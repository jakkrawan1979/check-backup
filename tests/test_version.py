"""The version shown on the page, and that every module the web page needs is installed on the server."""
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cloud_check_web  # noqa: E402
import cloud_version  # noqa: E402


class VersionTest(unittest.TestCase):
    def test_page_shows_the_version_and_its_changes(self):
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        self.assertIn(f'>v{cloud_version.VERSION}</button>', page)
        self.assertIn(cloud_version.RELEASES[-1][2][0], page)
        numbers = [tuple(map(int, r[0].split('.'))) for r in cloud_version.RELEASES]
        self.assertEqual(numbers, sorted(set(numbers), reverse=True))           # newest first, no repeats

    def test_installed_commit(self):
        path = Path(tempfile.mkdtemp()) / '.deployed-commit'
        self.assertEqual(cloud_version.deployed_commit(path), '')
        path.write_text('4382f25abcdef0123456789\n')
        self.assertEqual(cloud_version.deployed_commit(path), '4382f25')
        path.write_text('<script>')
        self.assertEqual(cloud_version.deployed_commit(path), '')

    def test_every_app_module_is_installed(self):
        listed = re.search(r'^FILES=\(([^)]*)\)', (ROOT / 'deploy' / 'install.sh').read_text(), re.M).group(1).split()
        self.assertEqual(sorted(listed), sorted(p.name for p in ROOT.glob('cloud_*.py')))


class BilingualMenuTest(unittest.TestCase):
    def test_menu_and_headings_show_english_first_with_thai(self):
        page = cloud_check_web.render(date(2026, 12, 10))
        page = page.decode() if isinstance(page, bytes) else page
        for english, thai in (('Overview', 'ภาพรวม'), ('Reports', 'รายงาน'), ('Customers', 'ลูกค้า'),
                              ('Print', 'พิมพ์'), ('Add entry', 'ลงรายการ')):
            self.assertRegex(page, f'{english}(</span>)?<small>{thai}')
        self.assertIn('<h2>Customer master list<small lang="th">แฟ้มหลักลูกค้า</small></h2>', page)
        self.assertIn('Schedule &amp; alerts<small>ตั้งค่าเวลาและแจ้งเตือน', page)


if __name__ == '__main__':
    unittest.main()
