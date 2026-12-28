"""Atomic local history for the two daily cloud checks."""
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

BKK = timezone(timedelta(hours=7))
DATA_DIR = Path(os.environ.get('CLOUD_CHECK_DATA_DIR', str(Path(__file__).resolve().parent.parent / 'data' / 'cloud-check-history')))
SERVICES = {'cloud-server', 'cloud-backup'}
MAX_FILES = 100          # file names kept per customer per day (counts and sizes cover every file)


RULE = 2      # how new files are counted; bump it when that changes, so old days are not compared (2: $BACKUP at any depth)


def _backup(found):
    """Structured facts about the newest backup object (from cloud_auto_check), for the customer page."""
    if not found:
        return None
    key, size, moment, count, bucket = found[:5]
    info = {'bucket': str(bucket), 'key': str(key)[:300], 'size': int(size), 'files': int(count),
            'modified': moment.astimezone(BKK).isoformat(timespec='seconds')}
    if len(found) > 5:
        info['total'] = int(found[5])
    if len(found) > 6:
        arrivals = found[6] or []
        by_bucket = {}
        for b, _k, size, _m in arrivals:
            entry = by_bucket.setdefault(str(b), {'files': 0, 'bytes': 0, 'empty': 0})
            entry['files'] += 1
            entry['bytes'] += int(size)
            entry['empty'] += int(size) <= 0
        info['new'] = {'rule': RULE, 'files': len(arrivals), 'bytes': sum(int(a[2]) for a in arrivals),
                       'empty': sum(int(a[2]) <= 0 for a in arrivals), 'by_bucket': by_bucket,
                       'list': [{'bucket': str(b), 'key': str(k)[:300], 'size': int(size),
                                 'modified': m.astimezone(BKK).isoformat(timespec='seconds')}
                                for b, k, size, m in arrivals[:MAX_FILES]]}
    return info


def save(service, rows=None, error=None, observed_at=None, details=None, places=None):
    if service not in SERVICES:
        raise ValueError('invalid service')
    observed_at = observed_at or datetime.now(BKK)
    if observed_at.tzinfo is None:
        raise ValueError('timestamp must have timezone')
    day = (observed_at.astimezone(BKK) - timedelta(days=1)).date().isoformat()
    records = []
    for row in rows or []:
        serial, name, status, detail = row
        records.append({'serial': str(serial), 'name': str(name),
                        'status': 'pass' if status == 'pass' else 'fail',
                        'reason': str(detail) if status != 'pass' else '',
                        'detail': str(detail) if status == 'pass' else ''})
        backup = _backup((details or {}).get(serial))
        if backup:
            records[-1]['backup'] = backup
        if (places or {}).get(str(serial)):
            records[-1]['storage'] = str(places[str(serial)])
    if error:
        state = 'incomplete'
    elif not records:
        state = 'incomplete'
        error = 'ไม่พบข้อมูลลูกค้า'
    else:
        state = 'complete'
    document = {'schema': 1, 'service': service, 'data_date': day,
                'checked_at': observed_at.isoformat(), 'state': state,
                'error': str(error)[:500] if error else None,
                'total': len(records), 'passed': sum(r['status'] == 'pass' for r in records),
                'failed': sum(r['status'] == 'fail' for r in records),
                'rows': records}
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)
    destination = DATA_DIR / f'{day}-{service}.json'
    fd, temporary = tempfile.mkstemp(prefix='.cloud-check-', dir=DATA_DIR)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(document, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return destination


def read(service, day):
    if service not in SERVICES or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
        raise ValueError('invalid filter')
    try:
        path = DATA_DIR / f'{day}-{service}.json'
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
