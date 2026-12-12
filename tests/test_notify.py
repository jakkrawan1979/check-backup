"""Tests for Discord / e-mail notifications (no network: the opener and SMTP client are fakes)."""
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cloud_notify as cn  # noqa: E402

HOOK = 'https://discord.com/api/webhooks/123/abc'
DAY = '2026-12-10'


class FakeResponse:
    def __init__(self):
        pass

    def read(self):
        return b''

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Opener:
    def __init__(self):
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        return FakeResponse()


class FakeSMTP:
    instances = []

    def __init__(self, host, port, security):
        self.host, self.port, self.security = host, port, security
        self.calls, self.messages = [], []
        FakeSMTP.instances.append(self)

    def starttls(self, context=None):
        self.calls.append('starttls')

    def login(self, user, password):
        self.calls.append(('login', user, password))

    def send_message(self, message):
        self.messages.append(message)

    def quit(self):
        self.calls.append('quit')


def results(failed=1, error=None):
    rows = [('12-0001', 'บริษัท ก', 'pass', 'ok')] + [
        (f'12-{i:04d}', f'บริษัท {i}', 'fail', 'ไฟล์ล่าสุดเก่ากว่า 3 วัน') for i in range(2, 2 + failed)]
    return [('cloud-server', rows, error), ('cloud-backup', [('B-1', 'ร้าน ข', 'pass', 'ok')], None)]


class NotifyTest(unittest.TestCase):
    def setUp(self):
        FakeSMTP.instances.clear()
        self.config = {'notify': {
            'when': 'problems',
            'discord': {'webhook_env': 'HOOK'},
            'email': {'host': 'smtp.example.com', 'port': 587, 'security': 'starttls', 'from': 'cc@example.com',
                      'to': ['ops@example.com', 'boss@example.com'], 'user_env': 'SMTP_USER',
                      'password_env': 'SMTP_PASSWORD'}}}
        self.env = {'HOOK': HOOK, 'SMTP_USER': 'cc@example.com', 'SMTP_PASSWORD': 'pw'}

    def test_summary_lists_failures(self):
        subject, text, problem = cn.summarize(DAY, results(2))
        self.assertTrue(problem)
        self.assertEqual(subject, '[Cloud Check] 10 ธ.ค. 2569: ไม่ผ่าน 2 ราย')
        self.assertIn('❌ Cloud-Server: ผ่าน 1/3', text)
        self.assertIn('✅ Cloud-Backup: ผ่าน 1/1', text)
        self.assertIn('• 12-0002 บริษัท 2: ไฟล์ล่าสุดเก่ากว่า 3 วัน', text)
        subject, _, problem = cn.summarize(DAY, results(0))
        self.assertFalse(problem)
        self.assertIn('ผ่านครบทุกราย', subject)
        subject, text, problem = cn.summarize(DAY, results(0, error='HTTP 403 InvalidAccessKeyId'))
        self.assertTrue(problem)
        self.assertIn('ตรวจไม่ครบ', subject)

    def test_sends_to_both_channels_when_there_is_a_problem(self):
        opener = Opener()
        sent = cn.notify(self.config, DAY, results(1), self.env, opener=opener, smtp_factory=FakeSMTP)
        self.assertEqual(sent, ['discord', 'email'])
        body = json.loads(opener.requests[0].data)
        self.assertIn('12-0002', body['content'])
        self.assertEqual(body['allowed_mentions'], {'parse': []})        # never pings @everyone
        self.assertEqual(opener.requests[0].full_url, HOOK)
        smtp = FakeSMTP.instances[0]
        self.assertEqual((smtp.host, smtp.port), ('smtp.example.com', 587))
        self.assertEqual(smtp.calls, ['starttls', ('login', 'cc@example.com', 'pw'), 'quit'])
        message = smtp.messages[0]
        self.assertEqual(message['To'], 'ops@example.com, boss@example.com')
        self.assertIn('ไม่ผ่าน 1 ราย', message['Subject'])

    def test_problems_only_skips_clean_runs_but_always_sends(self):
        opener = Opener()
        self.assertEqual(cn.notify(self.config, DAY, results(0), self.env, opener=opener, smtp_factory=FakeSMTP), [])
        self.assertEqual(opener.requests, [])
        self.config['notify']['when'] = 'always'
        self.assertEqual(cn.notify(self.config, DAY, results(0), self.env, opener=opener, smtp_factory=FakeSMTP),
                         ['discord', 'email'])

    def test_long_discord_message_is_split(self):
        opener = Opener()
        cn.notify({'notify': {'discord': {'webhook_env': 'HOOK'}}}, DAY, results(55), self.env, opener=opener)
        parts = [json.loads(r.data)['content'] for r in opener.requests]
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 2000 for p in parts))
        self.assertIn('12-0056', '\n'.join(parts))

    def test_unconfigured_channels_and_failures_never_raise(self):
        self.assertEqual(cn.channels({}, {}), [])
        err = io.StringIO()

        def broken(request, timeout=None):
            raise OSError('network down')
        sent = cn.notify({'notify': {'discord': {'webhook_env': 'HOOK'}}}, DAY, results(1), self.env,
                         opener=broken, err=err)
        self.assertEqual(sent, [])
        self.assertIn('ติดต่อ Discord ไม่ได้', err.getvalue())

    def test_announce_sends_free_text_whatever_when_says(self):
        opener = Opener()
        sent = cn.announce(self.config, 'Cloud Check: อัปเดตแล้ว', 'เวอร์ชัน abc1234', self.env,
                           opener=opener, smtp_factory=FakeSMTP)
        self.assertEqual(sent, ['discord', 'email'])
        self.assertIn('abc1234', json.loads(opener.requests[0].data)['content'])
        self.assertEqual(FakeSMTP.instances[0].messages[0]['Subject'], 'Cloud Check: อัปเดตแล้ว')
        self.assertEqual(cn.announce({}, 's', 't', {}), [])

    def test_rejects_non_discord_webhook(self):
        err = io.StringIO()
        sent = cn.notify({'notify': {'discord': {'webhook_env': 'HOOK'}}}, DAY, results(1),
                         {'HOOK': 'https://evil.example/hook'}, opener=Opener(), err=err)
        self.assertEqual(sent, [])
        self.assertIn('discord.com/api/webhooks', err.getvalue())


if __name__ == '__main__':
    unittest.main()
