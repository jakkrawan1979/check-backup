"""Edit the customer master list from the web page: add, edit, delete (hide) and restore.

Deleting only hides a customer (active=0), so the ledger and history keep their rows and the customer can be
restored. The automatic check reads active customers, so changes apply from its next run.
An optional bucket per customer is stored in auto_check.json (targets.<service>.buckets) for buckets whose
name does not contain the serial. Uses the same token and Origin check as the other forms.
"""
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode

import cloud_auto_check
import cloud_customer_import
import cloud_job_web
import cloud_providers
import cloud_settings
import cloud_settings_web

BKK = timezone(timedelta(hours=7))
SERIAL_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$')
BUCKET_RE = re.compile(r'^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/[A-Za-z0-9._/-]{1,200})?$')
FIELDS = (('company', 'ชื่อลูกค้า', 200), ('accid', 'รหัสบัญชี', 40), ('size', 'ขนาด', 40),
          ('add_1', 'ที่อยู่ 1', 200), ('add_2', 'ที่อยู่ 2', 200))
EXTRA = (('items', 'ข้อมูลที่สำรอง', 1000), ('retention', 'ระยะเวลาเก็บ', 100), ('note', 'หมายเหตุ', 500))
DETAILS_SCHEMA = '''CREATE TABLE IF NOT EXISTS customer_details (
 service TEXT NOT NULL, serial TEXT NOT NULL, items TEXT NOT NULL DEFAULT '', retention TEXT NOT NULL DEFAULT '',
 note TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL, PRIMARY KEY (service, serial)
);'''
GROUPS = ('CS-L', 'CS-M', 'CS-S', 'CS-MN')          # suggestions; another name can be typed
GROUP_RE = re.compile(r'^[A-Za-z0-9ก-๙][A-Za-z0-9ก-๙ ._-]{0,19}$')
GROUP_SCHEMA = '''CREATE TABLE IF NOT EXISTS customer_groups (
 service TEXT NOT NULL, serial TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY (service, serial)
);'''
Error = cloud_settings.SettingsError


def _h(value):
    return escape(str(value or ''), quote=True)


def _stamp():
    return 'web ' + datetime.now(BKK).isoformat(timespec='seconds')


def mappings():
    """{service: {serial: 'bucket[/folder]'}} from auto_check.json (only plain string values)."""
    config = cloud_settings.load_config() or {}
    out = {}
    for service, target in (config.get('targets') or {}).items():
        buckets = (target or {}).get('buckets') or {}
        out[service] = {k: v for k, v in buckets.items() if isinstance(v, str)} if isinstance(buckets, dict) else {}
    return out


def bucket_notes():
    """{(service, serial): [(storage name, 'bucket[/folder]')]} of every bucket name typed for a customer."""
    out = {}
    for service, buckets in mappings().items():
        for serial, value in buckets.items():
            out.setdefault((service, serial), []).append((MAIN_STORAGE.get(service, service), value))
    for (service, _sid), s in _extra_storages(cloud_settings.load_config()).items():
        held = s['holder'].get(s['field'])
        for serial, value in (held if isinstance(held, dict) else {}).items():
            if isinstance(value, str):
                out.setdefault((service, serial), []).append((s['name'], value))
    return out


def extra_info(service=None, serial=None):
    """{(service, serial): {'items', 'retention', 'note', 'updated_at'}} typed in on the web page."""
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return {}
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_details'").fetchone():
            return {}
        sql = 'SELECT service,serial,items,retention,note,updated_at FROM customer_details'
        args = ()
        if serial is not None:
            sql, args = sql + ' WHERE service=? AND serial=?', (service, serial)
        return {(r[0], r[1]): dict(zip(('items', 'retention', 'note', 'updated_at'), r[2:]))
                for r in db.execute(sql, args)}


def paused():
    """{(service, serial): (reason, since)} of customers that are not checked."""
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return {}
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_paused'").fetchone():
            return {}
        return {(r[0], r[1]): (r[2], r[3]) for r in db.execute('SELECT service,serial,reason,since FROM customer_paused')}


def bulk_bar(day):
    """Act on the ticked customers together. The row checkboxes belong to this form through form="cust-bulk"."""
    choices = ''.join(f'<option value="{_h(k)}">{_h(v)}</option>' for k, v in bulk_choices().items())
    this_year = datetime.now(BKK).year
    return (f'<form method="post" action="/customers" id="cust-bulk" class="cust-bulk no-print">'
            f'<input type="hidden" name="token" value="{cloud_job_web.TOKEN}">'
            f'<input type="hidden" name="date" value="{_h(day)}">'
            f'<label class="pick-all"><input type="checkbox" data-pick-all> เลือกทั้งหมด</label>'
            f'<span class="count" data-pick-count>เลือก 0 ราย</span>'
            f'<input name="reason" maxlength="200" placeholder="เหตุผล เช่น ย้ายระบบ (ไม่ใส่ก็ได้)" aria-label="เหตุผลที่หยุดตรวจ">'
            f'<button class="btn btn-danger btn-sm" name="action" value="pause">หยุดตรวจ</button>'
            f'<button class="btn btn-quiet btn-sm" name="action" value="resume">ตรวจต่อ</button>'
            f'<div class="bulk-edit"><span class="bulk-field">'
            f'<input name="bulk_group" maxlength="20" list="cust-groups" autocomplete="off" placeholder="กลุ่มใหม่ เช่น CS-L" aria-label="กลุ่มใหม่">'
            f'<button class="btn btn-quiet btn-sm" name="action" value="bulk-group">เปลี่ยนกลุ่ม</button></span>'
            f'<span class="bulk-field"><select name="bulk_storage" aria-label="ที่เก็บใหม่">'
            f'<option value="">เปลี่ยนที่เก็บเป็น…</option>{choices}</select>'
            f'<button class="btn btn-teal btn-sm" name="action" value="storage">เปลี่ยนที่เก็บ</button></span>'
            f'<span class="bulk-field"><input name="bulk_retention" maxlength="100" autocomplete="off" placeholder="ระยะเวลาเก็บ เช่น 30 วัน" aria-label="ระยะเวลาเก็บใหม่">'
            f'<button class="btn btn-quiet btn-sm" name="action" value="bulk-retention">เปลี่ยนระยะเวลาเก็บ</button></span>'
            f'<span class="bulk-field">ปีในโฟลเดอร์ Bucket '
            f'<input name="year_from" maxlength="4" inputmode="numeric" value="{this_year}" aria-label="ปีเดิม"> เป็น '
            f'<select name="year_to" aria-label="ปีใหม่"><option value="{{year}}">ตามปีอัตโนมัติ (แนะนำ)</option>'
            f'<option value="{this_year + 1}">{this_year + 1}</option></select>'
            f'<button class="btn btn-quiet btn-sm" name="action" value="bulk-year">เปลี่ยนปี</button></span>'
            f'<button class="btn btn-danger btn-sm" name="action" value="bulk-delete">ลบที่เลือก</button></div></form>')


# one choice per storage in the list's toolbar; a main storage has a different id for each customer group
MAIN_KEYS = {'aws': 'cloud-server', 'idrive': 'cloud-backup'}


def bulk_choices():
    """{key: name} of the storages the ticked customers can be moved to."""
    config = cloud_settings.load_config() or {}
    targets = config.get('targets') or {}
    out = {'auto': 'ตรวจทุกที่ (หาเองจาก Serial)'}
    for key, service in MAIN_KEYS.items():
        if targets.get(service) and not targets[service].get('disabled'):
            out[key] = MAIN_STORAGE[service]
    out.update({p['id']: p.get('label') or p['id'] for p in _providers(config) if p.get('enabled')})
    return out


def _picks(data):
    picks = []
    for value in data.get('pick', []):
        service, sep, serial = value.partition('|')
        if not sep or service not in cloud_job_web.SERVICES or not SERIAL_RE.match(serial):
            raise Error('รายการที่เลือกไม่ถูกต้อง')
        picks.append((service, serial))
    if not picks:
        raise Error('ยังไม่ได้เลือกลูกค้า — ติ๊กช่องหน้ารายชื่อ หรือกด “เลือกทั้งหมด”')
    return picks


def _require_customers(db, picks):
    for service, serial in picks:
        if not db.execute('SELECT 1 FROM customers WHERE service=? AND serial=? AND active=1',
                          (service, serial)).fetchone():
            raise Error(f'ไม่พบลูกค้า {serial}')


def _set_storage(data):
    picks = _picks(data)
    key = (data.get('bulk_storage', [''])[0] or '').strip()
    if not key:
        raise Error('ยังไม่ได้เลือกที่เก็บใหม่')
    choices = bulk_choices()
    extra = _extra_storages(cloud_settings.load_config())

    def storage_id(service):
        if key in MAIN_KEYS:
            return 'main' if MAIN_KEYS[key] == service else cloud_auto_check.BORROWED[MAIN_KEYS[key]][0]
        return '' if key == 'auto' else key

    ids = {}
    for service in {s for s, _ in picks}:
        sid = storage_id(service)
        if key not in choices or (sid not in ('', 'main') and (service, sid) not in extra):
            raise Error(f'ที่เก็บที่เลือกใช้ไม่ได้กับลูกค้า {cloud_job_web.SERVICES[service]}')
        ids[service] = sid
    db_path = cloud_job_web.DB
    if not db_path.exists():
        raise Error('ไม่พบฐานข้อมูล jobs.sqlite3')
    with closing(sqlite3.connect(db_path)) as db, db:          # all of them or none
        db.executescript(cloud_customer_import.SCHEMA)
        db.executescript(cloud_auto_check.STORAGE_SCHEMA)
        _require_customers(db, picks)
        for service, serial in picks:
            db.execute('DELETE FROM customer_storage WHERE service=? AND serial=?', (service, serial))
            if ids[service]:
                db.execute('INSERT INTO customer_storage VALUES (?,?,?)', (service, serial, ids[service]))
    stopped = sum(pick in paused() for pick in picks)
    return (f'เปลี่ยนที่เก็บ {len(picks)} ราย เป็น {choices[key]} แล้ว — มีผลตั้งแต่การตรวจรอบถัดไป'
            + (f' · ยังหยุดตรวจอยู่ {stopped} ราย กด “ตรวจต่อ” ถ้าต้องการให้ตรวจ' if stopped else ''))


def _bulk_edit(data, action):
    """Change one thing for all ticked customers: their group, how long backups are kept, or delete them."""
    picks = _picks(data)
    value = re.sub(r'\s+', ' ', (data.get(action.replace('-', '_'), [''])[0] or '').strip())
    if action == 'bulk-group':
        if value and not GROUP_RE.match(value):
            raise Error(f'กลุ่ม “{value}” ไม่ถูกต้อง ใช้ตัวอักษร ตัวเลข . _ - และเว้นวรรค ไม่เกิน 20 ตัว')
        value = next((g for g in GROUPS if g.lower() == value.lower()), value)
    elif action == 'bulk-retention' and len(value) > 100:
        raise Error('ระยะเวลาเก็บยาวเกิน 100 ตัวอักษร')
    db_path = cloud_job_web.DB
    if not db_path.exists():
        raise Error('ไม่พบฐานข้อมูล jobs.sqlite3')
    with closing(sqlite3.connect(db_path)) as db, db:          # all of them or none
        db.executescript(cloud_customer_import.SCHEMA)
        db.executescript(DETAILS_SCHEMA)
        db.executescript(GROUP_SCHEMA)
        _require_customers(db, picks)
        for service, serial in picks:
            if action == 'bulk-delete':
                db.execute('UPDATE customers SET active=0, imported_at=? WHERE service=? AND serial=?',
                           (_stamp(), service, serial))
            elif action == 'bulk-group':
                db.execute('DELETE FROM customer_groups WHERE service=? AND serial=?', (service, serial))
                if value:
                    db.execute('INSERT INTO customer_groups VALUES (?,?,?)', (service, serial, value))
            else:
                db.execute('''INSERT INTO customer_details (service, serial, retention, updated_at) VALUES (?,?,?,?)
                    ON CONFLICT(service,serial) DO UPDATE SET retention=excluded.retention,
                    updated_at=excluded.updated_at''', (service, serial, value, _stamp()[4:]))
    if action == 'bulk-delete':
        return f'ลบ {len(picks)} รายแล้ว — กู้คืนได้จาก “กู้คืนลูกค้าที่ลบ”'
    what = 'กลุ่ม' if action == 'bulk-group' else 'ระยะเวลาเก็บ'
    return f'{"เปลี่ยน" if value else "ล้าง"}{what} {len(picks)} ราย' + (f' เป็น {value}' if value else '') + ' แล้ว'


def _bulk_year(data):
    """Change the year in the folder part of the ticked customers' bucket names (the bucket itself is kept)."""
    picks = _picks(data)
    old = (data.get('year_from', [''])[0] or '').strip()
    new = (data.get('year_to', [''])[0] or '').strip()
    if not re.fullmatch(r'\d{4}', old):
        raise Error('ปีเดิมต้องเป็นตัวเลข 4 หลัก เช่น 2026')
    if new != cloud_auto_check.YEAR and not re.fullmatch(r'\d{4}', new):
        raise Error('ปีใหม่ต้องเป็นตัวเลข 4 หลัก หรือเลือก “ตามปีอัตโนมัติ”')
    db_path = cloud_job_web.DB
    if not db_path.exists():
        raise Error('ไม่พบฐานข้อมูล jobs.sqlite3')
    with closing(sqlite3.connect(db_path)) as db:
        _require_customers(db, picks)
    config = cloud_settings.load_config()
    if config is None:
        raise Error('ยังไม่ได้ตั้งค่าการตรวจอัตโนมัติ')
    boxes = [(service, (config.get('targets') or {}).get(service), 'buckets') for service in MAIN_STORAGE]
    boxes += [(service, s['holder'], s['field']) for (service, _sid), s in _extra_storages(config).items()]
    year = re.compile(rf'(?<!\d){old}(?!\d)')

    def swap(value):
        bucket, sep, folder = str(value).partition('/')
        return bucket + sep + year.sub(new, folder)

    changed, customers = 0, set()
    for service, serial in picks:
        for owner, holder, field in boxes:
            values = (holder or {}).get(field) if owner == service else None
            if not isinstance(values, dict) or serial not in values:
                continue
            value = values[serial]
            swapped = [swap(v) for v in value] if isinstance(value, list) else swap(value)
            if swapped != value:
                values[serial] = swapped
                changed += 1
                customers.add((service, serial))
    if not changed:
        raise Error(f'ไม่พบโฟลเดอร์ปี {old} ในชื่อ Bucket ของรายที่เลือก')
    cloud_settings.save_config(config)
    to = 'ตามปีอัตโนมัติ ({year})' if new == cloud_auto_check.YEAR else new
    return f'เปลี่ยนปี {old} เป็น {to} แล้ว {changed} ช่อง ({len(customers)} ราย)'


def _bulk_restore(data):
    """Bring back the ticked deleted customers."""
    picks = []
    for value in data.get('gone', []):
        service, sep, serial = value.partition('|')
        if not sep or service not in cloud_job_web.SERVICES or not SERIAL_RE.match(serial):
            raise Error('รายการที่เลือกไม่ถูกต้อง')
        picks.append((service, serial))
    if not picks:
        raise Error('ยังไม่ได้เลือกลูกค้าที่จะกู้คืน')
    db_path = cloud_job_web.DB
    if not db_path.exists():
        raise Error('ไม่พบฐานข้อมูล jobs.sqlite3')
    with closing(sqlite3.connect(db_path)) as db, db:          # all of them or none
        db.executescript(cloud_customer_import.SCHEMA)
        for service, serial in picks:
            if not db.execute('UPDATE customers SET active=1, imported_at=? WHERE service=? AND serial=?',
                              (_stamp(), service, serial)).rowcount:
                raise Error(f'ไม่พบลูกค้า {serial}')
    return f'กู้คืน {len(picks)} รายแล้ว'


def _set_paused(data, pause):
    picks = _picks(data)
    reason = re.sub(r'\s+', ' ', (data.get('reason', [''])[0] or '').strip())
    if len(reason) > 200:
        raise Error('เหตุผลยาวเกิน 200 ตัวอักษร')
    db_path = cloud_job_web.DB
    if not db_path.exists():
        raise Error('ไม่พบฐานข้อมูล jobs.sqlite3')
    with closing(sqlite3.connect(db_path)) as db, db:          # all of them or none
        db.executescript(cloud_customer_import.SCHEMA)
        db.executescript(cloud_auto_check.PAUSE_SCHEMA)
        _require_customers(db, picks)
        for service, serial in picks:
            if pause:
                db.execute('INSERT OR REPLACE INTO customer_paused VALUES (?,?,?,?)',
                           (service, serial, reason, datetime.now(BKK).date().isoformat()))
            else:
                db.execute('DELETE FROM customer_paused WHERE service=? AND serial=?', (service, serial))
    return f'{"หยุดตรวจ" if pause else "กลับมาตรวจ"} {len(picks)} รายแล้ว — มีผลตั้งแต่การตรวจรอบถัดไป'


def stored_groups():
    """{(service, serial): group} as chosen on the web page."""
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return {}
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_groups'").fetchone():
            return {}
        return {(r[0], r[1]): r[2] for r in db.execute('SELECT service,serial,name FROM customer_groups')}


def groups():
    """{(service, serial): group}: the chosen one, else CS-<size> for a Cloud-Server customer of size S/M/L/MN."""
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return {}
    out = {}
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customers'").fetchone():
            for serial, size in db.execute("SELECT serial,size FROM customers WHERE service='cloud-server'"):
                name = f'CS-{(size or "").strip().upper()}'
                if name in GROUPS:
                    out[('cloud-server', serial)] = name
    out.update(stored_groups())
    return out


def deleted():
    """Hidden customers: [(service, serial, company)]."""
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customers'").fetchone():
            return []
        return db.execute('SELECT service,serial,company FROM customers WHERE active=0 '
                          'ORDER BY service DESC, serial').fetchall()


def edit_button(service, serial, accid, company, add1, add2, size, bucket='', extra=None):
    extra = extra or {}
    data = json.dumps({'service': service, 'serial': serial, 'accid': accid, 'company': company,
                       'add_1': add1, 'add_2': add2, 'size': size, 'bucket': bucket,
                       'group': stored_groups().get((service, serial), ''),
                       'storage': storages().get((service, serial), ''),
                       **{f'bucket_{sid}': value for sid, value in customer_buckets(service, serial).items()},
                       **{k: extra.get(k, '') for k, _l, _n in EXTRA}}, ensure_ascii=False)
    return (f'<button type="button" class="btn btn-quiet btn-xs" data-cust-edit="{_h(data)}" '
            f'aria-label="แก้ไข {_h(serial)}">แก้ไข</button>')


def toolbar(day, notice=None):
    """Message after a change, the add button, and the restore list for hidden customers."""
    message = cloud_settings_web.notice_html(cloud_settings_web.take_notice(notice, 'customers'))
    gone = deleted()
    restore = ''
    if gone:
        items = ''.join(
            f'<li data-gone><label><input type="checkbox" name="gone" form="cust-restore" value="{_h(svc)}|{_h(serial)}"> '
            f'<b>{_h(serial)}</b> {_h(company)} <small>({cloud_job_web.SERVICES.get(svc, _h(svc))})</small></label>'
            f'<form method="post" action="/customers"><input type="hidden" name="token" value="{cloud_job_web.TOKEN}">'
            f'<input type="hidden" name="date" value="{_h(day)}">'
            f'<input type="hidden" name="service" value="{_h(svc)}"><input type="hidden" name="serial" value="{_h(serial)}">'
            f'<span class="cust-gone"><button class="btn btn-quiet btn-xs" name="action" value="restore">กู้คืน</button>'
            f'<button class="btn btn-danger btn-xs" name="action" value="purge" data-cust-purge="{_h(serial)}">ลบถาวร</button>'
            f'</span></form></li>' for svc, serial, company in gone)
        restore = (f'<details class="cust-deleted"><summary class="btn btn-quiet btn-sm">กู้คืนลูกค้าที่ลบ ({len(gone)})</summary>'
                   f'<form method="post" action="/customers" id="cust-restore" class="cust-restore">'
                   f'<input type="hidden" name="token" value="{cloud_job_web.TOKEN}">'
                   f'<input type="hidden" name="date" value="{_h(day)}">'
                   f'<label><input type="checkbox" data-gone-all> เลือกทั้งหมด</label>'
                   f'<button class="btn btn-teal btn-sm" name="action" value="bulk-restore">กู้คืนที่เลือก</button></form>'
                   f'<ul>{items}</ul></details>')
    return (f'{message}<div class="cust-bar no-print"><button type="button" class="btn btn-teal btn-sm" data-cust-add>'
            f'+ เพิ่มลูกค้า</button><small>ลบแล้วกู้คืนได้จนกว่าจะลบถาวร · การตรวจอัตโนมัติใช้รายชื่อนี้ตั้งแต่รอบถัดไป</small>'
            f'{restore}</div>')


def dialog(day, back=''):
    services = ''.join(f'<option value="{k}">{v}</option>' for k, v in cloud_job_web.SERVICES.items())
    fields = ''.join(
        f'<label{" class=wide" if key in ("company", "add_1", "add_2") else ""}>{label}'
        f'<input name="{key}" maxlength="{limit}"{" required" if key == "company" else ""}></label>'
        for key, label, limit in FIELDS)
    extra_storages = _extra_storages(cloud_settings.load_config())
    others = ''.join(
        f'<label class="wide" data-for-service="{_h(svc)}" data-storage="{_h(sid)}" '
        f'data-borrowed="{int(s["borrowed"])}">Bucket ที่ {_h(s["name"])} <small>(เว้นว่าง = หาเองจาก Serial)</small>'
        f'<input name="bucket_{_h(sid)}" maxlength="260" placeholder="เช่น ชื่อ-bucket หรือ ชื่อ-bucket/โฟลเดอร์"></label>'
        for (svc, sid), s in extra_storages.items())
    targets = (cloud_settings.load_config() or {}).get('targets') or {}
    closed = {k for k in MAIN_STORAGE if (targets.get(k) or {}).get('disabled')}      # switched off on settings
    choices = ''.join(f'<option value="main" data-for-service="{k}">{v} (ที่เก็บหลัก)'
                      f'{" (ปิดใช้อยู่)" if k in closed else ""}</option>' for k, v in MAIN_STORAGE.items())
    choices += ''.join(f'<option value="{_h(sid)}" data-for-service="{_h(svc)}">'
                       f'{_h(s["name"])}{"" if s["on"] else " (ปิดใช้อยู่)"}</option>'
                       for (svc, sid), s in extra_storages.items())
    return f'''<dialog id="cust-dlg" aria-labelledby="cust-dlg-title">
<form method="post" action="/customers" class="cust-form">
<div class="dlg-head"><h2 id="cust-dlg-title" data-cust-title>เพิ่มลูกค้า</h2><p>แฟ้มหลักลูกค้า</p></div>
<div class="cust-fields">
<input type="hidden" name="token" value="{cloud_job_web.TOKEN}"><input type="hidden" name="date" value="{_h(day)}">
<input type="hidden" name="orig_service"><input type="hidden" name="orig_serial">{'<input type="hidden" name="back" value="customer">' if back else ''}
<label>บริการ<select name="service">{services}</select></label>
<label>Serial<input name="serial" required maxlength="40" pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{{0,39}}" placeholder="เช่น 01-0443"></label>
{fields}
<label class="wide">ข้อมูลที่สำรอง <small>(เช่น ชื่อฐานข้อมูล โปรแกรม โฟลเดอร์ · บรรทัดละรายการ)</small>
<textarea name="items" rows="3" maxlength="1000" placeholder="เช่น ฐานข้อมูล Express (MSSQL)&#10;โฟลเดอร์ D:\\Data"></textarea></label>
<label class="wide">กลุ่ม <small>(เลือกหรือพิมพ์เอง · เว้นว่าง = Cloud-Server ใช้ CS-ตามขนาด)</small>
<input name="group" maxlength="20" list="cust-groups" placeholder="เช่น CS-L" autocomplete="off">
<datalist id="cust-groups">{"".join(f'<option value="{_h(g)}">{_h(g)}</option>' for g in sorted(set(GROUPS) | set(stored_groups().values())))}</datalist></label>
<label>ระยะเวลาเก็บ<input name="retention" maxlength="100" placeholder="เช่น 30 วัน"></label>
<label>หมายเหตุ<input name="note" maxlength="500"></label>
<label class="wide">ผู้ให้บริการที่ใช้ <small>(เลือกเพื่อย้าย จะตรวจเฉพาะที่นั่น)</small>
<select name="storage"><option value="">ตรวจทุกที่ (หาเองจาก Serial)</option>{choices}</select></label>
<label class="wide">Bucket ที่เก็บหลัก <small>(AWS S3 / IDrive e2 · ถ้าชื่อ bucket ไม่มี Serial เช่น cs.wak หรือ bucket/โฟลเดอร์ · เว้นว่าง = หาเอง)</small>
<input name="bucket" maxlength="260" placeholder="เว้นว่างได้"></label>
{others}
<div class="wide bucket-test"><button type="button" class="btn btn-quiet btn-sm" data-bucket-test>ทดสอบการเชื่อมต่อ</button>
<pre data-test-result role="status" hidden></pre></div>
</div>
<div class="dialog-actions"><button type="submit" class="btn btn-danger" name="action" value="delete" data-cust-delete
 formnovalidate hidden>ลบลูกค้า</button><span class="grow"></span>
<button type="button" class="btn btn-quiet" data-cust-cancel>ยกเลิก</button>
<button type="submit" class="btn btn-primary" name="action" value="save">บันทึก</button></div>
</form></dialog>'''


MAIN_STORAGE = {'cloud-server': 'AWS S3', 'cloud-backup': 'IDrive e2'}


def storages():
    """{(service, serial): 'main' or provider id} of customers moved to one storage."""
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return {}
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_storage'").fetchone():
            return {}
        return {(r[0], r[1]): r[2] for r in db.execute('SELECT service,serial,storage FROM customer_storage')}


def storage_labels():
    """{(service, serial): the storage's name} for the customer list."""
    names = {key: s['name'] for key, s in _extra_storages(cloud_settings.load_config()).items()}
    return {key: MAIN_STORAGE.get(key[0], value) if value == 'main' else names.get((key[0], value), f'{value} (ถูกลบแล้ว)')
            for key, value in storages().items()}


def test_bucket(data, opener=None):
    """(ok, text) for the dialog's test button: the chosen storage (or all of the service) with the typed buckets."""
    one = lambda k: (data.get(k, [''])[0] or '').strip()      # noqa: E731
    service, serial, storage = one('service'), one('serial'), one('storage')
    if service not in cloud_job_web.SERVICES or not SERIAL_RE.match(serial):
        raise Error('ใส่บริการและ Serial ให้ถูกต้องก่อน')
    config = cloud_settings.load_config()
    if config is None:
        raise Error('ยังไม่ได้ตั้งค่าการตรวจอัตโนมัติ')
    environ = {**os.environ, **cloud_settings.read_env()}
    results = []
    for target in cloud_auto_check.service_targets(config, service):
        key = target.get('provider_id') or 'main'
        if (storage and key != storage) or (not storage and target.get('only_chosen')):
            continue
        bucket = clean_bucket(one('bucket' if key == 'main' else f'bucket_{key}'))
        ok, text = cloud_auto_check.probe_storage(config, service, key, serial, bucket, environ, opener,
                                                  max_age_hours=float(config.get('max_age_hours', 26)))
        name = MAIN_STORAGE[service] if key == 'main' else target.get('storage_label') or key
        results.append((ok, f'{"✓" if ok else "✗"} {name}: {text}'))
    if not results:
        return False, '✗ ที่เก็บนี้ยังไม่ได้ตั้งค่า หรือปิดใช้อยู่'
    return any(ok for ok, _ in results), '\n'.join(text for _, text in results)


def clean_bucket(value):
    """A typed 'bucket[/folder]' as it is stored: "\\" is read as "/"; {year} stands for the current year."""
    value = value.replace('\\', '/').rstrip('/')
    if value and not BUCKET_RE.match(value.replace(cloud_auto_check.YEAR, '2000')):
        raise Error(f'Bucket “{value}” ไม่ถูกต้อง (ตัวพิมพ์เล็ก ตัวเลข . - และ /โฟลเดอร์ ได้ ใช้ {{year}} แทนปีได้)')
    return value


def _providers(config, service=None):
    return [p for p in cloud_providers.providers(config) if service is None or p.get('service') == service]


def _extra_storages(config, service=None):
    """{(service, id): storage} of everything besides the service's main storage that a customer can use."""
    out = {}
    for svc in (service,) if service else tuple(MAIN_STORAGE):
        for p in _providers(config, svc):
            out[(svc, p['id'])] = {'id': p['id'], 'name': p.get('label') or p['id'], 'on': bool(p.get('enabled')),
                                   'holder': p, 'field': 'buckets', 'borrowed': False}
        for s in cloud_auto_check.borrowed_storages(config or {}, svc):
            out[(svc, s['id'])] = dict(s, borrowed=True)
    return out


def customer_buckets(service, serial):
    """{storage id: 'bucket[/folder]'} typed for one customer, besides the main storage."""
    out = {}
    for (_svc, sid), s in _extra_storages(cloud_settings.load_config(), service).items():
        value = (s['holder'].get(s['field']) or {}).get(serial)
        out[sid] = value if isinstance(value, str) else ''
    return out


def _set_bucket(service, serial, bucket, old=None, extra=None):
    """Store a customer's buckets: `bucket` for the main storage, `extra` {provider id: bucket} for the others.

    `old` is the serial being renamed (same service). A provider missing from `extra` keeps what it has.
    """
    config = cloud_settings.load_config()
    if config is None:
        if bucket:
            raise Error('ยังไม่ได้ตั้งค่าการตรวจอัตโนมัติ จึงยังกำหนด bucket ไม่ได้ (เว้นช่อง Bucket ว่าง)')
        return
    before = json.dumps(config, sort_keys=True)

    def put(holder, value, field='buckets'):
        buckets = holder.get(field)
        if not isinstance(buckets, dict):
            if not value:
                return
            buckets = holder[field] = {}
        if old:
            buckets.pop(old, None)
        if value:
            buckets[serial] = value
        elif isinstance(buckets.get(serial), str):
            del buckets[serial]

    target = (config.get('targets') or {}).get(service)
    if target is not None:
        put(target, bucket)
    elif bucket:
        raise Error(f'ไม่มีการตรวจอัตโนมัติของ {cloud_job_web.SERVICES[service]} ใน auto_check.json')
    for (_svc, sid), s in _extra_storages(config, service).items():
        current = s['holder'].get(s['field']) if isinstance(s['holder'].get(s['field']), dict) else {}
        kept = current.get(old) if old else current.get(serial)
        value = (extra or {}).get(sid, kept if isinstance(kept, str) else None)
        if value is not None:
            put(s['holder'], value, s['field'])
    if json.dumps(config, sort_keys=True) != before:
        cloud_settings.save_config(config)


def _clear_buckets(service, serial):
    ids = [sid for _svc, sid in _extra_storages(cloud_settings.load_config(), service)]
    _set_bucket(service, serial, '', extra=dict.fromkeys(ids, ''))


def apply(data):
    """Validate and store one change. Returns the Thai message shown after the redirect."""
    one = lambda k: (data.get(k, [''])[0] or '').strip()      # noqa: E731
    action, service, serial = one('action'), one('service'), one('serial')
    if action in ('pause', 'resume'):
        return _set_paused(data, action == 'pause')
    if action == 'storage':
        return _set_storage(data)
    if action == 'bulk-restore':
        return _bulk_restore(data)
    if action == 'bulk-year':
        return _bulk_year(data)
    if action in ('bulk-group', 'bulk-retention', 'bulk-delete'):
        return _bulk_edit(data, action)
    if service not in cloud_job_web.SERVICES:
        raise Error('บริการไม่ถูกต้อง')
    if not SERIAL_RE.match(serial):
        raise Error(f'Serial “{serial}” ไม่ถูกต้อง ใช้ตัวอักษรอังกฤษ ตัวเลข . _ - ไม่เกิน 40 ตัว')
    db_path = cloud_job_web.DB
    if not db_path.exists():
        raise Error('ไม่พบฐานข้อมูล jobs.sqlite3')
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript(cloud_customer_import.SCHEMA)
        db.executescript(DETAILS_SCHEMA)
        db.executescript(GROUP_SCHEMA)
        db.executescript(cloud_auto_check.PAUSE_SCHEMA)
        db.executescript(cloud_auto_check.STORAGE_SCHEMA)
        row = db.execute('SELECT active FROM customers WHERE service=? AND serial=?', (service, serial)).fetchone()
        if action in ('delete', 'restore'):
            if action == 'delete':
                service, serial = one('orig_service') or service, one('orig_serial') or serial
                row = db.execute('SELECT active FROM customers WHERE service=? AND serial=?',
                                 (service, serial)).fetchone()
            if not row:
                raise Error(f'ไม่พบลูกค้า {serial}')
            db.execute('UPDATE customers SET active=?, imported_at=? WHERE service=? AND serial=?',
                       (0 if action == 'delete' else 1, _stamp(), service, serial))
            return (f'ลบ {serial} แล้ว — กู้คืนได้จาก “กู้คืนลูกค้าที่ลบ”' if action == 'delete'
                    else f'กู้คืน {serial} แล้ว')
        if action == 'purge':
            if not row:
                raise Error(f'ไม่พบลูกค้า {serial}')
            if row[0]:
                raise Error(f'ต้อง “ลบลูกค้า” {serial} ก่อน จึงจะลบถาวรได้')
            for table in ('customers', 'customer_details', 'customer_groups', 'customer_paused', 'customer_storage'):
                db.execute(f'DELETE FROM {table} WHERE service=? AND serial=?', (service, serial))
            _clear_buckets(service, serial)
            return f'ลบ {serial} ถาวรแล้ว (ประวัติผลตรวจเดิมยังอยู่)'
        if action != 'save':
            raise Error('คำสั่งไม่ถูกต้อง')
        values = {}
        for key, label, limit in FIELDS:
            value = re.sub(r'\s+', ' ', one(key))
            if len(value) > limit:
                raise Error(f'ช่อง “{label}” ยาวเกิน {limit} ตัวอักษร')
            values[key] = value
        extra = {}
        for key, label, limit in EXTRA:
            value = '\n'.join(re.sub(r'[ \t]+', ' ', line).strip()
                              for line in (data.get(key, [''])[0] or '').replace('\r', '').split('\n')).strip()
            if len(value) > limit:
                raise Error(f'ช่อง “{label}” ยาวเกิน {limit} ตัวอักษร')
            extra[key] = value
        if not values['company']:
            raise Error('ต้องใส่ชื่อลูกค้า')
        group = re.sub(r'\s+', ' ', one('group'))
        if group and not GROUP_RE.match(group):
            raise Error(f'กลุ่ม “{group}” ไม่ถูกต้อง ใช้ตัวอักษร ตัวเลข . _ - และเว้นวรรค ไม่เกิน 20 ตัว')
        group = next((g for g in GROUPS if g.lower() == group.lower()), group)
        bucket = clean_bucket(one('bucket'))
        extra_buckets = {}
        for _svc, pid in _extra_storages(cloud_settings.load_config(), service):
            key = f'bucket_{pid}'
            if key in data:
                extra_buckets[pid] = clean_bucket(one(key))
        storage = one('storage')
        if storage and storage not in {'main', *(sid for _s, sid in _extra_storages(cloud_settings.load_config(), service))}:
            raise Error('ไม่พบผู้ให้บริการที่เลือก')
        orig_service, orig_serial = one('orig_service'), one('orig_serial')
        editing = bool(orig_serial)
        if editing and (orig_service, orig_serial) != (service, serial):
            if row and row[0]:
                raise Error(f'มีลูกค้า Serial {serial} ใน{cloud_job_web.SERVICES[service]}อยู่แล้ว')
            db.execute('DELETE FROM customers WHERE service=? AND serial=? AND active=0', (service, serial))
            moved = db.execute('UPDATE customers SET service=?, serial=? WHERE service=? AND serial=?',
                               (service, serial, orig_service, orig_serial)).rowcount
            if not moved:
                raise Error(f'ไม่พบลูกค้า {orig_serial}')
            db.execute('DELETE FROM customer_details WHERE service=? AND serial=?', (service, serial))
            db.execute('UPDATE customer_details SET service=?, serial=? WHERE service=? AND serial=?',
                       (service, serial, orig_service, orig_serial))
            for table in ('customer_groups', 'customer_paused', 'customer_storage'):
                db.execute(f'DELETE FROM {table} WHERE service=? AND serial=?', (service, serial))
                db.execute(f'UPDATE {table} SET service=?, serial=? WHERE service=? AND serial=?',
                           (service, serial, orig_service, orig_serial))
        elif not editing and row and row[0]:
            found = stored_groups().get((service, serial))
            where = f'อยู่ในกลุ่ม {found}' if found else 'ยังไม่มีกลุ่ม'
            duplicate = Error(f'มีลูกค้า Serial {serial} ใน {cloud_job_web.SERVICES[service]} อยู่แล้ว ({where}) '
                              '— กดปุ่มด้านล่างเพื่อแก้ไขรายนั้น')
            duplicate.existing = (service, serial)
            raise duplicate
        db.execute('''INSERT INTO customers VALUES (?,?,?,?,?,?,?,1,?)
            ON CONFLICT(service,serial) DO UPDATE SET accid=excluded.accid, company=excluded.company,
            add_1=excluded.add_1, add_2=excluded.add_2, size=excluded.size, active=1, imported_at=excluded.imported_at''',
                   (service, serial, values['accid'], values['company'], values['add_1'], values['add_2'],
                    values['size'], _stamp()))
        db.execute('''INSERT INTO customer_details VALUES (?,?,?,?,?,?)
            ON CONFLICT(service,serial) DO UPDATE SET items=excluded.items, retention=excluded.retention,
            note=excluded.note, updated_at=excluded.updated_at''',
                   (service, serial, extra['items'], extra['retention'], extra['note'], _stamp()[4:]))
        if 'storage' in data:                       # a form without the field keeps what the customer has
            db.execute('DELETE FROM customer_storage WHERE service=? AND serial=?', (service, serial))
            if storage:
                db.execute('INSERT INTO customer_storage VALUES (?,?,?)', (service, serial, storage))
        db.execute('DELETE FROM customer_groups WHERE service=? AND serial=?', (service, serial))
        if group:
            db.execute('INSERT INTO customer_groups VALUES (?,?,?)', (service, serial, group))
        old = orig_serial if editing and orig_service == service and orig_serial != serial else None
        if editing and orig_service != service:
            _clear_buckets(orig_service, orig_serial)
        _set_bucket(service, serial, bucket, old, extra_buckets)
    return f'{"บันทึกการแก้ไข" if editing else "เพิ่ม"} {serial} {values["company"]} แล้ว'


def _reply_test(handler, data):
    """JSON answer for the dialog, so the typed form stays as it is."""
    try:
        ok, text = test_bucket(data)
    except (Error, cloud_providers.ProviderError) as exc:
        ok, text = False, f'✗ {exc}'
    body = json.dumps({'ok': ok, 'text': text}, ensure_ascii=False).encode('utf-8')
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def handle_post(handler, send_error_page):
    try:
        data = cloud_settings_web.read_form(handler)
        if data.get('action', [''])[0] == 'testbucket':
            _reply_test(handler, data)
            return
        text = apply(data)
    except Error as exc:
        title = 'แก้ไขแฟ้มหลักลูกค้าไม่สำเร็จ'
        existing = getattr(exc, 'existing', None)
        if not existing:
            send_error_page(handler, 400, title, str(exc))
            return
        day = (data.get('date', [''])[0] or '').strip()
        query = {'date': day} if re.fullmatch(r'\d{4}-\d{2}-\d{2}', day) else {}
        query['edit'] = '|'.join(existing)
        send_error_page(handler, 400, title, str(exc), (f'/?{urlencode(query)}#customers', f'เปิดแก้ไข {existing[1]}'))
        return
    except (sqlite3.Error, OSError):
        send_error_page(handler, 500, 'แก้ไขแฟ้มหลักลูกค้าไม่สำเร็จ',
                        'เขียนฐานข้อมูลหรือไฟล์ตั้งค่าไม่ได้ — ตรวจสิทธิ์ของ jobs.sqlite3 / auto_check.json บน VM')
        return
    query = {'notice': cloud_settings_web._notice(text, True, 'customers')}
    day = (data.get('date', [''])[0] or '').strip()
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
        query = {'date': day, **query}
    one = lambda k: (data.get(k, [''])[0] or '').strip()      # noqa: E731
    if one('back') == 'customer' and one('action') not in ('delete', 'purge'):
        location = '/customer?' + urlencode({'service': one('service'), 'serial': one('serial'), **query})
    else:
        location = '/?' + urlencode(query) + '#customers'
    handler.send_response(303)
    handler.send_header('Location', location)
    handler.send_header('Content-Length', '0')
    handler.end_headers()
