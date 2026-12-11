"""Tests for the day/month/year chart data, using fictional demo data."""
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]

import cloud_job_web  # noqa: E402
import cloud_stats  # noqa: E402
import make_demo_data  # noqa: E402

DAY = date(2026, 12, 10)


class StatsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix='cloud-stats-'))
        make_demo_data.main(cls.dir, days=5, end=DAY, ledger_days=400)
        cls.saved = (cloud_job_web.DB, cloud_stats.DATA_DIR)
        cloud_job_web.DB = cls.dir / 'jobs.sqlite3'
        cloud_stats.DATA_DIR = cls.dir / 'history'
        cls.data = cloud_stats.chart_data(DAY)

    @classmethod
    def tearDownClass(cls):
        cloud_job_web.DB, cloud_stats.DATA_DIR = cls.saved

    def sql(self, query, *args):
        with closing(sqlite3.connect(self.dir / "jobs.sqlite3")) as db:
            return db.execute(query, args).fetchone()

    def test_bucket_shapes_and_thai_labels(self):
        ledger = self.data['ledger']
        self.assertEqual(len(ledger['day']['keys']), 30)
        self.assertEqual(ledger['day']['keys'][-1], '2026-12-10')
        self.assertEqual(ledger['day']['full'][-1], '10 ธ.ค. 2569')
        self.assertEqual(ledger['month']['keys'], [f'2026-{m:02d}' for m in range(1, 13)])
        self.assertEqual(ledger['month']['labels'][-1], 'ธ.ค. 69')
        self.assertEqual(ledger['year']['keys'], ['2025', '2026'])
        self.assertEqual(ledger['year']['labels'], ['2568', '2569'])

    def test_ledger_counts_match_database(self):
        series = self.data['ledger']
        for service in cloud_stats.SERVICES:
            passed, failed = self.sql("SELECT sum(status='ผ่าน'), sum(status<>'ผ่าน') FROM job_entries "
                                      "WHERE service=? AND entry_date=?", service, '2026-12-10')
            self.assertEqual(series['day']['series'][service][-1], [passed, failed])
            passed, failed = self.sql("SELECT sum(status='ผ่าน'), sum(status<>'ผ่าน') FROM job_entries "
                                      "WHERE service=? AND entry_date LIKE '2026-03%'", service)
            self.assertEqual(series['month']['series'][service][2], [passed, failed])
            total = self.sql('SELECT count(*) FROM job_entries WHERE service=?', service)[0]
            self.assertEqual(sum(p + f for p, f in series['year']['series'][service]), total)

    def test_auto_counts_and_zero_fill(self):
        auto = self.data['auto']
        doc = json.loads((self.dir / 'history' / '2026-12-10-cloud-server.json').read_text(encoding='utf-8'))
        self.assertEqual(auto['day']['series']['cloud-server'][-1], [doc['passed'], doc['failed']])
        self.assertEqual(auto['day']['series']['cloud-server'][0], [0, 0])  # 30 days back: no file
        self.assertEqual(auto['year']['keys'], ['2026'])

    def test_calendar_is_whole_weeks_ending_today(self):
        cal = self.data['ledger']['calendar']
        first = date.fromisoformat(cal['keys'][0])
        self.assertEqual(first.weekday(), 0)  # starts on a Monday
        self.assertEqual(cal['keys'][-1], '2026-12-10')
        self.assertEqual(len(cal['keys']), 52 * 7 + DAY.weekday() + 1)
        self.assertEqual(cal['series']['cloud-server'][-1], self.data['ledger']['day']['series']['cloud-server'][-1])

    def test_top_failing_customers_match_database(self):
        top = self.data['ledger']['top']['month']['cloud-backup']
        self.assertLessEqual(len(top), cloud_stats.TOP)
        fails = [r[2] for r in top]
        self.assertEqual(fails, sorted(fails, reverse=True))
        serial, _name, failed, total = top[0]
        expect = self.sql("SELECT sum(status<>'ผ่าน'), count(*) FROM job_entries WHERE service='cloud-backup' "
                          "AND serial=? AND entry_date BETWEEN '2026-01-01' AND '2026-12-10'", serial)
        self.assertEqual([failed, total], list(expect))
        auto_top = self.data['auto']['top']['day']['cloud-server']
        self.assertTrue(all(r[2] > 0 and r[3] >= r[2] for r in auto_top))

    def test_missing_database_gives_empty_series(self):
        saved = cloud_job_web.DB
        cloud_job_web.DB = self.dir / 'missing.sqlite3'
        try:
            empty = cloud_stats.ledger(DAY)
        finally:
            cloud_job_web.DB = saved
        self.assertTrue(all(v == [0, 0] for v in empty['day']['series']['cloud-backup']))
        self.assertEqual(empty['year']['keys'], ['2026'])


if __name__ == '__main__':
    unittest.main()
