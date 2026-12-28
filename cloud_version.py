"""The version shown at the top of the page and what each one changed.

Add a new entry at the TOP of RELEASES with every change that reaches users. Standard library only.
"""
import html
import re
from pathlib import Path

RELEASES = (
    ('2.17', '28 ธ.ค. 2569', ('ปุ่มทดสอบ Discord และอีเมลแยกกัน ลองส่งได้ก่อนบันทึก',)),
    ('2.16', '28 ธ.ค. 2569', ('หน้าแจ้ง “มีลูกค้าอยู่แล้ว” มีปุ่มเปิดแก้ไขรายนั้นได้ทันที',)),
    ('2.15', '28 ธ.ค. 2569', (
        'ปุ่มกู้คืนลูกค้าที่ลบ กู้คืนได้หลายรายพร้อมกัน',
        'ค้นหาแล้วไม่เจอ ระบบบอกว่าถูกตัวกรองซ่อนหรือถูกลบ และข้อความ “มีอยู่แล้ว” บอกกลุ่มของรายนั้น',
    )),
    ('2.14', '28 ธ.ค. 2569', (
        'เปลี่ยนปีในโฟลเดอร์ Bucket ของหลายรายพร้อมกันได้ และใช้ {year} ให้ตามปีอัตโนมัติ',
        'ช่อง Bucket พิมพ์ \\ แทน / ได้',
    )),
    ('2.13', '28 ธ.ค. 2569', (
        'บันทึกลูกค้าแล้วหน้าจอยังอยู่ที่แถวเดิม ไม่ต้องเลื่อนหา',
    )),
    ('2.12', '28 ธ.ค. 2569', (
        'รายชื่อลูกค้าแสดง Bucket เฉพาะของที่เก็บที่ใช้ ไม่แสดงบรรทัดว่าง',
    )),
    ('2.11', '28 ธ.ค. 2569', (
        'รายชื่อลูกค้าแสดงช่อง Bucket ที่เก็บหลักและ Bucket ที่ Huawei OBS ทุกราย (ยังไม่ใส่ขึ้น —)',
    )),
    ('2.10', '28 ธ.ค. 2569', (
        'รายชื่อลูกค้าแสดงชื่อ Bucket ที่ตั้งไว้ และกรองตามที่เก็บได้',
    )),
    ('2.9', '28 ธ.ค. 2569', (
        'แก้กลุ่ม ระยะเวลาเก็บ และลบลูกค้าหลายรายพร้อมกันได้ จากแถบเลือกลูกค้า',
    )),
    ('2.8', '28 ธ.ค. 2569', (
        'เปลี่ยนที่เก็บของลูกค้าหลายรายพร้อมกันได้ จากแถบเลือกลูกค้า',
    )),
    ('2.7', '28 ธ.ค. 2569', (
        'การ์ดภาพรวมจัดลูกค้าที่ยังไม่ผ่านตามที่เก็บที่เลือกไว้ และบอกจำนวนที่รอตรวจรอบใหม่',
    )),
    ('2.6', '28 ธ.ค. 2569', (
        'ภาพรวมรายบริการแยกกลุ่มย่อยตามที่เก็บ (AWS S3, IDrive e2, Huawei OBS) พร้อมจำนวนผ่านของแต่ละกลุ่ม',
    )),
    ('2.5', '28 ธ.ค. 2569', (
        'รายชื่อลูกค้าจำกลุ่ม สถานะ และคำค้นที่เลือกไว้ หลังบันทึกหรือโหลดหน้าใหม่',
    )),
    ('2.4', '28 ธ.ค. 2569', (
        'ย้ายลูกค้าไปที่เก็บใดก็ได้ที่เปิดใช้ (Huawei OBS, IDrive e2, AWS S3) ไม่จำกัดเฉพาะกลุ่มของลูกค้า',
    )),
    ('2.3', '28 ธ.ค. 2569', (
        'หน้าผู้ให้บริการแสดง AWS S3 และ IDrive e2 (ที่เก็บหลัก) ด้วย พร้อมปุ่มทดสอบการเชื่อมต่อ และปิดใช้ / เปิดใช้',
    )),
    ('2.2', '28 ธ.ค. 2569', (
        'แสดงเลขเวอร์ชันมุมซ้ายบน และกดดูได้ว่าแต่ละเวอร์ชันปรับอะไร',
    )),
    ('2.1', '28 ธ.ค. 2569', (
        'เพิ่ม Huawei OBS และแก้อาการเชื่อมต่อได้แต่เห็น 0 bucket',
        'กลุ่มลูกค้า CS-L / CS-M / CS-S / CS-MN และเลือกดูตามกลุ่มได้',
        'หยุดตรวจ / ตรวจต่อ เลือกบางรายหรือทั้งหมด',
        'ลบลูกค้าถาวรได้ (หลังจากลบปกติแล้ว)',
        'ย้ายลูกค้าไปผู้ให้บริการอื่น กำหนด bucket เอง และทดสอบการเชื่อมต่อจากหน้าแก้ไขลูกค้า',
    )),
    ('2.0', '26 ธ.ค. 2569', (
        'ตรวจที่เก็บของผู้ให้บริการอื่น (Wasabi, Backblaze B2, R2 ฯลฯ) พร้อมคู่มือ PDF',
        'IDrive e2: หาโฟลเดอร์ $BACKUP ได้ทุกชั้น แก้ขนาดไฟล์แสดงผิด',
        'เตือน ⚠ เมื่อสำรองได้น้อยกว่าปกติ และบอกชื่อ bucket ที่เปิดดูไม่ได้',
        'สำรองฐานข้อมูลของระบบทุกวัน แจ้งเตือนเมื่อการตรวจล้มเหลว และป้องกันรหัส SMTP',
    )),
    ('1.2', '14 ธ.ค. 2569', (
        'IDrive e2: ตรวจโฟลเดอร์ $BACKUP ของลูกค้าที่มี',
        'ดูรายการไฟล์ที่ระบบเห็นของลูกค้ารายเดียวได้ (--files)',
    )),
    ('1.1', '12 ธ.ค. 2569', (
        'เปิด/ปิดการบันทึกรายการประจำวัน ชื่อไฟล์ของวัน และรายงานไฟล์ต่อ bucket',
        'ส่งออกรายงานเป็น CSV และหมายเหตุติดตามรายการไม่ผ่าน',
        'server อัปเดตจาก GitHub ให้อัตโนมัติ',
    )),
    ('1.0', '11 ธ.ค. 2569', (
        'ตรวจไฟล์สำรองบน AWS S3 และ IDrive e2 อัตโนมัติ พร้อมแจ้งเตือน Discord / อีเมล',
        'หน้าเว็บใหม่ กราฟ พิมพ์รายงาน และจัดการแฟ้มหลักลูกค้า',
    )),
)
VERSION = RELEASES[0][0]
DEPLOYED = Path(__file__).resolve().parent / '.deployed-commit'     # written by deploy/auto-deploy.sh


def deployed_commit(path=None):
    """Short id of the installed commit, or '' when the app was installed by hand."""
    try:
        text = Path(path or DEPLOYED).read_text(encoding='ascii').strip()
    except (OSError, UnicodeError):
        return ''
    return text[:7] if re.fullmatch(r'[0-9a-f]{7,64}', text) else ''


def badge():
    """The version button and the panel it opens (a plain HTML popover: no script needed)."""
    esc = html.escape
    commit = deployed_commit()
    releases = ''.join(
        f'<section><h3>เวอร์ชัน {esc(number)} <small>{esc(date)}</small></h3>'
        f'<ul>{"".join(f"<li>{esc(item)}</li>" for item in items)}</ul></section>'
        for number, date, items in RELEASES)
    return (f'<button type="button" class="ver-btn no-print" popovertarget="ver-panel" '
            f'title="ดูว่าเวอร์ชันนี้ปรับปรุงอะไร">v{VERSION}</button>'
            f'<div id="ver-panel" class="ver-panel" popover><div class="ver-head"><h2>มีอะไรปรับปรุง</h2>'
            f'<button type="button" class="btn btn-quiet btn-xs" popovertarget="ver-panel" '
            f'popovertargetaction="hide">ปิด</button></div>{releases}'
            f'{f"<p class=count>รหัสที่ติดตั้งบน server: {commit}</p>" if commit else ""}</div>')
