"""Local-only daily backup check dashboard (Python standard library only)."""
import html
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import json

import cloud_alerts
import cloud_auto_check
import cloud_customer_detail
import cloud_customer_web
import cloud_export
import cloud_file_report
import cloud_followup
import cloud_job_web
import cloud_providers_web
import cloud_settings_web
import cloud_stats
import cloud_version
from cloud_check_history import DATA_DIR, read
from cloud_check_style import STYLE
from cloud_check_ui import script

BKK = timezone(timedelta(hours=7))
SERVICES = [('cloud-server', 'Cloud-Server'), ('cloud-backup', 'Cloud-Backup')]
HISTORY_DAYS = 30
CURRENT = ' aria-current="date"'
THAI_MONTHS = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']
THAI_DAYS = ['จันทร์', 'อังคาร', 'พุธ', 'พฤหัสบดี', 'ศุกร์', 'เสาร์', 'อาทิตย์']


def _svg(path, extra=''):
    return (f'<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"{extra}>{path}</svg>')


ICON = {
    'download': _svg('<path d="M12 3v12M7 10l5 5 5-5"/><path d="M5 21h14"/>'),
    'bell': _svg('<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>'),
    'logo': _svg('<path d="M7 18a4.5 4.5 0 0 1-.6-8.96A6 6 0 0 1 18 10a4 4 0 0 1 0 8z"/><path d="m9.5 13.5 2 2 3.5-3.5"/>'),
    'server': _svg('<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/>'
                   '<path d="M7 7.5h.01M7 16.5h.01"/>'),
    'backup': _svg('<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.66 3.58 3 8 3s8-1.34 8-3V6"/>'
                   '<path d="M4 12v6c0 1.66 3.58 3 8 3s8-1.34 8-3v-6"/>'),
    'users': _svg('<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/>'
                  '<path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>'),
    'phone': _svg('<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 '
                  '2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 '
                  '2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z"/>'),
    'globe': _svg('<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20"/>'),
    'pin': _svg('<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0z"/><circle cx="12" cy="10" r="3"/>'),
    'plus': _svg('<path d="M12 5v14M5 12h14"/>'),
    'print': _svg('<path d="M6 9V3h12v6M6 18H4a1 1 0 0 1-1-1v-6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v6a1 1 0 0 1-1 1h-2"/><path d="M6 14h12v7H6z"/>'),
    'alert': _svg('<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>'),
}

esc = html.escape


def thai_date(d, weekday=False):
    text = f'{d.day} {THAI_MONTHS[d.month - 1]} {d.year + 543}'
    return f'วัน{THAI_DAYS[d.weekday()]}ที่ {text}' if weekday else text


def thai_time(value):
    """Format an ISO timestamp as Thai date + HH:MM; fall back to the raw text."""
    try:
        moment = datetime.fromisoformat(str(value)).astimezone(BKK)
    except (TypeError, ValueError):
        return esc(str(value or '-'))
    return f'{thai_date(moment.date())} {moment:%H:%M} น.'


def today_bkk():
    return datetime.now(BKK).date()


def _navbar(day=None):
    return f'''<header class="navbar"><div class="wrap">
<div class="brandbox"><a class="logo" href="/"><span class="logo-mark">{ICON['logo']}</span><span><b>Cloud Check</b><small>ผลตรวจสำรองข้อมูลรายวัน</small></span></a>{cloud_version.badge()}</div>
<nav class="navlinks" aria-label="Main menu / เมนูหลัก"><a href="#overview" class="bi">Overview<small>ภาพรวม</small></a>
<details class="dropdown"><summary><span class="bi">Reports<small>รายงาน</small></span></summary><div class="dropdown-menu">
<a href="#daily">Customer results<small>ผลตรวจรายลูกค้า · จาก Cron อัตโนมัติ</small></a>
<a href="#files">Files per bucket<small>ไฟล์เข้าต่อ bucket · จำนวนและขนาดรายวัน</small></a>
<a href="#customers">Customer master list<small>แฟ้มหลักลูกค้า · สถานะวันนี้ทุกราย</small></a>
<a href="#charts">Charts: day / month / year<small>กราฟ · แนวโน้มผ่าน/ไม่ผ่าน</small></a>
<a href="#records">Summary: day / month / year<small>สรุป · จากรายการที่บันทึก</small></a>
<a href="#history">Checked days<small>วันที่มีผลตรวจ · {HISTORY_DAYS} วันล่าสุด</small></a>
<a href="#settings">Schedule &amp; alerts<small>ตั้งค่าเวลาและแจ้งเตือน · Discord · อีเมล</small></a>
<a href="#providers">Other cloud providers<small>ผู้ให้บริการ cloud อื่น · S3-compatible</small></a></div></details>
<a href="#customers" class="bi">Customers<small>ลูกค้า</small></a></nav>
{cloud_alerts.bell(today_bkk(), thai_date, ICON['bell'])}
<details class="dropdown csv-menu"><summary class="btn btn-quiet btn-sm" aria-label="ดาวน์โหลด CSV">{ICON['download']}<span class="lbl"> CSV</span></summary>
<div class="dropdown-menu">{cloud_export.menu(day or (today_bkk() - timedelta(days=1)), esc)}</div></details>
<button type="button" class="btn btn-quiet btn-sm" data-print aria-label="พิมพ์รายงาน" aria-haspopup="dialog">{ICON['print']}<span class="lbl bi">Print<small>พิมพ์</small></span></button>
<a class="btn btn-outline btn-sm" href="#manual" aria-label="ลงรายการ">{ICON['plus']}<span class="lbl bi">Add entry<small>ลงรายการ</small></span></a>
</div></header>'''


def _hero(day, results, unchecked):
    failed = sum((item or {}).get('failed', 0) for _, item in results)
    have = [item for _, item in results if item]
    if not have:
        line2 = 'ยังไม่มีผลตรวจ'
    elif failed:
        line2 = f'ต้องตามต่อ {failed} ราย'
    elif len(have) < len(results) or any(i.get('state') != 'complete' for i in have):
        line2 = 'ผลตรวจยังไม่ครบ'
    else:
        line2 = 'ผ่านครบทุกราย'
    parts = []
    for (_s, label), item in results:
        parts.append(f'{label} {item.get("passed", 0)}/{item.get("total", 0)} ผ่าน' if item else f'{label} ยังไม่มีผล')
    if unchecked:
        parts.append(f'ยังไม่ตรวจตามแฟ้มหลัก {unchecked} ราย')
    prev_day, next_day = day - timedelta(days=1), day + timedelta(days=1)
    disabled = ' aria-disabled="true" tabindex="-1"' if next_day > today_bkk() else ''
    yesterday = today_bkk() - timedelta(days=1)
    return f'''<section class="hero" id="overview"><div class="wrap">
<div><h1>ผลสำรองข้อมูล {thai_date(day)}<span>{line2}</span></h1>
<p class="sub">{' · '.join(parts)}</p>
<div class="actions"><a class="btn btn-primary" href="#manual">ลงรายการประจำวัน</a>
<a class="btn btn-ghost" href="#attention">ดูรายการที่ต้องตาม</a>
<button type="button" class="btn btn-ghost" data-print aria-haspopup="dialog">{ICON['print']} พิมพ์รายงาน</button></div></div>
<div class="hero-card"><h2>เลือกวันที่ข้อมูล</h2><p>{thai_date(day, weekday=True)}</p>
<form method="get" action="/"><div class="daypicker">
<a class="step" href="/?{urlencode({'date': prev_day.isoformat()})}" aria-label="วันก่อนหน้า" data-tip="วันก่อนหน้า">‹</a>
<label class="sr-only" for="date">วันที่ข้อมูล</label><input type="date" id="date" name="date" value="{day.isoformat()}" max="{today_bkk().isoformat()}" required>
<a class="step" href="/?{urlencode({'date': next_day.isoformat()})}" aria-label="วันถัดไป" data-tip="วันถัดไป"{disabled}>›</a></div>
<button class="btn btn-teal">แสดงผล</button></form>
<div class="quick"><a href="/?date={yesterday.isoformat()}">เมื่อวาน</a><a href="/?date={(yesterday - timedelta(days=1)).isoformat()}">2 วันก่อน</a><a href="#history">ประวัติ</a></div>
</div></div></section>'''


NO_PLACE = 'ไม่พบที่เก็บ'


def _place(service, row):
    """The storage the check saw this customer on, or ''. Result files without "storage" are read as well."""
    if row.get('storage'):
        return str(row['storage'])
    bucket = str((row.get('backup') or {}).get('bucket') or '')
    if bucket:                                  # other storages' buckets are stored as "Name:bucket"
        return bucket.split(':', 1)[0] if ':' in bucket else cloud_auto_check.MAIN_NAMES.get(service, service)
    return ''


def _tapes(service, rows):
    """One strip of cells per storage, with its own count of passes.

    A customer who did not pass is listed under the storage chosen for them, also when the check ran before that
    choice and looked somewhere else; the group then says how many are waiting for the next check.
    """
    chosen = cloud_customer_web.storage_labels()
    groups, waiting = {}, {}
    for i, r in enumerate(rows):
        word = "pass" if r.get("status") == "pass" else "fail"
        said = "ผ่าน" if word == "pass" else "ไม่ผ่าน"
        serial = esc(str(r.get("serial", "")), quote=True)
        seen, want = _place(service, r), chosen.get((service, str(r.get('serial', ''))))
        name = want if want and (word == 'fail' or not seen) else seen or NO_PLACE
        if word == 'fail' and want and seen != want:
            waiting[name] = waiting.get(name, 0) + 1
        groups.setdefault(name, []).append(
            (word, f'<a href="#r-{service}-{i}" class="{word}" data-tip="{serial} · {said}" '
                   f'aria-label="{serial} {said}"></a>'))
    out = []
    for name, cells in sorted(groups.items(), key=lambda g: (g[0] == NO_PLACE, -len(g[1]), g[0])):
        passed = sum(word == 'pass' for word, _ in cells)
        later = f' · รอตรวจใหม่ {waiting[name]}' if name in waiting else ''
        out.append(f'<p class="place"><b>{esc(name)}</b> <span>ผ่าน {passed} / {len(cells)}{later}</span></p>'
                   f'<div class="tape">{"".join(cell for _, cell in cells)}</div>')
    return ''.join(out)


def _card(service, label, item):
    icon = f'<span class="card-icon{" violet" if service == "cloud-backup" else ""}">{ICON["server" if service == "cloud-server" else "backup"]}</span>'
    if item is None:
        return (f'<article class="card"><div class="card-top">{icon}<span class="badge none">ยังไม่มีผลตรวจ</span></div>'
                f'<h3>{label}</h3><p class="foot">ยังไม่มีไฟล์ผลตรวจของวันนี้ — Cron จะสร้างเมื่อรันรอบถัดไป '
                f'หรือเลือกวันอื่นจากประวัติ</p></article>')
    rows = item.get('rows', [])
    passed, failed, total = item.get('passed', 0), item.get('failed', 0), item.get('total', 0)
    if item.get('state') != 'complete':
        badge = '<span class="badge pending">ข้อมูลไม่ครบ</span>'
    elif failed:
        badge = f'<span class="badge fail">ไม่ผ่าน {failed} ราย</span>'
    else:
        badge = '<span class="badge pass">ผ่านทั้งหมด</span>'
    tape = _tapes(service, rows)
    error = f'<p class="error">สาเหตุ: {esc(str(item["error"]))}</p>' if item.get('error') else ''
    fail_n = f'<span class="fail-n">ไม่ผ่าน {failed}</span>' if failed else ''
    return f'''<article class="card"><div class="card-top">{icon}{badge}</div>
<h3>{label}</h3><p class="meta">{ICON['users']} {total:,} ลูกค้าในผลตรวจ</p>
<div class="figure"><b>{passed:,}</b><span class="of">/ {total:,} ผ่าน</span>
<span class="help"><button type="button" aria-describedby="tip-{service}" aria-label="วิธีอ่าน">?</button><span id="tip-{service}" role="tooltip">หนึ่งช่องคือลูกค้าหนึ่งราย สีเขียวคือผ่าน สีแดงคือไม่ผ่าน ชี้ที่ช่องเพื่อดู Serial แล้วคลิกเพื่อไปที่รายการ</span></span>{fail_n}</div>
{tape}{error}<p class="foot">ตรวจเมื่อ <time datetime="{esc(str(item.get("checked_at", "")), quote=True)}">{thai_time(item.get("checked_at"))}</time></p></article>'''


def _attention(results, unchecked, day=None, notice=None):
    failures = [(service, label, r) for (service, label), item in results for r in (item or {}).get('rows', [])
                if r.get('status') != 'pass']
    message = cloud_settings_web.notice_html(cloud_settings_web.take_notice(notice, 'attention'))
    notes = cloud_followup.notes(day) if day else {}
    missing = [label for (_s, label), item in results if item is None or item.get('state') != 'complete']
    extra = (f'<p class="lead">ลูกค้าในแฟ้มหลักที่ยังไม่มีผลตรวจหรือรายการบันทึกของวันนี้ {unchecked} ราย — '
             f'<a href="#customers">ดูในแฟ้มหลัก</a></p>') if unchecked else ''
    if not failures and not missing:
        return (f'<section id="attention" class="panel attention clear">{message}<h2>ไม่มีรายการที่ต้องตาม</h2>'
                f'<p class="lead">ลูกค้าทุกรายในผลตรวจอัตโนมัติของวันนี้ผ่าน</p>{extra}</section>')
    rows = []
    for service, label, r in failures:
        serial = str(r.get('serial', ''))
        entry = notes.get((service, serial, day.isoformat())) if day else None
        again = ''
        if day and not entry:
            before = cloud_followup.previous(service, serial, day)
            if before:
                again = (f'<span class="followup"><span class="badge fail">เมื่อวานลงไว้ว่า “{esc(before["label"])}”'
                         f' แต่วันนี้ยังไม่ผ่าน</span></span>')
        rows.append(f'<li><b>{esc(serial)}</b><span class="svc">{label}</span>'
                    f'<span>{esc(str(r.get("name", "")))} — {esc(str(r.get("reason") or "ไม่ระบุสาเหตุ"))}'
                    f'{cloud_followup.badge(entry, service, serial, day) if entry else again}</span>'
                    + (cloud_followup.button(service, serial, str(r.get("name", "")), day, entry) if day else '') + '</li>')
    items = ''.join(rows)
    pending = sum(1 for service, _l, r in failures
                  if day and (service, str(r.get('serial', '')), day.isoformat()) not in notes)
    gap = (f'<p class="lead">ยังตรวจไม่ครบ: {", ".join(missing)} — ผลด้านล่างอาจยังไม่ใช่ภาพรวมทั้งหมด</p>'
           if missing else '')
    heading = f'ต้องตามต่อ {len(failures)} ราย' if failures else 'ผลตรวจยังไม่ครบ'
    bulk = cloud_followup.bulk_form(day.isoformat(), pending) if day else ''
    return (f'<section id="attention" class="panel attention">{message}<h2>{heading}</h2>{gap}{extra}'
            f'{"<ul>" + items + "</ul>" if items else ""}{bulk}</section>{cloud_followup.dialog() if day else ""}')


def _auto_tables(results, query, day=None):
    notes = cloud_followup.notes(day) if day else {}
    groups = cloud_customer_web.groups()
    shown = []
    tables = []
    for (service, label), item in results:
        rows = []
        for i, r in enumerate((item or {}).get('rows', [])):
            ok = r.get('status') == 'pass'
            detail = r.get('detail') if ok else r.get('reason')
            entry = None if ok or day is None else notes.get((service, str(r.get('serial', '')), day.isoformat()))
            group = groups.get((service, str(r.get('serial', ''))), '')
            shown.append(group)
            rows.append(f'<tr id="r-{service}-{i}" data-status="{"pass" if ok else "fail"}" data-group="{esc(group)}">'
                        f'<td>{esc(str(r.get("serial", "")))}</td><td class="wrap-any">{esc(str(r.get("name", "")))}</td>'
                        f'<td>{esc(group) or "-"}</td>'
                        f'<td><span class="badge {"pass" if ok else "fail"}">{"ผ่าน" if ok else "ไม่ผ่าน"}</span></td>'
                        f'<td class="wrap-any">{esc(str(detail or ""))}'
                        f'{cloud_followup.badge(entry, service, str(r.get("serial", "")), day) if entry else ""}</td></tr>')
        empty = 'ไม่มีรายการที่ตรงกับตัวกรอง' if rows else 'ยังไม่มีผลตรวจของบริการนี้ในวันนี้'
        tables.append(f'''<div class="service-table"><h3>{label}</h3><div class="tablewrap"><table>
<thead><tr><th>รหัส</th><th>ลูกค้า</th><th>กลุ่ม</th><th>ผล</th><th>รายละเอียด</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
<p class="noresult" {"hidden" if rows else ""}>{empty}</p></div></div>''')
    return f'''<section id="daily" class="panel">
<div class="toolbar" data-filter-for="auto-tables"><label class="sr-only" for="auto-q">ค้นหารหัสหรือลูกค้า</label>
<input type="search" id="auto-q" placeholder="ค้นหา Serial หรือชื่อลูกค้า" value="{esc(query, quote=True)}">
<div class="pills" role="group" aria-label="กรองผล"><button type="button" data-mode="all" aria-pressed="true">ทั้งหมด</button>
<button type="button" data-mode="fail" aria-pressed="false">ไม่ผ่าน</button><button type="button" data-mode="pass" aria-pressed="false">ผ่าน</button></div>
{cloud_job_web.group_select(shown)}<span data-count class="count"></span></div>
<div id="auto-tables">{"".join(tables)}</div></section>'''


def _history(day):
    end = max(day, today_bkk())
    days = [end - timedelta(days=i) for i in range(HISTORY_DAYS)]
    found = [d for d in days if any((DATA_DIR / f'{d.isoformat()}-{s}.json').exists() for s, _ in SERVICES)]
    if not found:
        return ('<section id="history" class="panel"><p class="count">ยังไม่มีประวัติผลตรวจอัตโนมัติ — '
                'จะเริ่มมีเมื่อ Cron รอบถัดไปรัน</p></section>')
    links = ''.join(f'<a href="/?date={d.isoformat()}"{CURRENT if d == day else ""}>{thai_date(d)}</a>' for d in found)
    return f'<section id="history" class="panel"><div class="history">{links}</div></section>'


def _charts(day):
    """Trend charts: filters in one row above two small-multiple charts (one per service)."""
    # JSON data block (not executed, so no CSP nonce needed); escape "<" so it cannot close the tag.
    data = json.dumps(cloud_stats.chart_data(day), ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    cards = ''.join(f'''<article class="chart-card" data-service="{service}">
<div class="chart-head"><div><h3>{label}</h3><p class="chart-sub" data-totals>&nbsp;</p></div>
<p class="chart-stat"><b data-rate>–</b><span>ผ่านในช่วงนี้</span></p></div>
<div class="chart-legend" data-legend aria-hidden="true"></div>
<div class="chart-plot" data-plot role="group" aria-label="กราฟผ่านและไม่ผ่านของ {label}"></div>
<button type="button" class="btn btn-quiet btn-sm" data-table-toggle aria-expanded="false">ดูเป็นตาราง</button>
<div class="tablewrap chart-table" data-table hidden></div></article>''' for service, label in SERVICES)
    return f'''<section id="charts" class="panel">
<div class="chart-filters"><div class="pills" role="group" aria-label="มุมมอง" data-chart-view>
<button type="button" data-value="count" aria-pressed="true">จำนวน</button><button type="button" data-value="rate" aria-pressed="false">อัตราผ่าน %</button><button type="button" data-value="calendar" aria-pressed="false">ปฏิทิน</button><button type="button" data-value="top" aria-pressed="false">ไม่ผ่านบ่อย</button></div>
<div class="pills" role="group" aria-label="ช่วงเวลา" data-chart-period>
<button type="button" data-value="day" aria-pressed="true">รายวัน</button><button type="button" data-value="month" aria-pressed="false">รายเดือน</button><button type="button" data-value="year" aria-pressed="false">รายปี</button></div>
<div class="pills" role="group" aria-label="แหล่งข้อมูล" data-chart-source>
<button type="button" data-value="ledger" aria-pressed="true">รายการบันทึก</button><button type="button" data-value="auto" aria-pressed="false">ผลตรวจอัตโนมัติ</button></div>
<span class="count" data-chart-range></span></div>
<div class="chart-grid">{cards}</div>
<p class="count chart-note" data-chart-note>ทุกช่วงสิ้นสุดที่วันที่เลือกด้านบน</p>
<script type="application/json" id="chart-data">{data}</script></section>'''


# English main title of each section; the Thai one is shown under it
ENGLISH = {
    'ภาพรวมรายบริการ': 'Service overview', 'ต้องตามต่อ': 'Needs follow-up', 'กราฟ วัน เดือน ปี': 'Charts',
    'ผลตรวจอัตโนมัติรายลูกค้า': 'Automatic results by customer', 'ไฟล์ที่สำรองเข้าต่อ bucket': 'Files per bucket',
    'แฟ้มหลักลูกค้า': 'Customer master list', 'สรุปรายการบันทึก': 'Recorded summary',
    'ลงรายการตรวจประจำวัน': 'Daily check entry', 'ตั้งค่าเวลาตรวจและการแจ้งเตือน': 'Schedule & notifications',
    'ผู้ให้บริการ cloud อื่น (S3-compatible)': 'Other cloud providers', 'วันที่มีผลตรวจ': 'Checked days',
}


def _head(title, text='', cls=''):
    if title in ENGLISH:
        title = f'{esc(ENGLISH[title])}<small lang="th">{title}</small>'
    return f'<div class="section-head{" " + cls if cls else ""}"><h2>{title}</h2>{f"<p>{text}</p>" if text else ""}</div>'


# Sections a printed report can contain: (part id, label in the print dialog).
PRINT_PARTS = (('summary', 'ภาพรวมรายบริการ'), ('attention', 'ต้องตามต่อ'), ('charts', 'กราฟ'),
               ('daily', 'ผลตรวจอัตโนมัติรายลูกค้า'), ('files', 'ไฟล์เข้าต่อ bucket'), ('customers', 'แฟ้มหลักลูกค้า'),
               ('records', 'สรุปรายการบันทึก'))


def _part(key, html):
    return f'<div class="print-part" data-part="{key}">{html}</div>'


def _print_head(day):
    return (f'<div class="print-head" aria-hidden="true"><div><b>รายงานผลตรวจสำรองข้อมูล Cloud</b>'
            f'<span>ALL IN ONE SOFTWARE CO., LTD.</span></div><div><b>ข้อมูลวันที่ {thai_date(day, weekday=True)}</b>'
            f'<span data-printed-at></span></div></div>')



def _print_dialog():
    boxes = ''.join(f'<label class="check"><input type="checkbox" name="part" value="{k}" checked> {lbl}</label>'
                    for k, lbl in PRINT_PARTS)
    return f'''<dialog id="print-dlg" aria-labelledby="print-title"><form method="dialog" id="print-form">
<div class="dlg-head"><h2 id="print-title">พิมพ์รายงาน</h2><p>เลือกหัวข้อที่ต้องการพิมพ์ ตัวกรองที่เลือกไว้บนหน้าจอจะใช้กับรายงานด้วย</p></div>
<fieldset class="print-parts"><legend class="sr-only">หัวข้อในรายงาน</legend>{boxes}</fieldset>
<p class="print-hint">แนะนำกระดาษ A4 แนวตั้ง · เลือก “บันทึกเป็น PDF” ในหน้าต่างพิมพ์ถ้าต้องการไฟล์</p>
<p class="print-error" role="alert" hidden>เลือกอย่างน้อยหนึ่งหัวข้อ</p>
<div class="dialog-actions"><button type="button" class="btn btn-quiet" data-print-cancel>ยกเลิก</button>
<button type="submit" class="btn btn-primary" value="print">{ICON['print']} พิมพ์</button></div></form></dialog>'''


FOOTER = '''<footer class="site"><div class="wrap">
<p class="brand">© ALL IN ONE SOFTWARE CO., LTD.</p>
<p>152/300 Chaloem Phra Kiat Rama IX Road, Prawet, Bangkok 10250, Thailand</p>
<p>Tel: <a href="tel:+6621856050">+66 02 185 6050</a> <span aria-hidden="true">|</span> Fax: +66 02 185 6059 <span aria-hidden="true">|</span> Website: <a href="https://www.allinonesoft.com" rel="noopener noreferrer">https://www.allinonesoft.com</a></p>
</div></footer>'''


def page(title, body, nonce='', day=None):
    return f'''<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>{title}</title>{STYLE}</head><body><a class="skip" href="#content">ข้ามไปที่เนื้อหา</a>
{_navbar(day)}{body}{FOOTER}{script(nonce) if nonce else ''}</body></html>'''


def _customers(iso, statuses, master, notice):
    maps = cloud_customer_web.mappings()
    extra = cloud_customer_web.extra_info()
    actions = lambda r: (  # noqa: E731
        f'<a class="btn btn-quiet btn-xs" href="{esc(cloud_customer_detail.link(r[0], r[1], iso))}">รายละเอียด</a> '
        + cloud_customer_web.edit_button(*r, bucket=maps.get(r[0], {}).get(r[1], ''), extra=extra.get((r[0], r[1]))))
    return (cloud_job_web.customers_section(iso, statuses, master, actions, cloud_customer_web.toolbar(iso, notice),
                                            link=lambda svc, serial: cloud_customer_detail.link(svc, serial, iso),
                                            groups=cloud_customer_web.groups(), paused=cloud_customer_web.paused(),
                                            bulk=cloud_customer_web.bulk_bar(iso),
                                            storage=cloud_customer_web.storage_labels(),
                                            buckets=cloud_customer_web.bucket_notes())
            + cloud_customer_web.dialog(iso))


def render(day, query='', nonce='', notice=None):
    """Render the full dashboard for a `datetime.date`."""
    iso = day.isoformat()
    results = [((service, label), read(service, iso)) for service, label in SERVICES]
    master = cloud_job_web.customers()
    statuses = cloud_job_web.ledger_statuses(iso)
    for (service, _label), item in results:
        for r in (item or {}).get('rows', []):
            key = (service, str(r.get('serial', '')))
            if statuses.get(key) != 'fail':
                statuses[key] = 'pass' if r.get('status') == 'pass' else 'fail'
    stopped = cloud_customer_web.paused()
    unchecked = sum(1 for svc, serial, *_ in master if (svc, serial) not in statuses and (svc, serial) not in stopped)
    ledger = cloud_job_web.render(iso, query, master)
    manual_at = ledger.find('<section id="manual"')
    records, manual = (ledger[:manual_at], ledger[manual_at:]) if manual_at >= 0 else (ledger, '')
    body = f'''{_print_head(day)}{_hero(day, results, unchecked)}
<main id="content"><div class="wrap">
{_part('summary', _head('ภาพรวมรายบริการ', 'ผลตรวจไฟล์สำรองของวันนี้ ตรวจโดย Cron ในเช้าวันถัดไป (เวลาไทย)')
       + f'<div class="cards">{"".join(_card(s, l, item) for (s, l), item in results)}</div>')}
{_part('attention', _head('ต้องตามต่อ', 'ลงหมายเหตุรายการที่ไม่ผ่าน เช่น แก้ไขแล้ว รอตรวจสอบวันถัดไป') + _attention(results, unchecked, day, notice))}
{_part('charts', _head('กราฟ วัน เดือน ปี', 'เลือกมุมมอง ช่วงเวลา และแหล่งข้อมูลได้ ทุกช่วงสิ้นสุดที่วันที่เลือกด้านบน') + _charts(day))}
{_part('daily', _head('ผลตรวจอัตโนมัติรายลูกค้า', 'เป็นผลการตรวจไฟล์ ไม่ใช่สถานะการจบงานของ Cron') + _auto_tables(results, query, day))}
{_part('files', _head('ไฟล์ที่สำรองเข้าต่อ bucket', 'จำนวนไฟล์และขนาดที่เข้ามาในวันนี้ แยกตาม bucket พร้อมย้อนหลัง 7 วัน') + cloud_file_report.section(day, thai_date, link=lambda svc, serial: cloud_customer_detail.link(svc, serial, iso)))}
{_part('customers', _head('แฟ้มหลักลูกค้า', 'ลูกค้าทุกรายตามแฟ้มหลัก พร้อมสถานะของวันนี้จากผลอัตโนมัติและรายการที่บันทึก') + _customers(iso, statuses, master, notice))}
{_part('records', _head('สรุปรายการบันทึก') + records)}
<div class="no-print">{_head('ลงรายการตรวจประจำวัน', 'บันทึกผลที่ผู้ตรวจสอบดูเอง แยกจากผลอัตโนมัติ ระบบจะให้ตรวจทานก่อนบันทึก') if manual else ''}{manual}
{_head('ตั้งค่าเวลาตรวจและการแจ้งเตือน', 'ระบบตรวจ AWS / IDrive e2 เองตามเวลาที่กำหนด และแจ้งผลทาง Discord หรืออีเมล')}{cloud_settings_web.section(notice)}
{_head('ผู้ให้บริการ cloud อื่น (S3-compatible)', 'เพิ่มที่เก็บ bucket อื่นนอกจาก AWS S3 และ IDrive e2 ให้ระบบตรวจด้วย')}{cloud_providers_web.section(notice)}
{_head('วันที่มีผลตรวจ', f'{HISTORY_DAYS} วันล่าสุด')}{_history(day)}</div>
</div></main>{_print_dialog()}'''
    return page(f'ผลตรวจ Cloud {thai_date(day)}', body, nonce, day).encode('utf-8')


def error_page(status, title, message, link=None):
    extra = f'<a class="btn btn-teal" href="{esc(link[0])}">{esc(link[1])}</a> ' if link else ''
    body = f'''<main id="content"><div class="wrap"><section class="panel attention">
<h2>{esc(title)}</h2><p class="lead">{esc(message)}</p>
<p style="margin-top:14px">{extra}<a class="btn {"btn-quiet" if link else "btn-teal"}" href="/">กลับไปหน้าผลตรวจ</a></p></section></div></main>'''
    return status, page(esc(title), body).encode('utf-8')


def _security_headers(handler, nonce=''):
    script_src = f"'nonce-{nonce}'" if nonce else "'none'"
    handler.send_header('Content-Security-Policy',
                        "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                        f"font-src https://fonts.gstatic.com; script-src {script_src}; img-src 'self' data:; "
                        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('X-Frame-Options', 'DENY')
    handler.send_header('Referrer-Policy', 'same-origin')
    handler.send_header('Cache-Control', 'no-store')


def send_page(handler, status, data, content_type='text/html; charset=utf-8', nonce=''):
    handler.send_response(status)
    handler.send_header('Content-Type', content_type)
    _security_headers(handler, nonce)
    handler.send_header('Content-Length', str(len(data)))
    handler.end_headers()
    if handler.command != 'HEAD':
        handler.wfile.write(data)


def send_error_page(handler, status, title, message, link=None):
    send_page(handler, *error_page(status, title, message, link))


def parse_day(raw):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw or ''):
        raise ValueError('date')
    return datetime.strptime(raw, '%Y-%m-%d').date()


class Handler(BaseHTTPRequestHandler):
    server_version = 'cloud-check'
    sys_version = ''

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == '/entry':
            cloud_job_web.handle_post(self, send_error_page)
        elif path == '/customers':
            cloud_customer_web.handle_post(self, send_error_page)
        elif path == '/followup':
            cloud_followup.handle_post(self, send_error_page)
        elif path == '/settings':
            cloud_settings_web.handle_post(self, send_error_page)
        elif path == '/providers':
            cloud_providers_web.handle_post(self, send_error_page)
        else:
            send_error_page(self, 404, 'ไม่พบหน้านี้', 'ตรวจสอบที่อยู่อีกครั้ง หรือกลับไปหน้าผลตรวจ')

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/health':
            send_page(self, 200, b'ok', 'text/plain; charset=utf-8')
            return
        if url.path == '/export.csv':
            self._export(parse_qs(url.query))
            return
        if url.path == '/customer':
            self._customer(parse_qs(url.query))
            return
        if url.path != '/':
            send_error_page(self, 404, 'ไม่พบหน้านี้', 'ตรวจสอบที่อยู่อีกครั้ง หรือกลับไปหน้าผลตรวจ')
            return
        args = parse_qs(url.query)
        raw = args.get('date', [(today_bkk() - timedelta(days=1)).isoformat()])[0]
        try:
            day = parse_day(raw)
        except ValueError:
            send_error_page(self, 400, 'วันที่ไม่ถูกต้อง', 'ใช้รูปแบบ ปปปป-ดด-วว เช่น 2026-12-10')
            return
        nonce = secrets.token_urlsafe(16)
        notice = args.get('notice', [''])[0]
        notice = notice if re.fullmatch(r'[A-Za-z0-9_-]{1,20}', notice) else None
        send_page(self, 200, render(day, args.get('q', [''])[0][:100], nonce, notice), nonce=nonce)

    def _export(self, args):
        one = lambda k, d='': args.get(k, [d])[0]      # noqa: E731
        try:
            day = parse_day(one('date', (today_bkk() - timedelta(days=1)).isoformat()))
        except ValueError:
            send_error_page(self, 400, 'วันที่ไม่ถูกต้อง', 'ใช้รูปแบบ ปปปป-ดด-วว เช่น 2026-12-10')
            return
        try:
            name, data = cloud_export.build(one('report'), day, one('period', 'day'), one('service'), one('serial'))
        except cloud_export.ExportError as exc:
            send_error_page(self, 400, 'ส่งออก CSV ไม่ได้', str(exc))
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/csv; charset=utf-8')
        self.send_header('Content-Disposition', f'attachment; filename="{name}"')
        _security_headers(self)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def _customer(self, args):
        service, serial = args.get('service', [''])[0], args.get('serial', [''])[0]
        if service not in dict(SERVICES) or not cloud_customer_web.SERIAL_RE.match(serial):
            send_error_page(self, 400, 'ไม่พบลูกค้า', 'ลิงก์ไม่ถูกต้อง — เปิดจากแฟ้มหลักลูกค้าอีกครั้ง')
            return
        try:
            day = parse_day(args.get('date', [(today_bkk() - timedelta(days=1)).isoformat()])[0])
        except ValueError:
            send_error_page(self, 400, 'วันที่ไม่ถูกต้อง', 'ใช้รูปแบบ ปปปป-ดด-วว เช่น 2026-12-10')
            return
        notice = args.get('notice', [''])[0]
        notice = notice if re.fullmatch(r'[A-Za-z0-9_-]{1,20}', notice) else None
        body = cloud_customer_detail.body(service, serial, day, thai_date, '←', notice)
        if body is None:
            send_error_page(self, 404, 'ไม่พบลูกค้า', f'ไม่มี {serial} ในแฟ้มหลักหรือผลตรวจ {cloud_customer_detail.DAYS} วันล่าสุด')
            return
        nonce = secrets.token_urlsafe(16)
        send_page(self, 200, page(f'{esc(serial)} · รายละเอียดข้อมูลที่สำรอง', body, nonce, day).encode('utf-8'), nonce=nonce)

    do_HEAD = do_GET


def main():
    host = os.environ.get('CLOUD_CHECK_HOST', '127.0.0.1')
    port = int(os.environ.get('CLOUD_CHECK_PORT', '9187'))
    print(f'cloud-check listening on http://{host}:{port}/', flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == '__main__':
    main()
