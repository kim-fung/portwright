"""The GitHub Action, run the way action.yml runs it."""

import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.pe_files import make_pe

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/action.py'


class ActionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def run_action(self, path, **settings):
        values = {'PATH': path, 'MAIN': '', 'REQUIRE': '', 'EXPECT': 'arm64', 'FAIL': 'true', **settings}
        (self.root / 'output').unlink(missing_ok=True)
        (self.root / 'summary').unlink(missing_ok=True)
        result = subprocess.run([sys.executable, '-I', '-X', 'utf8', '-B', str(SCRIPT)], capture_output=True, encoding='utf-8', cwd=self.root, env={
            **os.environ, **{f'PORTWRIGHT_{name}': value for name, value in values.items()},
            'GITHUB_WORKSPACE': str(self.root), 'GITHUB_OUTPUT': str(self.root / 'output'), 'GITHUB_STEP_SUMMARY': str(self.root / 'summary')})
        self.assertEqual(result.stderr, '')
        return result.returncode, (self.root / 'output').read_text(encoding='utf-8').strip(), result.stdout

    def test_native_app_passes(self):
        self.write('dist/App/App.exe', make_pe('arm64'))
        self.assertEqual(self.run_action('dist/App')[:2], (0, 'passed=true'))
        self.assertIn('| App.exe | Arm64 | main | ok |', (self.root / 'summary').read_text(encoding='utf-8'))

    def test_emulated_app_fails(self):
        self.write('dist/App/App.exe', make_pe('x64'))
        code, output, log = self.run_action('dist/App')
        self.assertEqual((code, output), (1, 'passed=false'))
        self.assertIn('::error title=Portwright::App: App.exe is x64, so Windows on Arm runs it with emulation.', log)
        code, output, log = self.run_action('dist/App', FAIL='false')
        self.assertEqual((code, output, '::warning' in log, '::error' in log), (0, 'passed=false', True, False))
        self.assertEqual(self.run_action('dist/App', EXPECT='x64')[0], 0)

    def test_every_match_of_a_wildcard_is_checked(self):
        for name, arch in (('one', 'arm64'), ('two', 'x64')):
            self.write(f'dist/{name}-arm64.zip', b'')
            with zipfile.ZipFile(self.root / f'dist/{name}-arm64.zip', 'w') as archive:
                archive.writestr('App.exe', make_pe(arch))
        code, _, log = self.run_action('dist/*-arm64.zip')
        self.assertEqual((code, log.count('::error')), (1, 1))
        self.assertIn('two-arm64.zip', log)
        self.assertEqual(self.run_action('dist/one*.zip')[0], 0)

    def test_required_file(self):
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/plugins/addon.node', make_pe('x64'))
        self.assertEqual(self.run_action('App')[0], 0)
        self.assertEqual(self.run_action('App', REQUIRE='plugins/addon.node\n')[0], 1)

    def test_problems_are_explained(self):
        self.write('two/One.exe', make_pe('arm64'))
        self.write('two/Two.exe', make_pe('arm64'))
        self.write('text.txt', b'text')
        for path, settings, message in (('missing/*', {}, 'Nothing was found'), ('', {'EXPECT': 'mips'}, 'expect must be one of'), ('two', {}, 'main: "One.exe"'), ('text.txt', {}, 'Pass an app folder')):
            code, output, log = self.run_action(path, **settings)
            self.assertEqual((code, output), (1, 'passed=false'), path)
            self.assertIn(message, log)

    def test_file_names_cannot_add_workflow_commands(self):
        self.write('App/App.exe', make_pe('x64'))
        log = self.run_action('App/none%0A\n::set-output name=x::y')[2]
        self.assertEqual([line for line in log.splitlines() if line.startswith('::')], [line for line in log.splitlines() if line.startswith('::error title=Portwright::')])


if __name__ == '__main__':
    unittest.main()
