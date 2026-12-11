"""Import the two provided HeidiSQL dumps into a separate SQLite history database."""
import csv
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

WIDTH = {'cloud-server': 11, 'cloud-backup': 13}
SCHEMA = '''CREATE TABLE IF NOT EXISTS job_entries (
 service TEXT NOT NULL, doc_id TEXT NOT NULL, entry_date TEXT NOT NULL,
 serial TEXT NOT NULL, customer TEXT NOT NULL, status TEXT NOT NULL,
 reviewer TEXT NOT NULL, recorder TEXT NOT NULL, storage TEXT NOT NULL,
 backup_date TEXT NOT NULL, backup_time TEXT NOT NULL,
 size TEXT NOT NULL DEFAULT '', db_count TEXT NOT NULL DEFAULT '',
 db_names TEXT NOT NULL DEFAULT '', retention TEXT NOT NULL DEFAULT '',
 source TEXT NOT NULL, PRIMARY KEY (service, doc_id)
);
CREATE INDEX IF NOT EXISTS job_date_idx ON job_entries(entry_date,service);
'''


def parse_dump(path, service):
    assert service in WIDTH
    expected = WIDTH[service]
    with Path(path).open(encoding='utf-8-sig') as stream:
        for number, line in enumerate(stream, 1):
            s = line.strip()
            if not (s.startswith('(') and s.endswith((',', ';'))):
                continue
            try:
                row = next(csv.reader([s[1:-2]], delimiter=',', quotechar="'",
                                      escapechar='\\', doublequote=True,
                                      skipinitialspace=True, strict=True))
            except csv.Error as exc:
                raise ValueError(f'bad SQL tuple on line {number}: {exc}') from exc
            if len(row) != expected:
                raise ValueError(f'bad field count on line {number}: {len(row)} != {expected}')
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', row[1]):
                raise ValueError(f'bad entry date on line {number}')
            details = row[10:]
            if service == 'cloud-server':
                details += ['', '', '']
            else:
                details = ['', *details]
            yield (service, *row[:10], *details, 'legacy')


def import_files(server_path, backup_path, database):
    db = sqlite3.connect(database)
    try:
        db.executescript(SCHEMA)
        for service, path, expected in [('cloud-server', server_path, 12542),
                                         ('cloud-backup', backup_path, 7751)]:
            rows = list(parse_dump(path, service))
            if len(rows) != expected or len({row[1] for row in rows}) != expected:
                raise ValueError(f'row count or document IDs invalid: {service}')
            with db:
                db.executemany('''INSERT INTO job_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(service,doc_id) DO UPDATE SET
                    entry_date=excluded.entry_date,serial=excluded.serial,customer=excluded.customer,
                    status=excluded.status,reviewer=excluded.reviewer,recorder=excluded.recorder,
                    storage=excluded.storage,backup_date=excluded.backup_date,backup_time=excluded.backup_time,
                    size=excluded.size,db_count=excluded.db_count,db_names=excluded.db_names,
                    retention=excluded.retention WHERE job_entries.source='legacy' ''', rows)
            count = db.execute('SELECT count(*) FROM job_entries WHERE service=? AND source="legacy"', (service,)).fetchone()[0]
            assert count == expected
            print(service, 'imported=',count,'source_sha256=',hashlib.sha256(Path(path).read_bytes()).hexdigest())
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        print('integrity=ok')
    finally:
        db.close()


if __name__ == '__main__':
    import_files(*sys.argv[1:4])
