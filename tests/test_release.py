"""Release files that say x64 in their names. The examples follow what we met when we added Arm64 to a real project."""

import tempfile
import unittest
from pathlib import Path

from portwright.check import check
from portwright.frameworks.release import release_findings
from portwright.sources import LocalSource
from tests.test_frameworks import csproj


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def places(self, name, text):
        self.write(name, text)
        source = LocalSource(self.root)
        found = [f"{place['path']}:{place['line']}" for item in release_findings(source, source.files, 'sample') for place in item['evidence']]
        (self.root / name).unlink()
        return found

    def test_names_of_the_project(self):
        for name, line in (('scripts/release.mjs', 'const portable = `sample_${version}_x64-portable.zip`;'),
                           ('.github/workflows/release.yml', '      - run: 7z a Sample-${{ github.ref_name }}-win-x64.zip out'),
                           ('pack.ps1', 'Compress-Archive out "Sample-$version-windows-amd64.zip"'),
                           ('.github/workflows/release.yml', '      - run: gh release upload v1 dist/Sample-x64-setup.exe')):
            self.assertEqual(self.places(name, f'\n{line}\n'), [f'{name}:2'], line)

    def test_other_names(self):
        for name, line in (('scripts/get.mjs', "const tool = 'https://example.com/sample-x64.zip';"), ('scripts/get.mjs', "const tool = 'redis-x64.zip';"),
                           ('pack.ps1', '# Sample-x64.zip'), ('pack.ps1', 'Copy-Item Sample-*-x64.zip out'), ('pack.ps1', 'curl.exe -O Sample-x64.zip'),
                           ('scripts/test-install.ps1', "$file = 'Sample-x64.zip'"), ('pack.ps1', "$name = 'Sample-linux-x64.zip'"), ('src/main.ts', "const name = 'sample-x64.zip';")):
            self.assertEqual(self.places(name, line), [], line)

    def test_project_that_knows_windows_on_arm(self):
        line = '      - run: 7z a Sample-x64.zip out\n'
        for more in ('    runs-on: windows-11-arm\n', '      - run: 7z a Sample-win-arm64.zip out\n'):
            self.assertEqual(self.places('.github/workflows/release.yml', line + more), [], more)

    def test_only_in_a_report_without_an_arm64_target(self):
        (self.root / 'sample').mkdir()
        self.root = self.root / 'sample'
        self.write('pack.ps1', 'Compress-Archive out Sample-x64.zip\n')
        for more, expected in (([], True), (['<RuntimeIdentifiers>win-x64;win-arm64</RuntimeIdentifiers>'], False)):
            self.write('Sample.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>', *more]))
            report = check(str(self.root))
            found = [item for item in report['findings'] if item['code'] == 'release-names-x64']
            self.assertEqual(bool(found), expected, more)
            if expected:
                self.assertEqual((found[0]['level'], report['route']), ('review', 'add-target'))


if __name__ == '__main__':
    unittest.main()
