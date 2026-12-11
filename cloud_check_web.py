"""Local-only daily backup check dashboard (Python standard library only)."""
import html
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import cloud_job_web
from cloud_check_history import DATA_DIR, read
from cloud_check_style import STYLE
from cloud_check_ui import script

BKK = timezone(timedelta(hours=7))
SERVICES = [('cloud-server', 'Cloud-Server'), ('cloud-backup', 'Cloud-Backup')]
HISTORY_DAYS = 30
CURRENT = ' aria-current="date"'
THAI_MONTHS = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']
THAI_DAYS = ['จันทร์', 'อังคาร', 'พุธ', 'พฤหัสบดี', 'ศุกร์', 'เสาร์', 'อาทิตย์']

FOOTER = '''<footer class="site"><div class="wrap"><strong>© ALL IN ONE SOFTWARE CO., LTD.</strong><br>
152/300 Chaloem Phra Kiat Rama IX Road, Prawet, Bangkok 10250, Thailand<br>
Tel: +66 02 185 6050 | Fax: +66 02 185 6059 | <a href="https://www.allinonesoft.com" rel="noopener noreferrer">www.allinonesoft.com</a></div></footer>'''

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


def _verdict(service, label, item):
    """One service panel: state pill, counts, and the per-customer tape."""
    if item is None:
        return (f'<article class="verdict"><header><h3>{label}</h3><span class="state pending">ยังไม่มีผลตรวจ</span></header>'
                f'<p class="empty">ยังไม่มีไฟล์ผลตรวจของวันนี้ — Cron จะสร้างเมื่อรันรอบถัดไป '
                f'หรือเลือกวันอื่นจากประวัติด้านล่าง</p></article>')
    rows = item.get('rows', [])
    passed, failed, total = item.get('passed', 0), item.get('failed', 0), item.get('total', 0)
    complete = item.get('state') == 'complete'
    if not complete:
        pill = '<span class="state pending">ข้อมูลไม่ครบ</span>'
    elif failed:
        pill = f'<span class="state fail">ไม่ผ่าน {failed} ราย</span>'
    else:
        pill = '<span class="state pass">ผ่านทั้งหมด</span>'
    cells = ''.join(
        f'<a href="#r-{service}-{i}" class="{"pass" if r.get("status") == "pass" else "fail"}" '
        f'title="{esc(str(r.get("serial", "")), quote=True)} {esc(str(r.get("name", "")), quote=True)}" '
        f'aria-label="{esc(str(r.get("serial", "")), quote=True)} {"ผ่าน" if r.get("status") == "pass" else "ไม่ผ่าน"}"></a>'
        for i, r in enumerate(rows))
    tape = (f'<div class="tape" aria-label="ผลรายลูกค้า {total} ราย">{cells}</div>'
            f'<p class="tape-legend">หนึ่งช่องคือลูกค้าหนึ่งราย เขียว = ผ่าน แดง = ไม่ผ่าน · คลิกเพื่อไปที่รายการ</p>') if rows else ''
    error = f'<p class="error">สาเหตุ: {esc(str(item["error"]))}</p>' if item.get('error') else ''
    return f'''<article class="verdict"><header><h3>{label}</h3>{pill}</header>
<div class="counts"><div class="fail"><b>{failed:,}</b><span>ไม่ผ่าน</span></div><div class="pass"><b>{passed:,}</b><span>ผ่าน</span></div><div><b>{total:,}</b><span>ลูกค้าทั้งหมด</span></div></div>
{tape}{error}<p class="tape-legend">ตรวจเมื่อ <time datetime="{esc(str(item.get("checked_at", "")), quote=True)}">{thai_time(item.get("checked_at"))}</time></p></article>'''


def _attention(results):
    failures = [(label, r) for (service, label), item in results for r in (item or {}).get('rows', [])
                if r.get('status') != 'pass']
    missing = [label for (service, label), item in results if item is None or item.get('state') != 'complete']
    if not failures and not missing:
        return ('<section class="block attention clear" aria-labelledby="att-h"><h2 id="att-h">ไม่มีรายการที่ต้องตาม</h2>'
                '<p class="lead">ลูกค้าทุกรายในผลตรวจอัตโนมัติของวันนี้ผ่าน</p></section>')
    items = ''.join(f'<li><span>{esc(str(r.get("serial", "")))}</span><span class="svc">{label}</span>'
                    f'<span>{esc(str(r.get("name", "")))} — {esc(str(r.get("reason") or "ไม่ระบุสาเหตุ"))}</span></li>'
                    for label, r in failures)
    gap = (f'<p class="lead">ยังตรวจไม่ครบ: {", ".join(missing)} — ผลด้านล่างอาจยังไม่ใช่ภาพรวมทั้งหมด</p>'
           if missing else '')
    heading = f'ต้องตามต่อ {len(failures)} ราย' if failures else 'ผลตรวจยังไม่ครบ'
    return (f'<section class="block attention" aria-labelledby="att-h"><h2 id="att-h">{heading}</h2>{gap}'
            f'{"<ul>" + items + "</ul>" if items else ""}</section>')


def _auto_tables(results, query):
    tables = []
    for (service, label), item in results:
        rows = []
        for i, r in enumerate((item or {}).get('rows', [])):
            ok = r.get('status') == 'pass'
            detail = r.get('detail') if ok else r.get('reason')
            rows.append(f'<tr id="r-{service}-{i}" data-status="{"pass" if ok else "fail"}">'
                        f'<td>{esc(str(r.get("serial", "")))}</td><td class="wrap-any">{esc(str(r.get("name", "")))}</td>'
                        f'<td><span class="tag {"pass" if ok else "fail"}">{"ผ่าน" if ok else "ไม่ผ่าน"}</span></td>'
                        f'<td class="wrap-any">{esc(str(detail or ""))}</td></tr>')
        empty = 'ไม่มีรายการที่ตรงกับตัวกรอง' if rows else 'ยังไม่มีผลตรวจของบริการนี้ในวันนี้'
        tables.append(f'''<div class="service-table"><h3>{label}</h3><div class="tablewrap"><table>
<thead><tr><th>รหัส</th><th>ลูกค้า</th><th>ผล</th><th>รายละเอียด</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
<p class="noresult" {"hidden" if rows else ""}>{empty}</p></div></div>''')
    return f'''<section id="daily" class="block"><h2>ผลตรวจอัตโนมัติรายลูกค้า</h2>
<p class="lead">ตรวจไฟล์สำรองของวันก่อนหน้าตอนที่ Cron รัน (เวลาไทย) — เป็นผลการตรวจไฟล์ ไม่ใช่สถานะการจบงานของ Cron</p>
<div class="toolbar" data-filter-for="auto-tables"><label class="sr-only" for="auto-q">ค้นหารหัสหรือลูกค้า</label>
<input type="search" id="auto-q" placeholder="ค้นหา Serial หรือชื่อลูกค้า" value="{esc(query, quote=True)}">
<div class="chips" role="group" aria-label="กรองผล"><button type="button" data-mode="all" aria-pressed="true">ทั้งหมด</button>
<button type="button" data-mode="fail" aria-pressed="false">ไม่ผ่าน</button><button type="button" data-mode="pass" aria-pressed="false">ผ่าน</button></div>
<span data-count class="tape-legend" style="margin:0"></span></div>
<div id="auto-tables">{"".join(tables)}</div></section>'''


def _history(day):
    end = max(day, today_bkk())
    days = [end - timedelta(days=i) for i in range(HISTORY_DAYS)]
    found = [d for d in days if any((DATA_DIR / f'{d.isoformat()}-{s}.json').exists() for s, _ in SERVICES)]
    if not found:
        links = '<p class="lead">ยังไม่มีประวัติผลตรวจอัตโนมัติ — จะเริ่มมีเมื่อ Cron รอบถัดไปรัน</p>'
    else:
        links = '<div class="history">' + ''.join(
            f'<a href="/?date={d.isoformat()}"{CURRENT if d == day else ""}>{thai_date(d)}</a>'
            for d in found) + '</div>'
    return (f'<section id="history" class="block"><h2>วันที่มีผลตรวจ</h2>'
            f'<p class="lead">{HISTORY_DAYS} วันล่าสุด</p>{links}</section>')


def render(day, query='', nonce=''):
    """Render the full dashboard for a `datetime.date`."""
    results = [((service, label), read(service, day.isoformat())) for service, label in SERVICES]
    iso = day.isoformat()
    prev_day, next_day = day - timedelta(days=1), day + timedelta(days=1)
    q = {'q': query} if query else {}
    next_disabled = next_day > today_bkk()
    page = f'''<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>ผลตรวจ Cloud {thai_date(day)}</title>{STYLE}</head><body>
<a class="skip" href="#content">ข้ามไปที่เนื้อหา</a>
<div class="topbar"><div class="wrap">
<div class="brand"><h1>ผลตรวจ Cloud รายวัน</h1><span>Cloud-Server และ Cloud-Backup</span></div>
<nav class="jump" aria-label="ไปยังส่วน"><a href="#daily">รายลูกค้า</a><a href="#records">สรุป</a><a href="#manual">ลงรายการ</a></nav>
<div class="daynav"><a class="step" href="/?{urlencode({'date': prev_day.isoformat(), **q})}" aria-label="วันก่อนหน้า" title="วันก่อนหน้า">‹</a>
<form method="get" action="/"><label class="sr-only" for="date">วันที่ข้อมูล</label><input type="date" id="date" name="date" value="{iso}" max="{today_bkk().isoformat()}" required>
<button>แสดง</button></form>
<a class="step" href="/?{urlencode({'date': next_day.isoformat(), **q})}" aria-label="วันถัดไป" title="วันถัดไป"{' aria-disabled="true" tabindex="-1"' if next_disabled else ''}>›</a></div>
</div></div>
<main id="content"><div class="wrap">
<div class="headline"><h2>{thai_date(day, weekday=True)}</h2><p>ผลสำรองข้อมูลของวันนี้ ตรวจโดยอัตโนมัติในเช้าวันถัดไป</p></div>
<div class="verdicts">{"".join(_verdict(s, l, item) for (s, l), item in results)}</div>
{_attention(results)}
{_auto_tables(results, query)}
{cloud_job_web.render(iso, query)}
{_history(day)}
</div></main>{FOOTER}{script(nonce)}</body></html>'''
    return page.encode('utf-8')


def error_page(status, title, message):
    body = f'''<!doctype html><html lang="th"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>{STYLE}</head><body><main><div class="wrap"><section class="block attention">
<h2>{esc(title)}</h2><p class="lead" style="margin-top:8px">{esc(message)}</p>
<p><a href="/">กลับไปหน้าผลตรวจ</a></p></section></div></main></body></html>'''
    return status, body.encode('utf-8')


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


def send_error_page(handler, status, title, message):
    send_page(handler, *error_page(status, title, message))


def parse_day(raw):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw or ''):
        raise ValueError('date')
    return datetime.strptime(raw, '%Y-%m-%d').date()


class Handler(BaseHTTPRequestHandler):
    server_version = 'cloud-check'
    sys_version = ''

    def do_POST(self):
        if urlsplit(self.path).path != '/entry':
            send_error_page(self, 404, 'ไม่พบหน้านี้', 'ตรวจสอบที่อยู่อีกครั้ง หรือกลับไปหน้าผลตรวจ')
            return
        cloud_job_web.handle_post(self, send_error_page)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/health':
            send_page(self, 200, b'ok', 'text/plain; charset=utf-8')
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
        send_page(self, 200, render(day, args.get('q', [''])[0][:100], nonce), nonce=nonce)

    do_HEAD = do_GET


def main():
    host = os.environ.get('CLOUD_CHECK_HOST', '127.0.0.1')
    port = int(os.environ.get('CLOUD_CHECK_PORT', '9187'))
    print(f'cloud-check listening on http://{host}:{port}/', flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == '__main__':
    main()
