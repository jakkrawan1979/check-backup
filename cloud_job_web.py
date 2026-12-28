"""Job ledger, customer master list, manual daily entries, and period summaries."""
import html
import json
import os
import re
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode

DB = Path(os.environ.get('CLOUD_CHECK_DB', str(Path(__file__).resolve().parent / 'jobs.sqlite3')))
TOKEN = secrets.token_urlsafe(32)
SERVICES = {'cloud-server': 'Cloud-Server', 'cloud-backup': 'Cloud-Backup'}
STATUSES = ('ผ่าน', 'ไม่ผ่าน', 'ไม่ผ่าน (ข้อมูลไม่มีการอับเดท)')
PERIODS = [('day', 'รายวัน'), ('month', 'รายเดือน'), ('year', 'รายปี')]
STATUS_LABEL = {'pass': ('pass', 'ผ่าน'), 'fail': ('fail', 'ไม่ผ่าน'), 'none': ('none', 'ยังไม่ตรวจ'),
                'paused': ('none', 'หยุดตรวจ')}

# Thai messages shown when a POST is rejected, keyed by the failing check.
ERRORS = {
    'token': 'แบบฟอร์มหมดอายุ (ระบบเพิ่งเริ่มใหม่) — โหลดหน้าใหม่แล้วกรอกอีกครั้ง',
    'origin': 'คำขอไม่ได้มาจากหน้านี้ จึงไม่บันทึก',
    'size': 'ข้อมูลที่ส่งมาว่างหรือยาวเกินไป',
    'service/status': 'บริการหรือสถานะไม่ถูกต้อง',
    'date': 'รูปแบบวันที่ไม่ถูกต้อง (ต้องเป็น ปปปป-ดด-วว)',
    'time': 'รูปแบบเวลาไม่ถูกต้อง (ต้องเป็น ชช:นน)',
    'db': 'บันทึกลงฐานข้อมูลไม่ได้ — ตรวจสอบว่ามีไฟล์ jobs.sqlite3 และเขียนได้',
}
FIELD_NAMES = {'serial': 'Serial', 'customer': 'ลูกค้า', 'reviewer': 'ผู้ตรวจสอบ', 'storage': 'CloudStorage',
               'size_or_count': 'CS-Size / จำนวนฐาน', 'db_names': 'ชื่อฐาน', 'retention': 'การเก็บข้อมูล'}

h = html.escape


def _like(text):
    """Escape LIKE wildcards so a search for '50%' matches literally."""
    return '%' + text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def _ro():
    return closing(sqlite3.connect(f'file:{DB}?mode=ro', uri=True))


def _has_table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def ledger_statuses(day):
    """{(service, serial): 'pass'|'fail'} from the ledger for one entry date (a fail wins)."""
    if not DB.exists():
        return {}
    out = {}
    with _ro() as db:
        if not _has_table(db, 'job_entries'):
            return {}
        for service, serial, status in db.execute(
                'SELECT service,serial,status FROM job_entries WHERE entry_date=?', (day,)):
            state = 'pass' if status == 'ผ่าน' else 'fail'
            if out.get((service, serial)) != 'fail':
                out[(service, serial)] = state
    return out


SOURCES = {'manual': 'กรอกเอง', 'auto': 'อัตโนมัติ'}


def customers():
    """Active customers from the master list: [(service, serial, accid, company, add_1, add_2, size)]."""
    if not DB.exists():
        return []
    with _ro() as db:
        if not _has_table(db, 'customers'):
            return []
        return db.execute('''SELECT service,serial,accid,company,add_1,add_2,size FROM customers
            WHERE active=1 ORDER BY service DESC, serial''').fetchall()


def group_select(names):
    """Filter by customer group for a table toolbar; '' when no row has a group."""
    names = [n for n in names if n]
    if not names:
        return ''
    options = ''.join(f'<option value="{h(n)}">{h(n)} ({names.count(n)})</option>' for n in sorted(set(names)))
    return (f'<select class="group-filter" data-group-filter aria-label="กรองกลุ่ม"><option value="">ทุกกลุ่ม</option>'
            f'{options}</select>')


def storage_select(names):
    """Filter by chosen storage; '' until some customer has one. '-' stands for "none chosen"."""
    chosen = [n for n in names if n != '-']
    if not chosen:
        return ''
    options = ''.join(f'<option value="{h(n)}">{h(n)} ({chosen.count(n)})</option>' for n in sorted(set(chosen)))
    return (f'<select class="group-filter" data-storage-filter aria-label="กรองที่เก็บ"><option value="">ทุกที่เก็บ</option>'
            f'{options}<option value="-">ยังไม่กำหนด ({len(names) - len(chosen)})</option></select>')


def customers_section(day, statuses, master, actions=None, toolbar='', link=None, groups=None, paused=None,
                      bulk='', storage=None, buckets=None):
    """Master-list table with each customer's status for `day`.

    `actions(row)` returns the HTML of the edit cell for one master row; `toolbar` goes above the tables.
    """
    if not master:
        return (f'<section id="customers" class="panel">{toolbar}<h3>แฟ้มหลักลูกค้า</h3>'
                '<p class="lead">ยังไม่มีลูกค้าในแฟ้มหลัก — กด “เพิ่มลูกค้า” หรือนำเข้าด้วย <code>cloud_customer_import.py</code> '
                'กับไฟล์ CLOUD-SERVER.sql และ CLOUD-BACKUP.sql ตามขั้นตอนใน README</p></section>')
    groups, paused, storage, buckets = groups or {}, paused or {}, storage or {}, buckets or {}
    tables = []
    for service, label in SERVICES.items():
        rows = []
        for svc, serial, accid, company, add1, add2, size in master:
            if svc != service:
                continue
            stop = paused.get((service, serial))
            state = 'paused' if stop else statuses.get((service, serial), 'none')
            chosen = storage.get((service, serial), '')
            where = f'<br><small class="count">ที่เก็บ: {h(chosen)}</small>' if chosen else ''
            where += ''.join(f'<br><small class="count">{"Bucket" if chosen else "Bucket ที่ " + h(name)}: {h(value)}</small>'
                             for name, value in buckets.get((service, serial), []) if not chosen or name == chosen)
            why = f'<br><small class="count">{h(stop[0])}</small>' if stop and stop[0] else ''
            tick = (f'<td class="pick no-print"><input type="checkbox" name="pick" form="cust-bulk" '
                    f'value="{h(service)}|{h(serial)}" aria-label="เลือก {h(serial)}"></td>') if bulk else ''
            cls, text = STATUS_LABEL[state]
            serial_cell = f'<a href="{h(link(service, serial))}">{h(serial)}</a>' if link else h(serial)
            group = groups.get((service, serial), '')
            rows.append(f'<tr data-status="{state}" data-group="{h(group)}" data-storage="{h(chosen or "-")}">{tick}<td>{serial_cell}</td><td>{h(accid)}</td>'
                        f'<td class="wrap-any">{h(company)}{where}</td><td>{h(group) or "-"}</td><td>{h(size) or "-"}</td>'
                        f'<td><span class="badge {cls}">{text}</span>{why}</td>'
                        f'<td class="wrap-any">{h(" ".join(x for x in (add1, add2) if x))}</td>'
                        + (f'<td class="no-print">{actions((svc, serial, accid, company, add1, add2, size))}</td>'
                           if actions else '') + '</tr>')
        if rows:
            tables.append(f'''<div class="service-table"><h3>{label} <span class="count">({len(rows)} ราย)</span></h3>
<div class="tablewrap"><table><thead><tr>{'<th class="pick no-print"><span class="sr-only">เลือก</span></th>' if bulk else ''}<th>Serial</th><th>รหัสบัญชี</th><th>ลูกค้า</th><th>กลุ่ม</th><th>ขนาด</th><th>สถานะวันนี้</th><th>ที่อยู่</th>{'<th class="no-print"><span class="sr-only">จัดการ</span></th>' if actions else ''}</tr></thead>
<tbody>{"".join(rows)}</tbody></table><p class="noresult" hidden>ไม่มีลูกค้าที่ตรงกับตัวกรอง</p></div></div>''')
    return f'''<section id="customers" class="panel">{toolbar}
<div class="toolbar" data-filter-for="customer-tables"><label class="sr-only" for="cust-q">ค้นหาลูกค้า</label>
<input type="search" id="cust-q" placeholder="ค้นหา Serial รหัสบัญชี หรือชื่อลูกค้า">
<div class="pills" role="group" aria-label="กรองสถานะ"><button type="button" data-mode="all" aria-pressed="true">ทั้งหมด</button>
<button type="button" data-mode="fail" aria-pressed="false">ไม่ผ่าน</button><button type="button" data-mode="none" aria-pressed="false">ยังไม่ตรวจ</button>
<button type="button" data-mode="pass" aria-pressed="false">ผ่าน</button><button type="button" data-mode="paused" aria-pressed="false">หยุดตรวจ</button></div>
{group_select([groups.get((s, n), '') for s, n, *_ in master])}{storage_select([storage.get((s, n), '-') for s, n, *_ in master])}<span data-count class="count"></span></div>
<p class="find-hint no-print" data-find-hint hidden><span></span>
<button type="button" class="btn btn-quiet btn-xs" data-find-clear>ล้างตัวกรอง</button></p>
{bulk}<div id="customer-tables">{"".join(tables)}</div></section>'''


def _summary_panel(key, rows, first):
    if not rows:
        body = '<p class="count">ไม่มีรายการในช่วงนี้</p>'
    else:
        parts = []
        for service, total, passed in rows:
            pct = round(passed * 100 / total) if total else 0
            parts.append(
                f'<article><h4>{SERVICES.get(service, h(service))}</h4>'
                f'<div class="bar" role="img" aria-label="ผ่าน {pct}%"><i style="width:{pct}%"></i></div>'
                f'<p>ผ่าน {passed:,} · ไม่ผ่าน {total - passed:,} · รวม {total:,} ({pct}% ผ่าน)</p></article>')
        body = f'<div class="summary">{"".join(parts)}</div>'
    return (f'<div id="period-{key}" class="tabpanel" role="tabpanel" aria-labelledby="tab-{key}" tabindex="0"'
            f'{"" if first else " hidden"}>{body}</div>')


def _entry_form(day, master):
    options = ''.join(f'<option value="{k}">{v}</option>' for k, v in SERVICES.items())
    statuses = ''.join(f'<option>{s}</option>' for s in STATUSES)
    lists = ''.join(
        f'<datalist id="serials-{service}">' +
        ''.join(f'<option value="{h(serial, quote=True)}">{h(company)}</option>'
                for svc, serial, _a, company, *_ in master if svc == service) + '</datalist>'
        for service in SERVICES)
    names = {}
    for svc, serial, _a, company, *_ in master:
        names.setdefault(svc, {})[serial] = company
    # JSON data block (not executed, so it needs no CSP nonce); escape "<" so it cannot close the tag.
    data = json.dumps(names, ensure_ascii=False).replace('<', '\\u003c')
    hint = ('พิมพ์ Serial แล้วเลือกจากรายการ ระบบจะเติมชื่อลูกค้าจากแฟ้มหลักให้' if master
            else 'ยังไม่มีแฟ้มหลักลูกค้า ต้องพิมพ์ชื่อลูกค้าเอง')
    return f'''<section id="manual" class="panel entry">
<form method="post" action="/entry"><input type="hidden" name="token" value="{TOKEN}">
<label>บริการ<select name="service">{options}</select></label>
<label>วันที่บันทึก<input type="date" name="entry_date" value="{day}" required></label>
<label>สถานะ<select name="status">{statuses}</select></label>
<label>Serial<input name="serial" maxlength="100" required autocomplete="off" list="serials-cloud-server"></label>
<label class="wide">ลูกค้า<input name="customer" maxlength="250" required></label>
<label>ผู้ตรวจสอบ<input name="reviewer" maxlength="100" required autocomplete="name"></label>
<label>CloudStorage<input name="storage" maxlength="100" required></label>
<label>วันที่สำรอง<input type="date" name="backup_date" value="{day}" required></label>
<label>เวลาสำรอง<input type="time" name="backup_time" value="00:00" required></label>
<label>CS-Size / จำนวนฐาน<input name="size_or_count" maxlength="100"></label>
<div class="backup-only"><label class="wide">ชื่อฐาน <small>(Cloud-Backup)</small><input name="db_names" maxlength="500"></label>
<label>การเก็บข้อมูล <small>(Cloud-Backup)</small><input name="retention" maxlength="250"></label></div>
<p class="hint">{hint}</p>
<div class="actions"><button type="reset" class="btn btn-quiet">ล้างฟอร์ม</button><button class="btn btn-primary">ตรวจทานและบันทึก</button></div>
</form>{lists}<script type="application/json" id="customer-names">{data}</script></section>'''


def render(day, query='', master=()):
    """Ledger summaries + day's ledger entries + manual entry form."""
    if not DB.exists():
        return ('<section id="records" class="panel"><h3>รายการบันทึก</h3>'
                '<p class="lead">ยังไม่มีฐานข้อมูลรายการ (jobs.sqlite3) — นำเข้าด้วย '
                '<code>cloud_job_import.py</code> ตามขั้นตอนใน README แล้วโหลดหน้านี้ใหม่</p></section>'
                + _entry_form(day, master))
    with _ro() as db:
        if not _has_table(db, 'job_entries'):
            return ('<section id="records" class="panel"><h3>รายการบันทึก</h3><p class="lead">'
                    'ฐานข้อมูลยังไม่มีตารางรายการ — นำเข้าด้วย <code>cloud_job_import.py</code></p></section>'
                    + _entry_form(day, master))
        panels = []
        for i, ((key, _label), pattern) in enumerate(zip(PERIODS, (day, day[:7] + '%', day[:4] + '%'))):
            rows = db.execute('''SELECT service,count(*),sum(status='ผ่าน') FROM job_entries
                WHERE entry_date LIKE ? GROUP BY service ORDER BY service DESC''', (pattern,)).fetchall()
            panels.append(_summary_panel(key, rows, i == 0))
        monthly = db.execute('''SELECT entry_date,service,count(*),sum(status='ผ่าน') FROM job_entries
            WHERE entry_date LIKE ? GROUP BY entry_date,service ORDER BY entry_date DESC,service DESC''',
                             (day[:7] + '%',)).fetchall()
        like = _like(query)
        details = db.execute('''SELECT service,serial,customer,status,reviewer,storage,backup_date,backup_time,
            size,db_count,db_names,retention,source FROM job_entries WHERE entry_date=?
            AND (serial LIKE ? ESCAPE '\\' OR customer LIKE ? ESCAPE '\\')
            ORDER BY service DESC,(status='ผ่าน'),serial LIMIT 500''', (day, like, like)).fetchall()

    tabs = ''.join(f'<button type="button" id="tab-{k}" role="tab" aria-controls="period-{k}" '
                   f'aria-selected="{"true" if i == 0 else "false"}">{lbl}</button>'
                   for i, (k, lbl) in enumerate(PERIODS))
    daily = ''.join(
        f'<tr><td><a href="/?date={h(d)}#records">{h(d)}</a></td><td>{SERVICES.get(s, h(s))}</td>'
        f'<td class="num">{p:,}</td><td class="num">{n - p:,}</td><td class="num">{n:,}</td></tr>'
        for d, s, n, p in monthly)
    entries = []
    for r in details:
        service, serial, customer, status, reviewer, storage, bdate, btime, size, dbc, dbn, ret, src = r
        ok = status == 'ผ่าน'
        entries.append(
            f'<tr data-status="{"pass" if ok else "fail"}"><td>{SERVICES.get(service, h(service))}</td>'
            f'<td>{h(serial)}</td><td class="wrap-any">{h(customer)}</td>'
            f'<td><span class="badge {"pass" if ok else "fail"}">{h(status)}</span></td><td>{h(reviewer)}</td>'
            f'<td>{h(storage)}</td><td>{h(bdate)} {h(btime[:5])}</td><td>{h(size or dbc)}</td>'
            f'<td class="wrap-any">{h(dbn)}</td><td>{h(ret)}</td>'
            f'<td>{SOURCES.get(src, "นำเข้า")}</td></tr>')
    entry_rows = ''.join(entries)
    return f'''<section id="records" class="panel">
<p class="note">นับตามวันที่บันทึก ไม่ใช่วันที่สำรองหรือวันที่ Cron รัน
<span class="help"><button type="button" aria-describedby="date-tip" aria-label="คำอธิบายวันที่">?</button><span id="date-tip" role="tooltip">วันที่บันทึกใช้จัดกลุ่มรายวัน เดือน ปี ส่วนวันที่สำรองแสดงในรายละเอียดแต่ไม่ใช้จัดกลุ่ม ข้อมูลมาจากเอกสาร SQL เดิม รายการที่กรอกเอง และผลตรวจอัตโนมัติ</span></span></p>
<div class="pills" role="tablist" aria-label="ช่วงเวลาสรุป">{tabs}</div>{"".join(panels)}
<h3>แยกตามวันในเดือน {day[:7]}</h3>
<div class="tablewrap"><table><thead><tr><th>วันที่</th><th>บริการ</th><th>ผ่าน</th><th>ไม่ผ่าน</th><th>รวม</th></tr></thead>
<tbody>{daily or '<tr><td colspan="5" class="noresult">ไม่มีรายการในเดือนนี้</td></tr>'}</tbody></table></div>
<h3>รายการของวันที่ {day}</h3>
<div class="toolbar" data-filter-for="ledger-table"><div class="pills" role="group" aria-label="กรองสถานะ">
<button type="button" data-mode="all" aria-pressed="true">ทั้งหมด</button><button type="button" data-mode="fail" aria-pressed="false">ไม่ผ่าน</button><button type="button" data-mode="pass" aria-pressed="false">ผ่าน</button></div>
<span data-count class="count"></span></div>
<div id="ledger-table"><div class="service-table"><div class="tablewrap"><table class="ledger"><thead><tr><th>บริการ</th><th>Serial</th><th>ลูกค้า</th><th>สถานะ</th><th>ผู้ตรวจ</th><th>Storage</th><th>สำรองเมื่อ</th><th>Size / ฐาน</th><th>ชื่อฐาน</th><th>การเก็บข้อมูล</th><th>ที่มา</th></tr></thead>
<tbody>{entry_rows}</tbody></table>
<p class="noresult" {"hidden" if entry_rows else ""}>ไม่มีรายการ{"ที่ตรงกับการค้นหา" if query else "ในวันนี้"}</p></div></div></div>
<p class="count" style="margin-top:10px">แสดงสูงสุด 500 รายการ เรียงรายการที่ไม่ผ่านขึ้นก่อน</p></section>
{_entry_form(day, master)}'''


class EntryError(ValueError):
    pass


def _validate(handler):
    host = handler.headers.get('Host', '')
    origin = handler.headers.get('Origin', '')
    if origin and origin not in ('http://' + host, 'https://' + host):
        raise EntryError('origin')
    try:
        length = int(handler.headers.get('Content-Length', '0'))
    except ValueError:
        raise EntryError('size')
    if not 0 < length < 10000:
        raise EntryError('size')
    try:
        data = parse_qs(handler.rfile.read(length).decode('utf-8'), keep_blank_values=True)
    except UnicodeError:
        raise EntryError('size')

    def val(k):
        return data.get(k, [''])[0].strip()

    if not secrets.compare_digest(val('token').encode(), TOKEN.encode()):
        raise EntryError('token')
    service, day, backup_date, status = map(val, ('service', 'entry_date', 'backup_date', 'status'))
    if service not in SERVICES or status not in STATUSES:
        raise EntryError('service/status')
    for d in (day, backup_date):
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', d):
            raise EntryError('date')
        try:
            datetime.strptime(d, '%Y-%m-%d')
        except ValueError:
            raise EntryError('date')
    tm = val('backup_time')
    try:
        if not re.fullmatch(r'\d{2}:\d{2}', tm):
            raise ValueError
        datetime.strptime(tm, '%H:%M')
    except ValueError:
        raise EntryError('time')
    for key, limit in [('serial', 100), ('customer', 250), ('reviewer', 100), ('storage', 100)]:
        if not 0 < len(val(key)) <= limit:
            raise EntryError(key)
    for key, limit in [('size_or_count', 100), ('db_names', 500), ('retention', 250)]:
        if len(val(key)) > limit:
            raise EntryError(key)
    size = val('size_or_count')
    backup = service == 'cloud-backup'
    return (service, uuid.uuid4().hex, day, val('serial'), val('customer'), status, val('reviewer'),
            val('reviewer'), val('storage'), backup_date, tm + ':00', '' if backup else size,
            size if backup else '', val('db_names') if backup else '', val('retention') if backup else '',
            'manual')


def error_message(code):
    if code in FIELD_NAMES:
        return f'ช่อง “{FIELD_NAMES[code]}” ว่างหรือยาวเกินกำหนด'
    return ERRORS.get(code, 'ข้อมูลไม่ถูกต้อง')


def handle_post(handler, send_error_page):
    """Validate and store one manual entry; redirect back with ?saved=1."""
    try:
        record = _validate(handler)
    except EntryError as exc:
        code = str(exc)
        send_error_page(handler, 403 if code == 'origin' else 400, 'บันทึกไม่สำเร็จ', error_message(code))
        return
    try:
        if not DB.exists():
            raise sqlite3.OperationalError('missing database')
        with closing(sqlite3.connect(DB)) as db, db:
            db.execute('INSERT INTO job_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', record)
    except sqlite3.Error:
        send_error_page(handler, 500, 'บันทึกไม่สำเร็จ', ERRORS['db'])
        return
    handler.send_response(303)
    handler.send_header('Location', '/?' + urlencode({'date': record[2], 'saved': '1'}) + '#records')
    handler.send_header('Content-Length', '0')
    handler.end_headers()
