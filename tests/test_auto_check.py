"""Tests for the automatic S3 / IDrive e2 check, against a local fake S3 server (fictional data)."""
import io
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.parse
from contextlib import closing
from datetime import datetime, timedelta, timezone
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


# bucket contents: key -> (size, last modified)
OBJECTS = {
    'T-OK/': (0, NOW - timedelta(hours=1)),                       # folder placeholder, ignored
    'T-OK/db-old.bak': (100, NOW - timedelta(days=3)),
    'T-OK/db-new.bak': (5 * 1024 ** 2, NOW - timedelta(hours=5)),
    'T-OLD/db.bak': (100, NOW - timedelta(days=3)),
    'T-ZERO/db.bak': (0, NOW - timedelta(hours=2)),
    'custom/path/T-OVR.bak': (2048, NOW - timedelta(hours=3)),
}
for i in range(2500):                                              # forces 3 pages
    OBJECTS[f'T-MANY/part-{i:04d}'] = (10, NOW - timedelta(hours=30))
OBJECTS['T-MANY/part-9999'] = (10, NOW - timedelta(hours=2))


class FakeS3(BaseHTTPRequestHandler):
    bucket = 'cust-bucket'
    requests = []
    required_token = None

    def log_message(self, *args):
        pass

    def do_GET(self):
        parts = urllib.parse.urlsplit(self.path)
        url = f'http://{self.headers["Host"]}{self.path}'
        expected = cac.sign('GET', url, 'us-east-1', KEY, SECRET,
                            datetime.strptime(self.headers['x-amz-date'], '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc),
                            session_token=self.headers.get('x-amz-security-token'))
        FakeS3.requests.append(self.path)
        if FakeS3.required_token and self.headers.get('x-amz-security-token') != FakeS3.required_token:
            return self.reply(403, '<Error><Code>InvalidToken</Code></Error>')
        if self.headers.get('Authorization') != expected['Authorization']:
            return self.reply(403, '<Error><Code>SignatureDoesNotMatch</Code></Error>')
        if parts.path != f'/{self.bucket}':
            return self.reply(404, '<Error><Code>NoSuchBucket</Code></Error>')
        q = dict(urllib.parse.parse_qsl(parts.query))
        prefix, start = q.get('prefix', ''), int(q.get('continuation-token', '0'))
        keys = sorted(k for k in OBJECTS if k.startswith(prefix))
        page = keys[start:start + 1000]
        more = start + 1000 < len(keys)
        body = ''.join(f'<Contents><Key>{k}</Key><LastModified>{iso(OBJECTS[k][1])}</LastModified>'
                       f'<Size>{OBJECTS[k][0]}</Size></Contents>' for k in page)
        token = f'<NextContinuationToken>{start + 1000}</NextContinuationToken>' if more else ''
        self.reply(200, f'<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                        f'<IsTruncated>{"true" if more else "false"}</IsTruncated>{token}{body}</ListBucketResult>')

    def reply(self, code, text):
        data = text.encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/xml')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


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
            for serial, active in (('T-OK', 1), ('T-OLD', 1), ('T-ZERO', 1), ('T-NONE', 1), ('T-MANY', 1),
                                   ('T-OVR', 1), ('T-GONE', 0)):
                db.execute('INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?)',
                           ('cloud-backup', serial, '', f'บริษัท {serial}', '', '', '', active, ''))
            # a manual entry for the same day must survive
            db.execute('INSERT INTO job_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       ('cloud-backup', 'manual-1', DAY, 'T-OK', 'บริษัท T-OK', 'ผ่าน', 'คน', 'คน', 'x',
                        DAY, '01:00:00', '', '', '', '', 'manual'))
        self.config = {'targets': {'cloud-backup': {
            'endpoint': self.endpoint, 'region': 'us-east-1', 'bucket': 'cust-bucket', 'url_style': 'path',
            'prefix': '{serial}/', 'prefixes': {'T-OVR': 'custom/path/T-OVR'}, 'storage_label': 'IDrive e2',
            'access_key_env': 'E2_KEY', 'secret_key_env': 'E2_SECRET'}}}
        self.env = {'E2_KEY': KEY, 'E2_SECRET': SECRET}

    def tearDown(self):
        cloud_check_history.DATA_DIR = self._data_dir

    def run_check(self, **kw):
        out = io.StringIO()
        code = cac.run(self.config, self.db, ('cloud-backup',), now=NOW, environ=kw.pop('environ', self.env),
                       out=out, **kw)
        return code, out.getvalue()

    def test_judges_each_customer(self):
        code, out = self.run_check()
        self.assertEqual(code, 1)
        doc = json.loads((self.dir / 'history' / f'{DAY}-cloud-backup.json').read_text())
        self.assertEqual(doc['state'], 'complete')
        rows = {r['serial']: r for r in doc['rows']}
        self.assertNotIn('T-GONE', rows)                       # inactive customers are skipped
        self.assertEqual(rows['T-OK']['status'], 'pass')
        self.assertIn('5.0 MB', rows['T-OK']['detail'])       # newest file, not the old one
        self.assertIn('2026-12-11 02:00', rows['T-OK']['detail'])   # shown in Bangkok time
        self.assertEqual(rows['T-OLD']['reason'], 'ไฟล์ล่าสุดเก่ากว่า 3 วัน (2026-12-08 07:00)')
        self.assertIn('0 ไบต์', rows['T-ZERO']['reason'])
        self.assertEqual(rows['T-NONE']['reason'], 'ไม่พบไฟล์สำรอง')
        self.assertEqual(rows['T-MANY']['status'], 'pass')    # newest object sits on the 3rd page
        self.assertEqual(rows['T-OVR']['status'], 'pass')     # per-customer prefix override
        self.assertEqual((doc['passed'], doc['failed']), (3, 3))
        self.assertIn('✗ T-OLD', out)

    def test_ledger_rows_replace_on_rerun_and_keep_manual(self):
        self.run_check()
        self.run_check()
        with closing(sqlite3.connect(self.db)) as db:
            auto = db.execute("SELECT serial,status,reviewer,storage,backup_date,db_count FROM job_entries "
                              "WHERE source='auto' ORDER BY serial").fetchall()
            manual = db.execute("SELECT count(*) FROM job_entries WHERE source='manual'").fetchone()[0]
        self.assertEqual(len(auto), 6)
        self.assertEqual(manual, 1)
        ok = [r for r in auto if r[0] == 'T-OK'][0]
        self.assertEqual(ok[1:], ('ผ่าน', 'ระบบอัตโนมัติ', 'IDrive e2', '2026-12-11', '5.0 MB'))
        self.assertEqual([r for r in auto if r[0] == 'T-NONE'][0][1], 'ไม่ผ่าน')

    def test_dry_run_writes_nothing(self):
        self.run_check(dry_run=True)
        self.assertFalse((self.dir / 'history').exists())
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM job_entries WHERE source='auto'").fetchone()[0], 0)

    def test_wrong_secret_marks_service_incomplete_without_ledger_rows(self):
        code, out = self.run_check(environ={'E2_KEY': KEY, 'E2_SECRET': 'nope'})
        self.assertEqual(code, 1)
        doc = json.loads((self.dir / 'history' / f'{DAY}-cloud-backup.json').read_text())
        self.assertEqual(doc['state'], 'incomplete')
        self.assertIn('SignatureDoesNotMatch', doc['error'])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM job_entries WHERE source='auto'").fetchone()[0], 0)

    def test_session_token_is_sent_and_signed(self):
        FakeS3.required_token = 'SESSION/TOKEN+abc='
        try:
            self.config['targets']['cloud-backup']['session_token_env'] = 'E2_TOKEN'
            _, out = self.run_check(environ=dict(self.env, E2_TOKEN='SESSION/TOKEN+abc='), dry_run=True)
            self.assertIn('cloud-backup: 3/6 ผ่าน', out)
            _, out = self.run_check(environ=dict(self.env, E2_TOKEN='expired'), dry_run=True)
            self.assertIn('InvalidToken', out)
        finally:
            FakeS3.required_token = None

    def test_unconfigured_target_is_skipped(self):
        path = self.dir / 'c.json'
        placeholder = dict(self.config['targets']['cloud-backup'], bucket='CHANGE-ME-x')
        path.write_text(json.dumps({'targets': {'cloud-backup': self.config['targets']['cloud-backup'],
                                                'cloud-server': placeholder}}))
        self.assertEqual(list(cac.load_config(path)['targets']), ['cloud-backup'])
        path.write_text(json.dumps({'targets': {'cloud-server': placeholder}}))
        with self.assertRaises(SystemExit):
            cac.load_config(path)

    def test_missing_keys_reported(self):
        code, out = self.run_check(environ={})
        doc = json.loads((self.dir / 'history' / f'{DAY}-cloud-backup.json').read_text())
        self.assertEqual(doc['state'], 'incomplete')
        self.assertIn('E2_KEY', doc['error'])

    def test_signature_matches_aws_example(self):
        # Example from the AWS S3 Signature Version 4 documentation (ListObjects, GET /?max-keys=2&prefix=J).
        headers = cac.sign('GET', 'https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J', 'us-east-1',
                           'AKIAIOSFODNN7EXAMPLE', 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
                           datetime(2013, 5, 24, tzinfo=timezone.utc))
        self.assertTrue(headers['Authorization'].endswith(
            'Signature=34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7'))

    def test_config_validation(self):
        path = self.dir / 'c.json'
        path.write_text(json.dumps({'targets': {'cloud-backup': {'endpoint': 'x'}}}))
        with self.assertRaises(SystemExit):
            cac.load_config(path)
        path.write_text(json.dumps({'targets': {'cloud-backup': dict(self.config['targets']['cloud-backup'],
                                                                     prefix='fixed/')}}))
        with self.assertRaises(SystemExit):
            cac.load_config(path)


if __name__ == '__main__':
    unittest.main()
