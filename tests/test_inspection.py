import io
import json
import os
import platform
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from portwright.cli import main
from portwright.inspection import inspect_package, render_inspection
from portwright.pe import manifest_opts_in, read_binary
from tests.pe_files import MISPLACED, OPT_IN, make_pe


class ClassifierTests(unittest.TestCase):
    def read(self, *args, **options):
        return read_binary(io.BytesIO(make_pe(*args, **options)))

    def test_native_and_hybrid(self):
        self.assertEqual([self.read(m).arch for m in ('arm64', 'x64', 'x86')], ['arm64', 'x64', 'x86'])
        self.assertEqual(self.read('x64', hybrid=True).arch, 'arm64ec')
        self.assertEqual(self.read('arm64', hybrid=True).arch, 'arm64x')
        self.assertEqual(self.read(0x1C4).arch, '0x01C4')

    def test_managed(self):
        cases = {('x86', 0x1): 'anycpu', ('x86', 0x9): 'anycpu', ('x86', 0x3): 'x86', ('x86', 0x20003): 'x86',
                 ('x86', 0x0): 'x86', ('x64', 0x1): 'x64', ('x64', 0x4): 'x64', ('arm64', 0x1): 'arm64'}
        for (machine, flags), expected in cases.items():
            with self.subTest(machine=machine, flags=flags):
                found = self.read(machine, clr=flags)
                self.assertEqual((found.arch, found.managed), (expected, True))

    def test_manifest_and_imports(self):
        self.assertFalse(self.read('x86', clr=1, manifest='<assembly/>').arm64_opt_in)
        self.assertTrue(self.read('x86', clr=1, manifest=OPT_IN).arm64_opt_in)
        self.assertEqual(self.read(imports=['KERNEL32.dll', 'Engine.dll']).imports, ('kernel32.dll', 'engine.dll'))
        self.assertEqual(self.read('x86', manifest='<assemblyIdentity name="Nullsoft.NSIS.exehead"/>').installer, 'NSIS')
        self.assertEqual(self.read('x86', section=b'.wixburn').installer, 'WiX')

    def test_manifest_values_windows_accepts(self):
        # Each case was compiled and started on a Windows 11 Arm64 device.
        value = 'amd64 arm64'
        for accepted in ('arm64', 'AMD64 ARM64', ' amd64  arm64 ', '\n amd64 arm64 \n', 'amd64 <!-- note --> arm64'):
            self.assertTrue(manifest_opts_in(OPT_IN.replace(value, accepted)), accepted)
        for rejected in ('amd64', 'amd64 arm64\n', '\namd64 arm64\n', 'amd64\tarm64'):
            self.assertFalse(manifest_opts_in(OPT_IN.replace(value, rejected)), rejected)
        for text in (MISPLACED, OPT_IN.replace('SMI/2024', 'SMI/2020'), f'<a><!-- {OPT_IN} --></a>', '<broken', '<!DOCTYPE a>' + OPT_IN):
            self.assertFalse(manifest_opts_in(text), text)
        self.assertTrue(manifest_opts_in('<?xml version="1.0" encoding="utf-8"?>' + OPT_IN))

    def test_truncated_headers_are_errors(self):
        data = make_pe('x86', clr=1)
        for size in (0, 63, 134, 300, 0x400):
            with self.subTest(size=size), self.assertRaises(ValueError):
                read_binary(io.BytesIO(data[:size]))
        with self.assertRaises(ValueError):
            read_binary(io.BytesIO(make_pe('x64')[:0x450]))

    @unittest.skipUnless(os.name == 'nt', 'Windows files')
    def test_files_shipped_with_windows(self):
        windows = Path(os.environ['WINDIR'])
        framework = windows / 'Microsoft.NET/Framework/v4.0.30319'
        expected = {framework / 'System.Core.dll': 'anycpu', framework / 'RegAsm.exe': 'x86'}
        if platform.machine() == 'ARM64':
            expected[windows / 'System32/kernel32.dll'] = 'arm64x'
        for path, arch in expected.items():
            with self.subTest(path=path.name), path.open('rb') as stream:
                self.assertEqual(read_binary(stream).arch, arch)


class InspectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.app = self.write('Demo App.exe')

    def write(self, name, *args, **options):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(make_pe(*args, **options))
        return path

    def cli(self, *args, target=None):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            status = main(['inspect', str(target or self.root), *args])
        return status, out.getvalue(), err.getvalue()

    def codes(self, *args, **options):
        report = inspect_package(self.root, *args, **options)
        return {item['path']: (item['role'], item['code']) for item in report['files']}

    def test_strict_is_opt_in(self):
        self.write(self.app.name, 'x64')
        self.assertEqual(self.cli()[0], 0)
        code, output, errors = self.cli('--strict', '--json')
        self.assertEqual((code, errors), (3, ''))
        report = json.loads(output)
        self.assertEqual((report['schema_version'], report['files'][0]['arch'], report['required_mismatches']), (2, 'x64', 1))
        self.assertEqual(self.cli('--strict', '--expect', 'x64')[0], 0)
        self.assertRegex(self.cli()[1], r'x64\s+main\s+emulated')
        self.assertRegex(self.cli('--expect', 'x86')[1], r'x64\s+main\s+mismatch')

    def test_linked_modules_are_required(self):
        self.write(self.app.name, imports=['KERNEL32.dll', 'Engine.dll'])
        self.write('engine.dll', imports=['codec.dll'])
        self.write('codec.dll', 'x64')
        self.write('plugins/codec.dll', 'x64')
        found = self.codes()
        self.assertEqual(found['codec.dll'], ('linked', 'required-mismatch'))
        self.assertEqual(found['plugins/codec.dll'], ('module', 'review-architecture'))
        self.assertEqual(self.cli('--strict')[0], 3)
        self.assertIn('needs 1 file(s) it cannot load', self.cli()[1])
        (self.root / 'codec.dll').write_bytes(b'')
        self.assertEqual(self.codes()['codec.dll'], ('linked', 'required-mismatch'))

    def test_quote_that_windows_powershell_leaves(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            Path(folder, 'my app').mkdir()
            Path(folder, 'my app', 'a.exe').write_bytes(make_pe())
            self.assertEqual(main(['inspect', str(Path(folder, 'my app')) + '"']), 0)

    def test_runtime_that_is_not_included(self):
        self.write(self.app.name, imports=['KERNEL32.dll', 'VCRUNTIME140.dll', 'engine.dll'])
        self.write('engine.dll', imports=['MSVCP140.dll', 'vcruntime140.dll'])
        status, output, _ = self.cli('--strict')
        self.assertEqual(status, 0)
        self.assertIn("The app needs msvcp140.dll, vcruntime140.dll from the Visual C++ runtime, and they are not in the app's folder.", output)
        # One EXE can have its DLLs beside it.
        self.write('vcruntime140.dll')
        self.assertNotIn('The app needs', self.cli(target=self.app)[1])
        self.assertIn('The app needs msvcp140.dll from', self.cli()[1])
        self.write('msvcp140.dll')
        self.assertNotIn('The app needs', self.cli()[1])
        # A copy for x64 is a problem of its own, and an emulated app says enough.
        self.write('msvcp140.dll', 'x64')
        self.assertNotIn('The app needs', self.cli()[1])
        (self.root / 'msvcp140.dll').unlink()
        self.write(self.app.name, 'x64', imports=['msvcp140.dll'])
        self.assertNotIn('The app needs', self.cli()[1])

    def test_runtime_in_another_folder(self):
        self.write(self.app.name, imports=['vcruntime140.dll'])
        self.write('python/vcruntime140.dll')
        self.write('python/python.exe', imports=['vcruntime140.dll'])
        self.assertIn('The app needs vcruntime140.dll', self.cli()[1])
        self.assertNotIn('The app needs', self.cli('--main', 'python/python.exe')[1])

    def test_runtime_of_a_required_file(self):
        self.write(self.app.name)
        self.write('addons/fast.node', imports=['vcruntime140_1.dll'])
        self.assertNotIn('The app needs', self.cli()[1])
        self.assertIn('The app needs vcruntime140_1.dll', self.cli('--require', 'addons/fast.node')[1])
        self.write('addons/vcruntime140_1.dll')
        self.assertNotIn('The app needs', self.cli('--require', 'addons/fast.node')[1])

    def test_runtime_of_an_msix_package(self):
        self.write(self.app.name, imports=['vcruntime140.dll'])
        manifest = self.root / 'AppxManifest.xml'
        needs = '<Package><Dependencies>{}<PackageDependency MinVersion="14.0.0.0" Name="Microsoft.{}" /></Dependencies></Package>'
        for text, encoding, missing in ((needs.format('', 'VCLibs.140.00.UWPDesktop'), 'utf-8', False), (needs.format('', 'VCLibs.140.00.UWPDesktop'), 'utf-16', False),
                                        (needs.format('', 'WindowsAppRuntime.1.8'), 'utf-16', True), (needs.format('<!-- Microsoft.VCLibs -->', 'WindowsAppRuntime.1.8'), 'utf-8', True)):
            manifest.write_text(text, encoding)
            archive = self.root.parent / f'{self.root.name}.msix'
            self.addCleanup(archive.unlink, True)
            with zipfile.ZipFile(archive, 'w') as package:
                package.write(self.app, self.app.name)
                package.write(manifest, manifest.name)
            for target in (self.root, archive, self.app):
                self.assertEqual('The app needs' in self.cli(target=target)[1], missing, (target, text))

    def test_msi(self):
        package = self.root / 'App.msi'
        package.write_bytes(bytes.fromhex('d0cf11e0a1b11ae1') + bytes(512))
        status, _, errors = self.cli(target=package)
        self.assertEqual(status, 1)
        self.assertIn('msiexec /a "App.msi" TARGETDIR=', errors)

    def test_mixed_mode_app_reports_its_native_imports(self):
        self.write(self.app.name, clr=0, imports=['engine.dll'])
        self.write('engine.dll', 'x64')
        self.assertEqual(self.cli('--strict')[0], 3)

    def test_windows_skips_wrong_copies_of_its_own_dlls(self):
        self.write(self.app.name, imports=['version.dll', 'VCRUNTIME140.dll'])
        self.write('version.dll', 'x64')
        self.assertEqual(self.codes()['version.dll'], ('linked', 'windows-copy'))
        self.assertEqual(self.cli('--strict')[0], 0)
        self.write('vcruntime140.dll', 'x64')
        code, output, _ = self.cli('--strict')
        self.assertEqual(code, 3)
        self.assertIn('Ship the Arm64 Visual C++ runtime', output)

    def test_net_launcher_needs_its_program_dll(self):
        self.write('Demo App.dll', 'x64', clr=1)
        self.assertEqual(self.cli('--strict')[0], 3)
        self.write('Demo App.dll', 'x86', clr=1)
        self.assertEqual(self.cli('--strict')[0], 0)

    def test_what_each_process_can_load(self):
        for name, options in {'any.dll': dict(machine='x86', clr=1), 'il64.dll': dict(machine='x64', clr=1),
                              'ec.dll': dict(machine='x64', hybrid=True), 'armx.dll': dict(machine='arm64', hybrid=True),
                              'x64.dll': dict(machine='x64'), 'arm.dll': {}}.items():
            self.write(name, options.pop('machine', 'arm64'), **options)
        loadable = {name for name, (_, code) in self.codes().items() if code == 'match'}
        self.assertEqual(loadable, {'Demo App.exe', 'any.dll', 'armx.dll', 'arm.dll'})
        self.write(self.app.name, 'x64', hybrid=True)
        loadable = {name for name, (_, code) in self.codes(expect='arm64ec').items() if code == 'match'}
        self.assertEqual(loadable, {'Demo App.exe', 'ec.dll', 'armx.dll', 'x64.dll', 'il64.dll'})
        self.assertIn('--expect arm64ec', self.cli()[1])

    def test_anycpu_framework_app_needs_to_opt_in(self):
        self.write(self.app.name, 'x86', clr=1)
        self.assertEqual(self.cli('--strict')[0], 3)
        self.assertIn('emulated x64 by default', self.cli()[1])
        self.assertIn('Next: Set PreferNativeArm64', self.cli()[1])
        self.assertEqual(self.cli('--strict', '--expect', 'x64')[0], 0)
        self.write('sqlite3.dll', 'x64')
        self.assertIn('Next: Get Arm64 versions', self.cli()[1])
        self.write(self.app.name, 'x86', clr=1, manifest=OPT_IN)
        self.assertEqual(self.cli('--strict')[0], 3)
        self.assertEqual(self.cli('--strict', '--allow', 'sqlite3.dll')[0], 0)

    def test_setting_that_windows_ignores(self):
        self.write(self.app.name, 'x86', clr=1, manifest=MISPLACED)
        code, output, _ = self.cli('--strict')
        self.assertEqual(code, 3)
        self.assertIn('Windows ignores the setting', output)

    def test_external_manifest(self):
        self.write(self.app.name, 'x86', clr=1)
        (self.root / 'Demo App.exe.manifest').write_text(OPT_IN)
        self.assertEqual(self.cli('--strict')[0], 0)
        self.assertEqual(self.cli('--strict', target=self.app)[0], 0)
        self.write(self.app.name, 'x86', clr=1, manifest='<assembly/>')
        self.assertEqual(self.cli('--strict')[0], 3)

    def test_updater_beside_a_versioned_folder(self):
        self.app.unlink()
        self.write('Update.exe', 'x86', clr=1)
        self.write('app-1.0/Demo App.exe')
        self.assertEqual(inspect_package(self.root)['main'], 'app-1.0/Demo App.exe')

    def test_helpers_and_other_copies(self):
        self.write('tools/elevate.exe', 'x86')
        self.write('lib/prebuilds/win32-x64/key.node', 'x64')
        self.write('lib/prebuilds/win32-arm64/key.node')
        self.write('runtimes/win-x64/native/only.dll', 'x64')
        found = self.codes()
        self.assertEqual(found['tools/elevate.exe'], ('helper', 'review-architecture'))
        self.assertEqual(found['lib/prebuilds/win32-x64/key.node'], ('module', 'other-architecture'))
        self.assertEqual(found['runtimes/win-x64/native/only.dll'], ('module', 'review-architecture'))
        self.assertEqual(self.cli('--strict')[0], 3)
        self.assertEqual(self.cli('--strict', '--allow', 'runtimes/win-x64/*')[0], 0)

    def test_explicitly_required_module(self):
        self.write('lib/prebuilds/key.node', 'x64')
        code, output, _ = self.cli('--strict', '--require', r'lib\prebuilds\key.node')
        self.assertEqual(code, 3)
        self.assertRegex(output, r'x64\s+required\s+cannot load\s+lib/prebuilds/key.node')

    def test_several_apps(self):
        self.write('helper.exe', 'x86')
        code, output, error = self.cli('--strict')
        self.assertEqual(code, 1)
        self.assertIn('2 apps were found; 1 not Arm64', output)
        self.assertIn('--main', error)
        self.assertEqual(self.cli()[0], 0)
        self.assertEqual(self.cli('--main', 'Demo App.exe', '--strict')[0], 0)

    def test_installers_are_not_mistaken_for_the_app(self):
        self.app.unlink()
        setup = self.write('Setup.exe', 'x86')
        for target in (self.root, setup):
            code, output, _ = self.cli('--strict', target=target)
            self.assertEqual(code, 1)
            self.assertIn('Setup.exe is an installer', output)
        renamed = self.write('Demo-1.0.exe', 'x86', manifest='<assemblyIdentity name="JR.Inno.Setup"/>')
        self.assertIn('is an installer', self.cli(target=renamed)[1])

    def test_single_files(self):
        self.assertEqual(self.cli('--strict', target=self.app)[0], 0)
        dll = self.write('x64.dll', 'x64')
        self.assertEqual(self.cli('--strict', target=dll)[0], 3)
        text = self.root / 'notes.txt'
        text.write_text('hello')
        self.assertIn('Pass an app folder', self.cli(target=text)[2])

    def test_zip_is_read_without_extraction(self):
        self.write(self.app.name, imports=['engine.dll'])
        archive = self.root / 'Demo-1.0.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
            output.write(self.app, 'Demo-1.0/Demo App.exe')
            output.writestr('Demo-1.0/engine.dll', make_pe('x64'))
            output.writestr('../outside.dll', make_pe('x64'))
        before = sorted(self.root.iterdir())
        report = inspect_package(archive)
        self.assertEqual(report['main'], 'Demo-1.0/Demo App.exe')
        self.assertEqual(report['required_mismatches'], 1)
        self.assertEqual(report['skipped'], [{'path': '../outside.dll', 'reason': 'unsafe-name'}])
        self.assertEqual(sorted(self.root.iterdir()), before)
        with patch('portwright.inspection.MAX_MEMBER', 100):
            with self.assertRaisesRegex(ValueError, 'No EXE'):
                inspect_package(archive)

    def test_damaged_and_duplicate_zip_members(self):
        for method in (zipfile.ZIP_DEFLATED, zipfile.ZIP_LZMA):
            archive = self.root / 'damaged.zip'
            with zipfile.ZipFile(archive, 'w', method) as output:
                output.writestr('App.exe', make_pe())
                output.writestr('extra.dll', make_pe())
                output.writestr('EXTRA.dll', make_pe('x64'))
                offset = output.getinfo('extra.dll').header_offset
            data = bytearray(archive.read_bytes())
            data[offset + 45:offset + 65] = b'\xff' * 20
            archive.write_bytes(data)
            skipped = {item['path']: item['reason'] for item in inspect_package(archive)['skipped']}
            self.assertEqual(skipped, {'extra.dll': 'unreadable-file', 'EXTRA.dll': 'duplicate-name'})

    def test_redirected_output_with_unusual_names(self):
        self.write('\u65e5\u672c\u8a9e.dll', 'x64')
        result = subprocess.run([sys.executable, '-m', 'portwright', 'inspect', str(self.root)], capture_output=True,
                                cwd=Path(__file__).parents[1], env={**os.environ, 'PYTHONIOENCODING': 'cp1252', 'PYTHONUTF8': '0'})
        self.assertEqual((result.returncode, result.stderr), (0, b''))

    def test_no_escape_or_missing_required_paths(self):
        for name in ('../other.node', r'C:\external.dll', '/outside.dll', 'missing.pyd', self.app.name):
            with self.subTest(name=name):
                self.assertEqual(self.cli('--require', name)[0], 1)
        self.assertEqual(self.cli('--main', '../Demo App.exe')[0], 1)
        self.assertEqual(self.cli('--main', 'missing.exe')[0], 1)

    def test_unreadable_and_unknown_files(self):
        self.write('future.dll', 0x9999)
        (self.root / 'empty.node').write_bytes(b'')
        code, output, _ = self.cli('--strict', '--json')
        self.assertEqual(code, 3)
        self.assertIn('0x9999', output)
        self.assertIn('invalid-pe', output)
        self.assertEqual(self.cli('--strict', '--require', 'future.dll')[0], 3)
        self.assertEqual(self.cli('--require', 'empty.node')[0], 1)
        self.app.write_bytes(self.app.read_bytes()[:134])
        self.assertEqual(self.cli()[0], 1)

    def test_inaccessible_optional_vs_main(self):
        self.write('denied.dll')
        original = Path.open

        def deny(name):
            return lambda path, *args: (_ for _ in ()).throw(PermissionError()) if path.name == name else original(path, *args)

        with patch.object(Path, 'open', deny('denied.dll')):
            self.assertEqual(inspect_package(self.root)['skipped'], [{'path': 'denied.dll', 'reason': 'unreadable-file'}])
        with patch.object(Path, 'open', deny(self.app.name)):
            self.assertEqual(self.cli()[0], 1)

    def test_target_is_not_changed(self):
        before = self.app.read_bytes()
        self.cli()
        self.assertEqual(self.app.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.app])

    def test_markdown_paths_are_inert(self):
        report = inspect_package(self.root)
        report['files'][0]['path'] = '<img>|[x](url)\nnext.exe'
        text = render_inspection(report, markdown=True)
        self.assertIn(r'&lt;img&gt;\|\[x\](url)\\x0anext.exe', text)
        self.assertIn('| File |', self.cli('--markdown')[1])

    def test_links_not_followed(self):
        link = self.root / 'linked.dll'
        try:
            link.symlink_to(self.app)
        except OSError:
            self.skipTest('This account cannot create symbolic links')
        self.assertEqual(inspect_package(self.root)['skipped'], [{'path': 'linked.dll', 'reason': 'link-or-reparse-point'}])
        self.assertEqual(self.cli('--require', 'linked.dll')[0], 1)
