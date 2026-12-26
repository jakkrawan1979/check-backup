"""In-page daily notifications: one alert per data day from the automatic-check history.

The navbar bell lists the last DAYS days. Unread state is kept in the browser (localStorage), so the
server stores nothing new. Standard library only.
"""
import hashlib
import html
from datetime import timedelta

import cloud_check_history
import cloud_notify

DAYS = 14
SERVICES = (('cloud-server', 'Cloud-Server'), ('cloud-backup', 'Cloud-Backup'))
NAMES_SHOWN = 4
esc = html.escape


def daily_alerts(today, days=DAYS, read=cloud_check_history.read):
    """[{day, level: bad|warn|ok, title, lines, key}] newest first, for data days today-1 … today-days.

    A day with no file is reported only after the first day that has one, so a fresh install is quiet.
    """
    window = [today - timedelta(days=i) for i in range(1, days + 1)]
    found = {(d, s): read(s, d.isoformat()) for d in window for s, _ in SERVICES}
    have = [d for d in window if any(found[(d, s)] for s, _ in SERVICES)]
    if not have:
        return []
    first = min(have)
    out = []
    for d in window:
        if d < first:
            continue
        lines, level, failed, warned = [], 'ok', 0, 0
        for service, label in SERVICES:
            item = found[(d, service)]
            if not item:
                lines.append(f'{label}: ไม่มีผลตรวจ (ระบบอัตโนมัติไม่ได้รัน)')
                level = 'bad' if level == 'bad' else 'warn'
                continue
            if item.get('state') != 'complete':
                lines.append(f'{label}: ตรวจไม่ครบ — {item.get("error") or "ไม่ทราบสาเหตุ"}')
                level = 'bad'
            n = int(item.get('failed') or 0)
            if n:
                failed += n
                names = [f'{r.get("serial", "")} {r.get("name", "")}'.strip()
                         for r in item.get('rows', []) if r.get('status') != 'pass']
                more = f' และอีก {len(names) - NAMES_SHOWN} ราย' if len(names) > NAMES_SHOWN else ''
                lines.append(f'{label}: ไม่ผ่าน {n} ราย — {", ".join(names[:NAMES_SHOWN])}{more}')
                level = 'bad'
            elif item.get('state') == 'complete':
                lines.append(f'{label}: ผ่านครบ {int(item.get("total") or 0)} ราย')
            short = [f'{r.get("serial", "")} {r.get("name", "")}'.strip() for r in item.get('rows', [])
                     if r.get('status') == 'pass' and cloud_notify.WARNING in str(r.get('detail') or '')]
            if short:
                warned += len(short)
                more = f' และอีก {len(short) - NAMES_SHOWN} ราย' if len(short) > NAMES_SHOWN else ''
                lines.append(f'{label}: ได้น้อยกว่าปกติ {len(short)} ราย — {", ".join(short[:NAMES_SHOWN])}{more}')
        if level == 'bad':
            title = f'ไม่ผ่าน {failed} ราย' if failed else 'ตรวจไม่ครบ'
        elif level == 'warn':
            title = 'ผลตรวจไม่ครบทุกบริการ'
        elif warned:
            level, title = 'warn', f'ผ่านครบ แต่ควรตรวจ {warned} ราย'
        else:
            title = 'ผ่านครบทุกราย'
        digest = hashlib.sha256('\n'.join(lines).encode('utf-8')).hexdigest()[:10]
        out.append({'day': d, 'level': level, 'title': title, 'lines': lines,
                    'key': f'{d.isoformat()}:{level}:{digest}'})
    return out


def bell(today, thai_date, icon, alerts=None):
    """Navbar bell: a <details> dropdown with one link per day; JS adds the unread badge and the daily toast."""
    alerts = daily_alerts(today) if alerts is None else alerts
    problems = sum(a['level'] != 'ok' for a in alerts)
    if alerts:
        items = ''.join(
            f'<a class="alert-item {a["level"]}" href="/?date={a["day"].isoformat()}#attention" '
            f'data-alert-key="{esc(a["key"])}" data-alert-level="{a["level"]}">'
            f'<span class="alert-dot" aria-hidden="true"></span><span class="alert-body">'
            f'<b>{esc(thai_date(a["day"]))} · {esc(a["title"])}</b>'
            + ''.join(f'<small>{esc(line)}</small>' for line in a['lines']) + '</span></a>'
            for a in alerts)
    else:
        items = '<p class="alert-empty">ยังไม่มีผลตรวจอัตโนมัติ — การแจ้งเตือนจะเริ่มหลังระบบตรวจรอบแรก</p>'
    return (f'<details class="dropdown bell" data-alerts><summary aria-label="การแจ้งเตือนรายวัน '
            f'({problems} วันที่มีปัญหาใน {DAYS} วัน)">{icon}<span class="bell-badge" data-alert-badge hidden></span></summary>'
            f'<div class="dropdown-menu alert-menu" role="region" aria-label="การแจ้งเตือนรายวัน">'
            f'<div class="alert-head"><b>แจ้งเตือนรายวัน</b><small>{DAYS} วันล่าสุด</small>'
            f'<button type="button" class="linkish" data-alert-readall>อ่านทั้งหมดแล้ว</button></div>'
            f'<div class="alert-list">{items}</div></div></details>')
