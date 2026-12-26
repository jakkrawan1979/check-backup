"""Notifications for the automatic backup check: Discord webhook and/or e-mail (SMTP). Standard library only.

Settings live in ``auto_check.json`` under ``notify`` (no secrets there); the Discord webhook URL and the
SMTP password are read from environment variables (``auto-check.env``):

    "notify": {
      "when": "problems",                       # "problems" (fail or error only) or "always"
      "discord": {"webhook_env": "DISCORD_WEBHOOK_URL"},
      "email": {"host": "smtp.gmail.com", "port": 587, "security": "starttls",   # starttls | ssl | none
                "from": "cloud-check@example.com", "to": ["ops@example.com"],
                "user_env": "SMTP_USER", "password_env": "SMTP_PASSWORD"}
    }

A channel is used only when it is configured (webhook URL present / host and recipients set).
A failing notification never changes the check results; it is reported on stderr.
"""
import json
import smtplib
import ssl
import sys
import urllib.error
import urllib.request
from email.message import EmailMessage

MONTHS = ('ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.')
LABELS = {'cloud-server': 'Cloud-Server', 'cloud-backup': 'Cloud-Backup'}
DISCORD_LIMIT = 1900          # Discord allows 2000 characters per message
WARNING = '⚠'                 # marks a passed row that still needs a look
MAX_LINES = 60                # failures listed per service before "… and N more"
WEBHOOK_HOSTS = ('https://discord.com/api/webhooks/', 'https://discordapp.com/api/webhooks/',
                 'https://ptb.discord.com/api/webhooks/', 'https://canary.discord.com/api/webhooks/')


def thai_day(iso):
    y, m, d = (int(x) for x in iso.split('-'))
    return f'{d} {MONTHS[m - 1]} {y + 543}'


def summarize(day, results):
    """(subject, text, has_problem) from [(service, rows, error)]; rows are (serial, company, status, text)."""
    lines, failed_total, problem, warned_total = [], 0, False, 0
    for service, rows, error in results:
        passed = sum(r[2] == 'pass' for r in rows)
        failed = [r for r in rows if r[2] != 'pass']
        failed_total += len(failed)
        mark = '✅' if not failed and not error else '❌'
        lines.append(f'{mark} {LABELS.get(service, service)}: ผ่าน {passed}/{len(rows)}'
                     + (f' — ตรวจไม่ครบ: {error}' if error else ''))
        for serial, company, _status, text in failed[:MAX_LINES]:
            lines.append(f'   • {serial} {company}: {text}')
        if len(failed) > MAX_LINES:
            lines.append(f'   … และอีก {len(failed) - MAX_LINES} ราย')
        warned = [r for r in rows if r[2] == 'pass' and WARNING in r[3]]
        warned_total += len(warned)
        for serial, company, _status, text in warned[:MAX_LINES]:
            lines.append(f'   {WARNING} {serial} {company}: {text[text.index(WARNING) + 1:].strip()}')
        problem = problem or bool(failed or error or warned)
    if not results:
        lines.append('ไม่มีบริการที่ตั้งค่าไว้')
    head = f'ผลตรวจสำรองข้อมูล Cloud ประจำวันที่ {thai_day(day)}'
    if any(e for _, _, e in results):
        status = 'ตรวจไม่ครบ'
    elif failed_total:
        status = f'ไม่ผ่าน {failed_total} ราย'
    else:
        status = 'ผ่านครบทุกราย'
    if warned_total:
        status += f' · ควรตรวจ {warned_total} ราย'
    return f'[Cloud Check] {thai_day(day)}: {status}', head + '\n' + '\n'.join(lines), problem


def _chunks(text, limit=DISCORD_LIMIT):
    out, cur = [], ''
    for line in text.split('\n'):
        line = line[:limit]
        if len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = ''
        cur += ('\n' if cur else '') + line
    if cur:
        out.append(cur)
    return out


def send_discord(url, text, opener=None):
    if not url.startswith(WEBHOOK_HOSTS):
        raise ValueError('Discord webhook URL ต้องขึ้นต้นด้วย https://discord.com/api/webhooks/')
    open_ = opener or urllib.request.urlopen
    for part in _chunks(text):
        body = json.dumps({'username': 'Cloud Check', 'content': part,
                           'allowed_mentions': {'parse': []}}).encode('utf-8')
        request = urllib.request.Request(url, data=body, method='POST', headers={
            'Content-Type': 'application/json', 'User-Agent': 'CloudCheck-Notifier/1.0'})
        try:
            with open_(request, timeout=20) as response:
                response.read()
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f'Discord ตอบ HTTP {exc.code}') from None
        except (urllib.error.URLError, OSError) as exc:
            raise RuntimeError(f'ติดต่อ Discord ไม่ได้ ({getattr(exc, "reason", exc)})') from None


def send_email(cfg, subject, text, environ, smtp_factory=None):
    to = cfg.get('to') or []
    if isinstance(to, str):
        to = [a.strip() for a in to.split(',') if a.strip()]
    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = cfg.get('from') or environ.get(cfg.get('user_env', ''), '') or 'cloud-check@localhost'
    message['To'] = ', '.join(to)
    message.set_content(text)
    security = cfg.get('security', 'starttls')
    port = int(cfg.get('port') or (465 if security == 'ssl' else 587 if security == 'starttls' else 25))
    host = cfg['host']
    if smtp_factory:
        smtp = smtp_factory(host, port, security)
    elif security == 'ssl':
        smtp = smtplib.SMTP_SSL(host, port, timeout=30, context=ssl.create_default_context())
    else:
        smtp = smtplib.SMTP(host, port, timeout=30)
    try:
        if security == 'starttls':
            smtp.starttls(context=ssl.create_default_context())
        user, password = environ.get(cfg.get('user_env', '')), environ.get(cfg.get('password_env', ''))
        if user and password:
            smtp.login(user, password)
        smtp.send_message(message)
    finally:
        try:
            smtp.quit()
        except Exception:
            pass


def channels(notify, environ):
    """Which channels are configured: list of 'discord' / 'email'."""
    out = []
    discord = notify.get('discord') or {}
    if environ.get(discord.get('webhook_env', 'DISCORD_WEBHOOK_URL')):
        out.append('discord')
    email = notify.get('email') or {}
    if email.get('host') and email.get('to'):
        out.append('email')
    return out


def notify(config, day, results, environ, force=False, opener=None, smtp_factory=None, err=sys.stderr):
    """Send the summary to every configured channel. Returns the list of channels that were sent."""
    settings = config.get('notify') or {}
    subject, text, problem = summarize(day, results)
    if not force and settings.get('when', 'problems') != 'always' and not problem:
        return []
    return announce(config, subject, text, environ, opener, smtp_factory, err)


def announce(config, subject, text, environ, opener=None, smtp_factory=None, err=sys.stderr):
    """Send one free-text message (e.g. a deploy notice) to every configured channel."""
    settings = config.get('notify') or {}
    sent = []
    for channel in channels(settings, environ):
        try:
            if channel == 'discord':
                url = environ[(settings.get('discord') or {}).get('webhook_env', 'DISCORD_WEBHOOK_URL')]
                send_discord(url, text, opener)
            else:
                send_email(settings['email'], subject, text, environ, smtp_factory)
            sent.append(channel)
        except Exception as exc:              # noqa: BLE001 - never let a notification break the check
            print(f'แจ้งเตือนทาง {channel} ไม่สำเร็จ: {exc}', file=err)
    return sent


def main(argv=None):
    """python3 cloud_notify.py --config auto_check.json --subject "..." < message.txt"""
    import argparse
    import os
    parser = argparse.ArgumentParser(description='send a message to the configured Discord / e-mail channels')
    parser.add_argument('--config', default='auto_check.json')
    parser.add_argument('--subject', default='Cloud Check')
    args = parser.parse_args(argv)
    try:
        with open(args.config, encoding='utf-8') as f:
            config = json.load(f)
    except (OSError, ValueError) as exc:
        print(f'อ่าน {args.config} ไม่ได้: {exc}', file=sys.stderr)
        return 2
    text = sys.stdin.read().strip() or args.subject
    sent = announce(config, args.subject, text, os.environ)
    print('ส่งแล้ว: ' + (', '.join(sent) if sent else 'ไม่มีช่องทางที่ตั้งค่าไว้'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
