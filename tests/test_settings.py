"""Settings page (schedule, Discord, e-mail), the 5-minute scheduled runner and the daily in-page alerts."""
import json
import os
import re
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix='cloud-settings-test-'))
os.environ.setdefault('CLOUD_CHECK_DATA_DIR', str(TMP / 'history'))
os.environ.setdefault('CLOUD_CHECK_DB', str(TMP / 'jobs.sqlite3'))
sys.path[:0] = [str(ROOT)]

import cloud_alerts  # noqa: E402
import cloud_auto_check  # noqa: E402
import cloud_check_web  # noqa: E402
import cloud_job_web  # noqa: E402
import cloud_notify  # noqa: E402
import cloud_settings  # noqa: E402

BKK = timezone(timedelta(hours=7))
HOOK = 'https://discord.com/api/webhooks/123/SECRETabc_DEF'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ScheduleTest(unittest.TestCase):
    def at(self, text):
        return datetime.fromisoformat(text).replace(tzinfo=BKK)

    def test_due_within_catch_up_and_not_done(self):
        times = ['06:15', '18:00']
        self.assertEqual(cloud_settings.due(times, self.at('2026-12-11 06:14'), set()), [])
        self.assertEqual(cloud_settings.due(times, self.at('2026-12-11 06:15'), set()), ['2026-12-11 06:15'])
        self.assertEqual(cloud_settings.due(times, self.at('2026-12-11 06:20'), {'2026-12-11 06:15'}), [])
        self.assertEqual(cloud_settings.due(times, self.at('2026-12-11 12:16'), set()), [])      # > 6 h late
        # after the evening slot, within the catch-up window
        self.assertEqual(cloud_settings.due(times, self.at('2026-12-11 23:30'), set()), ['2026-12-11 18:00'])

    def test_next_run(self):
        times = ['06:15', '18:00']
        self.assertEqual(cloud_settings.next_run(times, self.at('2026-12-11 07:00')), self.at('2026-12-11 18:00'))
        self.assertEqual(cloud_settings.next_run(times, self.at('2026-12-11 19:00')), self.at('2026-12-12 06:15'))

    def test_clean_values(self):
        self.assertEqual(cloud_settings.clean_times(['18:00', '', '06:15', '06:15']), ['06:15', '18:00'])
        for bad in (['25:00'], [''], ['01:00', '02:00', '03:00', '04:00', '05:00']):
            with self.assertRaises(cloud_settings.SettingsError):
                cloud_settings.clean_times(bad)
        self.assertEqual(cloud_settings.clean_webhook(HOOK), HOOK)
        with self.assertRaises(cloud_settings.SettingsError):
            cloud_settings.clean_webhook('https://evil.example/api/webhooks/1/x')

    def test_write_env_keeps_other_keys_and_mode(self):
        path = TMP / 'env-test.env'
        path.write_text("AWS_ACCESS_KEY_ID='AKIA'\n# note\nSMTP_USER='old'\n", encoding='utf-8')
        cloud_settings.write_env({'SMTP_USER': 'new@example.com', 'DISCORD_WEBHOOK_URL': HOOK}, path)
        self.assertEqual(cloud_settings.read_env(path),
                         {'AWS_ACCESS_KEY_ID': 'AKIA', 'SMTP_USER': 'new@example.com', 'DISCORD_WEBHOOK_URL': HOOK})
        self.assertIn('# note', path.read_text(encoding='utf-8'))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        for bad in ("it's", 'a\nB=1'):
            with self.assertRaises(cloud_settings.SettingsError):
                cloud_settings.write_env({'SMTP_PASSWORD': bad}, path)


class ScheduledRunTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=TMP))
        self.config = self.dir / 'auto_check.json'
        self.config.write_text(json.dumps({'schedule': ['06:15'], 'targets': {}}), encoding='utf-8')

    def main(self, now):
        fake = mock.MagicMock(wraps=datetime)
        fake.now.return_value = now
        with mock.patch.object(cloud_auto_check, 'datetime', fake), \
                mock.patch.object(cloud_auto_check, 'run', return_value=0) as run, \
                mock.patch.object(cloud_auto_check, 'load_config', return_value={}):
            code = cloud_auto_check.main(['db', '--config', str(self.config), '--scheduled'])
        return code, run.call_count

    def test_first_tick_seeds_then_runs_once_per_slot(self):
        due = datetime(2026, 12, 11, 6, 20, tzinfo=BKK)
        self.assertEqual(self.main(due), (0, 0))                       # fresh install: no surprise run
        self.assertNotIn('last_run', cloud_settings.read_state(self.config))
        self.assertEqual(self.main(datetime(2026, 12, 12, 6, 15, tzinfo=BKK)), (0, 1))
        self.assertEqual(self.main(datetime(2026, 12, 12, 6, 20, tzinfo=BKK)), (0, 0))   # same slot: not again
        state = cloud_settings.read_state(self.config)
        self.assertIn('2026-12-12 06:15', state['done'])
        self.assertIn('last_run', state)

    def test_not_due_does_nothing(self):
        cloud_settings.mark_done([], self.config, ran=False)
        self.assertEqual(self.main(datetime(2026, 12, 11, 13, 0, tzinfo=BKK)), (0, 0))


def history(day, service, failed=0, state='complete', error=None):
    rows = [{'serial': f'S{i}', 'name': f'Customer {i}', 'status': 'fail' if i < failed else 'pass'} for i in range(5)]
    return {'service': service, 'data_date': day, 'state': state, 'error': error,
            'total': 5, 'passed': 5 - failed, 'failed': failed, 'rows': rows}


class AlertsTest(unittest.TestCase):
    def test_daily_alert_levels(self):
        today = date(2026, 12, 11)
        docs = {('2026-12-10', 'cloud-server'): history('2026-12-10', 'cloud-server', failed=2),
                ('2026-12-10', 'cloud-backup'): history('2026-12-10', 'cloud-backup'),
                ('2026-12-09', 'cloud-server'): history('2026-12-09', 'cloud-server'),
                ('2026-12-09', 'cloud-backup'): history('2026-12-09', 'cloud-backup'),
                ('2026-12-07', 'cloud-server'): history('2026-12-07', 'cloud-server', state='incomplete',
                                                        error='403 InvalidAccessKeyId'),
                ('2026-12-07', 'cloud-backup'): history('2026-12-07', 'cloud-backup')}
        alerts = cloud_alerts.daily_alerts(today, read=lambda s, d: docs.get((d, s)))
        self.assertEqual([a['day'].isoformat() for a in alerts], ['2026-12-10', '2026-12-09', '2026-12-08', '2026-12-07'])
        self.assertEqual([a['level'] for a in alerts], ['bad', 'ok', 'warn', 'bad'])
        self.assertEqual(alerts[0]['title'], 'ไม่ผ่าน 2 ราย')
        self.assertIn('S0 Customer 0', alerts[0]['lines'][0])
        self.assertIn('403 InvalidAccessKeyId', alerts[3]['lines'][0])
        self.assertEqual(cloud_alerts.daily_alerts(today, read=lambda s, d: None), [])   # fresh install: quiet

    def test_alert_for_a_backup_smaller_than_usual(self):
        doc = history('2026-12-10', 'cloud-server')
        doc['rows'][1]['detail'] = '5 MB · ⚠ ได้น้อยกว่าปกติ: 1 ไฟล์'
        docs = {('2026-12-10', 'cloud-server'): doc,
                ('2026-12-10', 'cloud-backup'): history('2026-12-10', 'cloud-backup')}
        alert = cloud_alerts.daily_alerts(date(2026, 12, 11), read=lambda s, d: docs.get((d, s)))[0]
        self.assertEqual((alert['level'], alert['title']), ('warn', 'ผ่านครบ แต่ควรตรวจ 1 ราย'))
        self.assertIn('S1 Customer 1', ' '.join(alert['lines']))

    def test_bell_escapes_text(self):
        alert = {'day': date(2026, 12, 10), 'level': 'bad', 'title': 'x', 'lines': ['<script>x</script>'],
                 'key': '2026-12-10:bad:abc'}
        html = cloud_alerts.bell(date(2026, 12, 11), str, '<svg></svg>', [alert])
        self.assertNotIn('<script>', html)
        self.assertIn('href="/?date=2026-12-10#attention"', html)
        self.assertIn('data-alert-badge', html)


class SettingsWebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(dir=TMP))
        cls.patches = [mock.patch.object(cloud_settings, 'CONFIG', cls.dir / 'auto_check.json'),
                       mock.patch.object(cloud_settings, 'ENV_FILE', cls.dir / 'auto-check.env')]
        for p in cls.patches:
            p.start()
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), cloud_check_web.Handler)
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}'
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.opener = urllib.request.build_opener(NoRedirect)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        for p in cls.patches:
            p.stop()

    def setUp(self):
        cloud_settings.CONFIG.write_text(json.dumps({'schedule': ['06:15'], 'targets': {'cloud-server': {}, 'cloud-backup': {}}}),
                                         encoding='utf-8')
        cloud_settings.ENV_FILE.write_text("AWS_ACCESS_KEY_ID='AKIAKEEP'\nAWS_SECRET_ACCESS_KEY='KEEPSECRET'\n",
                                           encoding='utf-8')
        os.chmod(cloud_settings.ENV_FILE, 0o600)

    def request(self, path, fields=None, origin=None):
        data = urllib.parse.urlencode(fields, doseq=True).encode() if fields is not None else None
        req = urllib.request.Request(self.base + path, data=data, method='POST' if data is not None else 'GET')
        if origin:
            req.add_header('Origin', origin)
        try:
            with self.opener.open(req) as r:
                return r.status, r.headers, r.read().decode('utf-8')
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode('utf-8')

    def form(self, **extra):
        fields = {'token': cloud_job_web.TOKEN, 'time': ['06:15', '18:00', '', ''], 'when': 'always',
                  'discord_url': HOOK, 'smtp_host': 'smtp.example.com', 'smtp_port': '587',
                  'smtp_security': 'starttls', 'smtp_user': 'me@example.com', 'smtp_password': 'pw secret',
                  'smtp_from': 'Cloud Check <me@example.com>', 'smtp_to': 'ops@example.com', 'action': 'save'}
        fields.update(extra)
        return fields

    def test_save_then_secrets_are_write_only(self):
        status, headers, _ = self.request('/settings', self.form(), origin=self.base)
        self.assertEqual(status, 303)
        self.assertRegex(headers['Location'], r'^/\?notice=[A-Za-z0-9_-]+#settings$')
        config = json.loads(cloud_settings.CONFIG.read_text(encoding='utf-8'))
        self.assertEqual(config['schedule'], ['06:15', '18:00'])
        self.assertEqual(config['notify']['when'], 'always')
        self.assertEqual(config['notify']['email']['to'], ['ops@example.com'])
        env = cloud_settings.read_env()
        self.assertEqual((env['AWS_SECRET_ACCESS_KEY'], env['DISCORD_WEBHOOK_URL'], env['SMTP_PASSWORD']),
                         ('KEEPSECRET', HOOK, 'pw secret'))
        self.assertEqual(stat.S_IMODE(cloud_settings.ENV_FILE.stat().st_mode), 0o600)
        _, _, page = self.request(headers['Location'].split('#')[0])
        self.assertIn('บันทึกการตั้งค่าแล้ว', page)
        for secret in ('SECRETabc', 'pw secret', 'KEEPSECRET', 'AKIAKEEP'):
            self.assertNotIn(secret, page)
        # blank secret fields keep the stored values
        self.request('/settings', self.form(discord_url='', smtp_password=''), origin=self.base)
        env = cloud_settings.read_env()
        self.assertEqual((env['DISCORD_WEBHOOK_URL'], env['SMTP_PASSWORD']), (HOOK, 'pw secret'))
        # the clear box removes the hook
        self.request('/settings', self.form(discord_url='', discord_clear='1'), origin=self.base)
        self.assertEqual(cloud_settings.read_env()['DISCORD_WEBHOOK_URL'], '')

    def test_try_a_channel_before_saving(self):
        before = (cloud_settings.CONFIG.read_text(), cloud_settings.ENV_FILE.read_text())

        def attempt(channel, **change):
            status, _, body = self.request('/settings', self.form(action='testchannel', channel=channel, **change))
            self.assertEqual(status, 200)
            return json.loads(body)

        with mock.patch.object(cloud_notify, 'send_discord') as discord, \
                mock.patch.object(cloud_notify, 'send_email') as email:
            result = attempt('discord', smtp_host='not a host')          # e-mail mistakes do not matter here
            self.assertTrue(result['ok'], result)
            self.assertEqual(discord.call_args[0][0], HOOK)
            self.assertFalse(email.called)
            result = attempt('email', discord_url='')
            self.assertTrue(result['ok'], result)
            self.assertEqual(email.call_args[0][0]['to'], ['ops@example.com'])
            self.assertEqual(email.call_args[0][3]['SMTP_PASSWORD'], 'pw secret')
            self.assertEqual(discord.call_count, 1)
            for channel, change in (('discord', {'discord_url': ''}), ('email', {'smtp_host': ''}), ('sms', {})):
                self.assertFalse(attempt(channel, **change)['ok'], (channel, change))
            email.side_effect = OSError('connection refused')
            result = attempt('email')
            self.assertFalse(result['ok'])
            self.assertIn('connection refused', result['text'])
            self.assertNotIn('pw secret', result['text'])
        self.assertEqual((cloud_settings.CONFIG.read_text(), cloud_settings.ENV_FILE.read_text()), before)
        # a saved password is not tried against another server
        self.request('/settings', self.form())
        with mock.patch.object(cloud_notify, 'send_email') as email:
            result = attempt('email', smtp_password='', smtp_host='other.example.net')
        self.assertFalse(result['ok'])
        self.assertFalse(email.called)
        page = self.request('/')[2]
        self.assertIn('data-notify-test="discord"', page)
        self.assertIn('data-notify-test="email"', page)

    def test_saved_smtp_password_is_not_sent_to_a_new_server(self):
        self.assertEqual(self.request('/settings', self.form())[0], 303)
        before = (cloud_settings.CONFIG.read_text(), cloud_settings.ENV_FILE.read_text())
        for change in ({'smtp_host': 'other.example.net'}, {'smtp_port': '2525'}, {'smtp_security': 'none'}):
            status, _, body = self.request('/settings', self.form(smtp_password='', **change))
            self.assertEqual(status, 400, change)
            self.assertIn('ใส่ SMTP password อีกครั้ง', body)
            self.assertEqual((cloud_settings.CONFIG.read_text(), cloud_settings.ENV_FILE.read_text()), before)
        # same server: blank keeps it; new server with the password typed again: accepted
        self.assertEqual(self.request('/settings', self.form(smtp_password='', smtp_to='b@example.com'))[0], 303)
        self.assertEqual(cloud_settings.read_env()['SMTP_PASSWORD'], 'pw secret')
        self.assertEqual(self.request('/settings', self.form(smtp_host='other.example.net', smtp_password='new'))[0], 303)
        self.assertEqual(cloud_settings.read_env()['SMTP_PASSWORD'], 'new')
        # e-mail switched off, then on again for another server: the stored password is not reused
        self.assertEqual(self.request('/settings', self.form(smtp_host='', smtp_password=''))[0], 303)
        status, _, _ = self.request('/settings', self.form(smtp_host='third.example.net', smtp_password=''))
        self.assertEqual(status, 400)

    def test_record_ledger_switch(self):
        _, _, page = self.request('/')
        self.assertEqual(len(re.findall(r'name="record" value="cloud-(server|backup)" checked', page)), 2)
        self.request('/settings', self.form(record_form='1', record=['cloud-server']), origin=self.base)
        targets = json.loads(cloud_settings.CONFIG.read_text(encoding='utf-8'))['targets']
        self.assertEqual((targets['cloud-server']['record_ledger'], targets['cloud-backup']['record_ledger']),
                         (True, False))
        _, _, page = self.request('/')
        self.assertIn('name="record" value="cloud-backup">', page)

    def test_checked_folder_setting(self):
        _, _, page = self.request('/')
        self.assertIn('name="folder_cloud-backup" maxlength="100" value="$BACKUP"', page)    # IDrive default
        self.assertIn('name="folder_cloud-server" maxlength="100" value=""', page)
        self.request('/settings', self.form(**{'folder_form': '1', 'folder_cloud-backup': '/data/$BACKUP/',
                                               'folder_cloud-server': ''}), origin=self.base)
        targets = json.loads(cloud_settings.CONFIG.read_text(encoding='utf-8'))['targets']
        self.assertEqual((targets['cloud-backup']['folder'], targets['cloud-server']['folder']), ('data/$BACKUP', ''))
        before = cloud_settings.CONFIG.read_text(encoding='utf-8')
        status, _, body = self.request('/settings', self.form(**{'folder_form': '1', 'folder_cloud-backup': '../x'}),
                                       origin=self.base)
        self.assertEqual(status, 400)
        self.assertIn('ใช้ไม่ได้', body)
        self.assertEqual(cloud_settings.CONFIG.read_text(encoding='utf-8'), before)

    def test_rejections(self):
        before = cloud_settings.CONFIG.read_text(encoding='utf-8')
        cases = [(self.form(token='stale'), self.base, 'โหลดหน้าใหม่'),
                 (self.form(), 'https://evil.example', 'ไม่ได้มาจากหน้านี้'),
                 (self.form(time=['26:00']), self.base, '26:00'),
                 (self.form(smtp_to='not-an-email'), self.base, 'not-an-email'),
                 (self.form(discord_url='https://evil.example/x'), self.base, 'Discord')]
        for fields, origin, words in cases:
            status, _, body = self.request('/settings', fields, origin=origin)
            self.assertEqual(status, 400, words)
            self.assertIn(words, body)
        self.assertEqual(cloud_settings.CONFIG.read_text(encoding='utf-8'), before)

    def test_page_has_settings_form_and_bell(self):
        status, _, page = self.request('/')
        self.assertEqual(status, 200)
        self.assertIn('id="settings"', page)
        self.assertEqual(len(re.findall(r'<input type="time" name="time"', page)), cloud_settings.MAX_TIMES)
        self.assertIn('data-alerts', page)
        self.assertIn('id="alert-toast"', page)


if __name__ == '__main__':
    unittest.main()
