"""Automatic daily backup check against S3-compatible storage (AWS S3 and IDrive e2).

For every active customer in the master list (``customers`` table) the newest object under the
customer's prefix is found with ListObjectsV2. A customer passes when that object is newer than
``max_age_hours`` (default 26) and is not empty. Results go to:

* the daily auto-check history (``cloud_check_history.save``) the dashboard reads, and
* the ledger (``job_entries``) as rows with source ``auto`` and reviewer ``ระบบอัตโนมัติ``;
  re-running on the same day replaces that day's automatic rows, never manual ones.

Standard library only: requests are signed with AWS Signature Version 4 here.

Usage:
    python3 cloud_auto_check.py --config auto_check.json jobs.sqlite3 [--dry-run] [--service cloud-server]

Configuration (JSON, no secrets) names, per service, the endpoint, region, bucket, prefix template and
the *names* of the environment variables that hold the access key, secret key and the optional
session token (temporary credentials). Keys are read from the environment
only (e.g. a systemd EnvironmentFile with mode 600), never from the config file.
"""
import argparse
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cloud_check_history
import cloud_job_import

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

class Bucket:
    """Minimal ListObjectsV2 client for one bucket on an S3-compatible endpoint."""

    def __init__(self, endpoint, region, bucket, access_key, secret_key, url_style='virtual', opener=None,
                 session_token=None):
        endpoint = endpoint.rstrip('/')
        if not endpoint.startswith(('https://', 'http://')):
            endpoint = 'https://' + endpoint
        parts = urllib.parse.urlsplit(endpoint)
        if url_style == 'virtual':
            self.base = f'{parts.scheme}://{bucket}.{parts.netloc}/'
        else:
            self.base = f'{parts.scheme}://{parts.netloc}/{_quote(bucket)}'
        self.region, self.access_key, self.secret_key = region, access_key, secret_key
        self.session_token = session_token or None
        self.open = opener or urllib.request.urlopen

    def _get(self, params):
        url = self.base + '?' + urllib.parse.urlencode(sorted(params.items()), quote_via=urllib.parse.quote)
        headers = sign('GET', url, self.region, self.access_key, self.secret_key, datetime.now(timezone.utc),
                       session_token=self.session_token)
        try:
            with self.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            code = ''
            try:
                code = ET.fromstring(exc.read()).findtext('Code') or ''
            except ET.ParseError:
                pass
            raise CheckError(f'HTTP {exc.code} {code}'.strip()) from None
        except (urllib.error.URLError, OSError) as exc:
            raise CheckError(f'เชื่อมต่อไม่ได้ ({getattr(exc, "reason", exc)})') from None

    def newest(self, prefix):
        """(key, size, last_modified UTC datetime, object count) of the newest object, or None."""
        best, count, token = None, 0, None
        for _ in range(MAX_PAGES):
            params = {'list-type': '2', 'prefix': prefix, 'max-keys': '1000'}
            if token:
                params['continuation-token'] = token
            try:
                root = ET.fromstring(self._get(params))
            except ET.ParseError:
                raise CheckError('คำตอบจาก storage อ่านไม่ได้') from None
            ns = S3_NS if root.tag.startswith(S3_NS) else ''
            for item in root.iter(f'{ns}Contents'):
                key = item.findtext(f'{ns}Key') or ''
                if key.endswith('/'):
                    continue                      # folder placeholder
                count += 1
                moment = _parse_time(item.findtext(f'{ns}LastModified') or '')
                size = int(item.findtext(f'{ns}Size') or 0)
                if best is None or moment > best[2]:
                    best = (key, size, moment)
            if (root.findtext(f'{ns}IsTruncated') or '').lower() != 'true':
                break
            token = root.findtext(f'{ns}NextContinuationToken')
            if not token:
                break
        else:
            raise CheckError(f'มีไฟล์มากเกินกว่าจะตรวจได้ (> {MAX_PAGES * 1000:,})')
        return None if best is None else (*best, count)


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


def judge(found, now, max_age_hours):
    """(status, text) for the newest object found under a customer prefix."""
    if found is None:
        return 'fail', 'ไม่พบไฟล์สำรอง'
    _key, size, moment, _count = found
    local = moment.astimezone(BKK)
    when = f'{local:%Y-%m-%d %H:%M}'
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
        for field in ('endpoint', 'region', 'bucket', 'access_key_env', 'secret_key_env'):
            if not t.get(field):
                raise SystemExit(f'config: targets.{service}.{field} is required')
        if '{serial}' not in t.get('prefix', '{serial}/'):
            raise SystemExit(f'config: targets.{service}.prefix must contain {{serial}}')
        if t.get('url_style', 'virtual') not in ('virtual', 'path'):
            raise SystemExit(f'config: targets.{service}.url_style must be "virtual" or "path"')
    for service in [s for s, t in targets.items() if 'CHANGE-ME' in t['endpoint'] + t['bucket']]:
        print(f'{service}: ยังไม่ได้ตั้งค่า bucket/endpoint — ข้าม (run setup-auto-check.sh)', file=sys.stderr)
        del targets[service]
    if not targets:
        raise SystemExit('config: no service is configured yet (run setup-auto-check.sh)')
    return config


def master_list(db_path, service):
    if not Path(db_path).is_file():
        raise CheckError(f'ไม่พบฐานข้อมูล {db_path}')
    with closing(sqlite3.connect(f'file:{Path(db_path).resolve()}?mode=ro', uri=True)) as db:
        has = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customers'").fetchone()
        if not has:
            raise CheckError('ยังไม่ได้นำเข้าแฟ้มหลักลูกค้า')
        return db.execute('SELECT serial, company FROM customers WHERE service=? AND active=1 ORDER BY serial',
                          (service,)).fetchall()


def check_service(service, target, db_path, now, environ=os.environ, opener=None, max_age_hours=26):
    """Check every customer of one service. Returns (rows, details, error)."""
    access, secret = environ.get(target['access_key_env']), environ.get(target['secret_key_env'])
    if not access or not secret:
        return [], {}, f'ไม่พบคีย์ใน {target["access_key_env"]} / {target["secret_key_env"]}'
    try:
        customers = master_list(db_path, service)
    except (CheckError, sqlite3.Error) as exc:
        return [], {}, str(exc)
    if not customers:
        return [], {}, 'ไม่มีลูกค้าในแฟ้มหลัก'
    token = environ.get(target['session_token_env']) if target.get('session_token_env') else None
    bucket = Bucket(target['endpoint'], target['region'], target['bucket'], access, secret,
                    target.get('url_style', 'virtual'), opener, token)
    template, overrides = target.get('prefix', '{serial}/'), target.get('prefixes') or {}
    rows, details, errors = [], {}, 0
    for serial, company in customers:
        prefix = overrides.get(serial) or template.format(serial=serial)
        try:
            found = bucket.newest(prefix)
            status, text = judge(found, now, max_age_hours)
        except CheckError as exc:
            found, status, text = None, 'fail', f'ตรวจไม่ได้: {exc}'
            errors += 1
        rows.append((serial, company, status, text))
        details[serial] = found
    error = None
    if errors == len(customers):
        error = f'ตรวจไม่ได้ทุกราย — {rows[0][3]}'   # likely wrong keys/bucket/endpoint
    return rows, details, error


def write_ledger(db_path, service, day, rows, details, storage):
    """Replace this day's automatic ledger rows for one service."""
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript(cloud_job_import.SCHEMA)
        db.execute("DELETE FROM job_entries WHERE service=? AND entry_date=? AND source='auto'", (service, day))
        backup = service == 'cloud-backup'
        for serial, company, status, _text in rows:
            found = details.get(serial)
            if found:
                local = found[2].astimezone(BKK)
                bdate, btime, size = local.strftime('%Y-%m-%d'), local.strftime('%H:%M:%S'), human_size(found[1])
            else:
                bdate, btime, size = '', '', ''
            db.execute('INSERT OR REPLACE INTO job_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                service, f'auto-{day}-{serial}', day, serial, company, 'ผ่าน' if status == 'pass' else 'ไม่ผ่าน',
                REVIEWER, REVIEWER, storage, bdate, btime, '' if backup else size, size if backup else '',
                '', '', 'auto'))


def run(config, db_path, services=SERVICES, dry_run=False, now=None, environ=os.environ, opener=None, out=sys.stdout):
    now = now or datetime.now(timezone.utc)
    max_age = float(config.get('max_age_hours', 26))
    day = (now.astimezone(BKK) - timedelta(days=1)).date().isoformat()
    status_code = 0
    for service in services:
        target = (config.get('targets') or {}).get(service)
        if not target:
            continue
        rows, details, error = check_service(service, target, db_path, now, environ, opener, max_age)
        passed = sum(r[2] == 'pass' for r in rows)
        print(f'{service}: {passed}/{len(rows)} ผ่าน' + (f' — {error}' if error else ''), file=out)
        for serial, company, status, text in rows:
            if status != 'pass':
                print(f'  ✗ {serial} {company}: {text}', file=out)
        if error or passed < len(rows):
            status_code = 1
        if dry_run:
            continue
        cloud_check_history.save(service, rows, error, now.astimezone(BKK))
        if rows and not error:
            write_ledger(db_path, service, day, rows, details, target.get('storage_label') or target['bucket'])
    return status_code


def main(argv=None):
    parser = argparse.ArgumentParser(description='Check customer backups on AWS S3 / IDrive e2 and record the results.')
    parser.add_argument('db', help='jobs.sqlite3 (with the customers master list)')
    parser.add_argument('--config', required=True, help='auto_check.json')
    parser.add_argument('--service', choices=SERVICES, action='append', help='only this service (repeatable)')
    parser.add_argument('--dry-run', action='store_true', help='print results only; write nothing')
    args = parser.parse_args(argv)
    return run(load_config(args.config), args.db, tuple(args.service or SERVICES), args.dry_run)


if __name__ == '__main__':
    sys.exit(main())
