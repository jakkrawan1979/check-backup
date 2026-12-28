"""One customer's page: what is backed up, the newest backup found, 30-day history and ledger entries.

GET /customer?service=cloud-server&serial=XXXX[&date=YYYY-MM-DD]. Read-only; editing uses the same dialog
as the customer list (cloud_customer_web).
"""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from html import escape
from urllib.parse import urlencode

import cloud_check_history
import cloud_customer_web
import cloud_followup
import cloud_job_web

DAYS = 30


def _h(value):
    return escape(str(value if value is not None else ''), quote=True)


def human_size(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return '-'
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024


def link(service, serial, day=None):
    query = {'service': service, 'serial': serial}
    if day:
        query['date'] = str(day)
    return '/customer?' + urlencode(query)


def master_row(service, serial):
    """(service, serial, accid, company, add_1, add_2, size, active) or None."""
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return None
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customers'").fetchone():
            return None
        return db.execute('SELECT service,serial,accid,company,add_1,add_2,size,active FROM customers '
                          'WHERE service=? AND serial=?', (service, serial)).fetchone()


def history(service, serial, end, days=DAYS, read=None):
    """[(date, record or None, day document)] newest first, for data days end … end-days+1."""
    read = read or cloud_check_history.read
    out = []
    for i in range(days):
        day = end - timedelta(days=i)
        doc = read(service, day.isoformat())
        record = None
        for r in (doc or {}).get('rows', []):
            if str(r.get('serial')) == serial:
                record = r
                break
        out.append((day, record, doc))
    return out


def ledger(service, serial, limit=30):
    db_path = cloud_job_web.DB
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_entries'").fetchone():
            return []
        return db.execute('''SELECT entry_date,status,reviewer,storage,backup_date,backup_time,size,db_count,
            db_names,retention,source FROM job_entries WHERE service=? AND serial=?
            ORDER BY entry_date DESC, backup_date DESC, backup_time DESC LIMIT ?''', (service, serial, limit)).fetchall()


def _when(iso, thai_date):
    try:
        moment = datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return _h(iso or '-')
    return f'{_h(thai_date(moment.date()))} {moment:%H:%M} น.'


def files_table(new, thai_date, brief=False):
    """The files that came in on one day: name, bucket, size (0 B in red), time."""
    rows = []
    for i, f in enumerate(new.get('list') or [], 1):
        empty = int(f.get('size') or 0) <= 0
        rows.append(f'<tr{" class=empty-file" if empty else ""}><td class="num">{i}.</td>'
                    f'<td class="wrap-any"><code>{_h(f.get("key"))}</code></td>'
                    + ('' if brief else f'<td><code>{_h(f.get("bucket"))}</code></td>')
                    + f'<td class="num">{human_size(f.get("size"))}</td><td>{_when(f.get("modified"), thai_date)}</td></tr>')
    more = int(new.get('files') or 0) - len(new.get('list') or [])
    extra = f'<p class="count">แสดง {len(rows)} ไฟล์ล่าสุด จากทั้งหมด {int(new.get("files") or 0):,} ไฟล์</p>' if more > 0 else ''
    head = '<th class="num">#</th><th>ชื่อไฟล์</th>' + ('' if brief else '<th>Bucket</th>') + '<th class="num">ขนาด</th><th>เวลา</th>'
    return (f'<div class="tablewrap files-list"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>{extra}')


def body(service, serial, day, thai_date, icon_back='', notice=None):
    """Page body HTML, or None when the customer is not in the master list nor in any history."""
    label = cloud_job_web.SERVICES[service]
    row = master_row(service, serial)
    hist = history(service, serial, day)
    if row is None and not any(r for _, r, _ in hist):
        return None
    _s, _n, accid, company, add1, add2, size, active = row or (service, serial, '', '', '', '', '', 1)
    if not company:
        company = next((r.get('name', '') for _, r, _ in hist if r), '')
    extra = cloud_customer_web.extra_info(service, serial).get((service, serial), {})
    bucket = cloud_customer_web.mappings().get(service, {}).get(serial, '')
    message = cloud_customer_web.cloud_settings_web.notice_html(
        cloud_customer_web.cloud_settings_web.take_notice(notice, 'customers'))
    edit = (cloud_customer_web.edit_button(service, serial, accid, company, add1, add2, size, bucket, extra)
            .replace('btn-xs', 'btn-sm').replace('>แก้ไข<', '>แก้ไขข้อมูล<') if row and active else '')
    gone = '' if active else '<span class="badge none">ลบออกจากแฟ้มหลักแล้ว</span>'
    stop = cloud_customer_web.paused().get((service, serial))
    if active and stop:
        gone = f'<span class="badge none">หยุดตรวจ{_h(" — " + stop[0]) if stop[0] else ""}</span>'
    address = ' '.join(x for x in (add1, add2) if x)
    group = cloud_customer_web.groups().get((service, serial), '')

    # what is backed up (typed in)
    if any(extra.get(k) for k in ('items', 'retention', 'note')):
        items = ''.join(f'<li>{_h(line)}</li>' for line in (extra.get('items') or '').split('\n') if line.strip())
        what = (f'<dl class="facts"><dt>ข้อมูลที่สำรอง</dt><dd>{f"<ul>{items}</ul>" if items else "-"}</dd>'
                f'<dt>ระยะเวลาเก็บ</dt><dd>{_h(extra.get("retention")) or "-"}</dd>'
                f'<dt>หมายเหตุ</dt><dd>{_h(extra.get("note")) or "-"}</dd>'
                f'<dt>แก้ไขล่าสุด</dt><dd>{_when(extra.get("updated_at"), thai_date)}</dd></dl>')
    else:
        what = ('<p class="count">ยังไม่ได้ระบุว่าสำรองข้อมูลอะไรบ้าง — กด “แก้ไขข้อมูล” แล้วใส่ช่อง '
                '“ข้อมูลที่สำรอง” “ระยะเวลาเก็บ” และ “หมายเหตุ”</p>')

    # newest automatic result
    latest = next(((d, r, doc) for d, r, doc in hist if r), None)
    if latest:
        d, r, doc = latest
        b = r.get('backup') or {}
        ok = r.get('status') == 'pass'
        rows = [('ผลตรวจ', f'<span class="badge {"pass" if ok else "fail"}">{"ผ่าน" if ok else "ไม่ผ่าน"}</span>'
                 + ('' if ok else f' <span class="reason">{_h(r.get("reason"))}</span>')),
                ('ข้อมูลวันที่', _h(thai_date(d)) + f' <small>(ตรวจเมื่อ {_when(doc.get("checked_at"), thai_date)})</small>')]
        if b:
            rows += [('Bucket', f'<code>{_h(b.get("bucket"))}</code>'),
                     ('ไฟล์ล่าสุด', f'<code class="wrap-any">{_h(b.get("key"))}</code>'),
                     ('ขนาดไฟล์ล่าสุด', human_size(b.get('size'))),
                     ('เวลาไฟล์ล่าสุด', _when(b.get('modified'), thai_date)),
                     ('จำนวนไฟล์ทั้งหมด', f'{int(b.get("files") or 0):,} ไฟล์')]
            if 'total' in b:
                rows.append(('ขนาดรวมทั้งหมด', human_size(b.get('total'))))
            if 'new' in b:
                n = b['new']
                buckets = ', '.join(f'{_h(k)}: {v.get("files", 0):,}' for k, v in (n.get('by_bucket') or {}).items())
                empty = f' <span class="badge fail">{n["empty"]} ไฟล์ 0 ไบต์</span>' if n.get('empty') else ''
                rows.append(('ไฟล์เข้าวันนั้น', f'<b>{int(n.get("files") or 0):,} ไฟล์</b> · {human_size(n.get("bytes"))}{empty}'
                             + (f'<br><small>{buckets}</small>' if buckets else '')))
        elif r.get('detail'):
            rows.append(('รายละเอียด', _h(r.get('detail'))))
            rows.append(('', '<small class="count">ไฟล์ล่าสุด จำนวนไฟล์ และขนาดรวม จะแสดงหลังการตรวจอัตโนมัติรอบถัดไป</small>'))
        newest = '<dl class="facts">' + ''.join(f'<dt>{k}</dt><dd>{v}</dd>' for k, v in rows) + '</dl>'
        if b.get('new', {}).get('list'):
            newest += files_table(b['new'], thai_date)
    else:
        newest = f'<p class="count">ไม่มีผลตรวจอัตโนมัติของลูกค้านี้ใน {DAYS} วันล่าสุด</p>'
    if bucket:
        newest += f'<p class="count">กำหนด bucket ไว้: <code>{_h(bucket)}</code></p>'

    # 30-day history
    trs = []
    fnotes = cloud_followup.notes(service=service, serial=serial)
    peak = max([int((r or {}).get('backup', {}).get('total') or (r or {}).get('backup', {}).get('size') or 0)
                for _, r, _ in hist] + [1])
    last = max((i for i, (_, r, _) in enumerate(hist) if r), default=-1)
    for d, r, _doc in hist[:last + 1]:
        if not r:
            trs.append(f'<tr data-status="none"><td>{_h(thai_date(d))}</td><td><span class="badge none">ไม่มีผล</span></td>'
                       '<td>-</td><td>-</td><td>-</td><td>-</td><td>-</td><td></td></tr>')
            continue
        b = r.get('backup') or {}
        ok = r.get('status') == 'pass'
        total = int(b.get('total') or b.get('size') or 0)
        bar = (f'<span class="sizebar" aria-hidden="true"><i style="width:{max(2, round(total * 100 / peak))}%"></i></span>'
               if total else '')
        files = f'{int(b.get("files") or 0):,}' if b else '-'
        n = b.get('new')
        if n is None:
            arrived = '-'
        else:
            arrived = f'{int(n.get("files") or 0):,} · {human_size(n.get("bytes"))}'
            if n.get('empty'):
                arrived += f' <span class="badge fail">0 B ×{n["empty"]}</span>'
            if n.get('list'):
                arrived = f'<details class="day-files"><summary>{arrived}</summary>{files_table(n, thai_date, brief=True)}</details>'
        trs.append(f'<tr data-status="{"pass" if ok else "fail"}"><td>{_h(thai_date(d))}</td>'
                   f'<td><span class="badge {"pass" if ok else "fail"}">{"ผ่าน" if ok else "ไม่ผ่าน"}</span></td>'
                   f'<td>{_when(b.get("modified"), thai_date) if b else "-"}</td>'
                   f'<td>{human_size(b.get("size")) if b else "-"}</td>'
                   f'<td>{files}</td><td>{arrived}</td>'
                   f'<td>{(human_size(b.get("total")) + bar) if b.get("total") is not None else "-"}</td>'
                   f'<td class="wrap-any">{_h(r.get("reason") or r.get("detail") or "")}'
                   f'{cloud_followup.badge(fnotes.get((service, serial, d.isoformat())), service, serial, d)}</td></tr>')
    hist_html = (f'<p class="count">ไม่มีผลตรวจอัตโนมัติใน {DAYS} วันล่าสุด</p>' if last < 0 else
                 '<div class="tablewrap"><table><thead><tr><th>ข้อมูลวันที่</th><th>ผล</th><th>ไฟล์ล่าสุดเมื่อ</th>'
                 '<th>ขนาดไฟล์ล่าสุด</th><th>จำนวนไฟล์</th><th>ไฟล์เข้า (กดดูชื่อ)</th><th>ขนาดรวม</th><th>รายละเอียด</th></tr></thead>'
                 f'<tbody>{"".join(trs)}</tbody></table></div>')

    # ledger entries
    entries = ledger(service, serial)
    if entries:
        rows = ''.join(
            f'<tr><td>{_h(e[0])}</td><td><span class="badge {"pass" if e[1] == "ผ่าน" else "fail"}">{_h(e[1])}</span></td>'
            f'<td>{_h(e[2])}</td><td class="wrap-any">{_h(e[3])}</td><td>{_h(e[4])} {_h(e[5][:5])}</td>'
            f'<td>{_h(e[6] or e[7]) or "-"}</td><td class="wrap-any">{_h(e[8]) or "-"}</td><td>{_h(e[9]) or "-"}</td>'
            f'<td>{cloud_job_web.SOURCES.get(e[10], _h(e[10]))}</td></tr>' for e in entries)
        ledger_html = ('<div class="tablewrap"><table class="ledger"><thead><tr><th>วันที่</th><th>สถานะ</th><th>ผู้ตรวจ</th>'
                       '<th>Storage</th><th>สำรองเมื่อ</th><th>Size / ฐาน</th><th>ชื่อฐาน</th><th>การเก็บข้อมูล</th>'
                       f'<th>ที่มา</th></tr></thead><tbody>{rows}</tbody></table></div>')
    else:
        ledger_html = '<p class="count">ยังไม่มีรายการที่บันทึกของลูกค้านี้</p>'

    back = f'/?{urlencode({"date": day.isoformat()})}#customers'
    return f'''<main id="content" class="customer-page"><div class="wrap">
<p class="crumb no-print"><a href="{back}">{icon_back} กลับไปแฟ้มหลักลูกค้า</a></p>
<section class="panel customer-head">{message}
<div class="customer-title"><div><p class="eyebrow">{label} · Serial {_h(serial)}</p><h1>{_h(company) or _h(serial)}</h1>
<p class="count">{" · ".join(_h(x) for x in (f"รหัสบัญชี {accid}" if accid else "", f"กลุ่ม {group}" if group else "", f"ขนาด {size}" if size else "", address) if x)}</p></div>
<div class="customer-actions no-print">{gone}{edit}<a class="btn btn-quiet btn-sm" download href="/export.csv?{_h(urlencode({'report': 'customer', 'service': service, 'serial': serial, 'date': day.isoformat()}))}">CSV</a><button type="button" class="btn btn-quiet btn-sm" data-print-now>พิมพ์</button></div></div>
</section>
<div class="customer-grid">
<section class="panel"><h2>ข้อมูลที่สำรอง</h2>{what}</section>
<section class="panel"><h2>สำรองล่าสุด <small>(ตรวจอัตโนมัติ)</small></h2>{newest}</section>
</div>
<section class="panel"><h2>ประวัติ {DAYS} วัน <small>ถึง {_h(thai_date(day))}</small></h2>{hist_html}</section>
<section class="panel"><h2>รายการที่บันทึก <small>(ล่าสุด 30 รายการ)</small></h2>{ledger_html}</section>
</div></main>{cloud_customer_web.dialog(day.isoformat(), back='customer')}'''
