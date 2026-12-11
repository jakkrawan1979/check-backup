"""Chart data: pass/fail counts per day, month and year, a one-year daily calendar, and top failing customers.

Two sources:
- ledger: job_entries in jobs.sqlite3, grouped by entry date (imported + manual entries)
- auto:   the daily automatic-check JSON files in CLOUD_CHECK_DATA_DIR

Every period is a continuous, zero-filled list of buckets ending at the selected day:
30 days, 12 months, and up to 10 years. The calendar covers 53 whole weeks (Monday first).
"""
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta

import cloud_job_web
from cloud_check_history import DATA_DIR

SERVICES = ['cloud-server', 'cloud-backup']
THAI_MONTHS = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']
DAYS, MONTHS, MAX_YEARS, WEEKS, TOP = 30, 12, 10, 53, 10
_FILE = re.compile(r'^(\d{4}-\d{2}-\d{2})-(cloud-server|cloud-backup)\.json$')


def _month_add(y, m, delta):
    i = y * 12 + (m - 1) + delta
    return i // 12, i % 12 + 1


def ranges(day):
    """First date of each period's window (the window ends at `day`)."""
    y, m = _month_add(day.year, day.month, -(MONTHS - 1))
    return {'day': day - timedelta(days=DAYS - 1), 'month': date(y, m, 1),
            'year': date(day.year - MAX_YEARS + 1, 1, 1),
            'calendar': day - timedelta(days=day.weekday() + 7 * (WEEKS - 1))}


def buckets(day, first_year=None):
    """Bucket keys, short labels and full labels for each period, oldest first."""
    days = [day - timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
    months = [_month_add(day.year, day.month, -i) for i in range(MONTHS - 1, -1, -1)]
    start = max(first_year or day.year, day.year - MAX_YEARS + 1)
    years = list(range(start, day.year + 1))
    first = ranges(day)['calendar']
    cal = [first + timedelta(days=i) for i in range((day - first).days + 1)]
    return {
        'day': ([d.isoformat() for d in days],
                [f'{d.day} {THAI_MONTHS[d.month - 1]}' for d in days],
                [f'{d.day} {THAI_MONTHS[d.month - 1]} {d.year + 543}' for d in days]),
        'month': ([f'{y:04d}-{m:02d}' for y, m in months],
                  [f'{THAI_MONTHS[m - 1]} {str(y + 543)[2:]}' for y, m in months],
                  [f'{THAI_MONTHS[m - 1]} {y + 543}' for y, m in months]),
        'year': ([f'{y:04d}' for y in years], [str(y + 543) for y in years], [f'ปี {y + 543}' for y in years]),
        'calendar': ([d.isoformat() for d in cal],
                     [THAI_MONTHS[d.month - 1] for d in cal],
                     [f'{d.day} {THAI_MONTHS[d.month - 1]} {d.year + 543}' for d in cal]),
    }


def _shape(day, counts, first_year, top):
    out = {}
    for period, (keys, labels, full) in buckets(day, first_year).items():
        out[period] = {'keys': keys, 'labels': labels, 'full': full,
                       'series': {s: [counts.get((period, k, s), [0, 0]) for k in keys] for s in SERVICES}}
    out['top'] = {p: {s: _rank(top.get((p, s), {})) for s in SERVICES} for p in ('day', 'month', 'year')}
    return out


def _rank(per_customer):
    """{serial: [name, fails, total]} -> top list of [serial, name, fails, total] by fails."""
    rows = [[serial, name, fails, total] for serial, (name, fails, total) in per_customer.items() if fails]
    rows.sort(key=lambda r: (-r[2], -r[2] / r[3], r[0]))
    return rows[:TOP]


def _add(counts, key, passed, failed):
    cell = counts.setdefault(key, [0, 0])
    cell[0] += passed
    cell[1] += failed


def _add_customer(top, key, serial, name, failed, total):
    cell = top.setdefault(key, {}).setdefault(serial, [name, 0, 0])
    if name and not cell[0]:
        cell[0] = name
    cell[1] += failed
    cell[2] += total


def ledger(day):
    counts, top, first_year = {}, {}, None
    if not cloud_job_web.DB.exists():
        return _shape(day, counts, None, top)
    r, end = ranges(day), day.isoformat()
    with closing(sqlite3.connect(f'file:{cloud_job_web.DB}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_entries'").fetchone():
            return _shape(day, counts, None, top)
        q = '''SELECT {k}, service, sum(status='ผ่าน'), sum(status<>'ผ่าน') FROM job_entries
               WHERE entry_date <= ? AND entry_date >= ? GROUP BY 1, 2'''
        for period, expr in (('day', 'entry_date'), ('month', 'substr(entry_date,1,7)'),
                             ('year', 'substr(entry_date,1,4)'), ('calendar', 'entry_date')):
            for key, service, passed, failed in db.execute(q.format(k=expr), (end, r[period].isoformat())):
                _add(counts, (period, key, service), passed or 0, failed or 0)
        for period in ('day', 'month', 'year'):
            for service, serial, name, failed, total in db.execute(
                    '''SELECT service, serial, max(customer), sum(status<>'ผ่าน'), count(*) FROM job_entries
                       WHERE entry_date <= ? AND entry_date >= ? GROUP BY service, serial''',
                    (end, r[period].isoformat())):
                _add_customer(top, (period, service), serial, name or '', failed or 0, total)
        row = db.execute('SELECT min(substr(entry_date,1,4)) FROM job_entries WHERE entry_date <= ?', (end,)).fetchone()
        if row and row[0] and row[0].isdigit():
            first_year = int(row[0])
    return _shape(day, counts, first_year, top)


def auto(day):
    counts, top, years = {}, {}, []
    r = ranges(day)
    if DATA_DIR.is_dir():
        for path in DATA_DIR.iterdir():
            match = _FILE.match(path.name)
            if not match:
                continue
            try:
                d = date.fromisoformat(match.group(1))
            except ValueError:
                continue
            if d > day or d < r['year']:
                continue
            try:
                doc = json.loads(path.read_text(encoding='utf-8'))
                passed, failed = int(doc.get('passed', 0)), int(doc.get('failed', 0))
                rows = doc.get('rows') or []
            except (OSError, ValueError, TypeError, AttributeError):
                continue
            service = match.group(2)
            years.append(d.year)
            keys = {'year': f'{d.year:04d}', 'month': d.isoformat()[:7], 'day': d.isoformat(), 'calendar': d.isoformat()}
            for period, key in keys.items():
                if d >= r[period]:
                    _add(counts, (period, key, service), passed, failed)
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict):
                    continue
                bad = 0 if row.get('status') == 'pass' else 1
                for period in ('day', 'month', 'year'):
                    if d >= r[period]:
                        _add_customer(top, (period, service), str(row.get('serial', '')), str(row.get('name', '')), bad, 1)
    return _shape(day, counts, min(years) if years else None, top)


def chart_data(day):
    return {'ledger': ledger(day), 'auto': auto(day)}
