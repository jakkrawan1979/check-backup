"""Legacy job ledger, manual daily entries, and period summaries."""
import html
import re
import secrets
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode

DB = Path(__file__).resolve().parent / 'jobs.sqlite3'
TOKEN = secrets.token_urlsafe(32)
SERVICES = {'cloud-server': 'Cloud-Server', 'cloud-backup': 'Cloud-Backup'}


def render(day, query=''):
    if not DB.exists():
        return '<section><h2>รายการบันทึก</h2>ยังไม่มีข้อมูลนำเข้า</section>'
    h = html.escape
    with sqlite3.connect(f'file:{DB}?mode=ro', uri=True) as db:
        summaries = []
        for label, pattern in [('วัน',day),('เดือน',day[:7]+'%'),('ปี',day[:4]+'%')]:
            rows = db.execute('''SELECT service,count(*),sum(CASE WHEN status='ผ่าน' THEN 1 ELSE 0 END)
                FROM job_entries WHERE entry_date LIKE ? GROUP BY service''',(pattern,)).fetchall()
            summaries.append(f'<div id="period-{label}" class="period-panel" role="tabpanel" aria-labelledby="tab-{label}"><b>สรุปราย{label}</b><p>' + ('<br>'.join(f'{SERVICES[s]}: ผ่าน {passed} / ไม่ผ่าน {n-passed} / รวม {n}' for s,n,passed in rows) or 'ไม่มีข้อมูล') + '</p></div>')
        monthly = db.execute('''SELECT entry_date,service,count(*),sum(CASE WHEN status='ผ่าน' THEN 1 ELSE 0 END)
            FROM job_entries WHERE entry_date LIKE ? GROUP BY entry_date,service ORDER BY entry_date DESC,service''',(day[:7]+'%',)).fetchall()
        details = db.execute('''SELECT service,serial,customer,status,reviewer,storage,backup_date,backup_time,
            size,db_count,db_names,retention,source FROM job_entries WHERE entry_date=?
            AND (serial LIKE ? OR customer LIKE ?) ORDER BY service,serial LIMIT 500''',(day,'%'+query+'%','%'+query+'%')).fetchall()
    daily = ''.join(f'<tr><td>{h(d)}</td><td>{SERVICES[s]}</td><td>{p}</td><td>{n-p}</td></tr>' for d,s,n,p in monthly)
    entries = ''.join('<tr>'+''.join(f'<td>{h(str(v))}</td>' for v in (SERVICES[r[0]],*r[1:]))+'</tr>' for r in details)
    options = ''.join(f'<option value="{key}">{value}</option>' for key,value in SERVICES.items())
    return f'''<section id="records"><h2>สรุปรายการบันทึก</h2><p class="source-note">แหล่งข้อมูล: เอกสาร SQL/รายการที่กรอกเอง · วันที่นับจากวันที่บันทึก ไม่ใช่วันที่สำรองหรือผล Cron <span class="help-tip"><button type="button" aria-describedby="date-tip" aria-label="คำอธิบายวันที่">?</button><span id="date-tip" role="tooltip">วันที่บันทึกข้อมูลใช้จัดกลุ่มรายวัน เดือน ปี ส่วนวันที่สำรองแสดงในรายละเอียดแต่ไม่ใช้จัดกลุ่ม</span></span></p>
    <div class="period-tabs" role="tablist" aria-label="ช่วงเวลาสรุป"><button type="button" id="tab-วัน" role="tab" aria-controls="period-วัน" aria-selected="true">รายวัน</button><button type="button" id="tab-เดือน" role="tab" aria-controls="period-เดือน" aria-selected="false">รายเดือน</button><button type="button" id="tab-ปี" role="tab" aria-controls="period-ปี" aria-selected="false">รายปี</button></div><div class="report-summary">{''.join(summaries)}</div>
    <h3>รายวันในเดือน {day[:7]}</h3><div class="tablewrap"><table><tr><th>วัน</th><th>บริการ</th><th>ผ่าน</th><th>ไม่ผ่าน</th></tr>{daily}</table></div>
    <h3>รายการวันที่ {day} (สูงสุด 500 รายการ)</h3><div class="tablewrap"><table><tr><th>บริการ</th><th>Serial</th><th>ลูกค้า</th><th>สถานะ</th><th>ผู้ตรวจ</th><th>Storage</th><th>วันที่สำรอง</th><th>เวลาสำรอง</th><th>Size</th><th>จำนวนฐาน</th><th>ชื่อฐาน</th><th>การเก็บข้อมูล</th><th>ที่มา</th></tr>{entries or '<tr><td colspan="13">ไม่มีรายการ</td></tr>'}</table></div></section>
    <section id="manual"><details class="entry-disclosure"><summary>ลงรายการประจำวัน</summary><p>บันทึกผลการตรวจโดยผู้ตรวจสอบ ข้อมูลนี้แยกจากผลอัตโนมัติ</p><form method="post" action="/entry" class="filters"><input type="hidden" name="token" value="{TOKEN}">
    <label>บริการ<select name="service">{options}</select></label>
    <label>วันที่บันทึก<input type="date" name="entry_date" value="{day}" required></label>
    <label>Serial<input name="serial" maxlength="100" required></label><label>ลูกค้า<input name="customer" maxlength="250" required></label>
    <label>สถานะ<select name="status"><option>ผ่าน</option><option>ไม่ผ่าน</option><option>ไม่ผ่าน (ข้อมูลไม่มีการอับเดท)</option></select></label>
    <label>ผู้ตรวจสอบ<input name="reviewer" maxlength="100" required></label><label>CloudStorage<input name="storage" maxlength="100" required></label>
    <label>วันที่สำรอง<input type="date" name="backup_date" value="{day}" required></label><label>เวลาสำรอง<input type="time" name="backup_time" value="00:00" required></label>
    <label>CS-Size / จำนวนฐาน<input name="size_or_count" maxlength="100"></label>
    <label>ชื่อฐาน (Cloud-Backup)<input name="db_names" maxlength="500"></label><label>การเก็บข้อมูล (Cloud-Backup)<input name="retention" maxlength="250"></label>
    <button>บันทึกรายการ</button></form></details></section>'''


def handle_post(handler):
    host = handler.headers.get('Host','')
    origin = handler.headers.get('Origin','')
    if origin and origin not in ('http://'+host,'https://'+host):
        handler.send_error(403)
        return
    try:
        length = int(handler.headers.get('Content-Length','0'))
        if not 0 < length < 10000:
            raise ValueError('size')
        data = parse_qs(handler.rfile.read(length).decode('utf-8'),keep_blank_values=True)
        val = lambda k: data.get(k,[''])[0].strip()
        if not secrets.compare_digest(val('token'),TOKEN):
            raise ValueError('token')
        service,day,backup_date,status=map(val,('service','entry_date','backup_date','status'))
        if service not in SERVICES or status not in ('ผ่าน','ไม่ผ่าน','ไม่ผ่าน (ข้อมูลไม่มีการอับเดท)'):
            raise ValueError('service/status')
        for d in (day,backup_date):
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',d):
                raise ValueError('date')
            datetime.strptime(d,'%Y-%m-%d')
        tm=val('backup_time')
        if not re.fullmatch(r'\d{2}:\d{2}',tm):
            raise ValueError('time')
        datetime.strptime(tm,'%H:%M')
        for key,limit in [('serial',100),('customer',250),('reviewer',100),('storage',100)]:
            if not 0 < len(val(key)) <= limit:
                raise ValueError(key)
        for key,limit in [('size_or_count',100),('db_names',500),('retention',250)]:
            if len(val(key)) > limit:
                raise ValueError(key)
        size=val('size_or_count')
        record=(service,uuid.uuid4().hex,day,val('serial'),val('customer'),status,val('reviewer'),
                val('reviewer'),val('storage'),backup_date,tm+':00',size if service=='cloud-server' else '',
                size if service=='cloud-backup' else '',val('db_names') if service=='cloud-backup' else '',
                val('retention') if service=='cloud-backup' else '','manual')
        with sqlite3.connect(DB) as db:
            db.execute('INSERT INTO job_entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',record)
        handler.send_response(303)
        handler.send_header('Location','/?'+urlencode({'date':day,'saved':'1'}))
        handler.send_header('Content-Length','0')
        handler.end_headers()
    except (ValueError,UnicodeError,sqlite3.Error):
        handler.send_error(400,'invalid entry')
