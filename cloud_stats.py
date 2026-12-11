"""Pass/fail counts per day, month and year for the trend charts.

Two sources:
- ledger: job_entries in jobs.sqlite3, grouped by entry date (imported + manual entries)
- auto:   the daily automatic-check JSON files in CLOUD_CHECK_DATA_DIR

Every period returns a continuous list of buckets (zero-filled) ending at the selected day:
30 days, 12 months, and up to 10 years.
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
DAYS, MONTHS, MAX_YEARS = 30, 12, 10
_FILE = re.compile(r'^(\d{4}-\d{2}-\d{2})-(cloud-server|cloud-backup)\.json$')


def _month_add(y, m, delta):
    i = y * 12 + (m - 1) + delta
    return i // 12, i % 12 + 1


def buckets(day, first_year=None):
    """Bucket keys and Thai labels for each period, oldest first."""
    days = [day - timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
    months = [_month_add(day.year, day.month, -i) for i in range(MONTHS - 1, -1, -1)]
    start = max(first_year or day.year, day.year - MAX_YEARS + 1)
    years = list(range(start, day.year + 1))
    return {
        'day': ([d.isoformat() for d in days],
                [f'{d.day} {THAI_MONTHS[d.month - 1]}' for d in days],
                [f'{d.day} {THAI_MONTHS[d.month - 1]} {d.year + 543}' for d in days]),
        'month': ([f'{y:04d}-{m:02d}' for y, m in months],
                  [f'{THAI_MONTHS[m - 1]} {str(y + 543)[2:]}' for y, m in months],
                  [f'{THAI_MONTHS[m - 1]} {y + 543}' for y, m in months]),
        'year': ([f'{y:04d}' for y in years], [str(y + 543) for y in years], [f'ปี {y + 543}' for y in years]),
    }


def _shape(day, counts, first_year):
    """counts: {(period, key, service): [passed, failed]} -> JSON-ready dict."""
    out = {}
    for period, (keys, labels, full) in buckets(day, first_year).items():
        out[period] = {'keys': keys, 'labels': labels, 'full': full,
                       'series': {s: [counts.get((period, k, s), [0, 0]) for k in keys] for s in SERVICES}}
    return out


def _add(counts, key, passed, failed):
    cell = counts.setdefault(key, [0, 0])
    cell[0] += passed
    cell[1] += failed


def ledger(day):
    counts, first_year = {}, None
    if not cloud_job_web.DB.exists():
        return _shape(day, counts, None)
    start_day = (day - timedelta(days=DAYS - 1)).isoformat()
    y, m = _month_add(day.year, day.month, -(MONTHS - 1))
    start_month = f'{y:04d}-{m:02d}'
    end = day.isoformat()
    with closing(sqlite3.connect(f'file:{cloud_job_web.DB}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_entries'").fetchone():
            return _shape(day, counts, None)
        q = '''SELECT {k}, service, sum(status='ผ่าน'), sum(status<>'ผ่าน') FROM job_entries
               WHERE entry_date <= ? AND {k} >= ? GROUP BY 1, 2'''
        for period, expr, start in (('day', 'entry_date', start_day),
                                    ('month', 'substr(entry_date,1,7)', start_month),
                                    ('year', 'substr(entry_date,1,4)', f'{day.year - MAX_YEARS + 1:04d}')):
            for key, service, passed, failed in db.execute(q.format(k=expr), (end, start)):
                _add(counts, (period, key, service), passed or 0, failed or 0)
        row = db.execute('SELECT min(substr(entry_date,1,4)) FROM job_entries WHERE entry_date <= ?', (end,)).fetchone()
        if row and row[0] and row[0].isdigit():
            first_year = int(row[0])
    return _shape(day, counts, first_year)


def auto(day):
    counts, years = {}, []
    start_day = day - timedelta(days=DAYS - 1)
    y, m = _month_add(day.year, day.month, -(MONTHS - 1))
    start_month = date(y, m, 1)
    if DATA_DIR.is_dir():
        for path in DATA_DIR.iterdir():
            match = _FILE.match(path.name)
            if not match:
                continue
            try:
                d = date.fromisoformat(match.group(1))
            except ValueError:
                continue
            if d > day or d.year < day.year - MAX_YEARS + 1:
                continue
            try:
                doc = json.loads(path.read_text(encoding='utf-8'))
                passed, failed = int(doc.get('passed', 0)), int(doc.get('failed', 0))
            except (OSError, ValueError, TypeError, AttributeError):
                continue
            service = match.group(2)
            years.append(d.year)
            _add(counts, ('year', f'{d.year:04d}', service), passed, failed)
            if d >= start_month:
                _add(counts, ('month', d.isoformat()[:7], service), passed, failed)
            if d >= start_day:
                _add(counts, ('day', d.isoformat(), service), passed, failed)
    return _shape(day, counts, min(years) if years else None)


def chart_data(day):
    return {'ledger': ledger(day), 'auto': auto(day)}
