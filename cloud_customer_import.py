"""Import the customer master files (HeidiSQL dumps of cloud_server / cloud_backup) into jobs.sqlite3.

    python3 cloud_customer_import.py jobs.sqlite3 CLOUD-SERVER.sql CLOUD-BACKUP.sql

- The service is taken from the table name in each dump (`cloud_server` or `cloud_backup`).
- Only the `customers` table is written; job entries (including manual ones) are never touched.
- Customers added, edited or deleted on the web page keep the web version.
- A dump is the full master list for its service: serials in it are inserted/updated and marked
  active, serials missing from it are kept but marked inactive (so past records still show a name).
- The row count in the dump's "N rows" comment must match what was parsed, and serials must be unique.
- A copy of the database is written to <db>.before-customer-import-<time> before any change.
"""
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

TABLES = {'cloud_server': 'cloud-server', 'cloud_backup': 'cloud-backup'}
COLUMNS = ['SERIAL', 'ACCID', 'XCOMP', 'ADD_1', 'ADD_2', 'SIZE']
SCHEMA = '''CREATE TABLE IF NOT EXISTS customers (
 service TEXT NOT NULL, serial TEXT NOT NULL, accid TEXT NOT NULL DEFAULT '',
 company TEXT NOT NULL DEFAULT '', add_1 TEXT NOT NULL DEFAULT '', add_2 TEXT NOT NULL DEFAULT '',
 size TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1, imported_at TEXT NOT NULL,
 PRIMARY KEY (service, serial)
);'''

_TOKEN = re.compile(r"\s*(?:'((?:[^'\\]|\\.|'')*)'|(NULL)|(-?\d+(?:\.\d+)?))\s*(,|\))", re.S)
_ESCAPES = {'0': '\0', 'n': '\n', 'r': '\r', 't': '\t', 'Z': '\x1a', 'b': '\b'}


def _unescape(text):
    text = text.replace("''", "'")
    return re.sub(r'\\(.)', lambda m: _ESCAPES.get(m.group(1), m.group(1)), text)


def parse_tuples(values):
    """Yield tuples from the text after VALUES: ('a', NULL, 3), ('b', ...);"""
    pos = 0
    while True:
        while pos < len(values) and values[pos] in ' \t\r\n,':
            pos += 1
        if pos >= len(values) or values[pos] == ';':
            return
        if values[pos] != '(':
            raise ValueError(f'unexpected text near: {values[pos:pos + 40]!r}')
        pos += 1
        row = []
        while True:
            m = _TOKEN.match(values, pos)
            if not m:
                raise ValueError(f'cannot parse value near: {values[pos:pos + 40]!r}')
            text, null, number, end = m.groups()
            row.append(None if null else number if number is not None else _unescape(text))
            pos = m.end()
            if end == ')':
                break
        yield row


def parse_dump(path):
    """Return (service, rows) where rows are dicts keyed by COLUMNS."""
    text = Path(path).read_text(encoding='utf-8-sig').replace('\r\n', '\n')
    m = re.search(r'INSERT INTO `(\w+)` \(([^)]*)\) VALUES\s*(.*?;)\s*\n', text, re.S)
    if not m:
        raise ValueError(f'{path}: no INSERT statement found')
    table, cols, values = m.group(1), [c.strip(' `') for c in m.group(2).split(',')], m.group(3)
    if table not in TABLES:
        raise ValueError(f'{path}: table {table!r} is not cloud_server or cloud_backup')
    missing = [c for c in COLUMNS if c not in cols]
    if missing:
        raise ValueError(f'{path}: missing columns {missing}')
    rows = []
    for number, values_row in enumerate(parse_tuples(values), 1):
        if len(values_row) != len(cols):
            raise ValueError(f'{path}: row {number} has {len(values_row)} values, expected {len(cols)}')
        record = dict(zip(cols, values_row))
        rows.append({c: (record[c] or '').strip() for c in COLUMNS})
    declared = re.search(rf'Dumping data for table [\w.]*{table}: (\d+) rows', text)
    if declared and int(declared.group(1)) != len(rows):
        raise ValueError(f'{path}: dump says {declared.group(1)} rows but {len(rows)} were parsed')
    serials = [r['SERIAL'] for r in rows]
    if '' in serials:
        raise ValueError(f'{path}: empty SERIAL')
    dupes = sorted({s for s in serials if serials.count(s) > 1})
    if dupes:
        raise ValueError(f'{path}: duplicate SERIAL {dupes}')
    return TABLES[table], rows


def backup(database):
    target = f'{database}.before-customer-import-{datetime.now():%Y%m%d-%H%M%S}'
    src = sqlite3.connect(database)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def import_files(database, *paths):
    parsed = [parse_dump(p) for p in paths]  # validate everything before writing anything
    services = [s for s, _ in parsed]
    if len(set(services)) != len(services):
        raise ValueError('the same service was given twice')
    if Path(database).exists():
        print('backup:', backup(database))
    now = datetime.now().astimezone().isoformat(timespec='seconds')
    db = sqlite3.connect(database)
    try:
        db.executescript(SCHEMA)
        with db:
            for service, rows in parsed:
                # Rows added, edited or deleted on the web page (imported_at 'web ...') are left as they are.
                db.execute("UPDATE customers SET active=0 WHERE service=? AND imported_at NOT LIKE 'web %'", (service,))
                db.executemany('''INSERT INTO customers VALUES (?,?,?,?,?,?,?,1,?)
                    ON CONFLICT(service,serial) DO UPDATE SET accid=excluded.accid, company=excluded.company,
                    add_1=excluded.add_1, add_2=excluded.add_2, size=excluded.size, active=1,
                    imported_at=excluded.imported_at WHERE customers.imported_at NOT LIKE 'web %' ''',
                               [(service, r['SERIAL'], r['ACCID'], r['XCOMP'], r['ADD_1'], r['ADD_2'], r['SIZE'], now)
                                for r in rows])
        for service, rows in parsed:
            active, inactive = db.execute('SELECT sum(active), sum(1-active) FROM customers WHERE service=?',
                                          (service,)).fetchone()
            print(f'{service}: imported={len(rows)} active={active} inactive={inactive}')
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        print('integrity=ok')
    finally:
        db.close()


if __name__ == '__main__':
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    try:
        import_files(sys.argv[1], *sys.argv[2:])
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(f'ERROR: {exc}\nNothing was imported.')
