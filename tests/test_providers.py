"""Other S3-compatible providers: validation, the settings page actions and storing keys on the VM."""
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix='cloud-providers-test-'))
os.environ.setdefault('CLOUD_CHECK_DATA_DIR', str(TMP / 'history'))
os.environ.setdefault('CLOUD_CHECK_DB', str(TMP / 'jobs.sqlite3'))
sys.path[:0] = [str(ROOT)]

import cloud_auto_check  # noqa: E402
import cloud_check_web  # noqa: E402
import cloud_job_web  # noqa: E402
import cloud_providers as cp  # noqa: E402
import cloud_settings  # noqa: E402

GOOD = {'id': 'wasabi-1', 'label': 'Wasabi', 'preset': 'wasabi', 'service': 'cloud-backup',
        'region': 'ap-southeast-1', 'endpoint': 'https://s3.ap-southeast-1.wasabisys.com', 'url_style': 'path',
        'enabled': '1'}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class OldListingTest(unittest.TestCase):
    """Storages without ListObjectsV2 (Huawei OBS) answer in the old form: NextMarker / marker, no token."""

    def client(self, keys, next_marker):
        client = cloud_auto_check.Client('https://obs.ap-southeast-2.myhuaweicloud.com', 'ap-southeast-2',
                                         'AK', 'SK', 'virtual')
        seen = []

        def pages(base, region, params):
            seen.append(params.get('marker'))
            start = keys.index(params['marker']) + 1 if params.get('marker') else 0
            page, more = keys[start:start + 2], start + 2 < len(keys)
            body = ''.join(f'<Contents><Key>{k}</Key><Size>1</Size>'
                           '<LastModified>2026-12-10T00:00:00.000Z</LastModified></Contents>' for k in page)
            tail = f'<NextMarker>{page[-1]}</NextMarker>' if more and next_marker else ''
            return (f'<ListBucketResult><IsTruncated>{"true" if more else "false"}</IsTruncated>{tail}{body}'
                    '</ListBucketResult>').encode()

        client._get = pages
        return client, seen

    def test_all_pages_are_read(self):
        keys = ['a', 'b', 'c', 'd', 'e']
        for next_marker in (True, False):                    # NextMarker is optional in the old form
            client, seen = self.client(keys, next_marker)
            self.assertEqual([k for k, _, _ in client.objects('bk')], keys)
            self.assertEqual(seen, [None, 'b', 'd'])

    def test_a_listing_that_does_not_move_on_is_an_error(self):
        client, _ = self.client(['a'], False)
        client._get = lambda *a: b'<ListBucketResult><IsTruncated>true</IsTruncated></ListBucketResult>'
        with self.assertRaises(cloud_auto_check.CheckError):
            list(client.objects('bk'))

    def test_a_storage_with_its_own_xml_namespace(self):
        # Huawei OBS answers in its own namespace; reading only the AWS one counted 0 buckets and 0 files
        client, _ = self.client([], False)
        ns = 'xmlns="http://obs.myhwclouds.com/doc/2015-06-30/"'
        client._get = lambda *a: (f'<ListAllMyBucketsResult {ns}><Buckets><Bucket><Name>shop</Name></Bucket>'
                                  '</Buckets></ListAllMyBucketsResult>').encode()
        self.assertEqual(client.list_buckets(), ['shop'])
        client._get = lambda *a: (f'<ListBucketResult {ns}><IsTruncated>false</IsTruncated><Contents><Key>a.bak</Key>'
                                  '<Size>5</Size><LastModified>2026-12-10T00:00:00.000Z</LastModified></Contents>'
                                  '<CommonPrefixes><Prefix>data/</Prefix></CommonPrefixes></ListBucketResult>').encode()
        self.assertEqual([k for k, _, _ in client.objects('shop')], ['a.bak'])
        self.assertEqual(client.top_folders('shop'), ['data'])

    def test_huawei_preset(self):
        p = cp.clean({'id': 'obs-1', 'preset': 'huawei', 'service': 'cloud-backup', 'url_style': 'virtual',
                      'endpoint': 'https://obs.ap-southeast-2.myhuaweicloud.com'})
        self.assertEqual((p['preset'], p['label'], p['region']), ('huawei', 'Huawei OBS', 'ap-southeast-2'))


class CleanTest(unittest.TestCase):
    def test_valid_provider(self):
        p = cp.clean(GOOD)
        self.assertEqual(p, {'id': 'wasabi-1', 'label': 'Wasabi', 'preset': 'wasabi', 'service': 'cloud-backup',
                             'endpoint': 'https://s3.ap-southeast-1.wasabisys.com', 'region': 'ap-southeast-1',
                             'url_style': 'path', 'enabled': True, 'buckets': {}})
        self.assertEqual(cp.env_names('wasabi-1'), ('PROVIDER_WASABI_1_ACCESS_KEY_ID',
                                                    'PROVIDER_WASABI_1_SECRET_ACCESS_KEY',
                                                    'PROVIDER_WASABI_1_SESSION_TOKEN'))
        target = cp.as_target(p, '$BACKUP')
        self.assertEqual((target['access_key_env'], target['folder'], target['provider_id']),
                         ('PROVIDER_WASABI_1_ACCESS_KEY_ID', '$BACKUP', 'wasabi-1'))

    def test_rejections(self):
        bad = [({'id': 'Bad ID'}, 'รหัส'), ({'id': 'wasabi-1'}, 'มีรหัส'), ({'service': 'other'}, 'กลุ่ม'),
               ({'endpoint': 'http://s3.example.com'}, 'https'), ({'endpoint': 'https://s3.example.com/x'}, 'path'),
               ({'endpoint': 'https://ACCOUNT_ID.r2.cloudflarestorage.com'}, 'ACCOUNT_ID'),
               ({'endpoint': 'https://localhost'}, 'https'), ({'region': 'a b'}, 'region'),
               ({'label': '<b>x</b>'}, 'ชื่อ')]
        for change, words in bad:
            with self.assertRaises(cp.ProviderError, msg=change) as ctx:
                cp.clean(dict(GOOD, **change), existing_ids={'wasabi-1'} if change.get('id') == 'wasabi-1' else ())
            self.assertIn(words, str(ctx.exception))

    def test_set_keys_writes_env_only(self):
        d = Path(tempfile.mkdtemp(dir=TMP))
        (d / 'auto_check.json').write_text(json.dumps({'providers': [cp.clean(GOOD)]}), encoding='utf-8')
        answers = iter(['AKIDWASABI', 'secret/KEY+1=', ''])
        out = __import__('io').StringIO()
        self.assertEqual(cp.set_keys('wasabi-1', d / 'auto_check.json', ask=lambda _p: next(answers), out=out), 0)
        env = cloud_settings.read_env(d / 'auto-check.env')
        self.assertEqual((env['PROVIDER_WASABI_1_ACCESS_KEY_ID'], env['PROVIDER_WASABI_1_SECRET_ACCESS_KEY']),
                         ('AKIDWASABI', 'secret/KEY+1='))
        self.assertEqual(stat.S_IMODE((d / 'auto-check.env').stat().st_mode), 0o600)
        self.assertNotIn('secret/KEY', out.getvalue())
        self.assertEqual(cp.set_keys('nope', d / 'auto_check.json', ask=lambda _p: 'x', out=out), 1)
        self.assertEqual(cp.set_keys('wasabi-1', d / 'auto_check.json', ask=lambda _p: "bad'key", out=out), 1)


class ProvidersWebTest(unittest.TestCase):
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
        cloud_settings.CONFIG.write_text(json.dumps({'schedule': ['06:15'], 'targets': {'cloud-backup': {}}}),
                                         encoding='utf-8')
        cloud_settings.ENV_FILE.write_text("IDRIVE_E2_SECRET_ACCESS_KEY='KEEPSECRET'\n", encoding='utf-8')

    def request(self, path, fields=None):
        data = urllib.parse.urlencode(fields, doseq=True).encode() if fields is not None else None
        req = urllib.request.Request(self.base + path, data=data, method='POST' if data is not None else 'GET')
        if data is not None:
            req.add_header('Origin', self.base)
        try:
            with self.opener.open(req) as r:
                return r.status, r.headers, r.read().decode('utf-8')
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode('utf-8')

    def post(self, **fields):
        return self.request('/providers', dict({'token': cloud_job_web.TOKEN}, **fields))

    def config(self):
        return json.loads(cloud_settings.CONFIG.read_text(encoding='utf-8'))

    def test_main_storages_are_listed_and_can_be_switched_off(self):
        main = {'endpoint': 'https://s3.ap-southeast-1.amazonaws.com', 'region': 'ap-southeast-1',
                'access_key_env': 'AWS_ACCESS_KEY_ID', 'secret_key_env': 'AWS_SECRET_ACCESS_KEY'}
        cloud_settings.CONFIG.write_text(json.dumps({'targets': {'cloud-server': main}}), encoding='utf-8')
        cloud_settings.write_env({'AWS_ACCESS_KEY_ID': 'AKIDMAIN', 'AWS_SECRET_ACCESS_KEY': 'MAINSECRET'})
        _, _, page = self.request('/')
        self.assertIn('AWS S3', page)
        self.assertIn('s3.ap-southeast-1.amazonaws.com', page)
        self.assertNotIn('MAINSECRET', page)

        def fake(client):
            return ['00-0003']
        with mock.patch.object(cloud_auto_check.Client, 'list_buckets', fake):
            _, headers, _ = self.post(action='main-test', id='cloud-server')
            _, _, page = self.request(headers['Location'].split('#')[0])
        self.assertIn('AWS S3: เชื่อมต่อได้ เห็น 1 bucket', page)
        status, _, body = self.post(action='main-toggle', id='cloud-server')     # nothing else would check them
        self.assertEqual(status, 400)
        self.assertIn('ไม่มีที่เก็บ', body)
        self.assertNotIn('disabled', self.config()['targets']['cloud-server'])
        self.post(action='add', **dict(GOOD, service='cloud-server', enabled='1'))
        cloud_settings.write_env({'PROVIDER_WASABI_1_ACCESS_KEY_ID': 'A', 'PROVIDER_WASABI_1_SECRET_ACCESS_KEY': 'B'})
        self.assertEqual(self.post(action='main-toggle', id='cloud-server')[0], 303)
        self.assertTrue(self.config()['targets']['cloud-server']['disabled'])
        names = [t.get('storage_label') for t in cloud_auto_check.service_targets(self.config(), 'cloud-server')]
        self.assertEqual(names, ['Wasabi'])
        for action in ('toggle', 'delete'):                      # the only one left cannot be taken away
            self.assertEqual(self.post(action=action, id='wasabi-1')[0], 400, action)
        self.post(action='main-toggle', id='cloud-server')
        self.assertNotIn('disabled', self.config()['targets']['cloud-server'])

    def test_add_edit_toggle_delete(self):
        _, _, page = self.request('/')
        self.assertIn('id="providers"', page)
        self.assertIn('ยังไม่มีผู้ให้บริการอื่น', page)
        status, headers, _ = self.post(action='add', **GOOD)
        self.assertEqual(status, 303)
        self.assertTrue(headers['Location'].endswith('#providers'))
        self.assertEqual([p['id'] for p in self.config()['providers']], ['wasabi-1'])
        _, _, page = self.request(headers['Location'].split('#')[0])
        self.assertIn('เพิ่ม Wasabi แล้ว', page)
        self.assertIn('cloud_providers.py --keys wasabi-1', page)
        self.assertIn('ยังไม่ตั้งคีย์', page)
        # keys set on the VM; the page shows only that they exist
        cloud_settings.write_env({'PROVIDER_WASABI_1_ACCESS_KEY_ID': 'AKIDW', 'PROVIDER_WASABI_1_SECRET_ACCESS_KEY': 'WSECRET'})
        _, _, page = self.request('/')
        self.assertIn('คีย์ตั้งแล้ว', page)
        self.assertNotIn('WSECRET', page)
        self.assertNotIn('AKIDW', page)
        # editing the label keeps the keys; changing the endpoint deletes them
        self.post(action='edit', **dict(GOOD, label='Wasabi SG'))
        self.assertEqual(cloud_settings.read_env()['PROVIDER_WASABI_1_SECRET_ACCESS_KEY'], 'WSECRET')
        self.post(action='edit', **dict(GOOD, endpoint='https://s3.us-east-1.wasabisys.com'))
        env = cloud_settings.read_env()
        self.assertEqual(env['PROVIDER_WASABI_1_SECRET_ACCESS_KEY'], '')
        self.assertEqual(env['IDRIVE_E2_SECRET_ACCESS_KEY'], 'KEEPSECRET')
        self.assertEqual(self.config()['providers'][0]['label'], 'Wasabi')
        self.post(action='toggle', id='wasabi-1')
        self.assertFalse(self.config()['providers'][0]['enabled'])
        cloud_settings.write_env({'PROVIDER_WASABI_1_SECRET_ACCESS_KEY': 'AGAIN'})
        self.post(action='delete', id='wasabi-1')
        self.assertEqual(self.config()['providers'], [])
        self.assertEqual(cloud_settings.read_env()['PROVIDER_WASABI_1_SECRET_ACCESS_KEY'], '')

    def test_rejections_change_nothing(self):
        before = cloud_settings.CONFIG.read_text(encoding='utf-8')
        for fields, words in ((dict(GOOD, endpoint='http://evil.example'), 'https'),
                              ({'action': 'edit', 'id': 'nope'}, 'ไม่พบ'), ({'action': 'bogus', 'id': 'x'}, 'ไม่พบ')):
            status, _, body = self.post(**dict({'action': 'add'}, **fields))
            self.assertEqual(status, 400, fields)
            self.assertIn(words, body)
        status, _, body = self.request('/providers', dict(GOOD, action='add', token='stale'))
        self.assertEqual(status, 400)
        self.assertEqual(cloud_settings.CONFIG.read_text(encoding='utf-8'), before)

    def test_connection_test_uses_stored_keys(self):
        self.post(action='add', **GOOD)
        cloud_settings.write_env({'PROVIDER_WASABI_1_ACCESS_KEY_ID': 'AKIDW', 'PROVIDER_WASABI_1_SECRET_ACCESS_KEY': 'WSECRET'})
        seen = {}

        def fake(self):
            seen.update(host=self.host, key=self.access_key, style=self.url_style)
            return ['bk-01-0045', 'bk-01-0081']
        with mock.patch.object(cloud_auto_check.Client, 'list_buckets', fake):
            _, headers, _ = self.post(action='test', id='wasabi-1')
            _, _, page = self.request(headers['Location'].split('#')[0])
        self.assertIn('เชื่อมต่อได้ เห็น 2 bucket — bk-01-0045, bk-01-0081', page)
        self.assertEqual(seen, {'host': 's3.ap-southeast-1.wasabisys.com', 'key': 'AKIDW', 'style': 'path'})

        def broken(self):
            raise cloud_auto_check.CheckError('HTTP 403 InvalidAccessKeyId')
        with mock.patch.object(cloud_auto_check.Client, 'list_buckets', broken):
            _, headers, _ = self.post(action='test', id='wasabi-1')
            _, _, page = self.request(headers['Location'].split('#')[0])
        self.assertIn('เชื่อมต่อไม่ได้ — HTTP 403 InvalidAccessKeyId', page)


if __name__ == '__main__':
    unittest.main()
