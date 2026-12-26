"""Daily backup of the ledger and the check history."""
import io
import sqlite3
import stat
import sys
import tarfile
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT)]

import cloud_backup  # noqa: E402

BKK = timezone(timedelta(hours=7))
NOW = datetime(2026, 12, 11, 0, 5, tzinfo=BKK)


class DailyBackupTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.db = self.dir / 'jobs.sqlite3'
        self.history = self.dir / 'history'
        self.history.mkdir()
        (self.history / '2026-12-10-cloud-backup.json').write_text('{}')
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('CREATE TABLE t (v)')
            db.execute("INSERT INTO t VALUES ('keep me')")
        self.out = self.dir / 'backups' / 'daily'

    def run_daily(self, now=NOW):
        return cloud_backup.daily(self.db, self.history, now)

    def test_copies_once_a_day_and_keeps_private(self):
        self.assertEqual(self.run_daily(), self.out / 'jobs-20261211.sqlite3')
        with closing(sqlite3.connect(self.out / 'jobs-20261211.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT v FROM t').fetchone(), ('keep me',))
        with tarfile.open(self.out / 'history-20261211.tar.gz') as tar:
            self.assertIn('history/2026-12-10-cloud-backup.json', tar.getnames())
        self.assertEqual(stat.S_IMODE((self.out / 'jobs-20261211.sqlite3').stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.out / 'history-20261211.tar.gz').stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o700)
        self.assertIsNone(self.run_daily(NOW + timedelta(hours=5)))

    def test_keeps_the_newest_days_and_leaves_deploy_backups(self):
        deploy = self.dir / 'backups' / '20260101-000000'
        deploy.mkdir(parents=True)
        for i in range(cloud_backup.KEEP_DAYS + 3):
            self.run_daily(NOW + timedelta(days=i))
        self.assertEqual(len(list(self.out.glob('jobs-*.sqlite3'))), cloud_backup.KEEP_DAYS)
        self.assertEqual(len(list(self.out.glob('history-*.tar.gz'))), cloud_backup.KEEP_DAYS)
        self.assertFalse((self.out / 'jobs-20261211.sqlite3').exists())
        self.assertTrue(deploy.is_dir())

    def test_no_database_yet(self):
        self.assertIsNone(cloud_backup.daily(self.dir / 'none.sqlite3', self.history, NOW))

    def test_a_failure_leaves_no_partial_file_and_is_reported_once_a_day(self):
        self.db.write_bytes(b'this is not a database' * 100)
        told = []
        with mock.patch('sys.stderr', new_callable=io.StringIO):
            for minutes in (0, 5, 10):
                cloud_backup.run_daily(self.db, self.history, told.append, NOW + timedelta(minutes=minutes))
        self.assertEqual(len(told), 1)
        self.assertEqual(list(self.out.glob('jobs-*')), [])


if __name__ == '__main__':
    unittest.main()
