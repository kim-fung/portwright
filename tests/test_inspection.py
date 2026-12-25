import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from portwright.cli import main
from portwright.inspection import inspect_package, render_inspection
from portwright.staging import pe_machine


class InspectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.app = self.write('Demo App.exe')

    def write(self, name, machine=0xAA64):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        header = bytearray(152)
        header[:2] = b'MZ'
        struct.pack_into('<I', header, 60, 128)
        struct.pack_into('<4sH', header, 128, b'PE\0\0', machine)
        path.write_bytes(header)
        return path

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            status = main(['inspect', str(self.root), *args])
        return status, out.getvalue(), err.getvalue()

    def test_mismatch_is_opt_in(self):
        self.write(self.app.name, 0x8664)
        self.assertEqual(self.cli()[0], 0)
        code, output, errors = self.cli('--strict', '--json')
        self.assertEqual((code, errors), (3, ''))
        report = json.loads(output)
        self.assertEqual(report['schema_version'], 1)
        self.assertEqual(report['files'][0]['machine'], 'x64')
        self.assertEqual(report['required_mismatches'], 1)
        self.assertEqual(self.cli('--strict', '--expect', 'x64')[0], 0)

    def test_helper_and_prebuild_do_not_fail_strict(self):
        self.write('tools/elevate.exe', 0x14c)
        self.write('lib/prebuilds/win32-x64/key.node', 0x8664)
        self.write('lib/prebuilds/win32-arm64/key.node')
        self.write('native.pyd')
        code, output, _ = self.cli('--strict', '--json')
        self.assertEqual(code, 0)
        report = json.loads(output)
        self.assertEqual(report['review'], 2)
        self.assertEqual({f['role'] for f in report['files']}, {'main', 'helper', 'prebuild', 'possible-module'})

    def test_required_module_overrides_prebuild_role(self):
        self.write('lib/prebuilds/key.node', 0x8664)
        self.write('lib/extra.dll')
        code, output, _ = self.cli('--strict', '--require', r'lib\prebuilds\key.node', '--require', 'lib/extra.dll')
        self.assertEqual(code, 3)
        self.assertIn('required-mismatch  x64  required-module', output)

    def test_ambiguity_requires_explicit_selection(self):
        self.write('helper.exe', 0x14c)
        self.assertEqual(self.cli()[0], 1)
        self.assertEqual(self.cli('--main', 'Demo App.exe', '--strict')[0], 0)
        self.app.unlink()
        (self.root / 'helper.exe').rename(self.root / 'Setup.exe')
        self.assertIn('--main', self.cli()[2])

    def test_no_escape_or_missing_required_paths(self):
        for name in ('../other.node', r'C:\external.dll', '/outside.dll', 'missing.pyd', self.app.name):
            with self.subTest(name=name):
                self.assertEqual(self.cli('--require', name)[0], 1)
        self.assertEqual(self.cli('--main', '../Demo App.exe')[0], 1)
        self.assertEqual(self.cli('--main', 'missing.exe')[0], 1)

    def test_invalid_and_unknown_machines(self):
        self.write('future.dll', 0x9999)
        (self.root / 'empty.node').write_bytes(b'')
        code, output, _ = self.cli('--strict', '--json')
        self.assertEqual(code, 0)
        self.assertIn('0x9999', output)
        self.assertIn('invalid-pe', output)
        self.assertEqual(self.cli('--require', 'future.dll')[0], 1)
        self.app.write_bytes(self.app.read_bytes()[:134])
        self.assertEqual(self.cli()[0], 1)

    def test_headers_only_and_no_mutation(self):
        before = self.app.read_bytes()
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('whole-file read')):
            self.assertEqual(pe_machine(self.app), 'ARM64')
            self.assertEqual(self.cli()[0], 0)
        self.assertEqual(self.app.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.app])

    def test_inaccessible_optional_vs_required(self):
        self.write('denied.dll')
        with patch('portwright.inspection.pe_machine', side_effect=['ARM64', PermissionError()]):
            self.assertEqual(inspect_package(self.root)['skipped'], [{'path': 'denied.dll', 'reason': 'unreadable-file'}])
        with patch('portwright.inspection.pe_machine', side_effect=PermissionError()):
            self.assertEqual(self.cli()[0], 1)

    def test_markdown_paths_are_inert(self):
        report = inspect_package(self.root)
        report['files'][0]['path'] = '<img>|[x](url)\nnext.exe'
        text = render_inspection(report, markdown=True)
        self.assertIn(r'&lt;img&gt;\|\[x\](url)\\x0anext.exe', text)
        self.assertIn('| Finding |', self.cli('--markdown')[1])

    def test_links_not_followed(self):
        link = self.root / 'linked.dll'
        try:
            link.symlink_to(self.app)
        except OSError:
            self.skipTest('This account cannot create symbolic links')
        self.assertEqual(inspect_package(self.root)['skipped'], [{'path': 'linked.dll', 'reason': 'link-or-reparse-point'}])
        self.assertEqual(self.cli('--require', 'linked.dll')[0], 1)

    def test_installer_file_rejected(self):
        with self.assertRaisesRegex(ValueError, 'unpacked'):
            inspect_package(self.app)

    def test_unknown_main_is_an_input_failure(self):
        self.write(self.app.name, 0x9999)
        code, output, error = self.cli('--json', '--strict')
        self.assertEqual((code, output), (1, ''))
        self.assertIn('0x9999', error)
