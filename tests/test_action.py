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
        self.assertEqual(self.run_action('App', REQUIRE='plugins/addon.node\n')[0], 1)

    def test_module_for_another_processor(self):
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/plugins/addon.node', make_pe('x64'))
        code, output, log = self.run_action('App')
        self.assertEqual((code, output), (1, 'passed=false'))
        self.assertIn('allow: "plugins/addon.node"', log)
        for allow in ('plugins/addon.node', 'Plugins\\*.node\n', './plugins/*'):
            self.assertEqual(self.run_action('App', ALLOW=allow)[0], 0, allow)
        self.assertEqual(self.run_action('App', ALLOW='other/*')[0], 1)
        # Allowing a file does not excuse one that the app links to.
        self.write('App/App.exe', make_pe('arm64', imports=['engine.dll']))
        self.write('App/engine.dll', make_pe('x64'))
        self.assertEqual(self.run_action('App', ALLOW='*')[0], 1)

    def test_emulated_helper_with_its_own_dll(self):
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/tools/encode.exe', make_pe('x64', imports=['codec.dll']))
        self.write('App/tools/codec.dll', make_pe('x64'))
        self.assertEqual(self.run_action('App')[0], 0)
        # The helper can load this one by name. The app is in another folder.
        self.write('App/tools/other.dll', make_pe('x64'))
        self.assertEqual(self.run_action('App')[0], 0)
        self.write('App/tools/old.dll', make_pe('x86'))
        self.assertEqual(self.run_action('App')[0], 1)

    def test_runtime_file_from_microsoft(self):
        # The Arm64 package of the Visual C++ runtime contains this file as Arm64EC.
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/vcruntime140_1.dll', make_pe('x64', hybrid=True))
        self.assertEqual(self.run_action('App')[0], 0)
        self.write('App/vcruntime140_1.dll', make_pe('x64'))
        self.assertEqual(self.run_action('App')[0], 1)

        # Only this file, and only for an Arm64 app.
        self.assertEqual(self.run_action('App', MAIN='App.exe', EXPECT='x64')[0], 1)
        self.write('App/vcruntime140_1.dll', make_pe('x64', hybrid=True))
        self.write('App/msvcp140.dll', make_pe('x64', hybrid=True))
        self.assertEqual(self.run_action('App')[0], 1)

    def test_addon_beside_a_helper(self):
        # node-pty keeps its addon and its helper program in one folder. The app loads the addon.
        folder = 'App/node_modules/node-pty/build/Release'
        self.write('App/App.exe', make_pe('arm64'))
        self.write(f'{folder}/winpty-agent.exe', make_pe('x64'))
        self.write(f'{folder}/winpty.dll', make_pe('x64'))
        code, _, log = self.run_action('App')
        self.assertEqual(code, 0)
        self.assertRegex(log, r'x64\s+module\s+for a helper\s+node_modules/node-pty/build/Release/winpty.dll')
        self.write(f'{folder}/pty.node', make_pe('x64'))
        self.assertEqual(self.run_action('App')[0], 1)

    def test_required_file_in_a_subfolder(self):
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/plugins/addon.node', make_pe('arm64', imports=['engine.dll']))
        self.write('App/plugins/engine.dll', make_pe('x64'))
        self.assertEqual(self.run_action('App', REQUIRE='plugins/addon.node', ALLOW='plugins/*')[0], 1)
        # Windows skips that copy and finds the one beside the app.
        self.write('App/engine.dll', make_pe('arm64'))
        self.assertEqual(self.run_action('App', REQUIRE='plugins/addon.node', ALLOW='plugins/*')[0], 0)

    def test_files_that_cannot_be_read(self):
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/prebuilds/linux-x64/addon.node', b'\x7fELF')
        self.assertEqual(self.run_action('App')[0], 0)
        for data in (b'', b'damaged'):
            self.write('App/prebuilds/linux-x64/addon.node', data)
            self.assertEqual(self.run_action('App')[0], 1)
        self.write('App/prebuilds/linux-x64/addon.node', b'\xcf\xfa\xed\xfe')
        self.write('App/engine.dll', b'MZ')
        code, _, log = self.run_action('App')
        self.assertEqual(code, 1)
        self.assertIn('could not be read', log)
        self.assertEqual(self.run_action('App', ALLOW='engine.dll')[0], 0)

    def test_encrypted_file_that_the_app_links_to(self):
        self.write('app.zip', b'')
        with zipfile.ZipFile(self.root / 'app.zip', 'w') as archive:
            archive.writestr('App.exe', make_pe('arm64', imports=['engine.dll']))
            archive.writestr('engine.dll', make_pe('x64'))
            archive.writestr('other.dll', make_pe('x64'))
        data = bytearray((self.root / 'app.zip').read_bytes())
        for name in (b'engine.dll', b'other.dll'):
            data[data.rindex(name) - 46 + 8] |= 1
        self.write('app.zip', bytes(data))
        self.assertEqual(self.run_action('app.zip', ALLOW='other.dll')[0], 1)
        code, _, log = self.run_action('app.zip', ALLOW='*.dll')
        self.assertEqual(code, 1)
        self.assertIn('The app needs "engine.dll"', log)
        self.assertNotIn('allow:', log)

    def test_updaters(self):
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/AppUpdater.exe', make_pe('x64'))
        self.assertEqual(self.run_action('App')[0], 0)
        # Here the updater is the product.
        self.write('Tool/DriverUpdater.exe', make_pe('x64'))
        self.write('Tool/crashhelper.exe', make_pe('arm64'))
        self.assertEqual(self.run_action('Tool')[0], 1)
        self.write('Deep/DriverUpdater.exe', make_pe('arm64'))
        self.write('Deep/tools/7za.exe', make_pe('arm64'))
        code, _, log = self.run_action('Deep')
        self.assertEqual(code, 1)
        self.assertIn('main: "DriverUpdater.exe"', log)
        self.assertEqual(self.run_action('Deep', MAIN='DriverUpdater.exe')[0], 0)

    def test_allowed_files_are_shown(self):
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/p[1]/x.dll', make_pe('x64'))
        log = self.run_action('App', ALLOW='p[1]/x.dll')[2]
        self.assertIn('App.exe is Arm64; 1 other file(s) were allowed', log)
        self.assertRegex(log, r'x64\s+module\s+allowed\s+p\[1\]/x.dll')

    def test_copies_for_other_processors(self):
        self.write('App/App.exe', make_pe('arm64'))
        self.write('App/eng.win32-x64-msvc.node', make_pe('x64'))
        self.assertEqual(self.run_action('App')[0], 1)
        self.write('App/eng.win32-arm64-msvc.node', make_pe('arm64'))
        self.write('App/lib/win-x64/a.dll', make_pe('x64'))
        self.write('App/lib/arm64/a.dll', make_pe('arm64'))
        self.assertEqual(self.run_action('App')[0], 0)
        # Only folders below the matching copy say what a file is for.
        self.write('Top/App-win64/App.exe', make_pe('arm64'))
        self.write('Top/App-win64/core.dll', make_pe('arm64'))
        self.write('Top/App-win64/x64/core.dll', make_pe('x64'))
        self.assertEqual(self.run_action('Top')[0], 0)
        self.write('Top/App-win64/plugins/core.dll', make_pe('x64'))
        self.assertEqual(self.run_action('Top')[0], 1)
        # A copy for something else does not help.
        self.write('App/one/x64/core.dll', make_pe('x64'))
        self.write('App/two/arm64/core.dll', make_pe('arm64'))
        self.assertEqual(self.run_action('App')[0], 1)

    def test_required_file_without_an_app(self):
        self.write('Addon/addon.node', make_pe('arm64', imports=['engine.dll']))
        self.write('Addon/engine.dll', make_pe('x64'))
        self.assertEqual(self.run_action('Addon', REQUIRE='addon.node')[0], 1)

    def test_required_file_does_not_choose_the_app(self):
        self.write('App/One.exe', make_pe('arm64'))
        self.write('App/Two.exe', make_pe('x64'))
        self.write('App/engine.dll', make_pe('arm64'))
        self.assertEqual(self.run_action('App', REQUIRE='engine.dll')[0], 1)
        self.assertEqual(self.run_action('App', REQUIRE='engine.dll', MAIN='One.exe')[0], 0)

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
