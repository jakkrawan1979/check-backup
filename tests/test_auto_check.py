"""Tests for the automatic S3 / IDrive e2 check, against a local fake S3 server (fictional data)."""
import io
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest import mock
import urllib.parse
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cloud_auto_check as cac  # noqa: E402
import cloud_check_history  # noqa: E402
import cloud_job_import  # noqa: E402

NOW = datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)        # 07:00 Bangkok
DAY = '2026-12-10'
KEY, SECRET = 'TESTKEY', 'TESTSECRET'


def iso(dt):
    return dt.strftime('%Y-%m-%dT%H:%M:%S.000Z')


# bucket -> {key: (size, last modified)}
BUCKETS = {
    # one bucket per customer, serial in the name (with or without the dash)
    'bk-12-3456-daily': {
        'db-old.bak': (100, NOW - timedelta(days=3)),
        'db-new.bak': (5 * 1024 ** 2, NOW - timedelta(hours=5)),
        'logs/': (0, NOW - timedelta(hours=1)),                     # folder placeholder, ignored
    },
    'cloud123457': {'db.bak': (100, NOW - timedelta(days=3))},
    'd-1000-files': {'db.bak': (0, NOW - timedelta(hours=2))},
    # a shared bucket with one folder per customer
    'shared-backups': {
        '12-3459/db.bak': (2048, NOW - timedelta(hours=3)),
        '12-3460_company/a.bak': (10, NOW - timedelta(hours=1)),
        'other/x.bak': (1, NOW),
    },
    # bucket in another region (answers with a redirect unless signed for eu-west-1)
    'far-12-3461': {**{f'part-{i:04d}': (10, NOW - timedelta(hours=30)) for i in range(2500)},
                    'part-9999': (10, NOW - timedelta(hours=2))},
    # manual mapping target, and buckets nobody uses
    'odd-name': {'sub/x.bak': (4096, NOW - timedelta(hours=4))},
    'unrelated-1': {}, 'logs-123456789': {},
}
REGIONS = {'far-12-3461': 'eu-west-1'}


class FakeS3(BaseHTTPRequestHandler):
    required_token = None

    def log_message(self, *args):
        pass

    def do_GET(self):
        parts = urllib.parse.urlsplit(self.path)
        auth = self.headers.get('Authorization', '')
        region = auth.split('Credential=')[1].split('/')[2] if 'Credential=' in auth else ''
        url = f'http://{self.headers["Host"]}{self.path}'
        expected = cac.sign('GET', url, region, KEY, SECRET,
                            datetime.strptime(self.headers['x-amz-date'], '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc),
                            session_token=self.headers.get('x-amz-security-token'))
        if auth != expected['Authorization']:
            return self.reply(403, '<Error><Code>SignatureDoesNotMatch</Code></Error>')
        if FakeS3.required_token and self.headers.get('x-amz-security-token') != FakeS3.required_token:
            return self.reply(403, '<Error><Code>InvalidToken</Code></Error>')
        if parts.path == '/':
            names = ''.join(f'<Bucket><Name>{b}</Name></Bucket>' for b in BUCKETS)
            return self.reply(200, f'<ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                                   f'<Buckets>{names}</Buckets></ListAllMyBucketsResult>')
        bucket = urllib.parse.unquote(parts.path.strip('/'))
        if bucket not in BUCKETS:
            return self.reply(404, '<Error><Code>NoSuchBucket</Code></Error>')
        home = REGIONS.get(bucket, 'us-east-1')
        if region != home:
            return self.reply(301, '<Error><Code>PermanentRedirect</Code></Error>', {'x-amz-bucket-region': home})
        q = dict(urllib.parse.parse_qsl(parts.query))
        prefix, start, delim = q.get('prefix', ''), int(q.get('continuation-token', '0')), q.get('delimiter')
        objects = BUCKETS[bucket]
        if delim:
            tops = sorted({k.split('/')[0] + '/' for k in objects if '/' in k})
            body = ''.join(f'<CommonPrefixes><Prefix>{t}</Prefix></CommonPrefixes>' for t in tops)
            return self.reply(200, f'<ListBucketResult><IsTruncated>false</IsTruncated>{body}</ListBucketResult>')
        keys = sorted(k for k in objects if k.startswith(prefix))
        page, more = keys[start:start + 1000], start + 1000 < len(keys)
        body = ''.join(f'<Contents><Key>{k}</Key><LastModified>{iso(objects[k][1])}</LastModified>'
                       f'<Size>{objects[k][0]}</Size></Contents>' for k in page)
        token = f'<NextContinuationToken>{start + 1000}</NextContinuationToken>' if more else ''
        self.reply(200, f'<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                        f'<IsTruncated>{"true" if more else "false"}</IsTruncated>{token}{body}</ListBucketResult>')

    def reply(self, code, text, headers=None):
        data = text.encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header('Content-Type', 'application/xml')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


CUSTOMERS = [('12-3456', 1), ('12-3457', 1), ('D-1000', 1), ('12-3459', 1), ('12-3460', 1), ('12-3461', 1),
             ('12-3462', 1), ('ODD-1', 1), ('12-3499', 0)]


class AutoCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), FakeS3)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.endpoint = f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.db = self.dir / 'jobs.sqlite3'
        self._data_dir = cloud_check_history.DATA_DIR
        cloud_check_history.DATA_DIR = self.dir / 'history'
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(cloud_job_import.SCHEMA)
            db.execute('''CREATE TABLE customers (service TEXT, serial TEXT, accid TEXT, company TEXT, add_1 TEXT,
                add_2 TEXT, size TEXT, active INTEGER, imported_at TEXT, PRIMARY KEY (service, serial))''')
            for serial, active in CUSTOMERS:
                db.execute('INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?)',
                           ('cloud-backup', serial, '', f'บริษัท {serial}', '', '', '', active, ''))
            # a manual entry for the same day must survive
            db.execute('INSERT INTO job_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       ('cloud-backup', 'manual-1', DAY, '12-3456', 'บริษัท 12-3456', 'ผ่าน', 'คน', 'คน', 'x',
                        DAY, '01:00:00', '', '', '', '', 'manual'))
        self.config = {'targets': {'cloud-backup': {
            'endpoint': self.endpoint, 'region': 'us-east-1', 'url_style': 'path',
            'buckets': {'ODD-1': 'odd-name/sub/'}, 'storage_label': 'IDrive e2',
            'access_key_env': 'E2_KEY', 'secret_key_env': 'E2_SECRET', 'folder': ''}}}
        self.env = {'E2_KEY': KEY, 'E2_SECRET': SECRET}

    def tearDown(self):
        cloud_check_history.DATA_DIR = self._data_dir

    def run_check(self, **kw):
        out = io.StringIO()
        code = cac.run(self.config, self.db, ('cloud-backup',), now=NOW, environ=kw.pop('environ', self.env),
                       out=out, **kw)
        return code, out.getvalue()

    def history(self):
        return json.loads((self.dir / 'history' / f'{DAY}-cloud-backup.json').read_text())

    def test_finds_buckets_and_judges_each_customer(self):
        code, out = self.run_check()
        self.assertEqual(code, 1)
        doc = self.history()
        self.assertEqual(doc['state'], 'complete')
        rows = {r['serial']: r for r in doc['rows']}
        self.assertNotIn('12-3499', rows)                       # inactive customers are skipped
        # bucket named after the serial; newest file wins, shown in Bangkok time with the bucket
        self.assertEqual(rows['12-3456']['status'], 'pass')
        self.assertEqual(rows['12-3456']['detail'], '5.0 MB · 2026-12-11 02:00 · bk-12-3456-daily')
        backup = rows['12-3456']['backup']
        self.assertEqual({k: backup[k] for k in ('bucket', 'key', 'size', 'files', 'total', 'modified')}, {
            'bucket': 'bk-12-3456-daily', 'key': 'db-new.bak', 'size': 5 * 1024 ** 2, 'files': 2,
            'total': 5 * 1024 ** 2 + 100, 'modified': '2026-12-11T02:00:00+07:00'})
        self.assertEqual(backup['new'], {
            'rule': cac.RULE, 'files': 1, 'bytes': 5 * 1024 ** 2, 'empty': 0,
            'by_bucket': {'bk-12-3456-daily': {'files': 1, 'bytes': 5 * 1024 ** 2, 'empty': 0}},
            'list': [{'bucket': 'bk-12-3456-daily', 'key': 'db-new.bak', 'size': 5 * 1024 ** 2,
                      'modified': '2026-12-11T02:00:00+07:00'}]})
        self.assertEqual(rows['D-1000']['backup']['new']['empty'], 1)        # 0-byte file is counted as empty
        self.assertNotIn('backup', rows['12-3462'])
        # serial without the dash inside the bucket name; old file fails
        self.assertEqual(rows['12-3457']['reason'], 'ไฟล์ล่าสุดเก่ากว่า 3 วัน (2026-12-08 07:00 · cloud123457)')
        self.assertIn('0 ไบต์', rows['D-1000']['reason'])
        # folder per customer in a shared bucket (exact folder and folder with a suffix)
        self.assertEqual(rows['12-3459']['status'], 'pass')
        self.assertIn('shared-backups', rows['12-3459']['detail'])
        self.assertEqual(rows['12-3460']['status'], 'pass')
        # bucket in another region: redirect followed; newest object sits on the 3rd page
        self.assertEqual(rows['12-3461']['status'], 'pass')
        self.assertIn('far-12-3461', rows['12-3461']['detail'])
        # manual mapping in the config
        self.assertEqual(rows['ODD-1']['status'], 'pass')
        self.assertEqual(rows['12-3462']['reason'], 'ไม่พบ bucket หรือโฟลเดอร์ของลูกค้านี้')
        self.assertEqual((doc['passed'], doc['failed']), (5, 3))
        # longer number must not match (logs-123456789), unused buckets are listed
        self.assertIn('bucket ที่ไม่ตรงกับลูกค้าใด (2): unrelated-1, logs-123456789', out)
        self.assertIn('✗ 12-3462', out)

    def test_idrive_checks_backup_folder_where_there_is_one(self):
        extra = {'bk-12-3456-daily': {'$BACKUP/db 1.bak': (300, NOW - timedelta(hours=6))},
                 'shared-backups': {'12-3459/$BACKUP/x.bak': (50, NOW - timedelta(days=5))},
                 'cloud123457': {'$BACKUP/': (0, NOW - timedelta(days=9))},          # empty folder (placeholder)
                 'odd-name': {'sub/$BACKUP/y.bak': (70, NOW - timedelta(hours=1))}}
        for bucket, items in extra.items():
            BUCKETS[bucket].update(items)
        try:
            del self.config['targets']['cloud-backup']['folder']        # default for IDrive e2: $BACKUP
            self.run_check()
            rows = {r['serial']: r for r in self.history()['rows']}
        finally:
            for bucket, items in extra.items():
                for key in items:
                    BUCKETS[bucket].pop(key)
        # has $BACKUP: only its files count (the newer db-new.bak outside is ignored)
        self.assertEqual(rows['12-3456']['status'], 'pass')
        self.assertEqual(rows['12-3456']['detail'], '300 B · 2026-12-11 01:00 · bk-12-3456-daily · $BACKUP')
        backup = rows['12-3456']['backup']
        self.assertEqual((backup['key'], backup['files'], backup['new']['files']), ('$BACKUP/db 1.bak', 1, 1))
        # customer folder with an old $BACKUP: fail, although other files there are new
        self.assertEqual(rows['12-3459']['status'], 'fail')
        self.assertTrue(rows['12-3459']['reason'].startswith('ไฟล์ล่าสุดเก่ากว่า 5 วัน'))
        self.assertTrue(rows['12-3459']['reason'].endswith('· $BACKUP'))
        # empty $BACKUP folder: nothing to pass with
        self.assertEqual(rows['12-3457']['status'], 'fail')
        self.assertIn('ไม่พบไฟล์สำรอง', rows['12-3457']['reason'])
        # no $BACKUP folder: checked as before (whole bucket / folder)
        self.assertEqual(rows['12-3460']['status'], 'pass')
        self.assertEqual(rows['12-3461']['status'], 'pass')
        self.assertNotIn('$BACKUP', rows['12-3461']['detail'])
        self.assertEqual(rows['ODD-1']['detail'], '70 B · 2026-12-11 06:00 · odd-name · $BACKUP')

    def test_backup_folder_inside_dated_folders(self):
        """IDrive layout seen on a real customer: <serial>/<date>/$BACKUP/$C/<serial>/*.sql, with small catalog
        files written a minute later next to $BACKUP. Only the files inside $BACKUP count."""
        extra = {'12-3460_company/25-December-2026/$BACKUP/$C/12-3460/DATA2026.sql': (139_700_000, NOW - timedelta(hours=2, minutes=1)),
                 '12-3460_company/25-December-2026/$BACKUP/$C/12-3460/DATA2025.sql': (138_800_000, NOW - timedelta(hours=2, minutes=3)),
                 '12-3460_company/25-December-2026/catalog.acx': (16_384, NOW - timedelta(minutes=30)),
                 '12-3460_company/24-December-2026/$BACKUP/$C/12-3460/DATA2026.sql': (139_600_000, NOW - timedelta(hours=26)),
                 '12-3460_company/24-December-2026/catalog.acx': (16_384, NOW - timedelta(hours=25))}
        BUCKETS['shared-backups'].update(extra)
        try:
            del self.config['targets']['cloud-backup']['folder']        # default for IDrive e2: $BACKUP
            self.run_check()
            rows = {r['serial']: r for r in self.history()['rows']}
            out = io.StringIO()
            cac.show_files(self.config, self.db, '12-3460', environ=self.env, out=out, now=NOW)
        finally:
            for key in extra:
                BUCKETS['shared-backups'].pop(key)
        row = rows['12-3460']
        self.assertEqual(row['status'], 'pass')
        self.assertTrue(row['detail'].startswith('133.2 MB · '), row['detail'])
        self.assertTrue(row['detail'].endswith('· $BACKUP'), row['detail'])
        self.assertEqual(row['backup']['key'], '12-3460_company/25-December-2026/$BACKUP/$C/12-3460/DATA2026.sql')
        self.assertEqual(row['backup']['files'], 3)          # a.bak and the catalog files do not count
        text = out.getvalue()
        self.assertIn('ตรวจ: เฉพาะไฟล์ในโฟลเดอร์ $BACKUP', text)
        self.assertIn('ทั้งหมด 3 ไฟล์', text)
        self.assertNotIn('catalog.acx', text)
        self.assertNotIn('a.bak', text)
        self.assertEqual(cac.in_folder('c/$BACKUP/x', 'c/', '$BACKUP'), True)
        self.assertEqual(cac.in_folder('c/d/$BACKUP/$C/x', 'c/', '$BACKUP'), True)
        self.assertEqual(cac.in_folder('c/$BACKUP', 'c/', '$BACKUP'), False)              # a file named $BACKUP
        self.assertEqual(cac.in_folder('c/my$BACKUP/x', 'c/', '$BACKUP'), False)
        self.assertEqual(cac.in_folder('$BACKUP/x', 'c/', '$BACKUP'), False)             # outside the prefix
        self.assertEqual(cac.in_folder('c/a/data/$BACKUP/x', 'c/', 'data/$BACKUP'), True)
        self.assertEqual(cac.in_folder('c/data/a/$BACKUP/x', 'c/', 'data/$BACKUP'), False)
        self.assertEqual(cac.in_folder('x/$BACKUP/y', 'x/$BACKUP/', '$BACKUP'), True)    # prefix is the folder

    def test_show_files_lists_what_the_check_sees(self):
        BUCKETS['bk-12-3456-daily']['$BACKUP/db 1.bak'] = (300, NOW - timedelta(hours=6))
        try:
            del self.config['targets']['cloud-backup']['folder']
            out = io.StringIO()
            code = cac.show_files(self.config, self.db, '12-3456', environ=self.env, out=out, now=NOW)
        finally:
            BUCKETS['bk-12-3456-daily'].pop('$BACKUP/db 1.bak')
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn('bk-12-3456-daily/  ตรวจ: เฉพาะไฟล์ในโฟลเดอร์ $BACKUP', text)
        self.assertIn('ทั้งหมด 1 ไฟล์ 300 B', text)
        self.assertIn('2026-12-11 01:00       300 B  $BACKUP/db 1.bak', text)
        self.assertNotIn('db-new.bak', text)
        self.assertEqual(cac.show_files(self.config, self.db, 'NOPE', environ=self.env, out=io.StringIO()), 1)

    def test_other_provider_is_checked_with_the_main_storage(self):
        provider = {'id': 'wasabi-1', 'label': 'Wasabi', 'preset': 'wasabi', 'service': 'cloud-backup',
                    'endpoint': self.endpoint, 'region': 'us-east-1', 'url_style': 'path', 'enabled': True,
                    'buckets': {'12-3462': 'shared-backups/other/'}}
        self.config['providers'] = [provider,
                                    dict(provider, id='nokeys', label='B2'),                     # no keys: skipped
                                    dict(provider, id='off', label='Off', enabled=False)]       # disabled: ignored
        env = dict(self.env, PROVIDER_WASABI_1_ACCESS_KEY_ID=KEY, PROVIDER_WASABI_1_SECRET_ACCESS_KEY=SECRET)
        code, out = self.run_check(environ=env)
        doc = self.history()
        rows = {r['serial']: r for r in doc['rows']}
        # 12-3462 has no bucket on the main storage but one on Wasabi: now it passes, shown as "Wasabi:bucket"
        self.assertEqual(rows['12-3462']['status'], 'pass')
        self.assertIn('Wasabi:shared-backups', rows['12-3462']['detail'])
        self.assertEqual(rows['12-3462']['backup']['bucket'], 'Wasabi:shared-backups')
        self.assertEqual(doc['state'], 'complete')
        self.assertIn('B2: ยังไม่ได้ใส่คีย์ — ข้าม', out)
        self.assertNotIn('Off', out)
        self.assertIn('Wasabi:unrelated-1', out)
        db = sqlite3.connect(self.db)
        ledger = db.execute("SELECT storage FROM job_entries WHERE source='auto' AND serial='12-3462'").fetchone()
        db.close()
        self.assertIn('Wasabi:shared-backups', ledger[0])
        # a provider that cannot be read makes the day incomplete (no ledger rows written)
        provider['endpoint'] = 'http://127.0.0.1:9'
        self.config['providers'] = [provider]
        code, out = self.run_check(environ=env)
        doc = self.history()
        self.assertEqual(doc['state'], 'incomplete')
        self.assertIn('Wasabi: อ่านรายชื่อ bucket ไม่ได้', doc['error'])

    def test_failure_while_saving_is_reported_and_other_services_continue(self):
        sent = []

        def opener(request, timeout=None):
            sent.append(json.loads(request.data)['content'])
            return io.BytesIO(b'')

        self.config['notify'] = {'discord': {'webhook_env': 'HOOK'}}
        env = dict(self.env, HOOK='https://discord.com/api/webhooks/1/x')
        with mock.patch.object(cac, 'write_ledger', side_effect=sqlite3.OperationalError('database is locked')):
            code, out = self.run_check(environ=env, notify_opener=opener)
        self.assertEqual(code, 1)
        self.assertIn('database is locked', out)
        self.assertIn('ตรวจไม่ครบ', sent[0])
        self.assertIn('database is locked', sent[0])
        with mock.patch.object(cac, 'check_targets', side_effect=ValueError('boom')):
            code, out = self.run_check(environ=env, notify_opener=opener)
        self.assertEqual(code, 1)
        self.assertIn('boom', sent[-1])

    def test_crash_before_the_check_is_reported(self):
        path = self.dir / 'auto_check.json'
        path.write_text(json.dumps({'targets': {}, 'notify': {'discord': {'webhook_env': 'HOOK'}}}))
        with mock.patch.object(cac.cloud_notify, 'announce', return_value=['discord']) as announce, \
                mock.patch('sys.stderr', new_callable=io.StringIO):
            code = cac.main([str(self.db), '--config', str(path)])
        self.assertEqual(code, 2)
        self.assertIn('ตรวจไม่สำเร็จ', announce.call_args[0][1])
        self.assertIn('no service is configured', announce.call_args[0][2])

    def past_days(self, serial, counts, rule=cac.RULE, size=1_000_000):
        """Write history files for the days before DAY: `counts` new files per day, newest first."""
        cloud_check_history.DATA_DIR.mkdir(parents=True, exist_ok=True)
        for i, count in enumerate(counts, 1):
            day = (date.fromisoformat(DAY) - timedelta(days=i)).isoformat()
            new = {'files': count, 'bytes': count * size}
            if rule:
                new['rule'] = rule
            (cloud_check_history.DATA_DIR / f'{day}-cloud-backup.json').write_text(json.dumps(
                {'rows': [{'serial': serial, 'status': 'pass', 'backup': {'new': new}}]}))

    def test_warning_when_less_arrived_than_usual(self):
        found = ('k', 100, NOW, 1, 'b', 100, [('b', 'k', 1_000_000, NOW)])      # one file of 1 MB arrived
        warn = lambda: cac.shortfall('cloud-backup', '12-3456', found, DAY)      # noqa: E731
        self.assertEqual(warn(), '')                                             # no history yet
        self.past_days('12-3456', [3, 3])
        self.assertEqual(warn(), '')                                             # two days are not enough
        self.past_days('12-3456', [3, 3, 3, 1])
        self.assertEqual(warn(), '⚠ ได้น้อยกว่าปกติ: 1 ไฟล์ 976.6 KB (ปกติ 3 ไฟล์ 2.9 MB)')
        self.past_days('12-3456', [1, 1, 1], size=10_000_000)                    # same count, a tenth of the size
        self.assertIn('⚠', warn())
        self.past_days('12-3456', [1, 1, 1], size=1_200_000)                     # normal wobble
        self.assertEqual(warn(), '')
        self.past_days('12-3456', [6, 6, 6], rule=None)                          # counted the old way: ignored
        self.assertEqual(cac.shortfall('cloud-backup', '12-3456', found, '2020-01-01'), '')
        self.assertEqual(warn(), '')

    def test_warning_reaches_the_result_and_the_notification(self):
        sent = []

        def opener(request, timeout=None):
            sent.append(json.loads(request.data)['content'])
            return io.BytesIO(b'')

        self.config['notify'] = {'discord': {'webhook_env': 'HOOK'}, 'when': 'problems'}
        self.past_days('12-3456', [9, 9, 9])
        _, out = self.run_check(environ=dict(self.env, HOOK='https://discord.com/api/webhooks/1/x'),
                                notify_opener=opener)
        row = {r['serial']: r for r in self.history()['rows']}['12-3456']
        self.assertEqual(row['status'], 'pass')                                  # a warning, not a failure
        self.assertIn('⚠ ได้น้อยกว่าปกติ', row['detail'])
        self.assertEqual(row['backup']['new']['rule'], cac.RULE)
        self.assertIn('⚠ 12-3456', out)
        self.assertIn('⚠ 12-3456', sent[0])

    def test_unreadable_bucket_is_named_when_a_customer_is_not_found(self):
        real = cac.Client.top_folders

        def refuse(client, bucket):
            if bucket == 'unrelated-1':
                raise cac.CheckError('HTTP 403 AccessDenied')
            return real(client, bucket)

        with mock.patch.object(cac.Client, 'top_folders', refuse):
            _, out = self.run_check()
        rows = {r['serial']: r for r in self.history()['rows']}
        self.assertEqual(rows['12-3462']['reason'],
                         'ไม่พบ bucket หรือโฟลเดอร์ของลูกค้านี้ (เปิดดูไม่ได้ 1 bucket: unrelated-1)')
        self.assertIn('เปิดดูไม่ได้: unrelated-1 (HTTP 403 AccessDenied)', out)
        self.assertEqual(self.history()['state'], 'complete')
        self.assertEqual(rows['12-3456']['status'], 'pass')

    def test_paused_customers_are_not_checked(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(cac.PAUSE_SCHEMA)
            db.execute("INSERT INTO customer_paused VALUES ('cloud-backup','12-3456','moved','2026-12-10')")
        _, out = self.run_check()
        serials = [r['serial'] for r in self.history()['rows']]
        self.assertNotIn('12-3456', serials)
        self.assertIn('12-3457', serials)
        self.assertIn('หยุดตรวจ 1 ราย: 12-3456', out)
        self.assertNotIn('bk-12-3456-daily', out)          # their bucket is not reported as nobody's

    def test_a_customer_moved_to_one_storage_is_checked_only_there(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(cac.STORAGE_SCHEMA)
            db.execute("INSERT INTO customer_storage VALUES ('cloud-backup','12-3456','obs-1')")
        _, out = self.run_check()                                          # obs-1 is not configured yet
        row = {r['serial']: r for r in self.history()['rows']}['12-3456']
        self.assertEqual(row['status'], 'fail')                            # the old bucket no longer counts
        self.assertIn('ยังตรวจที่นั่นไม่ได้', row['reason'])
        self.assertNotIn('bk-12-3456-daily', out)                          # still known as theirs
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE customer_storage SET storage='main'")
        self.run_check()
        self.assertEqual({r['serial']: r for r in self.history()['rows']}['12-3456']['status'], 'pass')

    def test_a_backup_customer_can_be_moved_to_aws(self):
        # the Cloud-Server storage (AWS) holds bk-12-3456-daily; only a customer set to "_aws" is looked for there
        server = dict(self.config['targets']['cloud-backup'], access_key_env='AWS_K', secret_key_env='AWS_S')
        self.config['targets']['cloud-server'] = server
        env = dict(self.env, AWS_K=KEY, AWS_S=SECRET)
        labels = [t.get('storage_label') for t in cac.service_targets(self.config, 'cloud-backup')]
        self.assertEqual(labels, ['IDrive e2', 'AWS S3'])
        _, out = self.run_check(environ=env)
        self.assertNotIn('AWS S3:', out)                                   # nobody moved: AWS is not even listed
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(cac.STORAGE_SCHEMA)
            db.execute("INSERT INTO customer_storage VALUES ('cloud-backup','12-3456','_aws')")
        self.run_check(environ=env)
        rows = {r['serial']: r for r in self.history()['rows']}
        self.assertEqual(rows['12-3456']['status'], 'pass')
        self.assertIn('AWS S3:bk-12-3456-daily', rows['12-3456']['detail'])
        self.assertNotIn('AWS S3:', str([r for s, r in rows.items() if s != '12-3456']))

    def test_any_storage_can_be_borrowed_from_the_other_group(self):
        main = self.config['targets']['cloud-backup']
        self.config['targets']['cloud-server'] = dict(main, access_key_env='AWS_K', secret_key_env='AWS_S')
        self.config['providers'] = [{'id': 'obs-1', 'label': 'Huawei OBS', 'service': 'cloud-backup', 'enabled': True,
                                     'endpoint': main['endpoint'], 'region': main['region'], 'url_style': 'path',
                                     'buckets': {'1': 'own'}, 'moved_buckets': {'2': 'moved'}}]
        found = {t.get('provider_id'): t for t in cac.service_targets(self.config, 'cloud-server')}
        self.assertEqual(sorted(k for k in found if k), ['_idrive', 'obs-1'])
        self.assertTrue(found['_idrive']['only_chosen'] and found['obs-1']['only_chosen'])
        self.assertEqual(found['obs-1']['buckets'], {'2': 'moved'})           # not the other group's own list
        self.config['providers'][0]['enabled'] = False
        self.assertNotIn('obs-1', [t.get('provider_id') for t in cac.service_targets(self.config, 'cloud-server')])

    def test_each_result_says_where_the_customer_backs_up(self):
        self.run_check()
        stored = {r['serial']: r.get('storage') for r in self.history()['rows']}
        for row in self.history()['rows']:
            if row['status'] == 'pass':
                self.assertEqual(stored[row['serial']], 'IDrive e2', row)
        self.assertIn(None, stored.values())        # a customer with no bucket anywhere has no place

    def test_year_in_a_bucket_name_follows_the_calendar(self):
        mapping = {'1': 'pks-color/{year}', '2': 'plain/2026', '3': ['a/{year}/db', 'b']}
        mid = cac.expand_years(mapping, datetime(2026, 6, 1, tzinfo=timezone.utc))
        self.assertEqual(mid, {'1': ['pks-color/2026'], '2': 'plain/2026', '3': ['a/2026/db', 'b']})
        # just after new year in Thailand the files of the last 24 hours may be in either year's folder
        turn = cac.expand_years(mapping, datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc))
        self.assertEqual(turn['1'], ['pks-color/2026', 'pks-color/2027'])
        where, _ = cac.locate(None, [], [('1', '')], turn)
        self.assertEqual(where['1'], [('pks-color', '2026'), ('pks-color', '2027')])

    def test_probe_one_storage(self):
        def probe(storage='main', bucket='', serial='12-3456'):
            return cac.probe_storage(self.config, 'cloud-backup', storage, serial, bucket, self.env, None, NOW)

        ok, text = probe()
        self.assertTrue(ok, text)
        self.assertIn('bk-12-3456-daily', text)
        ok, text = probe(bucket='no-such-bucket')
        self.assertFalse(ok)
        self.assertIn('no-such-bucket', text)
        ok, text = probe(serial='99-9999')
        self.assertFalse(ok)
        self.assertIn('ไม่พบ bucket', text)
        ok, text = probe(storage='obs-1')
        self.assertFalse(ok)
        self.assertIn('ยังไม่ได้ตั้ง', text)

    def test_check_folder_setting(self):
        self.assertEqual(cac.check_folder('cloud-backup', {}), '$BACKUP')
        self.assertEqual(cac.check_folder('cloud-server', {}), '')
        self.assertEqual(cac.check_folder('cloud-backup', {'folder': '/data/$BACKUP/'}), 'data/$BACKUP')
        self.assertEqual(cac.check_folder('cloud-backup', {'folder': ''}), '')
        for bad in ('../x', 'a/../b', 'a\nb', 'a?b'):
            with self.assertRaises(cac.CheckError):
                cac.check_folder('cloud-backup', {'folder': bad})
        self.config['targets']['cloud-backup']['folder'] = '../etc'
        code, out = self.run_check()
        self.assertIn('ชื่อโฟลเดอร์ที่ตรวจไม่ถูกต้อง', out)

    def test_run_notifies_unless_dry_run(self):
        sent = []

        class Opener:
            def __call__(self, request, timeout=None):
                sent.append(json.loads(request.data)['content'])

                class R:
                    def read(self):
                        return b''

                    def __enter__(self):
                        return self

                    def __exit__(self, *a):
                        return False
                return R()
        self.config['notify'] = {'discord': {'webhook_env': 'HOOK'}}
        env = dict(self.env, HOOK='https://discord.com/api/webhooks/1/x')
        out = io.StringIO()
        cac.run(self.config, self.db, ('cloud-backup',), dry_run=True, now=NOW, environ=env, out=out,
                notify_opener=Opener())
        self.assertEqual(sent, [])
        cac.run(self.config, self.db, ('cloud-backup',), now=NOW, environ=env, out=out, notify_opener=Opener())
        self.assertEqual(len(sent), 1)
        self.assertIn('Cloud-Backup: ผ่าน 5/8', sent[0])
        self.assertIn('12-3462', sent[0])
        self.assertIn('ส่งแจ้งเตือนแล้ว: discord', out.getvalue())

    def test_serial_pattern(self):
        pat = cac.serial_pattern('12-3456')
        for name in ('12-3456', 'bk-12-3456-daily', 'cloud123456', 'x.12.3456', '12-3456backup'):
            self.assertTrue(pat.search(name), name)
        for name in ('112-3456', '12-34567', 'logs-123456789', '12-345'):
            self.assertFalse(pat.search(name), name)

    def test_ledger_rows_replace_on_rerun_and_keep_manual(self):
        self.run_check()
        self.run_check()
        with closing(sqlite3.connect(self.db)) as db:
            auto = db.execute("SELECT serial,status,reviewer,storage,backup_date,db_count,db_names FROM job_entries "
                              "WHERE source='auto' ORDER BY serial").fetchall()
            manual = db.execute("SELECT count(*) FROM job_entries WHERE source='manual'").fetchone()[0]
        self.assertEqual(len(auto), 8)
        self.assertEqual(manual, 1)
        ok = [r for r in auto if r[0] == '12-3456'][0]
        # only the file modified in the 24 h before the check counts as that day's backup (db-old.bak is 3 days old)
        self.assertEqual(ok[1:], ('ผ่าน', 'ระบบอัตโนมัติ', 'IDrive e2: bk-12-3456-daily', '2026-12-11',
                                  '1 ไฟล์ · 5.0 MB', '1. db-new.bak (5.0 MB)'))
        missing = [r for r in auto if r[0] == '12-3462'][0]
        self.assertEqual(missing[1], 'ไม่ผ่าน')
        self.assertEqual(missing[3], 'IDrive e2')

    def test_record_ledger_off_keeps_history_only(self):
        self.config['targets']['cloud-backup']['record_ledger'] = False
        code, out = self.run_check()
        self.assertIn('ไม่บันทึกลงรายการ', out)
        self.assertEqual(self.history()['state'], 'complete')
        with closing(sqlite3.connect(self.db)) as db:
            has = db.execute("SELECT 1 FROM sqlite_master WHERE name='job_entries'").fetchone()
            n = db.execute("SELECT count(*) FROM job_entries WHERE source='auto'").fetchone()[0] if has else 0
        self.assertEqual(n, 0)

    def test_file_names_are_cut_for_the_ledger(self):
        moment = NOW
        many = [('b', f'folder/file-{i:03d}.bak', 1024 * i, moment) for i in range(60)]
        text = cac.file_names(many)
        self.assertLessEqual(len(text), cac.NAMES_IN_LEDGER)
        self.assertTrue(text.startswith('file-000.bak (0 B), file-001.bak (1.0 KB)'))
        self.assertRegex(text, r'… อีก \d+ ไฟล์$')
        self.assertEqual(cac.file_names(many[:2]), 'file-000.bak (0 B), file-001.bak (1.0 KB)')
        self.assertEqual(cac.file_names(many[:3], numbered=True),
                         '1. file-000.bak (0 B), 2. file-001.bak (1.0 KB), 3. file-002.bak (2.0 KB)')
        self.assertLessEqual(len(cac.file_names(many, numbered=True)), cac.NAMES_IN_LEDGER)

    def test_dry_run_writes_nothing(self):
        self.run_check(dry_run=True)
        self.assertFalse((self.dir / 'history').exists())
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM job_entries WHERE source='auto'").fetchone()[0], 0)

    def test_wrong_secret_marks_service_incomplete_without_ledger_rows(self):
        code, out = self.run_check(environ={'E2_KEY': KEY, 'E2_SECRET': 'nope'})
        self.assertEqual(code, 1)
        doc = self.history()
        self.assertEqual(doc['state'], 'incomplete')
        self.assertIn('SignatureDoesNotMatch', doc['error'])
        self.assertIn('อ่านรายชื่อ bucket ไม่ได้', doc['error'])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM job_entries WHERE source='auto'").fetchone()[0], 0)

    def test_session_token_is_sent_and_signed(self):
        FakeS3.required_token = 'SESSION/TOKEN+abc='
        try:
            self.config['targets']['cloud-backup']['session_token_env'] = 'E2_TOKEN'
            _, out = self.run_check(environ=dict(self.env, E2_TOKEN='SESSION/TOKEN+abc='), dry_run=True)
            self.assertIn('cloud-backup: 5/8 ผ่าน', out)
            _, out = self.run_check(environ=dict(self.env, E2_TOKEN='expired'), dry_run=True)
            self.assertIn('InvalidToken', out)
        finally:
            FakeS3.required_token = None

    def test_unconfigured_target_is_skipped(self):
        path = self.dir / 'c.json'
        placeholder = dict(self.config['targets']['cloud-backup'], endpoint='https://CHANGE-ME.example')
        path.write_text(json.dumps({'targets': {'cloud-backup': self.config['targets']['cloud-backup'],
                                                'cloud-server': placeholder}}))
        self.assertEqual(list(cac.load_config(path)['targets']), ['cloud-backup'])
        path.write_text(json.dumps({'targets': {'cloud-server': placeholder}}))
        with self.assertRaises(SystemExit):
            cac.load_config(path)

    def test_missing_keys_reported(self):
        self.run_check(environ={})
        doc = self.history()
        self.assertEqual(doc['state'], 'incomplete')
        self.assertIn('E2_KEY', doc['error'])

    def test_signature_matches_aws_example(self):
        # Example from the AWS S3 Signature Version 4 documentation (ListObjects, GET /?max-keys=2&prefix=J).
        headers = cac.sign('GET', 'https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J', 'us-east-1',
                           'AKIAIOSFODNN7EXAMPLE', 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
                           datetime(2013, 5, 24, tzinfo=timezone.utc))
        self.assertTrue(headers['Authorization'].endswith(
            'Signature=34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7'))

    def test_aws_bucket_urls_follow_region(self):
        client = cac.Client('https://s3.ap-southeast-1.amazonaws.com', 'ap-southeast-1', 'k', 's')
        self.assertEqual(client._bucket_base('my-bkt'), ('https://my-bkt.s3.ap-southeast-1.amazonaws.com/', 'ap-southeast-1'))
        client.regions['my-bkt'] = 'us-west-2'
        self.assertEqual(client._bucket_base('my-bkt')[0], 'https://my-bkt.s3.us-west-2.amazonaws.com/')
        self.assertEqual(client._bucket_base('dotted.name')[0], 'https://s3.ap-southeast-1.amazonaws.com/dotted.name')

    def test_config_validation(self):
        path = self.dir / 'c.json'
        path.write_text(json.dumps({'targets': {'cloud-backup': {'endpoint': 'x'}}}))
        with self.assertRaises(SystemExit):
            cac.load_config(path)
        path.write_text(json.dumps({'targets': {'cloud-backup': dict(self.config['targets']['cloud-backup'],
                                                                     buckets=['x'])}}))
        with self.assertRaises(SystemExit):
            cac.load_config(path)


if __name__ == '__main__':
    unittest.main()
