"""CSV exports of the reports: GET /export.csv?report=<name>&date=YYYY-MM-DD[&period=day|month|year][&service=&serial=].

UTF-8 with BOM so Excel shows Thai. Cells that start with = + - @ (or a tab / CR) get a leading ' so a
spreadsheet never runs them as formulas. Read-only.
"""
import csv
import io
import sqlite3
from contextlib import closing
from datetime import timedelta

import cloud_check_history
import cloud_customer_web
import cloud_file_report
import cloud_followup
import cloud_job_web

SERVICES = (('cloud-server', 'Cloud-Server'), ('cloud-backup', 'Cloud-Backup'))
STATUS = {'pass': 'ผ่าน', 'fail': 'ไม่ผ่าน'}
REPORTS = {
    'daily': 'ผลตรวจอัตโนมัติรายลูกค้า',
    'files': 'รายชื่อไฟล์ที่สำรองเข้า',
    'buckets': 'ไฟล์เข้าต่อ bucket',
    'customers': 'แฟ้มหลักลูกค้า',
    'ledger': 'รายการที่บันทึก',
    'customer': 'ประวัติลูกค้ารายเดียว',
}
PERIODS = {'day': 'รายวัน', 'month': 'รายเดือน', 'year': 'รายปี'}


class ExportError(ValueError):
    """Bad request; the message is shown to the user."""


def _safe(value):
    text = '' if value is None else str(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text


def to_csv(header, rows):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\r\n')
    writer.writerow(header)
    for row in rows:
        writer.writerow([_safe(v) for v in row])
    return ('﻿' + out.getvalue()).encode('utf-8')


def _backup(r):
    return (r or {}).get('backup') or {}


def daily(day, read):
    header = ['วันที่ข้อมูล', 'บริการ', 'Serial', 'ลูกค้า', 'ผล', 'เหตุผล / รายละเอียด', 'Bucket', 'ไฟล์ล่าสุด',
              'ขนาดไฟล์ล่าสุด (ไบต์)', 'เวลาไฟล์ล่าสุด', 'จำนวนไฟล์ทั้งหมด', 'ขนาดรวมทั้งหมด (ไบต์)',
              'ไฟล์เข้าวันนั้น', 'ขนาดไฟล์เข้า (ไบต์)', 'ไฟล์ 0 ไบต์', 'ตรวจเมื่อ', 'หมายเหตุติดตาม', 'ผู้ลงหมายเหตุ',
              'ผลวันถัดไป']
    notes = cloud_followup.notes(day)
    rows = []
    for service, label in SERVICES:
        doc = read(service, day.isoformat()) or {}
        for r in doc.get('rows', []):
            b, new = _backup(r), _backup(r).get('new') or {}
            rows.append([day.isoformat(), label, r.get('serial'), r.get('name'), STATUS.get(r.get('status'), r.get('status')),
                         r.get('reason') or r.get('detail'), b.get('bucket'), b.get('key'), b.get('size'), b.get('modified'),
                         b.get('files'), b.get('total'), new.get('files'), new.get('bytes'), new.get('empty'),
                         doc.get('checked_at')] + _note(notes, service, str(r.get('serial', '')), day, read))
    return header, rows


def _note(notes, service, serial, day, read):
    entry = notes.get((service, serial, day.isoformat()))
    if not entry:
        return ['', '', '']
    text = entry['label'] + (f' — {entry["note"]}' if entry.get('note') else '')
    return [text, entry.get('by', ''), cloud_followup.outcome(service, serial, day, read)[1]]


def files(day, read):
    header = ['วันที่ข้อมูล', 'บริการ', 'Serial', 'ลูกค้า', 'ลำดับ', 'Bucket', 'ไฟล์', 'ขนาด (ไบต์)', 'ขนาด', 'เวลาไฟล์']
    rows = []
    for service, label in SERVICES:
        for r in (read(service, day.isoformat()) or {}).get('rows', []):
            for i, f in enumerate((_backup(r).get('new') or {}).get('list') or [], 1):
                rows.append([day.isoformat(), label, r.get('serial'), r.get('name'), i, f.get('bucket'), f.get('key'),
                             f.get('size'), cloud_file_report.human_size(f.get('size')), f.get('modified')])
    return header, rows


def buckets(day, read):
    days = [day - timedelta(days=i) for i in range(cloud_file_report.TREND_DAYS)]
    header = (['วันที่ข้อมูล', 'บริการ', 'Bucket', 'ลูกค้า', 'ไฟล์เข้า', 'ขนาดรวม (ไบต์)', 'ขนาดรวม', 'ไฟล์ 0 ไบต์']
              + [f'ไฟล์เข้า {d.isoformat()}' for d in reversed(days)])
    rows = []
    for service, label in SERVICES:
        docs = {d: cloud_file_report.per_bucket(read(service, d.isoformat())) for d in days}
        today = docs[day] or {}
        for bucket in sorted(set().union(*(set(v) for v in docs.values() if v))):
            t = today.get(bucket) or {'files': 0, 'bytes': 0, 'empty': 0, 'customers': []}
            rows.append([day.isoformat(), label, bucket, ' '.join(t['customers']), t['files'], t['bytes'],
                         cloud_file_report.human_size(t['bytes']), t['empty']]
                        + ['' if docs[d] is None else (docs[d].get(bucket) or {}).get('files', 0) for d in reversed(days)])
    return header, rows


def customers(day, read):
    header = ['บริการ', 'Serial', 'รหัสบัญชี', 'ลูกค้า', 'ขนาด', 'ที่อยู่ 1', 'ที่อยู่ 2', f'สถานะ {day.isoformat()}',
              'ข้อมูลที่สำรอง', 'ระยะเวลาเก็บ', 'หมายเหตุ', 'Bucket ที่กำหนด']
    statuses = cloud_job_web.ledger_statuses(day.isoformat())
    for service, _label in SERVICES:
        for r in (read(service, day.isoformat()) or {}).get('rows', []):
            key = (service, str(r.get('serial', '')))
            if statuses.get(key) != 'fail':
                statuses[key] = 'pass' if r.get('status') == 'pass' else 'fail'
    extra = cloud_customer_web.extra_info()
    maps = cloud_customer_web.mappings()
    labels = dict(SERVICES)
    rows = []
    for service, serial, accid, company, add1, add2, size in cloud_job_web.customers():
        e = extra.get((service, serial), {})
        rows.append([labels.get(service, service), serial, accid, company, size, add1, add2,
                     STATUS.get(statuses.get((service, serial)), 'ยังไม่ตรวจ'),
                     (e.get('items') or '').replace('\n', ' / '), e.get('retention'), e.get('note'),
                     maps.get(service, {}).get(serial, '')])
    return header, rows


def period_range(day, period):
    if period == 'year':
        return day.replace(month=1, day=1).isoformat(), day.replace(month=12, day=31).isoformat()
    if period == 'month':
        nxt = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
        return day.replace(day=1).isoformat(), (nxt - timedelta(days=1)).isoformat()
    return day.isoformat(), day.isoformat()


def ledger(day, period, service=None, serial=None):
    header = ['วันที่', 'บริการ', 'Serial', 'ลูกค้า', 'สถานะ', 'ผู้ตรวจ', 'ผู้บันทึก', 'Storage', 'วันที่สำรอง',
              'เวลาสำรอง', 'Size', 'จำนวนฐาน / ไฟล์', 'ชื่อฐาน / ไฟล์', 'การเก็บข้อมูล', 'ที่มา']
    start, end = period_range(day, period)
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return header, []
    sql = ('SELECT entry_date,service,serial,customer,status,reviewer,recorder,storage,backup_date,backup_time,size,'
           'db_count,db_names,retention,source FROM job_entries WHERE entry_date BETWEEN ? AND ?')
    args = [start, end]
    if service:
        sql += ' AND service=? AND serial=?'
        args += [service, serial]
    labels = dict(SERVICES)
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_entries'").fetchone():
            return header, []
        rows = [list(r) for r in db.execute(sql + ' ORDER BY entry_date, service DESC, serial', args)]
    for r in rows:
        r[1] = labels.get(r[1], r[1])
        r[14] = cloud_job_web.SOURCES.get(r[14], r[14])
    return header, rows


def customer(day, read, service, serial, days=30):
    header = ['วันที่ข้อมูล', 'Serial', 'ลูกค้า', 'ผล', 'เหตุผล / รายละเอียด', 'Bucket', 'ไฟล์ล่าสุด',
              'ขนาดไฟล์ล่าสุด (ไบต์)', 'เวลาไฟล์ล่าสุด', 'จำนวนไฟล์ทั้งหมด', 'ขนาดรวมทั้งหมด (ไบต์)',
              'ไฟล์เข้า', 'ขนาดไฟล์เข้า (ไบต์)', 'ไฟล์ 0 ไบต์', 'ชื่อไฟล์เข้า']
    rows = []
    for i in range(days):
        d = day - timedelta(days=i)
        r = next((x for x in (read(service, d.isoformat()) or {}).get('rows', []) if str(x.get('serial')) == serial), None)
        if not r:
            continue
        b, new = _backup(r), _backup(r).get('new') or {}
        names = ', '.join(f'{n}. {f.get("key")}' for n, f in enumerate(new.get('list') or [], 1))
        rows.append([d.isoformat(), serial, r.get('name'), STATUS.get(r.get('status'), r.get('status')),
                     r.get('reason') or r.get('detail'), b.get('bucket'), b.get('key'), b.get('size'), b.get('modified'),
                     b.get('files'), b.get('total'), new.get('files'), new.get('bytes'), new.get('empty'), names])
    return header, rows


def build(report, day, period='day', service='', serial='', read=None):
    """(filename, csv bytes)."""
    read = read or cloud_check_history.read
    if report not in REPORTS:
        raise ExportError('ไม่มีรายงานนี้')
    if report == 'ledger':
        if period not in PERIODS:
            raise ExportError('ช่วงเวลาไม่ถูกต้อง')
        header, rows = ledger(day, period)
        cut = {'day': 10, 'month': 7, 'year': 4}[period]
        name = f'ledger-{period}-{period_range(day, period)[0][:cut]}'
    elif report == 'customer':
        if service not in dict(SERVICES) or not cloud_customer_web.SERIAL_RE.match(serial or ''):
            raise ExportError('ลูกค้าไม่ถูกต้อง')
        header, rows = customer(day, read, service, serial)
        name = f'customer-{service}-{serial}-{day.isoformat()}'
    else:
        header, rows = {'daily': daily, 'files': files, 'buckets': buckets, 'customers': customers}[report](day, read)
        name = f'{report}-{day.isoformat()}'
    return f'cloud-check-{name}.csv', to_csv(header, rows)


def menu(day, esc):
    """Links for the navbar CSV dropdown."""
    iso = day.isoformat()
    items = [('daily', 'Customer results', 'ผลตรวจอัตโนมัติรายลูกค้า'), ('files', 'Backup file list', 'รายชื่อไฟล์ ชื่อ ขนาด เวลา'),
             ('buckets', 'Files per bucket', 'ไฟล์เข้าต่อ bucket ย้อนหลัง 7 วัน'),
             ('customers', 'Customer master list', 'แฟ้มหลักลูกค้า พร้อมข้อมูลที่สำรอง')]
    english = {'day': 'daily', 'month': 'monthly', 'year': 'yearly'}
    links = ''.join(f'<a href="/export.csv?report={k}&amp;date={iso}" download>{t}<small>{s} · {iso}</small></a>'
                    for k, t, s in items)
    links += ''.join(f'<a href="/export.csv?report=ledger&amp;period={p}&amp;date={iso}" download>Recorded entries ({english.get(p, p)})'
                     f'<small>รายการที่บันทึก {lbl} · {esc(period_range(day, p)[0])} ถึง {esc(period_range(day, p)[1])}</small></a>'
                     for p, lbl in PERIODS.items())
    return links
