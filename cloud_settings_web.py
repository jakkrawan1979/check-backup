"""Web settings for the automatic check: schedule, Discord and e-mail notifications.

Secrets (Discord webhook URL, SMTP password) are write-only: the page shows only whether they are set.
AWS / IDrive e2 keys are not editable here (setup-auto-check.sh on the VM only).
The form uses the same token and Origin check as the manual entry form.
"""
import io
import json
import secrets
import threading
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import parse_qs, urlencode

import cloud_auto_check
import cloud_job_web
import cloud_notify
import cloud_settings

BKK = timezone(timedelta(hours=7))
_NOTICES, _LOCK = {}, threading.Lock()      # short-lived result messages shown after a redirect


def _h(value):
    return escape(str(value or ''), quote=True)


def _notice(text, ok, where='settings'):
    key = secrets.token_urlsafe(8)
    with _LOCK:
        if len(_NOTICES) > 50:
            _NOTICES.clear()
        _NOTICES[key] = (text, ok, where)
    return key


def take_notice(key, where):
    """Pop the message for `key` if it belongs to section `where`: (text, ok) or None."""
    with _LOCK:
        found = _NOTICES.get(key) if key else None
        if not found or found[2] != where:
            return None
        del _NOTICES[key]
    return found[:2]


def notice_html(found):
    if not found:
        return ''
    text, ok = found
    return f'<p class="settings-msg {"ok" if ok else "bad"}" role="status">{_h(text).replace(chr(10), "<br>")}</p>'




def _when(iso):
    try:
        moment = datetime.fromisoformat(iso).astimezone(BKK)
    except (TypeError, ValueError):
        return 'ยังไม่เคยรัน'
    return f'{moment:%Y-%m-%d %H:%M} น.'


def section(notice=None):
    config = cloud_settings.load_config()
    if config is None:
        return ('<section id="settings" class="panel"><p class="lead">ยังไม่ได้ตั้งค่าการตรวจอัตโนมัติ — รัน '
                '<code>deploy/setup-auto-check.sh</code> บน VM เพื่อใส่คีย์ AWS / IDrive e2 ก่อน '
                'แล้วจึงกำหนดเวลาและการแจ้งเตือนที่นี่ได้</p></section>')
    env = cloud_settings.read_env()
    times = cloud_settings.schedule(config)
    notify = config.get('notify') or {}
    email = notify.get('email') or {}
    when = notify.get('when', 'problems')
    hook_set, pw_set = bool(env.get('DISCORD_WEBHOOK_URL')), bool(env.get('SMTP_PASSWORD'))
    nxt = cloud_settings.next_run(times, datetime.now(BKK))
    state = cloud_settings.read_state()
    message = notice_html(take_notice(notice, 'settings'))
    time_inputs = ''.join(
        f'<input type="time" name="time" value="{_h(times[i]) if i < len(times) else ""}" '
        f'aria-label="เวลาตรวจที่ {i + 1}">' for i in range(cloud_settings.MAX_TIMES))
    sec = email.get('security', 'starttls')
    sec_opts = ''.join(f'<option value="{v}"{" selected" if v == sec else ""}>{lbl}</option>' for v, lbl in (
        ('starttls', 'STARTTLS (port 587)'), ('ssl', 'SSL/TLS (port 465)'), ('none', 'ไม่เข้ารหัส')))
    targets = config.get('targets') or {}
    labels = cloud_job_web.SERVICES
    record_boxes = ''.join(
        f'<label class="radio"><input type="checkbox" name="record" value="{svc}"'
        f'{" checked" if (targets.get(svc) or {}).get("record_ledger", True) is not False else ""}> {labels[svc]}</label>'
        for svc in labels if svc in targets)
    recording = [labels[svc] for svc in labels
                 if svc in targets and (targets.get(svc) or {}).get('record_ledger', True) is not False]
    folder_inputs = ''.join(
        f'<label>{labels[svc]} '
        f'<input name="folder_{svc}" maxlength="100" value="{_h(cloud_auto_check.check_folder_value(svc, targets[svc]))}" '
        f'placeholder="ทั้ง bucket" autocomplete="off"></label>'
        for svc in labels if isinstance(targets.get(svc), dict))
    channels = [c for c, on in (('Discord', hook_set), ('อีเมล', bool(email.get('host')))) if on]
    status = (f'<p class="settings-status"><span>ตรวจครั้งถัดไป <b>{_h(_when(nxt.isoformat()) if nxt else "-")}</b></span>'
              f'<span>ตรวจล่าสุด <b>{_h(_when(state.get("last_run")))}</b></span>'
              f'<span>แจ้งเตือนทาง <b>{_h(", ".join(channels) or "ยังไม่ได้ตั้ง")}</b></span>'
              f'<span>บันทึกลงรายการ <b>{_h(", ".join(recording) or "ปิดอยู่")}</b></span></p>')
    return f'''<section id="settings" class="panel entry settings">{message}{status}
<form method="post" action="/settings"><input type="hidden" name="token" value="{cloud_job_web.TOKEN}">
<fieldset class="wide-all"><legend>เวลาตรวจทุกวัน <small>(เวลาไทย สูงสุด {cloud_settings.MAX_TIMES} เวลา เว้นว่างช่องที่ไม่ใช้)</small></legend>
<div class="times">{time_inputs}</div></fieldset>
<fieldset class="wide-all"><legend>บันทึกผลตรวจลงรายการทุกวัน <small>(ติ๊ก = บันทึกผลอัตโนมัติลงรายการตรวจประจำวัน · ไม่ติ๊ก = ตรวจและแจ้งเตือนอย่างเดียว)</small></legend>
<input type="hidden" name="record_form" value="1">{record_boxes or '<p class="count">ยังไม่มีบริการที่ตั้งค่าการตรวจอัตโนมัติ</p>'}</fieldset>
<fieldset class="wide-all"><legend>โฟลเดอร์ที่ตรวจ <small>(bucket ที่มีโฟลเดอร์นี้ ตรวจเฉพาะไฟล์ในโฟลเดอร์นี้ · bucket ที่ไม่มี ตรวจทั้ง bucket เหมือนเดิม · เว้นว่าง = ตรวจทั้ง bucket ทุกราย)</small></legend>
<input type="hidden" name="folder_form" value="1"><div class="grid3">{folder_inputs}</div></fieldset>
<fieldset class="wide-all"><legend>ส่งแจ้งเตือนเมื่อ</legend>
<label class="radio"><input type="radio" name="when" value="problems"{" checked" if when != "always" else ""}> มีรายการไม่ผ่าน หรือตรวจไม่ครบ</label>
<label class="radio"><input type="radio" name="when" value="always"{" checked" if when == "always" else ""}> ทุกครั้งที่ตรวจ</label></fieldset>
<fieldset class="wide-all"><legend>Discord</legend>
<label class="wide">Webhook URL <small>{"ตั้งไว้แล้ว — เว้นว่างเพื่อใช้ค่าเดิม" if hook_set else "ตั้งค่าช่อง → Integrations → Webhooks → Copy Webhook URL"}</small>
<input type="password" name="discord_url" autocomplete="off" maxlength="300" placeholder="{"••••••••  (ตั้งไว้แล้ว)" if hook_set else "https://discord.com/api/webhooks/…"}"></label>
<label class="radio check-inline"><input type="checkbox" name="discord_clear" value="1"> เลิกใช้ Discord</label>
<div class="notify-test"><button type="button" class="btn btn-quiet btn-sm" data-notify-test="discord">ทดสอบ Discord</button><span data-notify-result role="status" hidden></span></div></fieldset>
<fieldset class="wide-all"><legend>อีเมล <small>(เว้น SMTP server ว่าง = ไม่ส่งอีเมล)</small></legend>
<div class="grid3">
<label>SMTP server<input name="smtp_host" maxlength="253" value="{_h(email.get("host"))}" placeholder="smtp.gmail.com" autocomplete="off"></label>
<label>Port<input name="smtp_port" inputmode="numeric" maxlength="5" value="{_h(email.get("port", 587))}"></label>
<label>การเข้ารหัส<select name="smtp_security">{sec_opts}</select></label>
<label>SMTP user<input name="smtp_user" maxlength="200" value="{_h(env.get("SMTP_USER"))}" autocomplete="off"></label>
<label>Password / App password <small>{"ตั้งไว้แล้ว — เว้นว่างได้ถ้าไม่เปลี่ยน server / port / การเข้ารหัส" if pw_set else ""}</small>
<input type="password" name="smtp_password" maxlength="200" autocomplete="new-password" placeholder="{"••••••••" if pw_set else ""}"></label>
<label>ผู้ส่ง (From)<input name="smtp_from" maxlength="200" value="{_h(email.get("from"))}" placeholder="Cloud Check &lt;me@example.com&gt;"></label>
<label class="wide">ผู้รับ <small>(คั่นด้วย , )</small><input name="smtp_to" maxlength="1000" value="{_h(", ".join(email.get("to") or []))}" placeholder="ops@example.com, boss@example.com"></label>
</div>
<div class="notify-test"><button type="button" class="btn btn-quiet btn-sm" data-notify-test="email">ทดสอบอีเมล</button><span data-notify-result role="status" hidden></span></div></fieldset>
<p class="hint">ข้อความแจ้งเตือนมีรายชื่อลูกค้าที่ไม่ผ่าน ส่งเฉพาะช่อง Discord / อีเมลภายในบริษัท · คีย์ AWS / IDrive e2 ตั้งได้จาก setup-auto-check.sh บน VM เท่านั้น</p>
<div class="actions"><button class="btn btn-quiet" name="action" value="test">บันทึกและส่งข้อความทดสอบ</button>
<button class="btn btn-primary" name="action" value="save">บันทึกการตั้งค่า</button></div>
</form></section>'''


def _read_form(handler):
    host = handler.headers.get('Host', '')
    origin = handler.headers.get('Origin', '')
    if origin and origin not in ('http://' + host, 'https://' + host):
        raise cloud_settings.SettingsError('คำขอไม่ได้มาจากหน้านี้ จึงไม่บันทึก')
    try:
        length = int(handler.headers.get('Content-Length', '0'))
    except ValueError:
        length = -1
    if not 0 < length < 20000:
        raise cloud_settings.SettingsError('ข้อมูลที่ส่งมามีขนาดไม่ถูกต้อง')
    try:
        data = parse_qs(handler.rfile.read(length).decode('utf-8'), keep_blank_values=True)
    except UnicodeError:
        raise cloud_settings.SettingsError('ข้อมูลที่ส่งมาอ่านไม่ได้') from None
    if not secrets.compare_digest(data.get('token', [''])[0].encode(), cloud_job_web.TOKEN.encode()):
        raise cloud_settings.SettingsError('หน้านี้เปิดค้างไว้นานหรือเซิร์ฟเวอร์เพิ่งรีสตาร์ต — โหลดหน้าใหม่แล้วลองอีกครั้ง')
    return data


read_form = _read_form


def _email_from_form(data, config, env):
    """(user, password, e-mail settings or None) from the form; a blank password means the stored one."""
    one = lambda k: (data.get(k, [''])[0] or '').strip()      # noqa: E731
    user, password = one('smtp_user'), (data.get('smtp_password', [''])[0] or '')
    typed = bool(password)
    if not password:
        password = env.get('SMTP_PASSWORD', '')
    email = cloud_settings.clean_email(one('smtp_host'), one('smtp_port'), one('smtp_security') or 'starttls',
                                       one('smtp_from'), one('smtp_to'), user, password)
    if email and password and not typed:
        # the stored password is only reused for the server it was saved for: otherwise anyone who can open
        # this page could point the settings at their own server and receive it
        saved = (config.get('notify') or {}).get('email') or {}
        if any(saved.get(k) != email[k] for k in ('host', 'port', 'security')):
            raise cloud_settings.SettingsError(
                'เปลี่ยน SMTP server, port หรือการเข้ารหัส ต้องใส่ SMTP password อีกครั้ง — ยังไม่ได้บันทึกอะไร')
    return user, password, email


def test_channel(data):
    """(ok, text) after sending a test message with what is typed in the form; nothing is stored."""
    one = lambda k: (data.get(k, [''])[0] or '').strip()      # noqa: E731
    config = cloud_settings.load_config()
    if config is None:
        raise cloud_settings.SettingsError('ยังไม่ได้ตั้งค่าการตรวจอัตโนมัติบน VM')
    env = cloud_settings.read_env()
    channel = one('channel')
    if channel == 'discord':
        hook = cloud_settings.clean_webhook(one('discord_url'))
        if not hook and not one('discord_clear'):
            hook = env.get('DISCORD_WEBHOOK_URL', '')
        if not hook:
            raise cloud_settings.SettingsError('ใส่ Discord Webhook URL ก่อน')
        notify, values, name = {}, {'DISCORD_WEBHOOK_URL': hook}, 'Discord'
    elif channel == 'email':
        user, password, email = _email_from_form(data, config, env)
        if not email:
            raise cloud_settings.SettingsError('ใส่ SMTP server และผู้รับก่อน')
        notify, values, name = {'email': email}, {'SMTP_USER': user, 'SMTP_PASSWORD': password}, 'อีเมล'
    else:
        raise cloud_settings.SettingsError('ไม่รู้จักช่องทางแจ้งเตือน')
    errors = io.StringIO()
    text = (f'ข้อความทดสอบจากหน้าเว็บ Cloud Check ({datetime.now(BKK):%Y-%m-%d %H:%M} น.)\n'
            'ถ้าเห็นข้อความนี้ แปลว่าช่องทางแจ้งเตือนใช้งานได้')
    if cloud_notify.announce({'notify': notify}, '[Cloud Check] ทดสอบการแจ้งเตือน', text, values, err=errors):
        return True, f'✓ ส่งข้อความทดสอบทาง {name} แล้ว — ยังไม่ได้บันทึก กด “บันทึกการตั้งค่า” เพื่อใช้ค่านี้'
    return False, '✗ ' + errors.getvalue().strip()


def _reply_test(handler, data):
    """JSON answer for the button, so the typed form stays as it is."""
    try:
        ok, text = test_channel(data)
    except cloud_settings.SettingsError as exc:
        ok, text = False, f'✗ {exc}'
    except OSError:
        ok, text = False, '✗ อ่านไฟล์ตั้งค่าไม่ได้'
    body = json.dumps({'ok': ok, 'text': text}, ensure_ascii=False).encode('utf-8')
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def apply(data):
    """Validate and store the form. Returns the action ('save' or 'test')."""
    one = lambda k: (data.get(k, [''])[0] or '').strip()      # noqa: E731
    config = cloud_settings.load_config()
    if config is None:
        raise cloud_settings.SettingsError('ยังไม่ได้ตั้งค่าการตรวจอัตโนมัติบน VM')
    times = cloud_settings.clean_times(data.get('time', []))
    when = one('when') if one('when') in ('problems', 'always') else 'problems'
    env = cloud_settings.read_env()
    hook = cloud_settings.clean_webhook(one('discord_url'))
    if one('discord_clear'):
        hook = ''
    elif not hook:
        hook = env.get('DISCORD_WEBHOOK_URL', '')
    user, password, email = _email_from_form(data, config, env)
    if one('folder_form'):
        for svc, target in (config.get('targets') or {}).items():
            if isinstance(target, dict) and f'folder_{svc}' in data:
                folder = one(f'folder_{svc}').strip('/')
                try:
                    target['folder'] = cloud_auto_check.check_folder(svc, {'folder': folder})
                except cloud_auto_check.CheckError:
                    raise cloud_settings.SettingsError(
                        f'ชื่อโฟลเดอร์ "{folder}" ใช้ไม่ได้ — ใช้ได้เฉพาะ A-Z a-z 0-9 $ . _ - เว้นวรรค และ /') from None
    cloud_settings.write_env({'DISCORD_WEBHOOK_URL': hook, 'SMTP_USER': user if email else env.get('SMTP_USER', ''),
                              'SMTP_PASSWORD': password if email else env.get('SMTP_PASSWORD', '')})
    if one('record_form'):
        chosen = set(data.get('record', []))
        for svc, target in (config.get('targets') or {}).items():
            if isinstance(target, dict):
                target['record_ledger'] = svc in chosen
    config['schedule'] = times
    notify = config.setdefault('notify', {})
    notify['when'] = when
    notify['discord'] = {'webhook_env': 'DISCORD_WEBHOOK_URL'}
    if email:
        notify['email'] = email
    else:
        notify.pop('email', None)
    cloud_settings.save_config(config)
    return 'test' if one('action') == 'test' else 'save'


def send_test():
    """(text, ok) after sending a sample message with the stored settings."""
    config = cloud_settings.load_config() or {}
    env = cloud_settings.read_env()
    found = cloud_notify.channels(config.get('notify') or {}, env)
    if not found:
        return 'บันทึกแล้ว แต่ยังไม่ได้ตั้งช่องทางแจ้งเตือน (Discord หรืออีเมล)', False
    day = (datetime.now(BKK) - timedelta(days=1)).date().isoformat()
    sample = [('cloud-server', [('TEST-0001', 'ทดสอบการแจ้งเตือน', 'fail', 'ข้อความทดสอบจากหน้าเว็บ Cloud Check')], None)]
    errors = io.StringIO()
    sent = cloud_notify.notify(config, day, sample, env, force=True, err=errors)
    names = {'discord': 'Discord', 'email': 'อีเมล'}
    lines = ['บันทึกแล้ว']
    if sent:
        lines.append('ส่งข้อความทดสอบสำเร็จ: ' + ', '.join(names[c] for c in sent))
    if errors.getvalue().strip():
        lines.append(errors.getvalue().strip())
    return '\n'.join(lines), len(sent) == len(found)


def handle_post(handler, send_error_page):
    try:
        data = _read_form(handler)
        if data.get('action', [''])[0] == 'testchannel':
            _reply_test(handler, data)
            return
        action = apply(data)
    except cloud_settings.SettingsError as exc:
        send_error_page(handler, 400, 'บันทึกการตั้งค่าไม่สำเร็จ', str(exc))
        return
    except OSError:
        send_error_page(handler, 500, 'บันทึกการตั้งค่าไม่สำเร็จ',
                        'เขียนไฟล์ตั้งค่าไม่ได้ — ตรวจสิทธิ์ของ auto_check.json / auto-check.env บน VM')
        return
    text, ok = send_test() if action == 'test' else ('บันทึกการตั้งค่าแล้ว — เวลาใหม่มีผลภายใน 5 นาที', True)
    handler.send_response(303)
    handler.send_header('Location', '/?' + urlencode({'notice': _notice(text, ok)}) + '#settings')
    handler.send_header('Content-Length', '0')
    handler.end_headers()
