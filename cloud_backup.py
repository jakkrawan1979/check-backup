"""Daily backup of the ledger (jobs.sqlite3) and the check history into backups/daily next to the database.

The 5-minute check timer calls run_daily(); only the first call of a day does anything. The copies stay on the
same machine, so they protect against a damaged or wrongly edited database, not against losing the disk.
"""
import os
import sqlite3
import sys
import tarfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

BKK = timezone(timedelta(hours=7))
KEEP_DAYS = 30


def folder(db_path):
    return Path(db_path).resolve().parent / 'backups' / 'daily'


def daily(db_path, history_dir, now=None):
    """Make today's copy if there is none yet. Returns the database copy, or None when nothing was done."""
    db_path, now = Path(db_path), now or datetime.now(BKK)
    if not db_path.exists():
        return None
    out = folder(db_path)
    stamp = f'{now.astimezone(BKK):%Y%m%d}'
    target = out / f'jobs-{stamp}.sqlite3'
    if target.exists():
        return None
    old_mask = os.umask(0o077)                      # customer data: readable by the owner only
    try:
        out.mkdir(parents=True, exist_ok=True)
        os.chmod(out, 0o700)
        history = Path(history_dir)
        if history.is_dir():
            part = out / f'history-{stamp}.part'
            with tarfile.open(part, 'w:gz') as tar:
                tar.add(history, arcname='history')
            os.replace(part, out / f'history-{stamp}.tar.gz')
        part = out / f'jobs-{stamp}.part'           # the database last: it marks the day as done
        try:
            source = f'file:{db_path.resolve()}?mode=ro'
            with closing(sqlite3.connect(source, uri=True, timeout=30)) as src, closing(sqlite3.connect(part)) as dst:
                src.backup(dst)
            os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)
    finally:
        os.umask(old_mask)
    for pattern in ('jobs-*.sqlite3', 'history-*.tar.gz'):
        for old in sorted(out.glob(pattern))[:-KEEP_DAYS]:
            old.unlink()
    return target


def run_daily(db_path, history_dir, tell, now=None):
    """daily() for the timer: never raises; a failure is passed to tell(message) at most once a day."""
    now = now or datetime.now(BKK)
    try:
        made = daily(db_path, history_dir, now)
    except (OSError, sqlite3.Error, tarfile.TarError) as exc:
        message = f'สำรองฐานข้อมูลประจำวันไม่สำเร็จ: {exc}'
        print(message, file=sys.stderr)
        marker = folder(db_path) / '.failed'
        today = f'{now.astimezone(BKK):%Y-%m-%d}'
        try:
            if marker.exists() and marker.read_text() == today:
                return
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(today)
        except OSError:
            pass
        tell(message)
        return
    if made:
        print(f'สำรองฐานข้อมูลแล้ว: {made}')
