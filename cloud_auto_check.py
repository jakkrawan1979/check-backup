"""Automatic daily backup check against S3-compatible storage (AWS S3 and IDrive e2).

No bucket names are configured: all buckets the key can see are listed (ListBuckets) and matched to the
active customers of the master list (``customers`` table):

1. ``buckets`` in the config, for exceptions (serial -> "bucket" or "bucket/folder");
2. a bucket whose name contains the serial ('12-3456' matches '12-3456-backup' or 'cloud123456');
3. otherwise a top-level folder named after the serial in a bucket that matched nobody by name.

The newest object found for a customer must be newer than ``max_age_hours`` (default 26) and not empty.
Results go to the daily auto-check history (``cloud_check_history.save``) the dashboard reads, and to the
ledger (``job_entries``) as rows with source ``auto`` and reviewer ``ระบบอัตโนมัติ``; re-running on the
same day replaces that day's automatic rows, never manual ones. Customers with no bucket, and buckets that
matched no customer, are printed so the mapping can be fixed.

Standard library only: requests are signed with AWS Signature Version 4 here. Keys (access key, secret
key, optional session token) are read from environment variables named in the config, never from the file.

Usage:
    python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3 [--dry-run] [--service cloud-server]
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import sqlite3
import statistics
import sys
import traceback
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import cloud_backup
import cloud_check_history
import cloud_job_import
import cloud_notify
import cloud_providers
import cloud_settings

BKK = timezone(timedelta(hours=7))
SERVICES = ('cloud-server', 'cloud-backup')
REVIEWER = 'ระบบอัตโนมัติ'
S3_NS = '{http://s3.amazonaws.com/doc/2006-03-01/}'
EMPTY_SHA256 = hashlib.sha256(b'').hexdigest()
MAX_PAGES = 200            # 200 x 1000 keys per customer prefix at most
TIMEOUT = 30


class CheckError(Exception):
    """A problem that stops one customer (or a whole service) from being checked."""


# ---------------------------------------------------------------- AWS Signature Version 4

def _quote(value, safe='-_.~'):
    return urllib.parse.quote(str(value), safe=safe)


def _hmac(key, text):
    return hmac.new(key, text.encode('utf-8'), hashlib.sha256).digest()


def sign(method, url, region, access_key, secret_key, now, service='s3', headers=None,
         payload_hash=EMPTY_SHA256, session_token=None):
    """Return the headers (incl. Authorization) for a SigV4-signed request.

    ``session_token`` (temporary credentials) is sent and signed as ``x-amz-security-token``.
    """
    parts = urllib.parse.urlsplit(url)
    amz_date = now.strftime('%Y%m%dT%H%M%SZ')
    scope_date = now.strftime('%Y%m%d')
    host = parts.netloc
    all_headers = {'host': host, 'x-amz-content-sha256': payload_hash, 'x-amz-date': amz_date}
    if session_token:
        all_headers['x-amz-security-token'] = session_token
    for k, v in (headers or {}).items():
        all_headers[k.lower()] = str(v).strip()
    names = sorted(all_headers)
    canonical_headers = ''.join(f'{k}:{all_headers[k]}\n' for k in names)
    signed_headers = ';'.join(names)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    canonical_query = '&'.join(f'{_quote(k)}={_quote(v)}' for k, v in sorted(query))
    canonical_uri = _quote(urllib.parse.unquote(parts.path or '/'), safe='-_.~/')
    canonical = '\n'.join([method, canonical_uri, canonical_query, canonical_headers, signed_headers, payload_hash])
    scope = f'{scope_date}/{region}/{service}/aws4_request'
    to_sign = '\n'.join(['AWS4-HMAC-SHA256', amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = _hmac(_hmac(_hmac(_hmac(('AWS4' + secret_key).encode(), scope_date), region), service), 'aws4_request')
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    out = {k: v for k, v in all_headers.items() if k != 'host'}
    out['Authorization'] = (f'AWS4-HMAC-SHA256 Credential={access_key}/{scope}, '
                            f'SignedHeaders={signed_headers}, Signature={signature}')
    return out


# ---------------------------------------------------------------- S3 listing

class Redirect(Exception):
    """AWS answered that the bucket lives in another region."""

    def __init__(self, region):
        super().__init__(region)
        self.region = region


class Client:
    """Minimal S3 client: ListBuckets plus ListObjectsV2 on any bucket of the account.

    Buckets are found automatically, so the config needs no bucket names. On AWS, a bucket in another
    region is detected from the redirect answer and retried against that region's endpoint.
    """

    def __init__(self, endpoint, region, access_key, secret_key, url_style='virtual', opener=None,
                 session_token=None):
        endpoint = endpoint.rstrip('/')
        if not endpoint.startswith(('https://', 'http://')):
            endpoint = 'https://' + endpoint
        parts = urllib.parse.urlsplit(endpoint)
        self.scheme, self.host = parts.scheme, parts.netloc
        self.aws = self.host.endswith('amazonaws.com')
        self.region, self.url_style = region, url_style
        self.access_key, self.secret_key = access_key, secret_key
        self.session_token = session_token or None
        self.open = opener or urllib.request.urlopen
        self.regions = {}                      # bucket -> region learnt from redirects

    def _host_for(self, region):
        return f's3.{region}.amazonaws.com' if self.aws else self.host

    def _bucket_base(self, bucket):
        region = self.regions.get(bucket, self.region)
        host = self._host_for(region)
        if self.url_style == 'virtual' and '.' not in bucket:
            return f'{self.scheme}://{bucket}.{host}/', region
        return f'{self.scheme}://{host}/{_quote(bucket)}', region

    def _get(self, base, region, params):
        url = base + ('?' + urllib.parse.urlencode(sorted(params.items()), quote_via=urllib.parse.quote) if params else '')
        headers = sign('GET', url, region, self.access_key, self.secret_key, datetime.now(timezone.utc),
                       session_token=self.session_token)
        try:
            with self.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            code, where = '', exc.headers.get('x-amz-bucket-region') if exc.headers else None
            try:
                doc = ET.fromstring(exc.read())
                code, where = doc.findtext('Code') or '', where or doc.findtext('Region')
            except ET.ParseError:
                pass
            if where and where != region and exc.code in (301, 307, 400):
                raise Redirect(where) from None
            raise CheckError(f'HTTP {exc.code} {code}'.strip()) from None
        except (urllib.error.URLError, OSError) as exc:
            raise CheckError(f'เชื่อมต่อไม่ได้ ({getattr(exc, "reason", exc)})') from None

    def _bucket_get(self, bucket, params):
        for _ in range(2):
            base, region = self._bucket_base(bucket)
            try:
                return self._xml(self._get(base, region, params))
            except Redirect as moved:
                self.regions[bucket] = moved.region
        raise CheckError('bucket ย้าย region ซ้ำ')

    @staticmethod
    def _xml(data):
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            raise CheckError('คำตอบจาก storage อ่านไม่ได้') from None
        # whatever namespace the answer uses: AWS's, none, or the storage's own (Huawei OBS)
        return root, root.tag[:root.tag.index('}') + 1] if root.tag.startswith('{') else ''

    def list_buckets(self):
        names, token = [], None
        for _ in range(MAX_PAGES):
            params = {'continuation-token': token} if token else {}
            try:
                root, ns = self._xml(self._get(f'{self.scheme}://{self._host_for(self.region)}/', self.region, params))
            except Redirect:
                raise CheckError('region ไม่ถูกต้อง') from None
            names += [b.findtext(f'{ns}Name') for b in root.iter(f'{ns}Bucket') if b.findtext(f'{ns}Name')]
            token = root.findtext(f'{ns}ContinuationToken')
            if not token:
                return names
        raise CheckError('มี bucket มากเกินไป')

    def _pages(self, bucket, params):
        token = marker = None
        for _ in range(MAX_PAGES):
            query = dict(params, **{'list-type': '2', 'max-keys': '1000'})
            if token:
                query['continuation-token'] = token
            if marker:
                query['marker'] = marker
            root, ns = self._bucket_get(bucket, query)
            yield root, ns
            if (root.findtext(f'{ns}IsTruncated') or '').lower() != 'true':
                return
            token = root.findtext(f'{ns}NextContinuationToken')
            if not token:                   # no ListObjectsV2 (e.g. Huawei OBS): page on from the last name
                last = root.findtext(f'{ns}NextMarker') or max(
                    [c.findtext(f'{ns}Key') or '' for c in root.iter(f'{ns}Contents')]
                    + [p.findtext(f'{ns}Prefix') or '' for p in root.iter(f'{ns}CommonPrefixes')], default='')
                if not last or (marker and last <= marker):     # stopping here would silently miss files
                    raise CheckError('อ่านรายการไฟล์หน้าถัดไปไม่ได้')
                marker = last
        raise CheckError(f'มีไฟล์มากเกินกว่าจะตรวจได้ (> {MAX_PAGES * 1000:,})')

    def top_folders(self, bucket):
        """Names of the top-level folders of a bucket (without the trailing slash)."""
        out = []
        for root, ns in self._pages(bucket, {'delimiter': '/'}):
            out += [(p.findtext(f'{ns}Prefix') or '').rstrip('/') for p in root.iter(f'{ns}CommonPrefixes')]
        return [f for f in out if f]

    def objects(self, bucket, prefix='', folders=False):
        """(key, size, last_modified UTC) of every object under the prefix.

        Folder placeholders (keys ending in /) are skipped unless ``folders`` is true.
        """
        for root, ns in self._pages(bucket, {'prefix': prefix} if prefix else {}):
            for item in root.iter(f'{ns}Contents'):
                key = item.findtext(f'{ns}Key') or ''
                if key.endswith('/') and not folders:
                    continue                      # folder placeholder
                yield key, int(item.findtext(f'{ns}Size') or 0), _parse_time(item.findtext(f'{ns}LastModified') or '')

    def newest(self, bucket, prefix='', since=None):
        """(key, size, last_modified UTC, object count, bucket, total bytes, arrivals) of the newest object, or None.

        arrivals: [(bucket, key, size, last_modified)] of objects modified after `since` (newest first).
        """
        return summarize(bucket, self.objects(bucket, prefix), since)


def summarize(bucket, items, since=None):
    """newest() for a list of (key, size, last_modified) of one bucket."""
    best, count, total, arrivals = None, 0, 0, []
    for key, size, moment in items:
        count += 1
        total += size
        if since is not None and moment > since:
            arrivals.append((bucket, key, size, moment))
        if best is None or moment > best[2]:
            best = (key, size, moment)
    arrivals.sort(key=lambda a: a[3], reverse=True)
    return None if best is None else (*best, count, bucket, total, arrivals)


def merge(hits):
    """One result from several newest() results (several buckets/folders of one customer), or None."""
    hits = [h for h in hits if h]
    if not hits:
        return None
    best = max(hits, key=lambda h: h[2])
    arrivals = sorted((a for h in hits for a in h[6]), key=lambda a: a[3], reverse=True)
    return (*best[:3], sum(h[3] for h in hits), best[4], sum(h[5] for h in hits), arrivals)


def serial_pattern(serial):
    """Regex finding a serial inside a bucket or folder name: '12-3456' matches '12-3456', '123456', 'x-12.3456-bk'."""
    parts = re.findall(r'[a-z0-9]+', str(serial).lower())
    if not parts:
        return None
    body = r'[-._]?'.join(map(re.escape, parts))
    # a digit edge may touch letters ('cloud123456') but not more digits; a letter edge touches neither
    before = r'(?<![0-9])' if body[0].isdigit() else r'(?<![a-z0-9])'
    after = r'(?![0-9])' if body[-1].isdigit() else r'(?![a-z0-9])'
    return re.compile(before + body + after)


def _parse_time(text):
    try:
        return datetime.fromisoformat(text.replace('Z', '+00:00')).astimezone(timezone.utc)
    except ValueError:
        raise CheckError(f'วันที่ไฟล์ไม่ถูกต้อง: {text[:40]}') from None


# ---------------------------------------------------------------- checking

def human_size(n):
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024


BASELINE_DAYS, MIN_BASELINE, LOOKBACK = 7, 3, 21     # "usual" = median of up to 7 of the last 21 days
LESS_THAN_USUAL = 0.7                       # warn under 70 % of the usual number of files or bytes
RULE = cloud_check_history.RULE
ARRIVAL_WINDOW = timedelta(hours=24)       # "files backed up that day" = modified in the 24 h before the check
NAMES_IN_LEDGER = 480                       # characters of file names kept in the ledger's name column


def file_names(arrivals, limit=NAMES_IN_LEDGER, numbered=False):
    """'a.bak (1.2 GB), b.bak (0 B)…' (or '1. a.bak (1.2 GB), 2. b.bak …' when numbered) for the ledger,
    newest first, cut to `limit` characters."""
    parts, used = [], 0
    for i, (_bucket, key, size, _moment) in enumerate(arrivals):
        part = f'{f"{i + 1}. " if numbered else ""}{key.rsplit("/", 1)[-1] or key} ({human_size(size)})'
        rest = len(arrivals) - i
        if used + len(part) + 2 > limit - (12 if rest > 1 else 0):
            parts.append(f'… อีก {rest} ไฟล์')
            break
        parts.append(part)
        used += len(part) + 2
    return ', '.join(parts)


def judge(found, now, max_age_hours):
    """(status, text) for the newest object found for a customer."""
    if found is None:
        return 'fail', 'ไม่พบไฟล์สำรอง'
    _key, size, moment, _count, bucket = found[:5]
    local = moment.astimezone(BKK)
    when = f'{local:%Y-%m-%d %H:%M} · {bucket}'
    age = (now - moment).total_seconds() / 3600
    if age > max_age_hours:
        days = age / 24
        span = f'{days:.0f} วัน' if days >= 2 else f'{age:.0f} ชม.'
        return 'fail', f'ไฟล์ล่าสุดเก่ากว่า {span} ({when})'
    if size <= 0:
        return 'fail', f'ไฟล์มีขนาด 0 ไบต์ ({when})'
    return 'pass', f'{human_size(size)} · {when}'


def load_config(path):
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    targets = config.get('targets') or {}
    unknown = set(targets) - set(SERVICES)
    if unknown:
        raise SystemExit(f'config: unknown service {sorted(unknown)} (use {", ".join(SERVICES)})')
    for service, t in targets.items():
        for field in ('endpoint', 'region', 'access_key_env', 'secret_key_env'):
            if not t.get(field):
                raise SystemExit(f'config: targets.{service}.{field} is required')
        if t.get('url_style', 'virtual') not in ('virtual', 'path'):
            raise SystemExit(f'config: targets.{service}.url_style must be "virtual" or "path"')
        if not isinstance(t.get('buckets') or {}, dict):
            raise SystemExit(f'config: targets.{service}.buckets must map serial -> "bucket" or "bucket/folder"')
    for service in [s for s, t in targets.items() if 'CHANGE-ME' in t['endpoint']]:
        print(f'{service}: ยังไม่ได้ตั้งค่า endpoint — ข้าม (run setup-auto-check.sh)', file=sys.stderr)
        del targets[service]
    if not targets and not cloud_providers.providers(config):
        raise SystemExit('config: no service is configured yet (run setup-auto-check.sh)')
    return config


PAUSE_SCHEMA = '''CREATE TABLE IF NOT EXISTS customer_paused (
 service TEXT NOT NULL, serial TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', since TEXT NOT NULL,
 PRIMARY KEY (service, serial)
);'''


STORAGE_SCHEMA = '''CREATE TABLE IF NOT EXISTS customer_storage (
 service TEXT NOT NULL, serial TEXT NOT NULL, storage TEXT NOT NULL, PRIMARY KEY (service, serial)
);'''


def chosen_storage(db_path, service):
    """{serial: 'main' or provider id} for customers moved to one storage; the others are looked for in all."""
    with closing(sqlite3.connect(f'file:{Path(db_path).resolve()}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_storage'").fetchone():
            return {}
        return dict(db.execute('SELECT serial, storage FROM customer_storage WHERE service=?', (service,)))


def probe_storage(config, service, storage, serial, bucket, environ, opener=None, now=None, max_age_hours=26):
    """(ok, text): try one storage for one customer, with the bucket typed on the page ('' = find it)."""
    now = now or datetime.now(timezone.utc)
    target = next((t for t in service_targets(config, service) if (t.get('provider_id') or 'main') == storage), None)
    if target is None:
        return False, 'ยังไม่ได้ตั้งค่าที่เก็บนี้ หรือปิดใช้อยู่'
    access, secret = environ.get(target['access_key_env']), environ.get(target['secret_key_env'])
    if not access or not secret:
        return False, 'ยังไม่ได้ตั้งคีย์บน server'
    token = environ.get(target['session_token_env']) if target.get('session_token_env') else None
    client = Client(target['endpoint'], target['region'], access, secret, target.get('url_style', 'virtual'),
                    opener, token)
    try:
        folder = check_folder(service, target)
        buckets = client.list_buckets()
        if bucket and bucket.partition('/')[0] not in buckets:
            return False, (f'เชื่อมต่อได้ แต่ไม่เห็น bucket “{bucket.partition("/")[0]}” '
                           f'(เห็น {len(buckets)} bucket: {", ".join(buckets[:10])}{" …" if len(buckets) > 10 else ""})')
        where, _ = locate(client, buckets, [(serial, '')], expand_years({serial: bucket} if bucket else {}, now))
        spots = where[serial]
        if not spots:
            return False, (f'เชื่อมต่อได้ แต่ไม่พบ bucket หรือโฟลเดอร์ที่มี {serial} '
                           f'(เห็น {len(buckets)} bucket: {", ".join(buckets[:10])}{" …" if len(buckets) > 10 else ""})')
        hits = []
        for name, prefix in spots:
            items, _used = only_folder(list(client.objects(name, prefix, folders=True)), prefix, folder)
            hits.append(summarize(name, [i for i in items if not i[0].endswith('/')], now - ARRIVAL_WINDOW))
    except CheckError as exc:
        return False, f'เชื่อมต่อไม่ได้ — {exc}'
    found = merge(hits)
    status, text = judge(found, now, max_age_hours)
    places = ', '.join(n + ('/' + p if p else '') for n, p in spots)
    count = f' · {found[3]:,} ไฟล์' if found else ''
    return status == 'pass', f'เชื่อมต่อได้ · {places}{count} · {"ผ่าน" if status == "pass" else "ไม่ผ่าน"}: {text}'


def paused_serials(db_path, service):
    """Customers the web page has set to "do not check"."""
    with closing(sqlite3.connect(f'file:{Path(db_path).resolve()}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_paused'").fetchone():
            return set()
        return {r[0] for r in db.execute('SELECT serial FROM customer_paused WHERE service=?', (service,))}


def master_list(db_path, service):
    if not Path(db_path).is_file():
        raise CheckError(f'ไม่พบฐานข้อมูล {db_path}')
    with closing(sqlite3.connect(f'file:{Path(db_path).resolve()}?mode=ro', uri=True)) as db:
        has = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customers'").fetchone()
        if not has:
            raise CheckError('ยังไม่ได้นำเข้าแฟ้มหลักลูกค้า')
        return db.execute('SELECT serial, company FROM customers WHERE service=? AND active=1 ORDER BY serial',
                          (service,)).fetchall()


YEAR = '{year}'            # in a typed bucket name: the current year, so nobody has to change it every January


def expand_years(mapping, now):
    """`mapping` with {year} filled in. Just after new year both years are searched: files of the last
    ARRIVAL_WINDOW may still be in the old year's folder."""
    years = sorted({(now - ARRIVAL_WINDOW).astimezone(BKK).year, now.astimezone(BKK).year})
    out = {}
    for serial, value in mapping.items():
        items = [value] if isinstance(value, str) else value
        if not isinstance(items, list) or not any(YEAR in str(i) for i in items):
            out[serial] = value
            continue
        out[serial] = list(dict.fromkeys(str(i).replace(YEAR, str(y)) for i in items for y in years))
    return out


def locate(client, buckets, customers, mapping, unreadable=None):
    """Where each customer's backups are: {serial: [(bucket, folder prefix)]}, plus buckets nobody uses.

    1. ``mapping`` from the config (serial -> "bucket" or "bucket/folder", or a list of those);
    2. buckets whose name contains the serial;
    3. top-level folders named after the serial, in buckets that matched no customer by name.

    Buckets whose folders cannot be listed are added to `unreadable` as (bucket, reason).
    """
    where, used = {}, set()
    patterns = {serial: serial_pattern(serial) for serial, _ in customers}
    for serial, _ in customers:
        manual = mapping.get(serial)
        if manual:
            spots = []
            for item in ([manual] if isinstance(manual, str) else manual):
                bucket, _, folder = str(item).partition('/')
                spots.append((bucket, folder))
            where[serial] = spots
        elif patterns[serial]:
            where[serial] = [(b, '') for b in buckets if patterns[serial].search(b)]
        else:
            where[serial] = []
        used.update(b for b, _ in where[serial])
    missing = [serial for serial, _ in customers if not where[serial]]
    if missing:
        for bucket in [b for b in buckets if b not in used]:
            try:
                folders = client.top_folders(bucket)
            except CheckError as exc:
                if unreadable is not None:
                    unreadable.append((bucket, str(exc)))
                continue
            for serial in missing:
                pat = patterns[serial]
                for folder in folders:
                    if pat and pat.search(folder.lower()):
                        where[serial].append((bucket, folder + '/'))
                        used.add(bucket)
    return where, [b for b in buckets if b not in used]


DEFAULT_FOLDER = {'cloud-backup': '$BACKUP'}   # IDrive e2: only the files inside the $BACKUP folder count
FOLDER_RE = re.compile(r'^[A-Za-z0-9$._ -]+(/[A-Za-z0-9$._ -]+)*$')


def check_folder(service, target):
    """The folder inside each customer's bucket (or customer folder) whose files are checked; '' = everything."""
    folder = str(target.get('folder', DEFAULT_FOLDER.get(service, '')) or '').strip().strip('/')
    if folder and (not FOLDER_RE.fullmatch(folder) or '..' in folder.split('/')):
        raise CheckError(f'ชื่อโฟลเดอร์ที่ตรวจไม่ถูกต้อง: {folder}')
    return folder


def check_folder_value(service, target):
    """The folder as configured (for the settings page), without validating it."""
    return str(target.get('folder', DEFAULT_FOLDER.get(service, '')) or '').strip().strip('/')


def in_folder(key, prefix, folder):
    """True when `key` lies inside the checked folder at any depth below `prefix`.

    '$BACKUP' matches 'c/$BACKUP/x' and 'c/25-December-2026/$BACKUP/$C/x' (IDrive puts it under dated folders);
    the folder is matched as whole path segments, so 'c/my$BACKUP/x' does not count.
    """
    if not key.startswith(prefix):
        return False
    if not folder or prefix.rstrip('/').endswith(folder):
        return True
    parts, dirs = folder.split('/'), key[len(prefix):].split('/')[:-1]
    return any(dirs[i:i + len(parts)] == parts for i in range(len(dirs) - len(parts) + 1))


def only_folder(items, prefix, folder):
    """(items, used): when some item lies inside the checked folder, only those count; otherwise all of them."""
    if not folder or prefix.rstrip('/').endswith(folder):
        return items, False
    inner = [i for i in items if in_folder(i[0], prefix, folder)]
    return (inner, True) if inner else (items, False)


def check_service(service, target, db_path, now, environ=os.environ, opener=None, max_age_hours=26):
    """Check every customer of one service on one storage. Returns (rows, details, error, unmatched buckets)."""
    rows, details, error, unmatched, _notes = check_targets(service, [target], db_path, now, environ, opener,
                                                            max_age_hours)
    return rows, details, error, unmatched


def check_targets(service, targets, db_path, now, environ=os.environ, opener=None, max_age_hours=26, places=None):
    """Check every customer of one service on all its storages (the main one plus other providers).

    A customer passes when a fresh backup is found in any of them. Buckets of other providers are shown as
    "Label:bucket". Returns (rows, details, error, unmatched buckets, notes); a provider without keys is skipped
    with a note, a provider that cannot be read makes the result incomplete (error).
    `places`, when given, is filled with {serial: name of the storage the customer backs up to, or None}.
    """
    try:
        customers = master_list(db_path, service)
        paused = paused_serials(db_path, service)
        chosen = chosen_storage(db_path, service)
    except (CheckError, sqlite3.Error) as exc:
        return [], {}, str(exc), [], []
    if not customers:
        return [], {}, 'ไม่มีลูกค้าในแฟ้มหลัก', [], []
    spots = {serial: [] for serial, _ in customers}     # serial -> [(client, bucket, prefix, folder, shown name)]
    unmatched, notes, failures, working, unreadable = [], [], [], 0, []
    usable = set()                                      # storages that could be listed
    storage_of = {}                                     # shown bucket name -> the storage's name
    moved = {chosen.get(serial) for serial, _ in customers if serial not in paused}
    for target in targets:
        only_chosen = target.get('only_chosen')
        if only_chosen and target['provider_id'] not in moved:
            continue
        extra = bool(target.get('provider_id'))
        label = target.get('storage_label') or service
        storage_name = target.get('storage_label') or MAIN_NAMES.get(service, service)
        access, secret = environ.get(target['access_key_env']), environ.get(target['secret_key_env'])
        if not access or not secret:
            if extra:
                notes.append(f'{label}: ยังไม่ได้ใส่คีย์ — ข้าม')
            else:
                failures.append(f'ไม่พบคีย์ใน {target["access_key_env"]} / {target["secret_key_env"]}')
            continue
        token = environ.get(target['session_token_env']) if target.get('session_token_env') else None
        client = Client(target['endpoint'], target['region'], access, secret, target.get('url_style', 'virtual'),
                        opener, token)
        try:
            folder = check_folder(service, target)
            buckets = client.list_buckets()
        except CheckError as exc:
            failures.append((f'{label}: ' if extra else '') + f'อ่านรายชื่อ bucket ไม่ได้ — {exc}'
                            if 'โฟลเดอร์' not in str(exc) else str(exc))
            continue
        working += 1
        key = target.get('provider_id') or 'main'
        usable.add(key)
        shown = (lambda b: f'{label}:{b}') if extra else (lambda b: b)
        refused = []
        where, free = locate(client, buckets, customers, expand_years(target.get('buckets') or {}, now), refused)
        notes += [f'เปิดดูไม่ได้: {shown(b)} ({why})' for b, why in refused]
        unreadable += [shown(b) for b, _ in refused]
        for serial, at in where.items():
            if chosen.get(serial) == key or (serial not in chosen and not only_chosen):
                spots[serial] += [(client, b, f, folder, shown(b)) for b, f in at]
                storage_of.update({shown(b): storage_name for b, _ in at})
        if not only_chosen:                             # AWS buckets are the Cloud-Server customers' own
            unmatched += [shown(b) for b in free]
    if not working:
        return [], {}, ' · '.join(failures) or 'ไม่มีที่เก็บข้อมูลที่ตรวจได้', [], notes
    skipped = [s for s, _ in customers if s in paused]
    if skipped:
        notes.append(f'หยุดตรวจ {len(skipped)} ราย: {", ".join(skipped)}')
    checked = [c for c in customers if c[0] not in paused]
    rows, details, errors = [], {}, 0
    if places is not None:
        names = {(t.get('provider_id') or 'main'): t.get('storage_label') or MAIN_NAMES.get(service, service)
                 for t in targets}
        for serial, _company in checked:
            where_at = sorted({storage_of[spot[4]] for spot in spots[serial]})
            places[serial] = ' + '.join(where_at) or names.get(chosen.get(serial))
    for serial, company in checked:
        if not spots[serial]:
            text = 'ไม่พบ bucket หรือโฟลเดอร์ของลูกค้านี้'
            if serial in chosen:
                name = next((t.get('storage_label') or service for t in targets
                             if (t.get('provider_id') or 'main') == chosen[serial]),
                            'ที่เก็บหลัก' if chosen[serial] == 'main' else chosen[serial])
                text += f' ที่ {name}'
                if chosen[serial] not in usable:
                    text = (f'ตั้งให้ตรวจที่ {name} แต่ยังตรวจที่นั่นไม่ได้ '
                            '(ยังไม่ได้ใส่คีย์ ปิดใช้ ถูกลบ หรือเชื่อมต่อไม่ได้)')
            if unreadable:                  # it may be inside one of these: say so instead of "there is none"
                more = ' …' if len(unreadable) > 5 else ''
                text += f' (เปิดดูไม่ได้ {len(unreadable)} bucket: {", ".join(unreadable[:5])}{more})'
            rows.append((serial, company, 'fail', text))
            details[serial] = None
            continue
        hits, problem, used = [], None, set()
        for client, bucket, prefix, folder, name in spots[serial]:
            try:
                items = list(client.objects(bucket, prefix, folders=True))
            except CheckError as exc:
                problem = f'ตรวจไม่ได้ ({name}): {exc}'
                continue
            items, found_folder = only_folder(items, prefix, folder)     # has the folder: only its files count
            if found_folder:
                used.add(folder)
            hits.append(summarize(name, [i for i in items if not i[0].endswith('/')], now - ARRIVAL_WINDOW))
        found = merge(hits)
        if found is None and problem:
            status, text = 'fail', problem
            errors += 1
        else:
            status, text = judge(found, now, max_age_hours)
            if used:
                text += ' · ' + ', '.join(sorted(used))
            if found is None:
                text += ' (' + ', '.join(n + ('/' + p if p else '') for _, _, p, _, n in spots[serial]) + ')'
        rows.append((serial, company, status, text))
        details[serial] = found
        if places is not None and found:                # it is where the newest file is
            places[serial] = storage_of.get(found[4], places.get(serial))
    error = ' · '.join(failures) or None            # a storage that could not be read: results are incomplete
    if not error and errors and errors == sum(1 for s, _ in checked if spots[s]):
        error = f'ตรวจไม่ได้ทุก bucket — {next(r[3] for r in rows if r[3].startswith("ตรวจไม่ได้"))}'
    return rows, details, error, unmatched, notes


def shortfall(service, serial, found, day):
    """A warning when clearly less arrived than this customer usually sends, else ''.

    Compared with the median of the last BASELINE_DAYS days (before `day`) on which something arrived; needs
    MIN_BASELINE such days. Only days counted by the same rule (RULE) are used.
    """
    past = []
    for back in range(1, LOOKBACK + 1):
        earlier = (date.fromisoformat(day) - timedelta(days=back)).isoformat()
        try:
            doc = cloud_check_history.read(service, earlier) or {}
        except (OSError, ValueError):
            continue
        for row in doc.get('rows') or []:
            new = (row.get('backup') or {}).get('new') or {}
            if row.get('serial') == serial and new.get('rule') == RULE and new.get('files'):
                past.append((new['files'], new.get('bytes') or 0))
        if len(past) >= BASELINE_DAYS:
            break
    if len(past) < MIN_BASELINE:
        return ''
    usual_files = statistics.median_low(p[0] for p in past)
    usual_bytes = statistics.median_low(p[1] for p in past)
    arrivals = found[6] if found and len(found) > 6 else []
    files, size = len(arrivals), sum(a[2] for a in arrivals)
    if files >= usual_files * LESS_THAN_USUAL and size >= usual_bytes * LESS_THAN_USUAL:
        return ''
    return (f'⚠ ได้น้อยกว่าปกติ: {files} ไฟล์ {human_size(size)} '
            f'(ปกติ {usual_files} ไฟล์ {human_size(usual_bytes)})')


def add_warnings(service, rows, details, day):
    """rows with the shortfall warning added to the text of the customers that passed."""
    out = []
    for serial, company, status, text in rows:
        warning = shortfall(service, serial, details.get(serial), day) if status == 'pass' else ''
        out.append((serial, company, status, f'{text} · {warning}' if warning else text))
    return out


# A customer can be moved to any storage, also one that belongs to the other group. Such a "borrowed" storage is
# only searched for customers moved there, and keeps its own bucket list for them.
MAIN_NAMES = {'cloud-server': 'AWS S3', 'cloud-backup': 'IDrive e2'}
BORROWED = {'cloud-server': ('_aws', 'aws_buckets'), 'cloud-backup': ('_idrive', 'idrive_buckets')}  # by owner
# the ids start with "_", which a provider id cannot, so they never collide


def borrowed_storages(config, service):
    """[{id, name, on, holder, field, provider}] of the other group's storages a `service` customer can move to."""
    targets = config.get('targets') or {}
    own = targets.get(service)
    if own is None:
        return []
    out = []
    for other, target in targets.items():
        if other != service and other in BORROWED and target:
            sid = BORROWED[other][0]
            out.append({'id': sid, 'name': MAIN_NAMES[other], 'on': not target.get('disabled'), 'holder': own,
                        'field': BORROWED[other][1], 'provider': None, 'target': target})
    for p in cloud_providers.providers(config):
        if p.get('service') != service:
            out.append({'id': p['id'], 'name': p.get('label') or p['id'], 'on': bool(p.get('enabled')), 'holder': p,
                        'field': 'moved_buckets', 'provider': p, 'target': None})
    return out


def service_targets(config, service):
    """The storages that can hold one service's backups: targets.<service>, its providers, and borrowed ones."""
    main = (config.get('targets') or {}).get(service)
    out = [main] if main and not main.get('disabled') else []       # switched off on the settings page
    folder = check_folder_value(service, main) if main else None
    out += [cloud_providers.as_target(p, folder) for p in cloud_providers.providers(config)
            if p.get('service') == service and p.get('enabled')]
    for s in borrowed_storages(config, service):
        if not s['on']:
            continue
        if s['provider']:
            target = cloud_providers.as_target(s['provider'], folder)
        else:
            target = {k: s['target'][k] for k in ('endpoint', 'region', 'url_style', 'access_key_env',
                                                  'secret_key_env', 'session_token_env') if k in s['target']}
            target.update(folder=folder, storage_label=s['name'], provider_id=s['id'])
        buckets = s['holder'].get(s['field'])
        out.append(dict(target, buckets=buckets if isinstance(buckets, dict) else {}, only_chosen=True))
    return out


def write_ledger(db_path, service, day, rows, details, storage):
    """Replace this day's automatic ledger rows for one service."""
    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:      # wait if the web page is writing
        db.executescript(cloud_job_import.SCHEMA)
        db.execute("DELETE FROM job_entries WHERE service=? AND entry_date=? AND source='auto'", (service, day))
        backup = service == 'cloud-backup'
        for serial, company, status, _text in rows:
            found = details.get(serial)
            names, count = '', ''
            if found:
                local = found[2].astimezone(BKK)
                bdate, btime, size = local.strftime('%Y-%m-%d'), local.strftime('%H:%M:%S'), human_size(found[1])
                arrivals = found[6] if len(found) > 6 else []
                buckets = sorted({a[0] for a in arrivals}) or [found[4]]
                where = f'{storage}: {", ".join(buckets)}'
                if arrivals:
                    size = human_size(sum(a[2] for a in arrivals))
                    count = f'{len(arrivals)} ไฟล์'
                    names = file_names(arrivals, numbered=backup)      # IDrive e2 (Cloud-Backup): 1. … 2. …
            else:
                bdate, btime, size, where = '', '', '', storage
            # Cloud-Server: size column = size of the day's files; Cloud-Backup: "Size / ฐาน" = number of files
            db.execute('INSERT OR REPLACE INTO job_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                service, f'auto-{day}-{serial}', day, serial, company, 'ผ่าน' if status == 'pass' else 'ไม่ผ่าน',
                REVIEWER, REVIEWER, where, bdate, btime, size if not backup else '',
                (f'{count} · {size}' if count else size) if backup else '', names, '', 'auto'))


def recording(target):
    """Whether results of this service go into the daily ledger (setting "record_ledger", default on)."""
    return target.get('record_ledger', True) is not False


def run(config, db_path, services=SERVICES, dry_run=False, now=None, environ=os.environ, opener=None, out=sys.stdout,
        notify_opener=None, smtp_factory=None):
    now = now or datetime.now(timezone.utc)
    max_age = float(config.get('max_age_hours', 26))
    day = (now.astimezone(BKK) - timedelta(days=1)).date().isoformat()
    status_code, results = 0, []
    for service in services:
        targets = service_targets(config, service)
        if not targets:
            continue
        places = {}
        try:
            rows, details, error, unmatched, notes = check_targets(service, targets, db_path, now, environ, opener,
                                                                   max_age, places)
        except Exception as exc:                  # noqa: BLE001 - report it, and go on with the other service
            traceback.print_exc(file=out)
            rows, details, error, unmatched, notes = [], {}, f'การตรวจหยุดเพราะข้อผิดพลาด — {exc}', [], []
        try:
            rows = add_warnings(service, rows, details, day)
        except Exception:                         # noqa: BLE001 - a warning must never stop the check
            traceback.print_exc(file=out)
        results.append((service, rows, error))
        passed = sum(r[2] == 'pass' for r in rows)
        print(f'{service}: {passed}/{len(rows)} ผ่าน' + (f' — {error}' if error else ''), file=out)
        for note in notes:
            print(f'  {note}', file=out)
        for serial, company, status, text in rows:
            if status != 'pass':
                print(f'  ✗ {serial} {company}: {text}', file=out)
            elif cloud_notify.WARNING in text:
                print(f'  ⚠ {serial} {company}: {text}', file=out)
        if unmatched:
            shown = ', '.join(unmatched[:40]) + (f' … (+{len(unmatched) - 40})' if len(unmatched) > 40 else '')
            print(f'  bucket ที่ไม่ตรงกับลูกค้าใด ({len(unmatched)}): {shown}', file=out)
        if error or passed < len(rows):
            status_code = 1
        if dry_run:
            continue
        try:
            cloud_check_history.save(service, rows, error, now.astimezone(BKK), details=details, places=places)
            target = (config.get('targets') or {}).get(service) or {}
            if rows and not error and not recording(target):
                print(f'  ไม่บันทึกลงรายการ (ปิดการบันทึกของ {service} ไว้ในหน้าตั้งค่า)', file=out)
            if rows and not error and recording(target):
                write_ledger(db_path, service, day, rows, details, targets[0].get('storage_label') or service)
        except Exception as exc:                  # noqa: BLE001 - a result that is not saved must still be told
            traceback.print_exc(file=out)
            status_code = 1
            results[-1] = (service, rows, ' · '.join(filter(None, [error, f'บันทึกผลไม่สำเร็จ — {exc}'])))
    if not dry_run:
        sent = cloud_notify.notify(config, day, results, environ, opener=notify_opener, smtp_factory=smtp_factory)
        if sent:
            print('ส่งแจ้งเตือนแล้ว: ' + ', '.join(sent), file=out)
    return status_code


def show_files(config, db_path, serial, environ=os.environ, opener=None, out=sys.stdout, now=None, limit=25):
    """Print what the check sees for one customer: where it looked, and the newest files with their sizes."""
    now = now or datetime.now(timezone.utc)
    shown = False
    for service, target in [(s, t) for s in SERVICES for t in service_targets(config, s)]:
        access, secret = environ.get(target['access_key_env']), environ.get(target['secret_key_env'])
        try:
            customers = [c for c in master_list(db_path, service) if c[0] == serial]
        except (CheckError, sqlite3.Error):
            continue
        if not customers or not access or not secret:
            continue
        if target.get('only_chosen') and chosen_storage(db_path, service).get(serial) != target['provider_id']:
            continue
        shown = True
        token = environ.get(target['session_token_env']) if target.get('session_token_env') else None
        client = Client(target['endpoint'], target['region'], access, secret, target.get('url_style', 'virtual'),
                        opener, token)
        print(f'{service} · {target.get("storage_label") or service}: {serial} {customers[0][1]}', file=out)
        try:
            folder = check_folder(service, target)
            where, _ = locate(client, client.list_buckets(), customers, expand_years(target.get('buckets') or {}, now))
        except CheckError as exc:
            print(f'  ตรวจไม่ได้: {exc}', file=out)
            continue
        if not where[serial]:
            print('  ไม่พบ bucket หรือโฟลเดอร์ของลูกค้านี้', file=out)
        for bucket, prefix in where[serial]:
            items, used = only_folder(list(client.objects(bucket, prefix, folders=True)), prefix, folder)
            files = [i for i in items if not i[0].endswith('/')]
            day = [i for i in files if i[2] > now - ARRIVAL_WINDOW]
            print(f'  {bucket}/{prefix}  ตรวจ: {f"เฉพาะไฟล์ในโฟลเดอร์ {folder}" if used else "ทั้ง bucket/โฟลเดอร์"}',
                  file=out)
            print(f'  ทั้งหมด {len(files):,} ไฟล์ {human_size(sum(i[1] for i in files))} · '
                  f'24 ชม.ล่าสุด {len(day):,} ไฟล์ {human_size(sum(i[1] for i in day))}', file=out)
            for key, size, moment in sorted(files, key=lambda i: i[2], reverse=True)[:limit]:
                print(f'    {moment.astimezone(BKK):%Y-%m-%d %H:%M}  {human_size(size):>10}  {key}', file=out)
    if not shown:
        print(f'ไม่พบลูกค้า {serial} ในแฟ้มหลัก หรือยังไม่มีคีย์', file=out)
        return 1
    return 0


def test_notify(config, environ=os.environ, out=sys.stdout):
    """Send a sample message to every configured channel (no storage is checked)."""
    settings = config.get('notify') or {}
    found = cloud_notify.channels(settings, environ)
    if not found:
        print('ยังไม่ได้ตั้งค่าช่องทางแจ้งเตือน (Discord webhook หรือ e-mail)', file=out)
        return 1
    day = (datetime.now(BKK) - timedelta(days=1)).date().isoformat()
    sample = [('cloud-server', [('TEST-0001', 'ทดสอบการแจ้งเตือน', 'fail', 'ข้อความทดสอบจาก Cloud Check')], None)]
    sent = cloud_notify.notify(config, day, sample, environ, force=True)
    print('ส่งข้อความทดสอบแล้ว: ' + (', '.join(sent) or '-'), file=out)
    return 0 if len(sent) == len(found) else 1


def tell_failure(config, title, text, environ=os.environ):
    """Send a failure notice to the configured channels, whatever the "when" setting says."""
    try:
        cloud_notify.announce(config, f'[Cloud Check] {title}', f'Cloud Check: {title}\n{text}', environ)
    except Exception:                             # noqa: BLE001 - nothing left to report it with
        traceback.print_exc()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Check customer backups on AWS S3 / IDrive e2 and record the results.')
    parser.add_argument('db', help='jobs.sqlite3 (with the customers master list)')
    parser.add_argument('--config', required=True, help='auto_check.json')
    parser.add_argument('--service', choices=SERVICES, action='append', help='only this service (repeatable)')
    parser.add_argument('--dry-run', action='store_true', help='print results only; write nothing, notify nobody')
    parser.add_argument('--test-notify', action='store_true', help='send a test message to Discord / e-mail and exit')
    parser.add_argument('--scheduled', action='store_true',
                        help='run only if one of the times in "schedule" has come (the timer calls this every 5 minutes)')
    parser.add_argument('--files', metavar='SERIAL', help='list the files the check sees for one customer and exit')
    args = parser.parse_args(argv)
    raw = json.loads(Path(args.config).read_text(encoding='utf-8'))
    if args.test_notify:
        return test_notify(raw)
    if args.files:
        try:
            return show_files(load_config(args.config), args.db, args.files.strip())
        except CheckError as exc:
            print(f'ตรวจไม่ได้: {exc}', file=sys.stderr)
            return 2
    keys = []
    if args.scheduled:
        cloud_backup.run_daily(args.db, cloud_check_history.DATA_DIR,
                               lambda text: tell_failure(raw, 'สำรองข้อมูลไม่สำเร็จ', text))
        now = datetime.now(timezone.utc)
        state = cloud_settings.read_state(args.config)
        keys = cloud_settings.due(cloud_settings.schedule(raw), now, set(state.get('done') or []))
        if 'done' not in state:                          # first tick after install: start with the next time
            cloud_settings.mark_done(keys, args.config, ran=False)
            return 0
        if not keys:
            return 0
        print('รอบตามเวลา: ' + ', '.join(keys))
        cloud_settings.mark_done(keys, args.config)      # before running: a crash must not retry every 5 minutes
    try:
        code = run(load_config(args.config), args.db, tuple(args.service or SERVICES), args.dry_run)
    except (Exception, SystemExit) as exc:        # noqa: BLE001 - the slot is used up: somebody has to know
        traceback.print_exc()
        if not args.dry_run:
            tell_failure(raw, 'ตรวจไม่สำเร็จ', f'การตรวจหยุดเพราะข้อผิดพลาด: {exc}')
        return 2
    if not args.dry_run and not args.scheduled:
        cloud_settings.mark_done([], args.config)        # records last_run for a manual run
    return code


if __name__ == '__main__':
    sys.exit(main())
