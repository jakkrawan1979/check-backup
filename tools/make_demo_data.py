"""Create fictional demo data for local preview and tests.

Writes history JSON files and a jobs.sqlite3 ledger into the given folder.
All customers are invented; never point this at a production data folder.

    python3 tools/make_demo_data.py /tmp/cloud-demo
    CLOUD_CHECK_DATA_DIR=/tmp/cloud-demo/history CLOUD_CHECK_DB=/tmp/cloud-demo/jobs.sqlite3 python3 cloud_check_web.py
"""
import json
import random
import sqlite3
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cloud_job_import import SCHEMA  # noqa: E402
from cloud_customer_import import SCHEMA as CUSTOMER_SCHEMA  # noqa: E402

BKK = timezone(timedelta(hours=7))
NAMES = ['ร้านตัวอย่างการค้า', 'บริษัท ทดสอบ จำกัด', 'สหกรณ์ตัวอย่าง', 'คลินิกสมมุติ', 'โรงงานตัวอย่าง',
         'Demo Trading Co.', 'Sample Logistics', 'ร้านวัสดุก่อสร้างทดลอง', 'Example Foods', 'หจก. เดโม']
REASONS = ['ไม่พบไฟล์สำรองของเมื่อวาน', 'ไฟล์มีขนาด 0 ไบต์', 'ไฟล์ล่าสุดเก่ากว่า 2 วัน']


def customers(n, seed):
    rnd = random.Random(seed)
    return [(f'DEMO{1000 + i}', f'{rnd.choice(NAMES)} สาขา {i + 1}') for i in range(n)]


def main(target, days=10, end=None, ledger_days=730):
    target = Path(target)
    history = target / 'history'
    history.mkdir(parents=True, exist_ok=True)
    end = end or (datetime.now(BKK).date() - timedelta(days=1))
    rnd = random.Random(7)
    db = sqlite3.connect(target / 'jobs.sqlite3')
    db.executescript(SCHEMA)
    db.executescript(CUSTOMER_SCHEMA)
    now = datetime.now(BKK).isoformat(timespec='seconds')
    for service, count in [('cloud-server', 48), ('cloud-backup', 31)]:
        people = customers(count, service)
        # master list = everyone in the checks plus 3 customers with no check yet
        extra = [(f'DEMO{1900 + i}', f'ลูกค้าใหม่ตัวอย่าง {i + 1}') for i in range(3)]
        for n, (serial, name) in enumerate(people + extra):
            db.execute('INSERT OR REPLACE INTO customers VALUES (?,?,?,?,?,?,?,1,?)',
                       (service, serial, f'ACC-{n:03d}', name, f'{n + 1} ถนนตัวอย่าง', 'กรุงเทพฯ 10000',
                        'SML'[n % 3] if service == 'cloud-server' else '', now))
        for offset in range(days):
            day = end - timedelta(days=offset)
            rows = []
            for serial, name in people:
                ok = rnd.random() > 0.06
                rows.append({'serial': serial, 'name': name, 'status': 'pass' if ok else 'fail',
                             'reason': '' if ok else rnd.choice(REASONS),
                             'detail': f'{rnd.randint(50, 900)} MB' if ok else ''})
            checked = datetime.combine(day + timedelta(days=1), datetime.min.time(), BKK) + timedelta(hours=6, minutes=15)
            doc = {'schema': 1, 'service': service, 'data_date': day.isoformat(), 'checked_at': checked.isoformat(),
                   'state': 'complete', 'error': None, 'total': len(rows),
                   'passed': sum(r['status'] == 'pass' for r in rows),
                   'failed': sum(r['status'] == 'fail' for r in rows), 'rows': rows}
            (history / f'{day.isoformat()}-{service}.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
        # ledger history: 12 entries a day for the recent days, 6 a day further back (for month/year charts)
        for offset in range(max(days, ledger_days)):
            day = end - timedelta(days=offset)
            fail_rate = 0.06 + 0.05 * ((day.month + (service == 'cloud-backup') * 3) % 4) / 3
            for serial, name in people[:12 if offset < days else 6]:
                status = 'ผ่าน' if rnd.random() > fail_rate else 'ไม่ผ่าน'
                backup = service == 'cloud-backup'
                db.execute('INSERT INTO job_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (service, uuid.uuid4().hex, day.isoformat(), serial, name, status, 'ผู้ตรวจตัวอย่าง',
                            'ผู้ตรวจตัวอย่าง', 'Storage-A', day.isoformat(), '01:30:00',
                            '' if backup else '1.2 GB', '3' if backup else '', 'db_main, db_hr' if backup else '',
                            '30 วัน' if backup else '', 'legacy'))
    db.commit()
    db.close()
    return target


if __name__ == '__main__':
    print('demo data written to', main(sys.argv[1] if len(sys.argv) > 1 else 'demo-data'))
