"""The toolbar and the guide on the website."""

import importlib.util
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec('markdown_it'), 'needs markdown-it-py')
class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'scripts'))
        global site_pages
        import site_pages
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.output = Path(folder.name) / 'site'
        shutil.copytree(ROOT / 'site', cls.output)
        site_pages.write(cls.output)
        cls.pages = {page.parent.relative_to(cls.output).as_posix(): page.read_text(encoding='utf-8') for page in cls.output.rglob('index.html')}

    def test_every_page_has_the_same_toolbar(self):
        self.assertLessEqual({'.', 'apps', 'guide'}, set(self.pages))
        bars = set()
        for place, text in self.pages.items():
            bar = re.search(r'<header>.*?</header>', text, re.S)[0]
            self.assertEqual(int(place != '.'), bar.count('aria-current'), place)
            for link in re.findall(r'(?:href|src)="(\.[^"#]*)', bar):
                target = self.output / place / link
                self.assertTrue(target.is_file() or (target / 'index.html').is_file(), f'{place}: {link}')
            bars.add(bar.replace(' aria-current="page"', '').replace('"../', '"./').replace('"./"', '""').replace('"./', '"'))
        self.assertEqual(1, len(bars))
        self.assertFalse((self.output / 'header.html').exists())

    def test_guide_has_everything(self):
        page, text = self.pages['guide'], (ROOT / 'docs' / 'quickstart.md').read_text(encoding='utf-8')
        code = re.sub(r'```.*?```', '', text, flags=re.S)
        self.assertEqual(len(re.findall(r'^#+ ', code, re.M)), len(re.findall(r'<h[1-6] id=', page)))
        self.assertEqual(len(re.findall(r'^\|[ -]+-', code, re.M)), page.count('<table>'))
        self.assertEqual(text.count('```') // 2, page.count('<pre>'))
        self.assertIn('id="3-build-it-then-inspect-it"', page)
        self.assertNotIn('](', page)
        self.assertNotIn('{{', page)

    def test_links(self):
        _, article = site_pages.guide('# A\n\n[a](inspect.md#use-it) [b](../README.md#install) [c](#a) [d](https://x.test/)')
        self.assertEqual(['https://github.com/kim-fung/portwright/blob/main/docs/inspect.md#use-it', '../#install', '#a', 'https://x.test/'], re.findall(r'href="([^"]*)"', article))
        for text in ('[a](gone.md)', '[a](#gone)'):
            with self.assertRaises(ValueError):
                site_pages.guide(text)

    def test_html_is_shown_as_text(self):
        self.assertNotIn('<script', site_pages.guide('<script>x</script>')[1])


if __name__ == '__main__':
    unittest.main()
