"""Follow-up notes on failed results ("แก้ไขแล้ว รอตรวจสอบวันถัดไป") and what the next day's check said.

A note belongs to (service, serial, data date). The next day's automatic result shows whether the fix worked.
POST /followup uses the same token and Origin check as the other forms.
"""
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode

import cloud_check_history
import cloud_customer_web
import cloud_job_web
import cloud_settings
import cloud_settings_web

BKK = timezone(timedelta(hours=7))
STATUSES = {'fixed': 'แก้ไขแล้ว รอตรวจสอบวันถัดไป', 'checking': 'กำลังตรวจสอบ',
            'customer': 'รอลูกค้าดำเนินการ', 'other': 'อื่น ๆ'}
DEFAULT = 'fixed'
SCHEMA = '''CREATE TABLE IF NOT EXISTS followups (
 service TEXT NOT NULL, serial TEXT NOT NULL, data_date TEXT NOT NULL, status TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT '', by_name TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
 PRIMARY KEY (service, serial, data_date)
);'''
Error = cloud_settings.SettingsError


def _h(value):
    return escape(str(value if value is not None else ''), quote=True)


def _ro():
    return closing(sqlite3.connect(f'file:{cloud_job_web.DB}?mode=ro', uri=True))


def _has(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='followups'").fetchone() is not None


def notes(day=None, service=None, serial=None):
    """{(service, serial, data_date): {'status', 'label', 'note', 'by', 'updated_at'}}."""
    if not cloud_job_web.DB.exists():
        return {}
    sql, args = 'SELECT service,serial,data_date,status,note,by_name,updated_at FROM followups WHERE 1=1', []
    if day is not None:
        sql, args = sql + ' AND data_date=?', args + [str(day)]
    if serial is not None:
        sql, args = sql + ' AND service=? AND serial=?', args + [service, serial]
    with _ro() as db:
        if not _has(db):
            return {}
        return {(r[0], r[1], r[2]): {'status': r[3], 'label': STATUSES.get(r[3], r[3]), 'note': r[4], 'by': r[5],
                                     'updated_at': r[6]} for r in db.execute(sql, args)}


def outcome(service, serial, day, read=None):
    """('pass'|'fail'|'wait', Thai text) from the automatic check of the day after `day`."""
    read = read or cloud_check_history.read
    nxt = day + timedelta(days=1)
    doc = read(service, nxt.isoformat())
    r = next((x for x in (doc or {}).get('rows', []) if str(x.get('serial')) == serial), None)
    if r is None:
        return 'wait', 'รอผลตรวจวันถัดไป'
    if r.get('status') == 'pass':
        return 'pass', f'วันถัดไป ({nxt:%d/%m}) ผ่านแล้ว'
    return 'fail', f'วันถัดไป ({nxt:%d/%m}) ยังไม่ผ่าน — {r.get("reason") or ""}'.rstrip(' —')


def badge(entry, service, serial, day, read=None):
    """Note + next-day outcome, for the attention list and tables."""
    if not entry:
        return ''
    state, text = outcome(service, serial, day, read)
    who = f' · {_h(entry["by"])}' if entry.get('by') else ''
    note = f' — {_h(entry["note"])}' if entry.get('note') else ''
    return (f'<span class="followup"><span class="badge pending">{_h(entry["label"])}</span>{note}{who}'
            f' <span class="badge {"pass" if state == "pass" else "fail" if state == "fail" else "none"}">{_h(text)}</span></span>')


def previous(service, serial, day):
    """A note left on the day before `day` (shown when the customer fails again)."""
    return notes(day - timedelta(days=1), service, serial).get((service, serial, (day - timedelta(days=1)).isoformat()))


def button(service, serial, name, day, entry=None):
    data = json.dumps({'service': service, 'serial': serial, 'name': name, 'date': str(day),
                       'status': (entry or {}).get('status', DEFAULT), 'note': (entry or {}).get('note', ''),
                       'by': (entry or {}).get('by', ''), 'has': bool(entry)}, ensure_ascii=False)
    return (f'<button type="button" class="btn btn-quiet btn-xs no-print" data-followup="{_h(data)}">'
            f'{"แก้หมายเหตุ" if entry else "ลงหมายเหตุ"}</button>')


def bulk_form(day, count):
    if not count:
        return ''
    return (f'<form method="post" action="/followup" class="followup-bulk no-print">'
            f'<input type="hidden" name="token" value="{cloud_job_web.TOKEN}"><input type="hidden" name="date" value="{_h(day)}">'
            f'<input type="hidden" name="action" value="bulk"><input type="hidden" name="status" value="{DEFAULT}">'
            f'<label class="sr-only" for="fu-bulk-by">ผู้ลงหมายเหตุ</label>'
            f'<input id="fu-bulk-by" name="by" maxlength="100" placeholder="ชื่อผู้แก้ไข (ไม่บังคับ)">'
            f'<button class="btn btn-teal btn-sm">ลง “{STATUSES[DEFAULT]}” ให้ทุกรายการที่ยังไม่มีหมายเหตุ ({count})</button></form>')


def dialog():
    options = ''.join(f'<option value="{k}">{v}</option>' for k, v in STATUSES.items())
    return f'''<dialog id="fu-dlg" aria-labelledby="fu-title"><form method="post" action="/followup" class="cust-form">
<div class="dlg-head"><h2 id="fu-title">ลงหมายเหตุรายการที่ไม่ผ่าน</h2><p data-fu-who></p></div>
<div class="cust-fields"><input type="hidden" name="token" value="{cloud_job_web.TOKEN}">
<input type="hidden" name="service"><input type="hidden" name="serial"><input type="hidden" name="date">
<label class="wide">สถานะ<select name="status">{options}</select></label>
<label class="wide">หมายเหตุ <small>(แก้อะไรไป เช่น รีสตาร์ต job สำรอง, เพิ่มพื้นที่)</small><textarea name="note" rows="3" maxlength="500"></textarea></label>
<label class="wide">ผู้ลงหมายเหตุ<input name="by" maxlength="100"></label></div>
<div class="dialog-actions"><button type="submit" class="btn btn-danger" name="action" value="clear" formnovalidate data-fu-clear hidden>ลบหมายเหตุ</button>
<span class="grow"></span><button type="button" class="btn btn-quiet" data-fu-cancel>ยกเลิก</button>
<button type="submit" class="btn btn-primary" name="action" value="save">บันทึก</button></div></form></dialog>'''


def _failed(day):
    out = []
    for service in cloud_job_web.SERVICES:
        for r in (cloud_check_history.read(service, day) or {}).get('rows', []):
            if r.get('status') != 'pass':
                out.append((service, str(r.get('serial', ''))))
    return out


def apply(data):
    one = lambda k: (data.get(k, [''])[0] or '').strip()      # noqa: E731
    day, action = one('date'), one('action')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
        raise Error('วันที่ไม่ถูกต้อง')
    try:
        date.fromisoformat(day)
    except ValueError:
        raise Error('วันที่ไม่ถูกต้อง') from None
    status = one('status') or DEFAULT
    if status not in STATUSES:
        raise Error('สถานะไม่ถูกต้อง')
    note = re.sub(r'\s+', ' ', one('note'))
    by = re.sub(r'\s+', ' ', one('by'))
    if len(note) > 500 or len(by) > 100:
        raise Error('หมายเหตุหรือชื่อยาวเกินไป')
    if not cloud_job_web.DB.exists():
        raise Error('ไม่พบฐานข้อมูล jobs.sqlite3')
    stamp = datetime.now(BKK).isoformat(timespec='seconds')
    with closing(sqlite3.connect(cloud_job_web.DB)) as db, db:
        db.executescript(SCHEMA)
        if action == 'bulk':
            have = {(s, n) for s, n in db.execute('SELECT service,serial FROM followups WHERE data_date=?', (day,))}
            todo = [k for k in _failed(day) if k not in have]
            db.executemany('INSERT INTO followups VALUES (?,?,?,?,?,?,?)',
                           [(s, n, day, status, note, by, stamp) for s, n in todo])
            return f'ลง “{STATUSES[status]}” แล้ว {len(todo)} รายการ'
        service, serial = one('service'), one('serial')
        if service not in cloud_job_web.SERVICES or not cloud_customer_web.SERIAL_RE.match(serial):
            raise Error('ลูกค้าไม่ถูกต้อง')
        if action == 'clear':
            db.execute('DELETE FROM followups WHERE service=? AND serial=? AND data_date=?', (service, serial, day))
            return f'ลบหมายเหตุของ {serial} แล้ว'
        if action != 'save':
            raise Error('คำสั่งไม่ถูกต้อง')
        db.execute('''INSERT INTO followups VALUES (?,?,?,?,?,?,?) ON CONFLICT(service,serial,data_date) DO UPDATE SET
            status=excluded.status, note=excluded.note, by_name=excluded.by_name, updated_at=excluded.updated_at''',
                   (service, serial, day, status, note, by, stamp))
        return f'บันทึกหมายเหตุของ {serial}: {STATUSES[status]}'


def handle_post(handler, send_error_page):
    try:
        data = cloud_settings_web.read_form(handler)
        text = apply(data)
    except Error as exc:
        send_error_page(handler, 400, 'ลงหมายเหตุไม่สำเร็จ', str(exc))
        return
    except sqlite3.Error:
        send_error_page(handler, 500, 'ลงหมายเหตุไม่สำเร็จ', 'เขียนฐานข้อมูลไม่ได้ — ตรวจสิทธิ์ของ jobs.sqlite3 บน VM')
        return
    day = (data.get('date', [''])[0] or '').strip()
    query = urlencode({'date': day, 'notice': cloud_settings_web._notice(text, True, 'attention')})
    handler.send_response(303)
    handler.send_header('Location', f'/?{query}#attention')
    handler.send_header('Content-Length', '0')
    handler.end_headers()
