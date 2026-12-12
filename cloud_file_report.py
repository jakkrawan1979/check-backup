"""Report: how many backup files came in per bucket per day, from the automatic-check history.

"Came in" = modified in the 24 hours before the check (cloud_auto_check.ARRIVAL_WINDOW). Older history
files (before this version) have no file lists and show as "-".
"""
from datetime import timedelta
from html import escape

import cloud_check_history

SERVICES = (('cloud-server', 'Cloud-Server'), ('cloud-backup', 'Cloud-Backup'))
TREND_DAYS = 7


def _h(value):
    return escape(str(value if value is not None else ''), quote=True)


def human_size(n):
    n = float(n or 0)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024


def per_bucket(doc):
    """{bucket: {'files', 'bytes', 'empty', 'customers': [serial]}} for one history document, or None if it has
    no file lists (older history)."""
    if not doc:
        return None
    out, seen = {}, False
    for r in doc.get('rows', []):
        new = (r.get('backup') or {}).get('new')
        if new is None:
            continue
        seen = True
        for bucket, c in (new.get('by_bucket') or {}).items():
            entry = out.setdefault(bucket, {'files': 0, 'bytes': 0, 'empty': 0, 'customers': []})
            entry['files'] += int(c.get('files') or 0)
            entry['bytes'] += int(c.get('bytes') or 0)
            entry['empty'] += int(c.get('empty') or 0)
            entry['customers'].append(str(r.get('serial', '')))
        if not new.get('by_bucket') and r.get('backup', {}).get('bucket'):
            bucket = r['backup']['bucket']                    # a customer with no new file: show its bucket at 0
            entry = out.setdefault(bucket, {'files': 0, 'bytes': 0, 'empty': 0, 'customers': []})
            entry['customers'].append(str(r.get('serial', '')))
    return out if seen else None


def section(day, thai_date, read=None, link=None):
    read = read or cloud_check_history.read
    days = [day - timedelta(days=i) for i in range(TREND_DAYS)]
    parts = []
    for service, label in SERVICES:
        docs = {d: per_bucket(read(service, d.isoformat())) for d in days}
        today = docs[day]
        if today is None:
            parts.append(f'<div class="service-table"><h3>{label}</h3><p class="count">ยังไม่มีรายชื่อไฟล์ของวันนี้ — '
                         'จะเริ่มมีหลังการตรวจอัตโนมัติรอบถัดไป</p></div>')
            continue
        buckets = sorted(set().union(*(set(v) for v in docs.values() if v)),
                         key=lambda b: (bool((today.get(b) or {}).get('files')) and not (today.get(b) or {}).get('empty'), b))
        head = ''.join(f'<th class="num">{_h(thai_date(d)[:-5])}</th>' for d in reversed(days))
        rows = []
        for bucket in buckets:
            t = today.get(bucket) or {'files': 0, 'bytes': 0, 'empty': 0, 'customers': []}
            who = ', '.join(t['customers'][:6]) + (f' +{len(t["customers"]) - 6}' if len(t['customers']) > 6 else '')
            if link and len(t['customers']) == 1:
                who = f'<a href="{_h(link(service, t["customers"][0]))}">{_h(who)}</a>'
            else:
                who = _h(who)
            trend = ''.join(
                f'<td class="num{" zero" if (docs[d] or {}).get(bucket, {}).get("files", 0) == 0 and docs[d] is not None else ""}">'
                f'{"-" if docs[d] is None else (docs[d].get(bucket) or {}).get("files", 0)}</td>' for d in reversed(days))
            state = 'fail' if t['files'] == 0 or t['empty'] else 'pass'
            empty = f'<span class="badge fail">{t["empty"]} ไฟล์ 0 ไบต์</span>' if t['empty'] else ''
            rows.append(f'<tr data-status="{state}"><td><code>{_h(bucket)}</code></td><td class="wrap-any">{who}</td>'
                        f'<td class="num"><b>{t["files"]:,}</b></td><td class="num">{human_size(t["bytes"])}</td>'
                        f'<td>{empty}</td>{trend}</tr>')
        total_files = sum(v['files'] for v in today.values())
        total_bytes = sum(v['bytes'] for v in today.values())
        quiet = sum(1 for b in buckets if (today.get(b) or {}).get('files', 0) == 0)
        parts.append(f'''<div class="service-table"><h3>{label} <span class="count">({len(buckets)} bucket · ไฟล์เข้า
{total_files:,} ไฟล์ · {human_size(total_bytes)}{f" · ไม่มีไฟล์เข้า {quiet} bucket" if quiet else ""})</span></h3>
<div class="tablewrap"><table class="files-table"><thead><tr><th>Bucket</th><th>ลูกค้า</th><th class="num">ไฟล์เข้า</th>
<th class="num">ขนาดรวม</th><th></th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div></div>''')
    return (f'<section id="files" class="panel"><p class="count">ไฟล์เข้า = ไฟล์ที่แก้ไขล่าสุดภายใน 24 ชม. ก่อนเวลาตรวจ · '
            f'ช่องวันที่ด้านขวา = จำนวนไฟล์เข้าย้อนหลัง {TREND_DAYS} วัน · “-” = ยังไม่มีข้อมูลรายชื่อไฟล์</p>'
            f'{"".join(parts)}</section>')
