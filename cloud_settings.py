"""Shared settings for the automatic check: auto_check.json (non-secret) and auto-check.env (secrets).

Used by the web page (settings form), setup-auto-check.sh's output and cloud_auto_check.py (schedule).
Standard library only.
"""
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

BKK = timezone(timedelta(hours=7))
HERE = Path(__file__).resolve().parent
CONFIG = Path(os.environ.get('CLOUD_CHECK_AUTO_CONFIG', str(HERE / 'auto_check.json')))
ENV_FILE = Path(os.environ.get('CLOUD_CHECK_AUTO_ENV', str(CONFIG.parent / 'auto-check.env')))
DEFAULT_SCHEDULE = ['06:15']
MAX_TIMES = 4
CATCH_UP = timedelta(hours=6)          # a missed time still runs if the machine was down for less than this

TIME_RE = re.compile(r'^([01][0-9]|2[0-3]):[0-5][0-9]$')
WEBHOOK_RE = re.compile(r'^https://(discord\.com|discordapp\.com|ptb\.discord\.com|canary\.discord\.com)'
                        r'/api/webhooks/[A-Za-z0-9/_-]+$')
HOST_RE = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?)+$')
EMAIL_RE = re.compile(r'^[^@\s<>,;"\']+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')
FROM_RE = re.compile(r'^([^<>\r\n"]{0,60} ?<)?[^@\s<>,;"\']+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}>?$')


class SettingsError(ValueError):
    """Invalid value; the message is shown to the user (Thai)."""


# ---------------------------------------------------------------- files

def _atomic_write(path, text, mode):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_config(path=None):
    """The config dict, or None when the automatic check has not been set up."""
    path = Path(path or CONFIG)
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None


def save_config(config, path=None):
    _atomic_write(path or CONFIG, json.dumps(config, ensure_ascii=False, indent=2) + '\n', 0o644)


def read_env(path=None):
    """KEY=value lines of auto-check.env (single or double quotes removed)."""
    out = {}
    try:
        lines = Path(path or ENV_FILE).read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return out
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '\'"':
            value = value[1:-1]
        out[key.strip()] = value
    return out


def write_env(updates, path=None):
    """Set/replace keys in auto-check.env, keeping every other line; file stays mode 600."""
    path = Path(path or ENV_FILE)
    for key, value in updates.items():
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*', key) or "'" in value or '\n' in value or '\r' in value:
            raise SettingsError('ค่าที่ใส่มีอักขระที่ไม่อนุญาต (เครื่องหมาย \' หรือขึ้นบรรทัดใหม่)')
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        lines = ['# Keys for the automatic backup check. Keep private (mode 600).']
    pending = dict(updates)
    out = []
    for line in lines:
        key = line.split('=', 1)[0].strip() if '=' in line and not line.lstrip().startswith('#') else None
        if key in pending:
            out.append(f"{key}='{pending.pop(key)}'")
        else:
            out.append(line)
    out += [f"{k}='{v}'" for k, v in pending.items()]
    _atomic_write(path, '\n'.join(out) + '\n', 0o600)


# ---------------------------------------------------------------- validation

def clean_times(values):
    times = sorted({v.strip() for v in values if v and v.strip()})
    for t in times:
        if not TIME_RE.match(t):
            raise SettingsError(f'เวลา “{t}” ไม่ถูกต้อง ใช้รูปแบบ ชช:นน เช่น 06:15')
    if not times:
        raise SettingsError('ต้องมีเวลาตรวจอย่างน้อย 1 เวลา')
    if len(times) > MAX_TIMES:
        raise SettingsError(f'กำหนดเวลาได้ไม่เกิน {MAX_TIMES} เวลา')
    return times


def clean_email(host, port, security, sender, to, user, password):
    """Validated e-mail settings dict, or None when host is empty (e-mail off)."""
    host = (host or '').strip()
    if not host:
        return None
    if not HOST_RE.match(host) or len(host) > 253:
        raise SettingsError('ชื่อ SMTP server ไม่ถูกต้อง')
    try:
        port = int(port or (465 if security == 'ssl' else 587))
    except ValueError:
        raise SettingsError('SMTP port ต้องเป็นตัวเลข') from None
    if not 0 < port < 65536:
        raise SettingsError('SMTP port ไม่ถูกต้อง')
    if security not in ('starttls', 'ssl', 'none'):
        raise SettingsError('การเข้ารหัสต้องเป็น starttls, ssl หรือ none')
    recipients = [a.strip() for a in re.split(r'[,;\s]+', to or '') if a.strip()]
    if not recipients:
        raise SettingsError('ใส่อีเมลผู้รับอย่างน้อย 1 อีเมล')
    if len(recipients) > 20:
        raise SettingsError('ผู้รับได้ไม่เกิน 20 อีเมล')
    for address in recipients:
        if not EMAIL_RE.match(address):
            raise SettingsError(f'อีเมลผู้รับ “{address}” ไม่ถูกต้อง')
    sender = (sender or user or '').strip()
    if sender and not FROM_RE.match(sender):
        raise SettingsError('อีเมลผู้ส่ง (From) ไม่ถูกต้อง')
    if len(user or '') > 200 or len(password or '') > 200:
        raise SettingsError('SMTP user หรือ password ยาวเกินไป')
    return {'host': host, 'port': port, 'security': security, 'from': sender, 'to': recipients,
            'user_env': 'SMTP_USER', 'password_env': 'SMTP_PASSWORD'}


def clean_webhook(url):
    url = (url or '').strip()
    if url and not WEBHOOK_RE.match(url):
        raise SettingsError('Discord webhook URL ต้องขึ้นต้นด้วย https://discord.com/api/webhooks/')
    return url


# ---------------------------------------------------------------- schedule

def schedule(config):
    times = (config or {}).get('schedule') or DEFAULT_SCHEDULE
    return [t for t in times if TIME_RE.match(str(t))] or DEFAULT_SCHEDULE


def _slots(times, now):
    local = now.astimezone(BKK)
    for day in (local.date() - timedelta(days=1), local.date()):
        for t in times:
            h, m = map(int, t.split(':'))
            yield datetime(day.year, day.month, day.day, h, m, tzinfo=BKK)


def due(times, now, done):
    """Slots (as 'YYYY-MM-DD HH:MM') whose time has come within CATCH_UP and that have not run yet."""
    out = []
    for slot in _slots(times, now):
        key = f'{slot:%Y-%m-%d %H:%M}'
        if slot <= now.astimezone(BKK) < slot + CATCH_UP and key not in done:
            out.append(key)
    return out


def next_run(times, now):
    local = now.astimezone(BKK)
    future = [s for s in _slots(times, local + timedelta(days=1)) if s > local]
    return min(future) if future else None


def state_path(config_path=None):
    return Path(config_path or CONFIG).parent / '.auto-check-state.json'


def read_state(config_path=None):
    try:
        return json.loads(state_path(config_path).read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return {}


def mark_done(keys, config_path=None, ran_at=None, ran=True):
    """Record slots as handled; ran=False only seeds them (first start) without recording a run."""
    state = read_state(config_path)
    done = (state.get('done') or []) + list(keys)
    state['done'] = done[-50:]
    if ran:
        state['last_run'] = (ran_at or datetime.now(BKK)).isoformat()
    _atomic_write(state_path(config_path), json.dumps(state, ensure_ascii=False), 0o644)
