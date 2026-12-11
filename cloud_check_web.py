"""Local-only read-only daily backup check dashboard."""
import html
import json
import re
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from cloud_check_history import DATA_DIR, read
import cloud_job_web
from cloud_check_style import STYLE
from cloud_check_ui import SCRIPT

BKK = timezone(timedelta(hours=7))
SERVICES = [('cloud-server', 'Cloud-Server'), ('cloud-backup', 'Cloud-Backup')]

FOOTER = '<footer style="max-width:1100px;margin:28px auto 0;padding:20px 24px;border-top:1px solid #b8cad4;color:#405b6d;font:14px Sarabun,sans-serif;line-height:1.7"><strong>© ALL IN ONE SOFTWARE CO., LTD.</strong><br>152/300 Chaloem Phra Kiat Rama IX Road, Prawet, Bangkok 10250, Thailand<br>Tel: +66 02 185 6050 | Fax: +66 02 185 6059 | Website: <a href="https://www.allinonesoft.com" rel="noopener noreferrer">https://www.allinonesoft.com</a></footer>'


def render(day, query=''):
    esc = html.escape
    cards, sections = [], []
    for service, label in SERVICES:
        item = read(service, day)
        if item is None:
            cards.append(f'<div class="card"><h2>{label}</h2><strong class="unknown">ยังไม่มีผลตรวจ</strong><p>ไม่มีข้อมูลสำหรับวันที่ {day}</p></div>')
            continue
        complete = item.get('state') == 'complete'
        status = 'ตรวจครบ' if complete else 'ข้อมูลไม่ครบ / ตรวจไม่ได้'
        cls = 'ok' if complete else 'unknown'
        cards.append(f'<div class="card"><h2>{label}</h2><strong class="{cls}">{status}</strong><p>ผ่าน <b class="ok">{item.get("passed",0)}</b> · ไม่ผ่าน <b class="bad">{item.get("failed",0)}</b> · รวม {item.get("total",0)}</p><small>ตรวจเมื่อ {esc(str(item.get("checked_at","-")))}</small></div>')
        rows = []
        for row in item.get('rows', []):
            if query and query.casefold() not in (str(row.get('serial','')) + ' ' + str(row.get('name',''))).casefold():
                continue
            passing = row.get('status') == 'pass'
            rows.append('<tr><td>{}</td><td>{}</td><td class="{}">{}</td><td>{}</td></tr>'.format(
                esc(str(row.get('serial',''))), esc(str(row.get('name',''))),
                'ok' if passing else 'bad', 'ผ่าน' if passing else 'ไม่ผ่าน',
                esc(str(row.get('detail') if passing else row.get('reason','')))))
        error = f'<p class="unknown">สาเหตุ: {esc(str(item.get("error")))}</p>' if item.get('error') else ''
        sections.append(f'<section><h2>{label}</h2>{error}<div class="tablewrap"><table><thead><tr><th>รหัส</th><th>ลูกค้า</th><th>ผล</th><th>รายละเอียด</th></tr></thead><tbody>{"".join(rows) if rows else "<tr><td colspan=4>ไม่มีรายการที่ตรงกับการค้นหา</td></tr>"}</tbody></table></div></section>')
    previous = [(day and (datetime.strptime(day,'%Y-%m-%d').date()-timedelta(days=i)).isoformat()) for i in range(0, 14)]
    links = ' '.join(f'<a href="/?date={d}">{d}</a>' for d in previous if any((DATA_DIR / f'{d}-{s}.json').exists() for s, _ in SERVICES))
    body = f'''<!doctype html><html lang="th"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ผลตรวจ Cloud รายวัน</title>{STYLE}<main>
    <nav aria-label="ส่วนของรายงาน" class="top-nav"><a href="#daily">ผลอัตโนมัติ</a><a href="#records">รายการและสรุป</a><details class="nav-dropdown"><summary>ส่วนต่าง ๆ</summary><div><a href="#daily">ผลอัตโนมัติ</a><a href="#records">สรุปรายวัน เดือน ปี</a><a href="#manual">ลงรายการประจำวัน</a></div></details></nav>
    <header><div><h1>ผลตรวจ Cloud รายวัน</h1><p>ติดตามผลสำรองข้อมูล Cloud-Server และ Cloud-Backup</p><a class="hero-cta" href="#manual">ลงรายการประจำวัน</a></div><div class="date-mark">ข้อมูลวันที่ {day}</div></header>
    <form class="filters"><label>วันที่ข้อมูล<input type="date" name="date" value="{day}" required></label><label>ค้นหารหัสหรือลูกค้า<input name="q" value="{esc(query,quote=True)}" placeholder="Serial หรือชื่อลูกค้า"></label><button>แสดงผล</button></form>
    <h2 id="daily" class="section-title">ผลตรวจอัตโนมัติ <small>ตรวจไฟล์ของวันก่อนหน้าที่ Cron รัน</small></h2>
    <div class="cards">{"".join(cards)}</div>
    <p class="period-note">ผลตรวจอัตโนมัติ · เวลาไทย · ไม่ใช่สถานะจบงาน Cron</p>
    {cloud_job_web.render(day, query)}
    {"".join(sections)}
    <section><h2>วันที่มีผลตรวจอัตโนมัติ</h2>{links or 'ยังไม่มีประวัติผลตรวจอัตโนมัติ — จะเริ่มบันทึกเมื่อ Cron รอบถัดไปรัน'}</section>
    </main></html>'''
    return body.replace('</html>', FOOTER + SCRIPT + '</html>').encode('utf-8')


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if urlsplit(self.path).path != '/entry':
            self.send_error(404)
            return
        cloud_job_web.handle_post(self)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path not in ('/', '/health'):
            self.send_error(404)
            return
        if url.path == '/health':
            data = b'ok'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
        else:
            args = parse_qs(url.query)
            day = args.get('date', [(datetime.now(BKK)-timedelta(days=1)).date().isoformat()])[0]
            try:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
                    raise ValueError('date')
                datetime.strptime(day, '%Y-%m-%d')
            except ValueError:
                self.send_error(400, 'invalid date')
                return
            data = render(day, args.get('q',[''])[0][:100])
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 9187), Handler).serve_forever()
