"""End-to-end tests against a real server on a random local port, using demo data."""
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix='cloud-check-test-'))
os.environ['CLOUD_CHECK_DATA_DIR'] = str(TMP / 'history')
os.environ['CLOUD_CHECK_DB'] = str(TMP / 'jobs.sqlite3')
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]

import cloud_check_web  # noqa: E402
import cloud_check_history  # noqa: E402
import cloud_job_web  # noqa: E402
import cloud_stats  # noqa: E402
import make_demo_data  # noqa: E402

DAY = date(2026, 12, 10)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class DashboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Point every module at this test's folder (another test module may have imported them first).
        cloud_job_web.DB = TMP / 'jobs.sqlite3'
        for module in (cloud_check_history, cloud_check_web, cloud_stats):
            module.DATA_DIR = TMP / 'history'
        make_demo_data.main(TMP, days=3, end=DAY, ledger_days=60)
        hostile = TMP / 'history' / f'{DAY.isoformat()}-cloud-server.json'
        doc = json.loads(hostile.read_text(encoding='utf-8'))
        doc['rows'][0].update(name='<script>alert(1)</script>', status='fail', reason='"><img src=x>')
        hostile.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), cloud_check_web.Handler)
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}'
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.opener = urllib.request.build_opener(NoRedirect)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path):
        try:
            with self.opener.open(self.base + path) as r:
                return r.status, r.headers, r.read().decode('utf-8')
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode('utf-8')

    def post(self, fields, origin=None):
        data = urllib.parse.urlencode(fields).encode()
        req = urllib.request.Request(self.base + '/entry', data=data, method='POST')
        if origin:
            req.add_header('Origin', origin)
        try:
            with self.opener.open(req) as r:
                return r.status, r.headers, r.read().decode('utf-8')
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode('utf-8')

    def valid_entry(self, **extra):
        fields = {'token': cloud_job_web.TOKEN, 'service': 'cloud-backup', 'entry_date': DAY.isoformat(),
                  'serial': 'TEST-1', 'customer': 'ลูกค้าทดสอบ', 'status': 'ไม่ผ่าน', 'reviewer': 'ผู้ทดสอบ',
                  'storage': 'S1', 'backup_date': DAY.isoformat(), 'backup_time': '02:15',
                  'size_or_count': '4', 'db_names': 'a,b', 'retention': '7 วัน'}
        fields.update(extra)
        return fields

    def test_health(self):
        status, _, body = self.get('/health')
        self.assertEqual((status, body), (200, 'ok'))

    def test_card_groups_customers_by_storage(self):
        rows = [{'serial': 'A', 'status': 'pass', 'storage': 'Huawei OBS'},
                {'serial': 'B', 'status': 'fail', 'storage': None},
                {'serial': 'C', 'status': 'fail', 'storage': 'Huawei OBS'},
                {'serial': 'D', 'status': 'pass', 'backup': {'bucket': 'Wasabi:bk-d'}},     # older result files
                {'serial': 'E', 'status': 'pass', 'backup': {'bucket': 'bk-e/sub'}},
                {'serial': 'F', 'status': 'fail'}]
        with mock.patch.object(cloud_check_web.cloud_customer_web, 'storage_labels',
                               return_value={('cloud-server', 'F'): 'IDrive e2'}):
            card = cloud_check_web._card('cloud-server', 'Cloud-Server',
                                         {'state': 'complete', 'rows': rows, 'passed': 3, 'failed': 3, 'total': 6})
        names = re.findall(r'<p class="place"><b>(.*?)</b> <span>ผ่าน (\d+) / (\d+)', card)
        self.assertIn('ผ่าน 0 / 1 · รอตรวจใหม่ 1</span>', card)      # F: chosen, but not looked for there yet
        self.assertEqual(names, [('Huawei OBS', '1', '2'), ('AWS S3', '1', '1'), ('IDrive e2', '0', '1'),
                                 ('Wasabi', '1', '1'), ('ไม่พบที่เก็บ', '0', '1')])
        self.assertIn('href="#r-cloud-server-3"', card)          # cells still link to the row they stand for

    def test_card_follows_the_storage_chosen_after_the_check(self):
        rows = [{'serial': 'A', 'status': 'fail', 'backup': {'bucket': 'old-bk'}},        # stale file left on AWS
                {'serial': 'B', 'status': 'fail', 'storage': 'AWS S3'},
                {'serial': 'C', 'status': 'fail', 'storage': 'Huawei OBS'},               # already checked there
                {'serial': 'D', 'status': 'pass', 'storage': 'AWS S3'}]                   # it did pass on AWS
        chosen = {('cloud-server', s): 'Huawei OBS' for s in 'ABCD'}
        with mock.patch.object(cloud_check_web.cloud_customer_web, 'storage_labels', return_value=chosen):
            card = cloud_check_web._card('cloud-server', 'Cloud-Server',
                                         {'state': 'complete', 'rows': rows, 'passed': 1, 'failed': 3, 'total': 4})
        names = re.findall(r'<p class="place"><b>(.*?)</b> <span>ผ่าน (\d+) / (\d+)', card)
        self.assertEqual(names, [('Huawei OBS', '0', '3'), ('AWS S3', '1', '1')])
        self.assertEqual(card.count('รอตรวจใหม่ 2'), 1)

    def test_dashboard_renders_thai_date_and_sections(self):
        status, headers, body = self.get(f'/?date={DAY.isoformat()}')
        self.assertEqual(status, 200)
        self.assertIn('10 ธ.ค. 2569', body)
        for anchor in ('id="daily"', 'id="records"', 'id="manual"', 'id="history"', 'class="tape"'):
            self.assertIn(anchor, body)
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])

    def test_script_carries_csp_nonce(self):
        _, headers, body = self.get(f'/?date={DAY.isoformat()}')
        nonce = headers['Content-Security-Policy'].split("'nonce-")[1].split("'")[0]
        self.assertIn(f'<script nonce="{nonce}">', body)

    def test_customer_text_is_escaped(self):
        _, _, body = self.get(f'/?date={DAY.isoformat()}')
        self.assertNotIn('<script>alert(1)</script>', body)
        self.assertNotIn('"><img src=x>', body)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', body)

    def test_customer_master_section_and_unchecked(self):
        _, _, body = self.get(f'/?date={DAY.isoformat()}')
        self.assertIn('id="customers"', body)
        self.assertIn('DEMO1900', body)
        self.assertIn('ยังไม่ตรวจตามแฟ้มหลัก 6 ราย', body)
        self.assertIn('<datalist id="serials-cloud-backup">', body)
        self.assertIn('id="customer-names"', body)

    def test_chart_section_and_data(self):
        _, _, body = self.get(f'/?date={DAY.isoformat()}')
        self.assertIn('id="charts"', body)
        raw = body.split('<script type="application/json" id="chart-data">')[1].split('</script>')[0]
        data = json.loads(raw)
        self.assertEqual(set(data), {'ledger', 'auto'})
        self.assertEqual(len(data['ledger']['day']['keys']), 30)
        self.assertGreater(sum(p + f for p, f in data['ledger']['month']['series']['cloud-server']), 0)

    def test_print_report_parts_and_dialog(self):
        _, _, body = self.get(f'/?date={DAY.isoformat()}')
        self.assertIn('<dialog id="print-dlg"', body)
        self.assertEqual(body.count('data-print '), 2)  # navbar + hero buttons
        self.assertIn('class="print-head"', body)
        for part in ('summary', 'attention', 'charts', 'daily', 'customers', 'records'):
            self.assertIn(f'data-part="{part}"', body)
            self.assertIn(f'name="part" value="{part}" checked', body)
        # the entry form and history links never print
        records = body.split('data-part="records"')[1].split('<div class="no-print">')[0]
        self.assertNotIn('id="manual"', records)
        self.assertIn('id="manual"', body.split('<div class="no-print">')[1])

    def test_followup_note_from_the_page(self):
        status, _, body = self.get(f'/?date={DAY.isoformat()}')
        self.assertIn('data-followup=', body)
        self.assertIn('id="fu-dlg"', body)
        data = urllib.parse.urlencode({'token': cloud_job_web.TOKEN, 'action': 'bulk', 'date': DAY.isoformat()}).encode()
        req = urllib.request.Request(self.base + '/followup', data=data, method='POST')
        try:
            self.opener.open(req)
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 303)
            location = e.headers['Location']
        self.assertTrue(location.startswith(f'/?date={DAY.isoformat()}&notice='))
        _, _, body = self.get(location.split('#')[0])
        self.assertIn('แก้ไขแล้ว รอตรวจสอบวันถัดไป', body)
        self.assertIn('แก้หมายเหตุ', body)

    def test_failures_listed_in_attention_block(self):
        _, _, body = self.get(f'/?date={DAY.isoformat()}')
        self.assertIn('ต้องตามต่อ', body)

    def test_missing_day_shows_guidance(self):
        status, _, body = self.get('/?date=2001-01-01')
        self.assertEqual(status, 200)
        self.assertIn('ยังไม่มีผลตรวจ', body)

    def test_invalid_date_and_unknown_path(self):
        self.assertEqual(self.get('/?date=2026-13-40')[0], 400)
        self.assertEqual(self.get('/?date=../etc')[0], 400)
        self.assertEqual(self.get('/nope')[0], 404)

    def test_like_wildcards_are_literal(self):
        _, _, body = self.get(f'/?date={DAY.isoformat()}&q=%25')
        self.assertIn('ไม่มีรายการที่ตรงกับการค้นหา', body)

    def test_manual_entry_saved_and_redirects(self):
        status, headers, _ = self.post(self.valid_entry())
        self.assertEqual(status, 303)
        self.assertIn('saved=1', headers['Location'])
        with closing(sqlite3.connect(cloud_job_web.DB)) as db:
            row = db.execute("SELECT db_count,db_names,source FROM job_entries WHERE serial='TEST-1'").fetchone()
        self.assertEqual(row, ('4', 'a,b', 'manual'))

    def test_cloud_server_entry_ignores_backup_only_fields(self):
        self.post(self.valid_entry(service='cloud-server', serial='TEST-2', size_or_count='2 GB'))
        with closing(sqlite3.connect(cloud_job_web.DB)) as db:
            row = db.execute("SELECT size,db_count,db_names FROM job_entries WHERE serial='TEST-2'").fetchone()
        self.assertEqual(row, ('2 GB', '', ''))

    def test_rejections_explain_the_problem(self):
        status, _, body = self.post(self.valid_entry(token='stale'))
        self.assertEqual(status, 400)
        self.assertIn('แบบฟอร์มหมดอายุ', body)
        status, _, body = self.post(self.valid_entry(serial=''))
        self.assertEqual(status, 400)
        self.assertIn('Serial', body)
        status, _, body = self.post(self.valid_entry(backup_time='25:99'))
        self.assertIn('เวลา', body)
        status, _, _ = self.post(self.valid_entry(), origin='https://evil.example')
        self.assertEqual(status, 403)


class MissingDatabaseTest(unittest.TestCase):
    def test_empty_state_when_db_missing(self):
        original = cloud_job_web.DB
        cloud_job_web.DB = TMP / 'does-not-exist.sqlite3'
        try:
            html = cloud_job_web.render(DAY.isoformat())
            self.assertIn('ยังไม่มีฐานข้อมูลรายการ', html)
        finally:
            cloud_job_web.DB = original


if __name__ == '__main__':
    unittest.main()
