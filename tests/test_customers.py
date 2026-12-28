"""Editing the customer master list from the web page (add, edit, delete, restore, bucket mapping)."""
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

import cloud_check_web  # noqa: E402
import cloud_customer_detail as ccd  # noqa: E402
import cloud_customer_import  # noqa: E402
import cloud_customer_web as ccw  # noqa: E402
import cloud_job_web  # noqa: E402
import cloud_settings  # noqa: E402
from test_customer_import import dump  # noqa: E402


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def form(**fields):
    return {k: [v] for k, v in fields.items()}


class CustomerWebTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix='cloud-customers-test-'))
        self.db = self.dir / 'jobs.sqlite3'
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(cloud_customer_import.SCHEMA)
            db.execute("INSERT INTO customers VALUES ('cloud-server','WA-TA-00','A1','Old Name','','','S',1,'2026-01-01')")
        config = self.dir / 'auto_check.json'
        config.write_text(json.dumps({'targets': {'cloud-server': {'buckets': {}}, 'cloud-backup': {}}}),
                          encoding='utf-8')
        self.patches = [mock.patch.object(cloud_job_web, 'DB', self.db),
                        mock.patch.object(cloud_settings, 'CONFIG', config)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def rows(self):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute('SELECT service,serial,company,active FROM customers ORDER BY service,serial').fetchall()

    def buckets(self, service='cloud-server'):
        return cloud_settings.load_config()['targets'][service].get('buckets')

    def test_add_edit_delete_restore(self):
        ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='  New   Co ', bucket=''))
        self.assertIn(('cloud-backup', 'NEW-1', 'New Co', 1), self.rows())
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'อยู่แล้ว'):
            ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='Again'))
        # edit: rename the serial and set a bucket for a name that does not match
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-01', company='New Name', bucket='cs.wak',
                       orig_service='cloud-server', orig_serial='WA-TA-00'))
        self.assertIn(('cloud-server', 'WA-TA-01', 'New Name', 1), self.rows())
        self.assertNotIn('WA-TA-00', [r[1] for r in self.rows()])
        self.assertEqual(self.buckets(), {'WA-TA-01': 'cs.wak'})
        ccw.apply(form(action='delete', service='cloud-server', serial='WA-TA-01',
                       orig_service='cloud-server', orig_serial='WA-TA-01'))
        self.assertIn(('cloud-server', 'WA-TA-01', 'New Name', 0), self.rows())
        self.assertEqual(ccw.deleted(), [('cloud-server', 'WA-TA-01', 'New Name')])
        self.assertNotIn('WA-TA-01', [c[1] for c in cloud_job_web.customers()])
        ccw.apply(form(action='restore', service='cloud-server', serial='WA-TA-01'))
        self.assertIn(('cloud-server', 'WA-TA-01', 'New Name', 1), self.rows())
        # clearing the bucket removes the mapping
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-01', company='New Name', bucket='',
                       orig_service='cloud-server', orig_serial='WA-TA-01'))
        self.assertEqual(self.buckets(), {})

    def test_groups(self):
        key = ('cloud-server', 'WA-TA-00')
        self.assertEqual(ccw.groups()[key], 'CS-S')                        # from the size in the master list
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='Old Name', size='S',
                       group=' cs-mn ', orig_service='cloud-server', orig_serial='WA-TA-00'))
        self.assertEqual(ccw.groups()[key], 'CS-MN')
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-09', company='Old Name', size='L',
                       group='CS-MN', orig_service='cloud-server', orig_serial='WA-TA-00'))       # renamed
        self.assertEqual(ccw.groups(), {('cloud-server', 'WA-TA-09'): 'CS-MN'})
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-09', company='Old Name', size='L',
                       group='', orig_service='cloud-server', orig_serial='WA-TA-09'))
        self.assertEqual(ccw.groups(), {('cloud-server', 'WA-TA-09'): 'CS-L'})
        ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='New'))
        self.assertNotIn(('cloud-backup', 'NEW-1'), ccw.groups())           # no group, no guess
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'กลุ่ม'):
            ccw.apply(form(action='save', service='cloud-backup', serial='NEW-2', company='x', group='<b>'))
        self.assertNotIn('NEW-2', [r[1] for r in self.rows()])

    def test_permanent_delete(self):
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='Old Name', size='S',
                       group='CS-M', note='secret', bucket='cs.wak', orig_service='cloud-server',
                       orig_serial='WA-TA-00'))
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'ก่อน'):    # must be deleted the normal way first
            ccw.apply(form(action='purge', service='cloud-server', serial='WA-TA-00'))
        ccw.apply(form(action='delete', service='cloud-server', serial='WA-TA-00'))
        self.assertIn('value="purge"', ccw.toolbar('2026-12-10'))
        ccw.apply(form(action='purge', service='cloud-server', serial='WA-TA-00'))
        self.assertEqual((self.rows(), ccw.deleted(), ccw.extra_info(), ccw.groups(), self.buckets()),
                         ([], [], {}, {}, {}))
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'ไม่พบ'):
            ccw.apply(form(action='purge', service='cloud-server', serial='WA-TA-00'))

    def test_bucket_at_another_provider(self):
        config = cloud_settings.load_config()
        config['providers'] = [
            {'id': 'obs-1', 'label': 'Huawei OBS', 'service': 'cloud-server', 'enabled': True, 'buckets': {}},
            {'id': 'obs-2', 'label': 'Huawei 2', 'service': 'cloud-backup', 'enabled': True, 'buckets': {}}]
        cloud_settings.save_config(config)

        def stored():
            return {p['id']: p['buckets'] for p in cloud_settings.load_config()['providers']}

        def save(**fields):
            ccw.apply(form(action='save', company='Old Name', orig_service='cloud-server', **fields))

        save(service='cloud-server', serial='WA-TA-00', orig_serial='WA-TA-00', **{'bucket_obs-1': 'cs-wak/Data'})
        self.assertEqual(stored(), {'obs-1': {'WA-TA-00': 'cs-wak/Data'}, 'obs-2': {}})
        self.assertEqual(self.buckets(), {})                                 # the main storage is not touched
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        self.assertIn('name="bucket_obs-1"', page)
        self.assertIn('&quot;bucket_obs-1&quot;: &quot;cs-wak/Data&quot;', page)     # the edit dialog is filled in
        save(service='cloud-server', serial='WA-TA-05', orig_serial='WA-TA-00')      # renamed, field not sent
        self.assertEqual(stored()['obs-1'], {'WA-TA-05': 'cs-wak/Data'})
        save(service='cloud-server', serial='WA-TA-05', orig_serial='WA-TA-05', **{'bucket_obs-1': ''})
        self.assertEqual(stored()['obs-1'], {})
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'ไม่ถูกต้อง'):
            save(service='cloud-server', serial='WA-TA-05', orig_serial='WA-TA-05', **{'bucket_obs-1': 'Bad Name'})
        save(service='cloud-server', serial='WA-TA-05', orig_serial='WA-TA-05', **{'bucket_obs-1': 'cs-wak'})
        ccw.apply(form(action='delete', service='cloud-server', serial='WA-TA-05'))
        ccw.apply(form(action='purge', service='cloud-server', serial='WA-TA-05'))
        self.assertEqual(stored()['obs-1'], {})

    def test_move_to_another_provider(self):
        config = cloud_settings.load_config()
        config['providers'] = [{'id': 'obs-1', 'label': 'Huawei OBS', 'service': 'cloud-server', 'enabled': True}]
        cloud_settings.save_config(config)
        save = lambda serial='WA-TA-00', orig='WA-TA-00', **f: ccw.apply(form(      # noqa: E731
            action='save', service='cloud-server', serial=serial, company='Old Name',
            orig_service='cloud-server', orig_serial=orig, **f))
        save(storage='obs-1')
        self.assertEqual(ccw.storages(), {('cloud-server', 'WA-TA-00'): 'obs-1'})
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        for part in ('name="storage"', 'data-bucket-test', 'ที่เก็บ: Huawei OBS'):
            self.assertIn(part, page)
        save(serial='WA-TA-01')                                            # renamed, field not sent: kept
        self.assertEqual(ccw.storages(), {('cloud-server', 'WA-TA-01'): 'obs-1'})
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'ผู้ให้บริการ'):
            save(serial='WA-TA-01', orig='WA-TA-01', storage='nope')
        save(serial='WA-TA-01', orig='WA-TA-01', storage='')
        self.assertEqual(ccw.storages(), {})

    def test_move_a_backup_customer_to_aws(self):
        ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='New', storage='_aws',
                       bucket__aws='aws-bucket'))
        self.assertEqual(ccw.storages(), {('cloud-backup', 'NEW-1'): '_aws'})
        self.assertEqual(ccw.storage_labels(), {('cloud-backup', 'NEW-1'): 'AWS S3'})
        config = cloud_settings.load_config()
        self.assertEqual(config['targets']['cloud-backup']['aws_buckets'], {'NEW-1': 'aws-bucket'})
        self.assertEqual(config['targets']['cloud-server'].get('buckets'), {})    # not the server customers' list
        ccw.apply(form(action='delete', service='cloud-backup', serial='NEW-1'))
        ccw.apply(form(action='purge', service='cloud-backup', serial='NEW-1'))
        self.assertEqual(cloud_settings.load_config()['targets']['cloud-backup']['aws_buckets'], {})

    def test_move_a_server_customer_to_storages_of_the_other_group(self):
        config = cloud_settings.load_config()
        config['providers'] = [{'id': 'obs-1', 'label': 'Huawei OBS', 'service': 'cloud-backup', 'enabled': True,
                                'buckets': {'WA-TA-00': 'backup-side'}}]
        config['targets']['cloud-backup'] = {'endpoint': 'https://e2.example.com'}
        cloud_settings.save_config(config)
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        for value in ('_idrive', 'obs-1'):
            self.assertIn(f'<option value="{value}" data-for-service="cloud-server">', page)

        def save(**fields):
            ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='Old Name',
                           orig_service='cloud-server', orig_serial='WA-TA-00', **fields))

        save(storage='obs-1', **{'bucket_obs-1': 'server-side'})
        config = cloud_settings.load_config()
        self.assertEqual(config['providers'][0]['moved_buckets'], {'WA-TA-00': 'server-side'})
        self.assertEqual(config['providers'][0]['buckets'], {'WA-TA-00': 'backup-side'})
        self.assertEqual(ccw.storage_labels(), {('cloud-server', 'WA-TA-00'): 'Huawei OBS'})
        save(storage='_idrive', bucket__idrive='e2-bucket')
        self.assertEqual(ccw.storage_labels(), {('cloud-server', 'WA-TA-00'): 'IDrive e2'})
        config = cloud_settings.load_config()
        self.assertEqual(config['targets']['cloud-server']['idrive_buckets'], {'WA-TA-00': 'e2-bucket'})

    def test_pause_and_resume_several(self):
        ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='New'))
        picks = {'action': ['pause'], 'pick': ['cloud-server|WA-TA-00', 'cloud-backup|NEW-1'],
                 'reason': ['  ย้ายไป   Huawei ']}
        self.assertIn('2 ราย', ccw.apply(picks))
        self.assertEqual({k: v[0] for k, v in ccw.paused().items()},
                         {('cloud-server', 'WA-TA-00'): 'ย้ายไป Huawei', ('cloud-backup', 'NEW-1'): 'ย้ายไป Huawei'})
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        for part in ('data-status="paused"', 'ย้ายไป Huawei', 'id="cust-bulk"', 'value="cloud-server|WA-TA-00"'):
            self.assertIn(part, page)
        self.assertNotIn('ยังไม่ตรวจตามแฟ้มหลัก', page)                  # paused is not "not checked yet"
        # a renamed serial stays paused
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-07', company='Old Name',
                       orig_service='cloud-server', orig_serial='WA-TA-00'))
        self.assertIn(('cloud-server', 'WA-TA-07'), ccw.paused())
        ccw.apply({'action': ['resume'], 'pick': ['cloud-server|WA-TA-07']})
        self.assertEqual(list(ccw.paused()), [('cloud-backup', 'NEW-1')])
        for bad, message in (([], 'เลือกลูกค้า'), (['cloud-backup|NEW-1', 'cloud-server|NOPE'], 'ไม่พบ'),
                             (['rubbish'], 'ไม่ถูกต้อง')):
            with self.assertRaisesRegex(cloud_settings.SettingsError, message):
                ccw.apply({'action': ['resume'], 'pick': bad})
        self.assertEqual(list(ccw.paused()), [('cloud-backup', 'NEW-1')])      # nothing changed on an error

    def test_change_the_storage_of_several(self):
        config = cloud_settings.load_config()
        config['targets']['cloud-server'] = dict(config['targets'].get('cloud-server') or {}, endpoint='https://s3.example.com')
        config['targets']['cloud-backup'] = {'endpoint': 'https://e2.example.com'}
        config['providers'] = [{'id': 'obs-1', 'label': 'Huawei OBS', 'service': 'cloud-server', 'enabled': True},
                               {'id': 'old-1', 'label': 'Old', 'service': 'cloud-server', 'enabled': False}]
        cloud_settings.save_config(config)
        ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='New'))
        both = ['cloud-server|WA-TA-00', 'cloud-backup|NEW-1']
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        for value in ('auto', 'aws', 'idrive', 'obs-1'):
            self.assertIn(f'<option value="{value}">', page)
        self.assertNotIn('<option value="old-1">', page)                       # switched off

        def change(key, picks=both):
            return ccw.apply({'action': ['storage'], 'pick': picks, 'bulk_storage': [key]})

        self.assertIn('2 ราย', change('obs-1'))
        self.assertEqual(ccw.storages(), {('cloud-server', 'WA-TA-00'): 'obs-1', ('cloud-backup', 'NEW-1'): 'obs-1'})
        change('aws')                                   # one name, the right storage for each group
        self.assertEqual(ccw.storages(), {('cloud-server', 'WA-TA-00'): 'main', ('cloud-backup', 'NEW-1'): '_aws'})
        change('idrive')
        self.assertEqual(ccw.storages(), {('cloud-server', 'WA-TA-00'): '_idrive', ('cloud-backup', 'NEW-1'): 'main'})
        change('auto')
        self.assertEqual(ccw.storages(), {})
        ccw.apply({'action': ['pause'], 'pick': both[:1]})
        self.assertIn('ยังหยุดตรวจอยู่ 1 ราย', change('obs-1'))
        for key, picks, message in (('', both, 'เลือกที่เก็บ'), ('old-1', both, 'ใช้ไม่ได้'), ('nope', both, 'ใช้ไม่ได้'),
                                    ('aws', [], 'เลือกลูกค้า'), ('aws', both + ['cloud-server|NOPE'], 'ไม่พบ')):
            with self.assertRaisesRegex(cloud_settings.SettingsError, message):
                change(key, picks)
        self.assertEqual(ccw.storages()[('cloud-server', 'WA-TA-00')], 'obs-1')       # nothing changed on an error

    def test_group_retention_and_delete_several(self):
        ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='New', note='keep me'))
        both = ['cloud-server|WA-TA-00', 'cloud-backup|NEW-1']

        def bulk(action, picks=both, **fields):
            return ccw.apply(dict(form(action=action, **fields), pick=picks))

        self.assertIn('2 ราย', bulk('bulk-group', bulk_group=' cs-m '))
        self.assertEqual({ccw.groups()[tuple(p.split('|'))] for p in both}, {'CS-M'})
        bulk('bulk-retention', bulk_retention='  60   วัน ')
        info = ccw.extra_info()
        self.assertEqual({info[tuple(p.split('|'))]['retention'] for p in both}, {'60 วัน'})
        self.assertEqual(info[('cloud-backup', 'NEW-1')]['note'], 'keep me')            # the rest is untouched
        for action, fields, message in (('bulk-group', {'bulk_group': 'x' * 30}, 'กลุ่ม'),
                                        ('bulk-retention', {'bulk_retention': 'x' * 101}, 'ยาวเกิน')):
            with self.assertRaisesRegex(cloud_settings.SettingsError, message):
                bulk(action, **fields)
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'ไม่พบ'):
            bulk('bulk-delete', both + ['cloud-server|NOPE'])
        self.assertIn(('cloud-backup', 'NEW-1'), {(r[0], r[1]) for r in cloud_job_web.customers()})   # none deleted
        bulk('bulk-group', bulk_group='')                                  # empty clears it
        self.assertNotIn(('cloud-backup', 'NEW-1'), ccw.stored_groups())
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        for value in ('bulk-group', 'bulk-retention', 'bulk-delete'):
            self.assertIn(f'value="{value}"', page)
        self.assertIn('2 ราย', bulk('bulk-delete'))
        left = {(r[0], r[1]) for r in cloud_job_web.customers()}
        self.assertFalse(left & {tuple(p.split('|')) for p in both})
        ccw.apply(form(action='restore', service='cloud-backup', serial='NEW-1'))        # can be taken back
        self.assertIn(('cloud-backup', 'NEW-1'), {(r[0], r[1]) for r in cloud_job_web.customers()})

    def test_list_shows_storage_and_bucket_names(self):
        config = cloud_settings.load_config()
        config['targets']['cloud-server'] = dict(config['targets'].get('cloud-server') or {}, endpoint='https://s3.example.com')
        config['providers'] = [{'id': 'obs-1', 'label': 'Huawei OBS', 'service': 'cloud-server', 'enabled': True}]
        cloud_settings.save_config(config)

        def page():
            out = cloud_check_web.render(date(2026, 12, 10))
            return out.decode() if isinstance(out, bytes) else out

        self.assertNotIn('data-storage-filter', page().split('<script')[0])          # nothing set yet
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='Old Name', storage='obs-1',
                       bucket='old-aws', **{'bucket_obs-1': 'wa-ta-00/2026'}, orig_service='cloud-server',
                       orig_serial='WA-TA-00'))
        config = cloud_settings.load_config()
        config['targets']['cloud-backup'] = {'endpoint': 'https://e2.example.com'}
        cloud_settings.save_config(config)
        ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='New'))
        shown = page()
        for part in ('ที่เก็บ: Huawei OBS', '>Bucket: wa-ta-00/2026<', 'data-storage="Huawei OBS"',
                     'data-storage="-"', 'data-storage-filter', '<option value="Huawei OBS">Huawei OBS (1)</option>'):
            self.assertIn(part, shown)
        rows = shown.split('id="customer-tables"')[1].split('<dialog')[0]      # the list, not the edit dialog
        self.assertNotIn('Bucket ที่', rows)             # only the storage the customer uses, and no empty lines
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='Old Name', storage='',
                       bucket='old-aws', orig_service='cloud-server', orig_serial='WA-TA-00'))
        shown = page()                                    # no storage chosen: whatever names were typed
        self.assertIn('>Bucket ที่ AWS S3: old-aws<', shown)
        self.assertIn('>Bucket ที่ Huawei OBS: wa-ta-00/2026<', shown)

    def test_change_the_year_folder_of_several(self):
        config = cloud_settings.load_config()
        config['targets']['cloud-server'] = dict(config['targets'].get('cloud-server') or {}, endpoint='https://s3.example.com')
        config['providers'] = [{'id': 'obs-1', 'label': 'Huawei OBS', 'service': 'cloud-server', 'enabled': True}]
        cloud_settings.save_config(config)
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='Old Name',
                       bucket='bk-2026/2026', **{'bucket_obs-1': 'pks-color' + chr(92) + '2026'},
                       orig_service='cloud-server', orig_serial='WA-TA-00'))
        stored = cloud_settings.load_config()
        self.assertEqual(stored['providers'][0]['buckets'], {'WA-TA-00': 'pks-color/2026'})     # backslash read as /
        pick = ['cloud-server|WA-TA-00']

        def change(old, new):
            return ccw.apply({'action': ['bulk-year'], 'pick': pick, 'year_from': [old], 'year_to': [new]})

        self.assertIn('2 ช่อง', change('2026', '2027'))
        stored = cloud_settings.load_config()
        self.assertEqual(stored['providers'][0]['buckets'], {'WA-TA-00': 'pks-color/2027'})
        self.assertEqual(stored['targets']['cloud-server']['buckets'], {'WA-TA-00': 'bk-2026/2027'})  # name kept
        self.assertIn('ตามปีอัตโนมัติ', change('2027', '{year}'))
        self.assertEqual(cloud_settings.load_config()['providers'][0]['buckets'], {'WA-TA-00': 'pks-color/{year}'})
        for old, new, message in (('2026', '2027', 'ไม่พบ'), ('26', '2027', '4 หลัก'), ('2026', 'x', 'ปีใหม่')):
            with self.assertRaisesRegex(cloud_settings.SettingsError, message):
                change(old, new)
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        self.assertIn('value="bulk-year"', page)
        self.assertIn('Bucket ที่ Huawei OBS: pks-color/{year}', page)

    def test_restore_several_deleted_customers(self):
        ccw.apply(form(action='save', service='cloud-backup', serial='NEW-1', company='New'))
        ccw.apply(form(action='save', service='cloud-backup', serial='STAYS-1', company='Stays', group='CS-M'))
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'กลุ่ม CS-M'):     # says where it is
            ccw.apply(form(action='save', service='cloud-backup', serial='STAYS-1', company='Again'))
        both = ['cloud-server|WA-TA-00', 'cloud-backup|NEW-1']
        ccw.apply({'action': ['bulk-delete'], 'pick': both})
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        for part in ('กู้คืนลูกค้าที่ลบ (', 'value="bulk-restore"', 'data-find-hint',
                     'name="gone" form="cust-restore" value="cloud-backup|NEW-1"'):
            self.assertIn(part, page)
        for bad, message in (([], 'เลือก'), (both + ['cloud-server|NOPE'], 'ไม่พบ'), (['rubbish'], 'ไม่ถูกต้อง')):
            with self.assertRaisesRegex(cloud_settings.SettingsError, message):
                ccw.apply({'action': ['bulk-restore'], 'gone': bad})
        self.assertIn('2 ราย', ccw.apply({'action': ['bulk-restore'], 'gone': both}))
        active = {(r[0], r[1]) for r in cloud_job_web.customers()}
        self.assertTrue({tuple(p.split('|')) for p in both} <= active)

    def test_already_exists_page_opens_that_customer(self):
        sent = {}
        data = form(action='save', service='cloud-server', serial='WA-TA-00', company='Again', date='2026-12-10')

        def error_page(handler, status, title, message, link=None):
            sent.update(status=status, message=message, link=link)

        with mock.patch.object(ccw.cloud_settings_web, 'read_form', return_value=data):
            ccw.handle_post(None, error_page)
        self.assertEqual(sent['status'], 400)
        self.assertIn('ยังไม่มีกลุ่ม', sent['message'])
        href, label = sent['link']
        self.assertEqual(href, '/?date=2026-12-10&edit=cloud-server%7CWA-TA-00#customers')
        self.assertIn('WA-TA-00', label)
        body = cloud_check_web.error_page(400, 't', 'm', sent['link'])[1].decode()
        self.assertIn('href="/?date=2026-12-10&amp;edit=cloud-server%7CWA-TA-00#customers"', body)

    def test_group_filter_on_the_page(self):
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        self.assertIn('data-group="CS-S"', page)
        self.assertIn('<option value="CS-S">CS-S (1)</option>', page)
        self.assertIn('<option value="CS-MN">CS-MN</option>', page)        # offered in the dialog

    def test_backed_up_data_and_detail_page(self):
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='Old Name',
                       items='MSSQL Express\r\n  Payroll   DB \n\n', retention='30 วัน', note='<i>x</i>',
                       orig_service='cloud-server', orig_serial='WA-TA-00'))
        info = ccw.extra_info('cloud-server', 'WA-TA-00')[('cloud-server', 'WA-TA-00')]
        self.assertEqual((info['items'], info['retention']), ('MSSQL Express\nPayroll DB', '30 วัน'))
        # renaming the serial carries the details along
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-09', company='Old Name',
                       items='MSSQL Express', orig_service='cloud-server', orig_serial='WA-TA-00'))
        self.assertIn(('cloud-server', 'WA-TA-09'), ccw.extra_info())
        self.assertNotIn(('cloud-server', 'WA-TA-00'), ccw.extra_info())
        with self.assertRaisesRegex(cloud_settings.SettingsError, 'ข้อมูลที่สำรอง'):
            ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-09', company='x', items='y' * 1001,
                           orig_service='cloud-server', orig_serial='WA-TA-09'))
        day = date(2026, 12, 10)
        docs = {'2026-12-10': {'checked_at': '2026-12-11T06:15:00+07:00', 'rows': [
            {'serial': 'WA-TA-09', 'name': 'Old Name', 'status': 'pass', 'detail': 'ok',
             'backup': {'bucket': 'cs.wak', 'key': 'db/<b>.bak', 'size': 1048576, 'files': 3, 'total': 3145728,
                        'modified': '2026-12-10T02:00:00+07:00'}}]}}
        with mock.patch.object(ccd.cloud_check_history, 'read', lambda s, d: docs.get(d)):
            hist = ccd.history('cloud-server', 'WA-TA-09', day, read=lambda s, d: docs.get(d))
            self.assertEqual(hist[0][1]['backup']['bucket'], 'cs.wak')
            html = ccd.body('cloud-server', 'WA-TA-09', day, str)
        for words in ('MSSQL Express', 'cs.wak', '1.0 MB', '3.0 MB', 'db/&lt;b&gt;.bak', 'ข้อมูลที่สำรอง'):
            self.assertIn(words, html)
        self.assertNotIn('<b>.bak', html)
        self.assertIsNone(ccd.body('cloud-server', 'NOPE-1', day, str))

    def test_file_report_per_bucket(self):
        import cloud_file_report as cfr

        def doc(day, files):
            rows = []
            for serial, bucket, sizes in files:
                lst = [{'bucket': bucket, 'key': f'{serial}/f{i}.bak', 'size': n, 'modified': f'{day}T02:00:00+07:00'}
                       for i, n in enumerate(sizes)]
                by = {bucket: {'files': len(sizes), 'bytes': sum(sizes), 'empty': sum(n == 0 for n in sizes)}} if sizes else {}
                rows.append({'serial': serial, 'status': 'pass', 'backup': {'bucket': bucket, 'new': {
                    'files': len(sizes), 'bytes': sum(sizes), 'empty': sum(n == 0 for n in sizes),
                    'by_bucket': by, 'list': lst}}})
            return {'rows': rows}
        docs = {('cloud-server', '2026-12-10'): doc('2026-12-10', [('A', 'shared', [1024, 2048]), ('B', 'shared', [0]),
                                                                    ('C', 'cs.c', [])]),
                ('cloud-server', '2026-12-09'): doc('2026-12-09', [('A', 'shared', [1]), ('C', 'cs.c', [5, 5, 5])])}
        report = cfr.per_bucket(docs[('cloud-server', '2026-12-10')])
        self.assertEqual(report['shared'], {'files': 3, 'bytes': 3072, 'empty': 1, 'customers': ['A', 'B']})
        self.assertEqual(report['cs.c']['files'], 0)
        self.assertIsNone(cfr.per_bucket({'rows': [{'serial': 'A', 'backup': {'bucket': 'x'}}]}))   # older history
        html = cfr.section(date(2026, 12, 10), lambda d: d.isoformat() + ' 2569',
                           read=lambda s, d: docs.get((s, d)))
        self.assertIn('ไฟล์เข้า\n3 ไฟล์', html)
        self.assertIn('1 ไฟล์ 0 ไบต์', html)
        self.assertIn('ไม่มีไฟล์เข้า 1 bucket', html)
        self.assertLess(html.index('cs.c'), html.index('<code>shared'))            # problems listed first
        self.assertIn('ยังไม่มีรายชื่อไฟล์', html)                                   # Cloud-Backup has none

    def test_csv_exports(self):
        import csv as csvmod
        import io
        import cloud_export as ce
        day = date(2026, 12, 10)
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='=HYPERLINK("x")',
                       items='MSSQL\nPayroll', orig_service='cloud-server', orig_serial='WA-TA-00'))
        doc = {'checked_at': '2026-12-11T06:15:00+07:00', 'rows': [
            {'serial': 'WA-TA-00', 'name': 'Old', 'status': 'pass', 'detail': 'ok', 'backup': {
                'bucket': 'cs.wak', 'key': 'a.bak', 'size': 10, 'files': 2, 'total': 20,
                'modified': '2026-12-11T02:00:00+07:00',
                'new': {'files': 2, 'bytes': 10, 'empty': 1, 'by_bucket': {'cs.wak': {'files': 2, 'bytes': 10, 'empty': 1}},
                        'list': [{'bucket': 'cs.wak', 'key': 'a.bak', 'size': 10, 'modified': '2026-12-11T02:00:00+07:00'},
                                 {'bucket': 'cs.wak', 'key': '-b.bak', 'size': 0, 'modified': '2026-12-11T01:00:00+07:00'}]}}}]}
        read = lambda s, d: doc if (s, d) == ('cloud-server', '2026-12-10') else None   # noqa: E731

        def rows(report, **kw):
            name, data = ce.build(report, day, read=read, **kw)
            self.assertTrue(data.startswith('\ufeff'.encode('utf-8')))
            return name, list(csvmod.reader(io.StringIO(data.decode('utf-8-sig'))))
        name, r = rows('files')
        self.assertEqual(name, 'cloud-check-files-2026-12-10.csv')
        self.assertEqual([x[4:8] for x in r[1:]], [['1', 'cs.wak', 'a.bak', '10'], ['2', 'cs.wak', "'-b.bak", '0']])
        _, r = rows('buckets')
        self.assertEqual(r[1][2:8], ['cs.wak', 'WA-TA-00', '2', '10', '10 B', '1'])
        _, r = rows('customers')
        row = [x for x in r if x[1] == 'WA-TA-00'][0]
        self.assertEqual((row[3], row[7], row[8]), ('\'=HYPERLINK("x")', 'ผ่าน', 'MSSQL / Payroll'))
        _, r = rows('daily')
        self.assertEqual(r[1][12:15], ['2', '10', '1'])
        _, r = rows('customer', service='cloud-server', serial='WA-TA-00')
        self.assertEqual(r[1][-1], "1. a.bak, 2. -b.bak")
        name, r = rows('ledger', period='month')
        self.assertEqual(name, 'cloud-check-ledger-month-2026-12.csv')
        self.assertEqual(ce.period_range(date(2026, 2, 10), 'month'), ('2026-02-01', '2026-02-28'))
        for bad in (dict(report='nope'), dict(report='ledger', period='week'), dict(report='customer', serial='x y')):
            with self.assertRaises(ce.ExportError):
                ce.build(bad.pop('report'), day, read=read, **bad)

    def test_followup_notes(self):
        import cloud_followup as cf
        docs = {('cloud-server', '2026-12-10'): {'rows': [{'serial': 'A-1', 'status': 'fail', 'reason': 'old file'},
                                                          {'serial': 'B-1', 'status': 'fail'},
                                                          {'serial': 'C-1', 'status': 'pass'}]},
                ('cloud-server', '2026-12-11'): {'rows': [{'serial': 'A-1', 'status': 'pass'},
                                                          {'serial': 'B-1', 'status': 'fail', 'reason': 'still'}]}}
        read = lambda s, d: docs.get((s, d))   # noqa: E731
        with mock.patch.object(cf.cloud_check_history, 'read', read):
            self.assertEqual(cf.apply(form(action='save', service='cloud-server', serial='A-1', date='2026-12-10',
                                           status='fixed', note='restarted  job', by='Ops')),
                             'บันทึกหมายเหตุของ A-1: แก้ไขแล้ว รอตรวจสอบวันถัดไป')
            self.assertEqual(cf.apply(form(action='bulk', date='2026-12-10', by='Ops')),
                             'ลง “แก้ไขแล้ว รอตรวจสอบวันถัดไป” แล้ว 1 รายการ')      # only B-1 was left
            notes = cf.notes('2026-12-10')
            self.assertEqual(notes[('cloud-server', 'A-1', '2026-12-10')]['note'], 'restarted job')
            self.assertIn(('cloud-server', 'B-1', '2026-12-10'), notes)
            self.assertNotIn(('cloud-server', 'C-1', '2026-12-10'), notes)
            day = date(2026, 12, 10)
            self.assertEqual(cf.outcome('cloud-server', 'A-1', day, read)[0], 'pass')
            self.assertEqual(cf.outcome('cloud-server', 'B-1', day, read)[0], 'fail')
            self.assertEqual(cf.outcome('cloud-server', 'A-1', date(2026, 12, 11), read)[0], 'wait')
            html = cf.badge(notes[('cloud-server', 'A-1', '2026-12-10')], 'cloud-server', 'A-1', day, read)
            self.assertIn('ผ่านแล้ว', html)
            self.assertEqual(cf.previous('cloud-server', 'B-1', date(2026, 12, 11))['status'], 'fixed')
            cf.apply(form(action='clear', service='cloud-server', serial='A-1', date='2026-12-10'))
            self.assertNotIn(('cloud-server', 'A-1', '2026-12-10'), cf.notes('2026-12-10'))
            for bad in (dict(action='save', service='x', serial='A-1', date='2026-12-10'),
                        dict(action='save', service='cloud-server', serial='A-1', date='2026-13-40'),
                        dict(action='save', service='cloud-server', serial='A-1', date='2026-12-10', status='nope'),
                        dict(action='save', service='cloud-server', serial='A-1', date='2026-12-10', note='x' * 501)):
                with self.assertRaises(cloud_settings.SettingsError):
                    cf.apply(form(**bad))

    def test_validation(self):
        for fields, words in [(dict(serial='bad serial!', company='x'), 'Serial'),
                              (dict(serial='OK-1', company=''), 'ชื่อลูกค้า'),
                              (dict(serial='OK-1', company='x' * 201), 'ยาวเกิน'),
                              (dict(serial='OK-1', company='x', bucket='Bad_Bucket'), 'Bucket'),
                              (dict(serial='OK-1', company='x', service='other'), 'บริการ')]:
            fields = {'action': 'save', 'service': 'cloud-server', **fields}
            with self.assertRaisesRegex(cloud_settings.SettingsError, words):
                ccw.apply(form(**fields))
        self.assertEqual(len(self.rows()), 1)

    def test_reimport_keeps_web_changes(self):
        ccw.apply(form(action='save', service='cloud-server', serial='WEB-1', company='Added on web'))
        ccw.apply(form(action='save', service='cloud-server', serial='WA-TA-00', company='Edited on web',
                       orig_service='cloud-server', orig_serial='WA-TA-00'))
        path = self.dir / 's.sql'
        path.write_text(dump('cloud_server', [['WA-TA-00', 'A1', 'Dump Name', 'a', 'b', 'S'],
                                              ['DUMP-1', 'A2', 'From dump', 'a', 'b', 'M']]), encoding='utf-8')
        cloud_customer_import.import_files(self.db, path)
        self.assertEqual(self.rows(), [('cloud-server', 'DUMP-1', 'From dump', 1),
                                       ('cloud-server', 'WA-TA-00', 'Edited on web', 1),
                                       ('cloud-server', 'WEB-1', 'Added on web', 1)])

    def test_http_post_redirects_and_checks_token(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), cloud_check_web.Handler)
        base = f'http://127.0.0.1:{server.server_address[1]}'
        threading.Thread(target=server.serve_forever, daemon=True).start()
        opener = urllib.request.build_opener(NoRedirect)

        def post(fields, origin=base):
            req = urllib.request.Request(base + '/customers', data=urllib.parse.urlencode(fields).encode(),
                                         method='POST', headers={'Origin': origin})
            try:
                with opener.open(req) as r:
                    return r.status, r.headers, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.headers, e.read().decode()
        try:
            ok = {'token': cloud_job_web.TOKEN, 'action': 'save', 'service': 'cloud-server', 'serial': 'H-1',
                  'company': '<b>Co</b>', 'date': '2026-12-10'}
            status, headers, _ = post(ok)
            self.assertEqual(status, 303)
            self.assertRegex(headers['Location'], r'^/\?date=2026-12-10&notice=[A-Za-z0-9_-]+#customers$')
            with opener.open(base + headers['Location'].split('#')[0]) as r:
                page = r.read().decode()
            self.assertIn('เพิ่ม H-1', page)
            self.assertIn('id="cust-dlg"', page)
            self.assertIn('data-cust-edit=', page)
            status, _, detail = (lambda r: (r.status, None, r.read().decode()))(
                opener.open(base + '/customer?service=cloud-server&serial=H-1&date=2026-12-10'))
            self.assertEqual(status, 200)
            self.assertIn('&lt;b&gt;Co&lt;/b&gt;', detail)
            for bad in ('/customer?service=x&serial=H-1', '/customer?service=cloud-server&serial=NOPE-9'):
                try:
                    opener.open(base + bad)
                    self.fail(bad)
                except urllib.error.HTTPError as e:
                    self.assertIn(e.code, (400, 404))
            self.assertNotIn('<b>Co</b>', page)
            with opener.open(base + '/export.csv?report=customers&date=2026-12-10') as r:
                self.assertEqual(r.headers['Content-Type'], 'text/csv; charset=utf-8')
                self.assertIn('attachment; filename="cloud-check-customers-2026-12-10.csv"', r.headers['Content-Disposition'])
                self.assertIn('H-1', r.read().decode('utf-8-sig'))
            try:
                opener.open(base + '/export.csv?report=nope')
                self.fail('bad report')
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 400)
            self.assertEqual(post({**ok, 'serial': 'H-2', 'token': 'stale'})[0], 400)
            self.assertEqual(post({**ok, 'serial': 'H-3'}, origin='https://evil.example')[0], 400)
            self.assertNotIn('H-2', [r[1] for r in self.rows()])
            self.assertNotIn('H-3', [r[1] for r in self.rows()])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()
