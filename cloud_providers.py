"""Other S3-compatible cloud providers (Wasabi, Backblaze B2, Cloudflare R2, ...) checked next to AWS S3 / IDrive e2.

Stored in auto_check.json under ``providers`` (no secrets there):

    "providers": [
      {"id": "wasabi-1", "label": "Wasabi", "preset": "wasabi", "service": "cloud-backup",
       "endpoint": "https://s3.ap-southeast-1.wasabisys.com", "region": "ap-southeast-1", "url_style": "path",
       "enabled": true, "buckets": {}}
    ]

Each provider checks the customers of one existing group (service). A customer passes when a fresh backup is found
in any of the group's storages. Keys live only in auto-check.env, under PROVIDER_<ID>_ACCESS_KEY_ID /
PROVIDER_<ID>_SECRET_ACCESS_KEY / PROVIDER_<ID>_SESSION_TOKEN, and are entered on the VM:

    python3 cloud_providers.py --keys wasabi-1        (as the app user, in the app folder)

The web page never shows or takes keys. Changing a provider's endpoint on the web deletes its keys, so nobody can
point a stored key at another server.
"""
import argparse
import getpass
import re
import sys
import urllib.parse
from pathlib import Path

import cloud_settings

SERVICES = ('cloud-server', 'cloud-backup')
MAX_PROVIDERS = 10

# preset -> (label, endpoint template, default region, url style, help)
PRESETS = {
    'wasabi': ('Wasabi', 'https://s3.{region}.wasabisys.com', 'ap-southeast-1', 'path', 'region เช่น ap-southeast-1, us-east-1'),
    'backblaze': ('Backblaze B2', 'https://s3.{region}.backblazeb2.com', 'us-west-004', 'path',
                  'region ดูได้จาก endpoint ของ bucket เช่น us-west-004'),
    'r2': ('Cloudflare R2', 'https://ACCOUNT_ID.r2.cloudflarestorage.com', 'auto', 'path',
           'แทน ACCOUNT_ID ด้วย Account ID ของ Cloudflare · region = auto'),
    'spaces': ('DigitalOcean Spaces', 'https://{region}.digitaloceanspaces.com', 'sgp1', 'path', 'region เช่น sgp1, nyc3'),
    'linode': ('Akamai / Linode', 'https://{region}.linodeobjects.com', 'ap-south-1', 'path', 'region เช่น ap-south-1'),
    'aws': ('AWS S3 (บัญชีอื่น)', 'https://s3.{region}.amazonaws.com', 'ap-southeast-1', 'virtual', 'region เช่น ap-southeast-1'),
    'huawei': ('Huawei OBS', 'https://obs.{region}.myhuaweicloud.com', 'ap-southeast-2', 'virtual',
               'region เช่น ap-southeast-2 (กรุงเทพฯ), ap-southeast-3 (สิงคโปร์)'),
    'idrive': ('IDrive e2 (บัญชีอื่น)', 'https://xxxx.idrivee2-00.com', 'us-east-1', 'path', 'ใส่ endpoint จากหน้า IDrive e2'),
    'custom': ('S3-compatible อื่น ๆ (MinIO ฯลฯ)', 'https://', 'us-east-1', 'path', 'ใส่ endpoint ของผู้ให้บริการ'),
}

ID_RE = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,28}[a-z0-9])?$')
REGION_RE = re.compile(r'^[A-Za-z0-9-]{1,40}$')
HOST_RE = re.compile(r'^(?=.{1,253}$)([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}(:[0-9]{1,5})?$')
KEY_RE = re.compile(r'^[A-Za-z0-9/+=._-]+$')


class ProviderError(ValueError):
    """A provider setting that cannot be stored."""


def env_names(provider_id):
    base = 'PROVIDER_' + provider_id.upper().replace('-', '_')
    return base + '_ACCESS_KEY_ID', base + '_SECRET_ACCESS_KEY', base + '_SESSION_TOKEN'


def providers(config):
    """The providers list of a config (only well-formed entries)."""
    return [p for p in (config or {}).get('providers') or [] if isinstance(p, dict) and ID_RE.match(str(p.get('id', '')))]


def clean_endpoint(value):
    value = (value or '').strip().rstrip('/')
    if 'ACCOUNT_ID' in value or 'xxxx' in value:
        raise ProviderError('แก้ endpoint ให้เป็นค่าจริงก่อน (ยังมี ACCOUNT_ID หรือ xxxx)')
    parts = urllib.parse.urlsplit(value)
    if parts.scheme != 'https' or not HOST_RE.match(parts.netloc or '') or parts.path or parts.query or parts.fragment:
        raise ProviderError('endpoint ต้องเป็น https://ชื่อโฮสต์ (ไม่มี path) เช่น https://s3.ap-southeast-1.wasabisys.com')
    return value


def clean(fields, existing_ids=()):
    """Validate one provider from the web form (dict of strings). Returns the provider dict without secrets."""
    pid = (fields.get('id') or '').strip().lower()
    if not ID_RE.match(pid):
        raise ProviderError('รหัสผู้ให้บริการใช้ได้เฉพาะ a-z 0-9 และ - (ยาวไม่เกิน 30 ตัว) เช่น wasabi-1')
    if pid in existing_ids:
        raise ProviderError(f'มีรหัส {pid} อยู่แล้ว')
    preset = fields.get('preset') if fields.get('preset') in PRESETS else 'custom'
    service = fields.get('service')
    if service not in SERVICES:
        raise ProviderError('เลือกกลุ่มลูกค้าที่จะตรวจ')
    region = (fields.get('region') or '').strip() or PRESETS[preset][2]
    if not REGION_RE.match(region):
        raise ProviderError('region ใช้ได้เฉพาะ A-Z a-z 0-9 และ -')
    label = ' '.join((fields.get('label') or '').split())[:40] or PRESETS[preset][0]
    if any(c in label for c in '<>"\'&:'):
        raise ProviderError('ชื่อที่แสดงห้ามมีอักขระ < > " \' & :')
    url_style = fields.get('url_style') if fields.get('url_style') in ('path', 'virtual') else PRESETS[preset][3]
    return {'id': pid, 'label': label, 'preset': preset, 'service': service,
            'endpoint': clean_endpoint(fields.get('endpoint')), 'region': region, 'url_style': url_style,
            'enabled': bool(fields.get('enabled')), 'buckets': {}}


def has_keys(provider, env):
    access, secret, _ = env_names(provider['id'])
    return bool(env.get(access) and env.get(secret))


def as_target(provider, folder=None):
    """The provider in the shape of a targets.<service> entry, for the checker."""
    access, secret, token = env_names(provider['id'])
    target = {'endpoint': provider['endpoint'], 'region': provider['region'],
              'url_style': provider.get('url_style', 'path'), 'access_key_env': access, 'secret_key_env': secret,
              'session_token_env': token, 'buckets': provider.get('buckets') or {},
              'storage_label': provider.get('label') or provider['id'], 'provider_id': provider['id']}
    if folder is not None:
        target['folder'] = folder
    return target


def set_keys(provider_id, config_path=None, ask=getpass.getpass, out=sys.stdout):
    """Ask for a provider's keys (hidden) and store them in auto-check.env (mode 600)."""
    config = cloud_settings.load_config(config_path)
    match = [p for p in providers(config) if p['id'] == provider_id]
    if not match:
        known = ', '.join(p['id'] for p in providers(config)) or 'ยังไม่มี — เพิ่มที่หน้าตั้งค่าก่อน'
        print(f'ไม่พบผู้ให้บริการ {provider_id} (มี: {known})', file=out)
        return 1
    provider = match[0]
    print(f'{provider["label"]} ({provider["id"]}) · {provider["endpoint"]}', file=out)
    print('ใส่คีย์แบบอ่านอย่างเดียว (List/Read) — ไม่แสดงขณะพิมพ์, กด Enter ที่ Token ถ้าไม่มี', file=out)
    values = []
    for prompt, required in (('Access Key ID: ', True), ('Secret Access Key: ', True), ('Session Token: ', False)):
        value = ask(prompt).strip()
        if (required and not value) or (value and not KEY_RE.match(value)):
            print('คีย์ว่างหรือมีอักขระที่ใช้ไม่ได้ — ไม่ได้บันทึก', file=out)
            return 1
        values.append(value)
    env_path = None if config_path is None else Path(config_path).parent / 'auto-check.env'
    cloud_settings.write_env(dict(zip(env_names(provider_id), values)), env_path)
    print('บันทึกคีย์แล้ว (auto-check.env, mode 600) — กด "ทดสอบการเชื่อมต่อ" ที่หน้าตั้งค่าได้เลย', file=out)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Keys for other S3-compatible providers (stored in auto-check.env)')
    parser.add_argument('--keys', metavar='PROVIDER_ID', required=True, help='ask for and store this provider\'s keys')
    args = parser.parse_args(argv)
    return set_keys(args.keys.strip().lower())


if __name__ == '__main__':
    sys.exit(main())
