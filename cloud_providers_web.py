"""Settings page part: other S3-compatible cloud providers (add / edit / enable / test / delete).

Keys are never shown or taken here: the page shows the command that stores them on the VM. Changing a provider's
endpoint, or deleting it, removes its stored keys.
"""
import json
import os
from urllib.parse import urlencode

import cloud_auto_check
import cloud_job_web
import cloud_providers
import cloud_settings
import cloud_settings_web
from cloud_settings_web import _h

GROUPS = {'cloud-server': 'Cloud-Server', 'cloud-backup': 'Cloud-Backup'}
MAIN = {'cloud-server': 'AWS S3', 'cloud-backup': 'IDrive e2'}       # the storages set up on the VM


def _presets_json():
    data = {k: {'label': v[0], 'endpoint': v[1], 'region': v[2], 'url_style': v[3], 'help': v[4]}
            for k, v in cloud_providers.PRESETS.items()}
    return _h(json.dumps(data, ensure_ascii=False))


def _options(choices, current):
    return ''.join(f'<option value="{_h(k)}"{" selected" if k == current else ""}>{_h(v)}</option>'
                   for k, v in choices)


def _form(provider=None):
    """Add form (provider None) or edit form for one provider."""
    p = provider or {}
    edit = provider is not None
    preset = p.get('preset', 'wasabi')
    defaults = cloud_providers.PRESETS[preset if preset in cloud_providers.PRESETS else 'custom']
    region = p.get('region', defaults[2])
    endpoint = p.get('endpoint') or defaults[1].replace('{region}', region)
    id_field = (f'<input type="hidden" name="id" value="{_h(p["id"])}">' if edit else
                '<label>รหัส <small>(a-z 0-9 - ใช้ตั้งคีย์บน VM)</small>'
                '<input name="id" required maxlength="30" pattern="[a-z0-9](?:[a-z0-9\\-]{0,28}[a-z0-9])?" '
                'placeholder="เช่น wasabi-1" autocomplete="off"></label>')
    return f'''<form method="post" action="/providers" class="provider-form" data-provider-form>
<input type="hidden" name="token" value="{cloud_job_web.TOKEN}"><input type="hidden" name="action" value="{"edit" if edit else "add"}">
<div class="grid3">{id_field}
<label>ผู้ให้บริการ<select name="preset" data-preset>{_options([(k, v[0]) for k, v in cloud_providers.PRESETS.items()], preset)}</select></label>
<label>ชื่อที่แสดง<input name="label" maxlength="40" value="{_h(p.get("label"))}" placeholder="{_h(defaults[0])}" data-label></label>
<label>ตรวจลูกค้ากลุ่ม<select name="service">{_options(GROUPS.items(), p.get("service", "cloud-backup"))}</select></label>
<label>Region<input name="region" maxlength="40" value="{_h(region)}" data-region autocomplete="off"></label>
<label>รูปแบบ URL<select name="url_style" data-style>{_options([("path", "path (ส่วนใหญ่)"), ("virtual", "virtual-hosted")], p.get("url_style", defaults[3]))}</select></label>
<label class="wide">Endpoint <small data-help>{_h(defaults[4])}</small>
<input name="endpoint" required maxlength="200" value="{_h(endpoint)}" data-endpoint autocomplete="off" inputmode="url"></label>
</div>
<label class="radio"><input type="checkbox" name="enabled" value="1"{" checked" if p.get("enabled", True) else ""}> เปิดใช้ (รวมในการตรวจตามเวลา)</label>
{"<p class='hint'>ถ้าเปลี่ยน endpoint คีย์ที่ตั้งไว้ของผู้ให้บริการนี้จะถูกลบ ต้องตั้งคีย์ใหม่บน VM</p>" if edit else ""}
<div class="actions"><button class="btn btn-primary">{"บันทึกการแก้ไข" if edit else "เพิ่มผู้ให้บริการ"}</button></div>
</form>'''


def _small_form(action, pid, label, cls='btn-quiet', confirm=''):
    data = f' data-confirm-msg="{_h(confirm)}"' if confirm else ''
    return (f'<form method="post" action="/providers"><input type="hidden" name="token" value="{cloud_job_web.TOKEN}">'
            f'<input type="hidden" name="action" value="{action}"><input type="hidden" name="id" value="{_h(pid)}">'
            f'<button class="btn btn-sm {cls}"{data}>{label}</button></form>')


def _env():
    return {**os.environ, **cloud_settings.read_env()}


def _main_targets(config):
    targets = (config or {}).get('targets') or {}
    return [(s, targets[s]) for s in MAIN if (targets.get(s) or {}).get('endpoint')]


def _main_keys(target, env):
    return bool(env.get(target.get('access_key_env', '')) and env.get(target.get('secret_key_env', '')))


def _main_rows(config, env):
    rows = []
    for service, target in _main_targets(config):
        keys, on = _main_keys(target, env), not target.get('disabled')
        state = '<span class="badge pass">เปิด</span>' if on else '<span class="badge none">ปิด</span>'
        key_state = ('<span class="badge pass">คีย์ตั้งแล้ว</span>' if keys
                     else '<span class="badge fail">ยังไม่ตั้งคีย์</span>')
        off = (f'ปิดใช้ {MAIN[service]}? ลูกค้า {GROUPS[service]} จะไม่ถูกตรวจที่นี่อีก'
               + (' และลูกค้า Cloud-Backup ที่ย้ายมา AWS ก็จะตรวจไม่ได้' if service == 'cloud-server' else ''))
        rows.append(f'''<tr><td><b>{MAIN[service]}</b><br><small>ที่เก็บหลัก (ตั้งค่าบน VM)</small></td>
<td>{GROUPS[service]}</td>
<td><code>{_h(target.get("endpoint"))}</code><br><small>region {_h(target.get("region"))} · {_h(target.get("url_style", "virtual"))}</small></td>
<td>{state} {key_state}</td>
<td class="provider-actions">{_small_form("main-test", service, "ทดสอบการเชื่อมต่อ") if keys else ""}
{_small_form("main-toggle", service, "ปิดใช้" if on else "เปิดใช้", confirm=off if on else "")}</td></tr>''')
    return rows


def _require_covered(config):
    """Refuse a change that leaves a service whose main storage is off with nothing that can check it."""
    env = _env()
    for service, target in _main_targets(config):
        if target.get('disabled') and not any(
                _main_keys(t, env) for t in cloud_auto_check.service_targets(config, service)
                if not t.get('only_chosen')):
            raise cloud_providers.ProviderError(
                f'ทำไม่ได้: ลูกค้า {GROUPS[service]} จะไม่มีที่เก็บที่ตรวจได้เลย — ต้องมีผู้ให้บริการอื่นของกลุ่มนี้'
                f'ที่เปิดใช้และตั้งคีย์แล้ว หรือเปิดใช้ {MAIN[service]} ไว้')


def section(notice=None):
    config = cloud_settings.load_config()
    message = cloud_settings_web.notice_html(cloud_settings_web.take_notice(notice, 'providers'))
    if config is None:
        return (f'<section id="providers" class="panel">{message}<p class="lead">ตั้งค่าการตรวจอัตโนมัติบน VM ก่อน '
                '(setup-auto-check.sh) แล้วจึงเพิ่มผู้ให้บริการอื่นได้</p></section>')
    env = cloud_settings.read_env()
    items = cloud_providers.providers(config)
    rows = _main_rows(config, _env())
    for p in items:
        keys = cloud_providers.has_keys(p, env)
        preset = cloud_providers.PRESETS.get(p.get('preset'), cloud_providers.PRESETS['custom'])[0]
        state = ('<span class="badge pass">เปิด</span>' if p.get('enabled') else '<span class="badge none">ปิด</span>')
        key_state = ('<span class="badge pass">คีย์ตั้งแล้ว</span>' if keys else '<span class="badge fail">ยังไม่ตั้งคีย์</span>')
        command = (f'sudo -u deploy python3 /home/deploy/cloud-check/cloud_providers.py --keys {p["id"]}')
        rows.append(f'''<tr><td><b>{_h(p.get("label"))}</b><br><small>{_h(p["id"])} · {_h(preset)}</small></td>
<td>{_h(GROUPS.get(p.get("service"), p.get("service")))}</td>
<td><code>{_h(p.get("endpoint"))}</code><br><small>region {_h(p.get("region"))} · {_h(p.get("url_style"))}</small></td>
<td>{state} {key_state}</td>
<td class="provider-actions">{_small_form("test", p["id"], "ทดสอบการเชื่อมต่อ") if keys else ""}
{_small_form("toggle", p["id"], "ปิดใช้" if p.get("enabled") else "เปิดใช้")}
{_small_form("delete", p["id"], "ลบ", "btn-danger", f"ลบ {p.get('label')} ({p['id']})? คีย์ที่ตั้งไว้จะถูกลบด้วย")}</td></tr>
<tr class="provider-more"><td colspan="5">
{"" if keys else f"<p class='hint'>ตั้งคีย์ (อ่านอย่างเดียว) บน VM ด้วยคำสั่ง: <code>{_h(command)}</code></p>"}
<details><summary>แก้ไข {_h(p.get("label"))}</summary>{_form(p)}</details></td></tr>''')
    table = (f'''<div class="tablewrap"><table class="providers"><thead><tr><th>ผู้ให้บริการ</th><th>กลุ่มลูกค้า</th>
<th>Endpoint</th><th>สถานะ</th><th></th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>''' if rows else
             '')
    if not items:
        table += '<p class="count">ยังไม่มีผู้ให้บริการอื่น — ตอนนี้ตรวจเฉพาะ AWS S3 (Cloud-Server) และ IDrive e2 (Cloud-Backup)</p>'
    add = ('' if len(items) >= cloud_providers.MAX_PROVIDERS else
           f'<details class="provider-add"{" open" if not items else ""}><summary class="btn btn-teal btn-sm">+ เพิ่มผู้ให้บริการ</summary>{_form()}</details>')
    return f'''<section id="providers" class="panel entry settings" data-presets="{_presets_json()}">{message}
<p class="lead">ตรวจ bucket บนผู้ให้บริการที่รองรับ S3 API เพิ่มเติม เช่น Wasabi, Backblaze B2, Cloudflare R2, DigitalOcean Spaces
— แต่ละรายตรวจลูกค้ากลุ่มที่เลือก (หา bucket ตาม serial เหมือนเดิม) ลูกค้าผ่านเมื่อพบไฟล์สำรองใหม่ในที่เก็บใดที่หนึ่ง</p>
{table}{add}
<p class="hint">คีย์ไม่ถูกแสดงหรือรับผ่านหน้าเว็บ · ตั้งคีย์บน VM ด้วยคำสั่งที่แสดงในแต่ละรายการ · ใช้คีย์แบบอ่านอย่างเดียว (List/Read)</p>
</section>'''


def _fields(data):
    one = lambda k: (data.get(k, [''])[0] or '').strip()      # noqa: E731
    return {k: one(k) for k in ('id', 'label', 'preset', 'service', 'region', 'endpoint', 'url_style', 'enabled')}


def _clear_keys(pid):
    env = cloud_settings.read_env()
    names = [n for n in cloud_providers.env_names(pid) if env.get(n)]
    if names:
        cloud_settings.write_env({n: '' for n in names})
    return bool(names)


def _test(label, target, keys, env):
    """(text, ok) after listing the storage's buckets with its stored keys."""
    if not keys:
        return f'{label}: ยังไม่ได้ตั้งคีย์', False
    client = cloud_auto_check.Client(target['endpoint'], target['region'], env[target['access_key_env']],
                                     env[target['secret_key_env']], target.get('url_style', 'virtual'), None,
                                     env.get(target.get('session_token_env') or '') or None)
    try:
        buckets = client.list_buckets()
    except cloud_auto_check.CheckError as exc:
        return f'{label}: เชื่อมต่อไม่ได้ — {exc}', False
    shown = ', '.join(buckets[:15]) + (f' … (+{len(buckets) - 15})' if len(buckets) > 15 else '')
    return f'{label}: เชื่อมต่อได้ เห็น {len(buckets)} bucket' + (f' — {shown}' if buckets else ''), True


def test(provider):
    env = cloud_settings.read_env()
    return _test(provider['label'], cloud_providers.as_target(provider), cloud_providers.has_keys(provider, env), env)


def apply(data):
    """Carry out one action of the providers form. Returns (text, ok)."""
    config = cloud_settings.load_config()
    if config is None:
        raise cloud_providers.ProviderError('ยังไม่ได้ตั้งค่าการตรวจอัตโนมัติบน VM')
    fields = _fields(data)
    action = (data.get('action', [''])[0] or '').strip()
    items = config.setdefault('providers', [])
    by_id = {p.get('id'): p for p in items if isinstance(p, dict)}
    if action == 'add':
        if len(cloud_providers.providers(config)) >= cloud_providers.MAX_PROVIDERS:
            raise cloud_providers.ProviderError(f'เพิ่มได้สูงสุด {cloud_providers.MAX_PROVIDERS} ราย')
        provider = cloud_providers.clean(fields, set(by_id))
        _clear_keys(provider['id'])                 # never inherit keys left over from a deleted provider
        items.append(provider)
        cloud_settings.save_config(config)
        command = f'sudo -u deploy python3 /home/deploy/cloud-check/cloud_providers.py --keys {provider["id"]}'
        return f'เพิ่ม {provider["label"]} แล้ว — ตั้งคีย์บน VM: {command}', True
    pid = fields['id'].lower()
    if action in ('main-test', 'main-toggle'):
        target = dict(_main_targets(config)).get(pid)
        if target is None:
            raise cloud_providers.ProviderError('ไม่พบที่เก็บหลักนี้')
        if action == 'main-test':
            return _test(MAIN[pid], target, _main_keys(target, _env()), _env())
        if target.pop('disabled', False):
            cloud_settings.save_config(config)
            return f'เปิดใช้ {MAIN[pid]} แล้ว', True
        target['disabled'] = True
        _require_covered(config)
        cloud_settings.save_config(config)
        return f'ปิดใช้ {MAIN[pid]} แล้ว — มีผลตั้งแต่การตรวจรอบถัดไป', True
    old = by_id.get(pid)
    if old is None:
        raise cloud_providers.ProviderError('ไม่พบผู้ให้บริการนี้ (อาจถูกลบไปแล้ว) — โหลดหน้าใหม่')
    if action == 'edit':
        new = cloud_providers.clean(fields, set(by_id) - {pid})
        new['buckets'] = old.get('buckets') or {}
        items[items.index(old)] = new
        _require_covered(config)
        cleared = new['endpoint'] != old.get('endpoint') and _clear_keys(pid)
        cloud_settings.save_config(config)
        return (f'บันทึก {new["label"]} แล้ว' + (' — endpoint เปลี่ยน จึงลบคีย์เดิม ตั้งคีย์ใหม่บน VM' if cleared else '')), True
    if action == 'toggle':
        old['enabled'] = not old.get('enabled')
        _require_covered(config)
        cloud_settings.save_config(config)
        return f'{"เปิด" if old["enabled"] else "ปิด"}ใช้ {old.get("label")} แล้ว', True
    if action == 'delete':
        items.remove(old)
        _require_covered(config)
        cloud_settings.save_config(config)
        _clear_keys(pid)
        return f'ลบ {old.get("label")} และคีย์ของรายนี้แล้ว', True
    if action == 'test':
        return test(old)
    raise cloud_providers.ProviderError('คำสั่งไม่ถูกต้อง')


def handle_post(handler, send_error_page):
    try:
        text, ok = apply(cloud_settings_web.read_form(handler))
    except (cloud_settings.SettingsError, cloud_providers.ProviderError) as exc:
        send_error_page(handler, 400, 'บันทึกผู้ให้บริการไม่สำเร็จ', str(exc))
        return
    except OSError:
        send_error_page(handler, 500, 'บันทึกผู้ให้บริการไม่สำเร็จ',
                        'เขียนไฟล์ตั้งค่าไม่ได้ — ตรวจสิทธิ์ของ auto_check.json / auto-check.env บน VM')
        return
    handler.send_response(303)
    handler.send_header('Location', '/?' + urlencode({'notice': cloud_settings_web._notice(text, ok, 'providers')})
                        + '#providers')
    handler.send_header('Content-Length', '0')
    handler.end_headers()
