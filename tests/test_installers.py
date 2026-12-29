import io
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from portwright import web
from portwright.cli import main
from portwright.installers import read_installer
from tests.installer_files import ARM64, BCJ, archive, make_installer
from tests.pe_files import make_pe

STUB = make_pe('x86', manifest='<assemblyIdentity name="Nullsoft.NSIS.exehead"/>')


def app(arch, kind, *, small=True, **more):
    binary = make_pe(arch or 'arm64')
    binary = binary if arch else b'not a program' + binary
    files = {'resources\\elevate.exe': (make_pe('x86'), BCJ), 'Demo.exe': (binary, kind), 'ffmpeg.dll': (binary, kind),
             'resources\\app.asar': (b'text', None)}
    return archive({**files, **more}, small=small)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def inspect(self, *archives, options=(), name='Demo-Setup.exe'):
        path = self.root / name
        path.write_bytes(make_installer(STUB, *archives))
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = main(['inspect', str(path), *options])
        return code, output.getvalue() + errors.getvalue()

    def test_installer_that_leaves_out_the_app(self):
        for small in (True, False):
            code, output = self.inspect(app('arm64', ARM64, small=small), options=['--strict'])
            self.assertEqual(code, 3)
            self.assertIn('Demo-Setup.exe leaves out Demo.exe and 1 other program file on Arm PCs', output)
        self.assertEqual(self.inspect(app('arm64', ARM64), app('x64', BCJ), options=['--strict'])[0], 3)

    def test_x64_app_that_loses_only_an_arm64_addon(self):
        code, output = self.inspect(app('x64', BCJ, **{'resources\\arm64\\addon.node': (make_pe('arm64'), ARM64)}))
        self.assertIn('contains only the x64 version of Demo.exe', output)

    def test_installer_that_works(self):
        for archives, expected in (([app('arm64', BCJ)], 'contains the Arm64 version of Demo.exe'),
                                   ([app('x64', BCJ), app('arm64', None)], 'contains the Arm64 version of Demo.exe'),
                                   ([app('x64', None)], 'contains only the x64 version of Demo.exe'),
                                   ([], "is an installer that Portwright can't look inside")):
            with self.subTest(expected=expected):
                code, output = self.inspect(*archives, options=['--strict'])
                self.assertIn(expected, output)
                self.assertEqual(code, 0 if 'the Arm64' in expected else 3 if 'only' in expected else 1)

    def test_summary_agrees_with_the_result(self):
        for archives, summary, word in (([app('arm64', BCJ)], '1 installer contains the Arm64 app. Its DLLs were not checked.', 'has Arm64 app'),
                                        ([app('x64', BCJ), app('arm64', BCJ)], '1 installer contains the Arm64 app. Its DLLs were not checked.', 'has Arm64 app'),
                                        ([app('x64', BCJ)], '1 installer contains the app, but not for Arm64.', 'has another version'),
                                        ([app('arm64', ARM64)], '1 installer leaves out the app on Arm PCs.', 'leaves out app'),
                                        ([app('arm64', ARM64)[:-40]], 'The contents of 1 installer are unknown.', 'contents unknown'),
                                        ([], 'The contents of 1 installer are unknown.', 'contents unknown')):
            with self.subTest(summary=summary):
                output = self.inspect(*archives)[1]
                self.assertIn(summary, output)
                self.assertIn(word, output)
                self.assertNotIn('of 1 file', output)
                self.assertIn(summary, self.inspect(*archives, options=['--markdown'])[1])
                self.assertIn(summary, ' '.join(json.loads(self.inspect(*archives, options=['--json'])[1])['summary']))
                self.assertIn(word, json.loads(web.inspect(str(self.root / 'Demo-Setup.exe')))['report']['rows'][0][2])

    def test_app_with_an_unknown_processor(self):
        code, output = self.inspect(app(None, BCJ), options=['--strict'])
        self.assertEqual(code, 1)
        self.assertIn('contains Demo.exe, but its processor could not be read', output)
        self.assertIn('processor unknown', output)

    def test_app_folder_with_an_uninstaller(self):
        (self.root / 'Demo.exe').write_bytes(make_pe('arm64'))
        self.inspect(name='Uninstall Demo.exe')
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['inspect', str(self.root), '--strict']), 0)
        self.assertIn('1 of 1 file matches Arm64.', output.getvalue())
        self.assertIn('The contents of 1 installer are unknown.', output.getvalue())

    def test_app_is_the_largest_program(self):
        large = make_pe('arm64') + b'\0' * 5000
        self.assertIn('leaves out Demo.exe', self.inspect(archive({'crashpad.exe': (make_pe('x64'), BCJ), 'Demo.exe': (large, ARM64)}))[1])
        large = make_pe('x64') + b'\0' * 5000
        self.assertIn('only the x64 version of Demo.exe', self.inspect(archive({'arm-helper.exe': (make_pe('arm64'), ARM64), 'Demo.exe': (large, BCJ)}))[1])

    def test_folder_with_an_installer_for_each_processor(self):
        self.inspect(app('x64', BCJ), name='Demo-Setup-x64.exe')
        self.inspect(app('arm64', BCJ), name='Demo-Setup-z-arm64.exe')
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['inspect', str(self.root), '--strict']), 0)
        self.assertIn('Demo-Setup-z-arm64.exe contains the Arm64 version', output.getvalue())

    def test_known_broken_installer_can_be_allowed(self):
        for archives in ([app('arm64', ARM64)], [app('arm64', ARM64), app('x64', BCJ)]):
            code, output = self.inspect(*archives, options=['--allow', 'Demo-Setup.exe', '--strict'])
            self.assertEqual(code, 0)
            self.assertIn('which you allowed', output)

    def test_part_that_cannot_be_read(self):
        damaged = bytearray(app('arm64', ARM64))
        damaged[-1] ^= 255
        for archives in ([bytes(damaged)], [app('x64', BCJ), bytes(damaged)], [app('x64', BCJ), app('arm64', ARM64)[:-40]]):
            code, output = self.inspect(*archives, options=['--strict'])
            self.assertEqual(code, 1)
            self.assertIn('could not be read completely', output)

    def test_several_installers(self):
        def run(*options):
            with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                return main(['inspect', str(self.root), '--strict', *options]), output.getvalue()

        self.inspect(app('x64', BCJ), name='A-Setup.exe')
        self.inspect(app('arm64', ARM64)[:-40], name='B-Setup.exe')
        self.assertIn('B-Setup.exe is an installer that could not be read', run()[1])
        self.inspect(app('arm64', BCJ), name='A-Setup.exe')
        code, output = run()
        self.assertEqual(code, 0)
        self.assertIn('Another installer here could not be read', output)
        self.inspect(app('arm64', ARM64), app('x64', BCJ), name='A-Setup.exe')
        self.inspect(app('x64', BCJ), name='B-Setup.exe')
        code, output = run('--allow', 'A-Setup.exe')
        self.assertEqual(code, 3)
        self.assertIn('B-Setup.exe contains only the x64 version', output)
        self.inspect(name='B-Setup.exe')
        self.assertEqual(run('--allow', 'A-Setup.exe')[0], 1)

    def test_other_architecture_is_named(self):
        code, output = self.inspect(app('arm64', BCJ), options=['--expect', 'x64', '--strict'])
        self.assertEqual(code, 3)
        self.assertIn('contains only the Arm64 version of Demo.exe', output)

    def test_wrong_dll_beside_a_good_installer(self):
        (self.root / 'engine.dll').write_bytes(make_pe('x64'))
        self.inspect(app('arm64', BCJ))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['inspect', str(self.root), '--strict']), 3)

    def test_work_is_limited(self):
        tiny = archive({'Demo.exe': (make_pe('arm64'), ARM64)})
        self.assertLess(len(read_installer(io.BytesIO(make_installer(STUB, *[tiny] * 500)))[0]), 20)
        self.assertEqual(read_installer(io.BytesIO(make_installer(STUB, *[b'7z\xbc\xaf\x27\x1c' + b'\0' * 40] * 5000)))[0], [])

    def test_second_app_after_a_large_one(self):
        large = make_pe('x64') + b'\0' * 5_000_000
        first = archive({'Demo.exe': (large, BCJ), 'z.dll': (large, BCJ)}, small=True)
        self.assertEqual(len(read_installer(io.BytesIO(make_installer(STUB, first, app('arm64', ARM64))))[0]), 2)

    def test_x64_check_ignores_the_arm64_part(self):
        self.assertIn('contains the x64 version', self.inspect(app('arm64', ARM64), app('x64', BCJ), options=['--expect', 'x64'])[1])

    def test_broken_installer_beside_a_good_app(self):
        unpacked = self.root / 'win-arm64-unpacked'
        unpacked.mkdir()
        (unpacked / 'Demo.exe').write_bytes(make_pe('arm64'))
        self.inspect(app('arm64', ARM64))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['inspect', str(self.root), '--strict']), 3)
        self.assertIn('leaves out Demo.exe', output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            main(['inspect', str(self.root), '--json'])
        self.assertEqual(json.loads(output.getvalue())['broken_installers'], 1)

    def test_action_fails(self):
        self.inspect(app('arm64', ARM64))
        script = Path(__file__).resolve().parents[1] / 'scripts' / 'action.py'
        settings = {**os.environ, 'GITHUB_WORKSPACE': str(self.root), 'PORTWRIGHT_PATH': '*.exe', 'PORTWRIGHT_EXPECT': 'arm64', 'GITHUB_OUTPUT': '', 'GITHUB_STEP_SUMMARY': ''}
        result = subprocess.run([sys.executable, '-I', '-X', 'utf8', str(script)], env=settings, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 1)
        self.assertIn('leaves out Demo.exe', result.stdout)

    def test_damaged_installers(self):
        good = make_installer(STUB, app('arm64', ARM64), app('x64', BCJ, small=False))
        self.assertEqual(len(read_installer(io.BytesIO(good))[0]), 2)
        chance = random.Random(7)

        def damage(header):
            data = bytearray(header)
            for _ in range(chance.randint(0, 3)):
                data[chance.randrange(len(data))] = chance.choice((0, 1, 127, 128, 255, chance.randrange(256)))
            return bytes(data[:chance.choice((len(data), len(data), chance.randrange(1, len(data))))])

        files = {'Demo.exe': (make_pe('arm64'), ARM64), 'a.dll': (make_pe('x64'), BCJ), 'b.txt': (b'text', None)}
        for turn in range(1500):
            read_installer(io.BytesIO(make_installer(STUB, archive(files, small=turn % 2 == 0, damage=damage))))
        for size in range(len(STUB), len(good), 97):
            read_installer(io.BytesIO(good[:size]))


if __name__ == '__main__':
    unittest.main()
