"""Tests for the customer master importer, using small fictional dumps."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cloud_customer_import as cci  # noqa: E402

HEAD = "-- HeidiSQL dump (fictional test data)\r\nUSE `service_team_v1`;\r\n"


def dump(table, rows, declared=None):
    declared = len(rows) if declared is None else declared
    body = ',\r\n'.join('\t(' + ', '.join(v if v == 'NULL' else "'" + v + "'" for v in r) + ')' for r in rows)
    return (HEAD + f"-- Dumping data for table service_team_v1.{table}: {declared} rows\r\n"
            f"INSERT INTO `{table}` (`SERIAL`, `ACCID`, `XCOMP`, `ADD_1`, `ADD_2`, `SIZE`) VALUES\r\n{body};\r\n"
            "/*!40000 ALTER TABLE x ENABLE KEYS */;\r\n")


class CustomerImportTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.db = self.dir / 'jobs.sqlite3'

    def write(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding='utf-8')
        return path

    def test_parses_quotes_escapes_and_null(self):
        path = self.write('s.sql', dump('cloud_server', [
            ['T-1', 'ACC-1', "บริษัท ทดสอบ (ไทย) จำกัด", "12/3 ซ.\\'เอ\\'", "เขต, กรุงเทพฯ", 'L'],
            ['T-2', 'ACC-2', "O''Brien Co.,LTD.", 'a', 'b', 'NULL']]))
        service, rows = cci.parse_dump(path)
        self.assertEqual(service, 'cloud-server')
        self.assertEqual(rows[0]['ADD_1'], "12/3 ซ.'เอ'")
        self.assertEqual(rows[0]['ADD_2'], 'เขต, กรุงเทพฯ')
        self.assertEqual(rows[1]['XCOMP'], "O'Brien Co.,LTD.")
        self.assertEqual(rows[1]['SIZE'], '')

    def test_rejects_count_mismatch_and_duplicates(self):
        bad = self.write('a.sql', dump('cloud_backup', [['X', 'A', 'n', 'a', 'b', 'NULL']], declared=2))
        with self.assertRaisesRegex(ValueError, 'says 2 rows'):
            cci.parse_dump(bad)
        dup = self.write('b.sql', dump('cloud_backup', [['X', 'A', 'n', 'a', 'b', 'NULL']] * 2))
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            cci.parse_dump(dup)
        other = self.write('c.sql', dump('users', [['X', 'A', 'n', 'a', 'b', 'NULL']]))
        with self.assertRaisesRegex(ValueError, 'not cloud_server'):
            cci.parse_dump(other)

    def test_import_upserts_marks_missing_inactive_and_keeps_jobs(self):
        con = sqlite3.connect(self.db)
        con.execute('CREATE TABLE job_entries (x TEXT)')
        con.execute("INSERT INTO job_entries VALUES ('keep')")
        con.commit()
        con.close()
        first = self.write('1.sql', dump('cloud_server', [['A', '1', 'Old', 'a', 'b', 'S'], ['B', '2', 'Bee', 'a', 'b', 'M']]))
        cci.import_files(self.db, first)
        second = self.write('2.sql', dump('cloud_server', [['A', '1', 'New name', 'a', 'b', 'L']]))
        cci.import_files(self.db, second)
        con = sqlite3.connect(self.db)
        rows = con.execute('SELECT serial,company,size,active FROM customers ORDER BY serial').fetchall()
        self.assertEqual(rows, [('A', 'New name', 'L', 1), ('B', 'Bee', 'M', 0)])
        self.assertEqual(con.execute('SELECT x FROM job_entries').fetchall(), [('keep',)])
        con.close()
        self.assertTrue(list(self.dir.glob('jobs.sqlite3.before-customer-import-*')))

    def test_nothing_written_when_any_file_is_bad(self):
        good = self.write('g.sql', dump('cloud_server', [['A', '1', 'n', 'a', 'b', 'S']]))
        bad = self.write('x.sql', dump('cloud_backup', [['A', '1', 'n', 'a', 'b', 'S']], declared=9))
        with self.assertRaises(ValueError):
            cci.import_files(self.db, good, bad)
        self.assertFalse(self.db.exists())


if __name__ == '__main__':
    unittest.main()
