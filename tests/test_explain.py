"""Reading the log of a failed build."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portwright.cli import main
from portwright.explain import explain, render_explanation


def log(*lines, step='Build'):
    return '\n'.join(f'build-arm64\t{step}\t2026-12-26T10:00:00.1234567Z {line}' for line in lines)


class ExplainTests(unittest.TestCase):
    def test_known_causes(self):
        for line, kind, word in (
                ("##[error]The version '3.8' with architecture 'arm64' was not found for Windows Enterprise.", 'python version', 'Python 3.8'),
                ("a.targets(475,5): error MSB8020: The build tools for Visual Studio 2022 (Platform Toolset = 'v143') cannot be found.", 'build tools', 'v143'),
                ('ERROR: PyICU-2.16-cp313-cp313-win_amd64.whl is not a supported wheel on this platform.', 'x64 package', 'PyICU'),
                ('error: Failed to build `vapoursynth==79`', 'package from source', 'vapoursynth==79'),
                ("foo.lib(a.obj) : fatal error LNK1112: module machine type 'x64' conflicts with target machine type 'ARM64'", 'wrong processor', 'for x64, but it builds for ARM64'),
                ("Could not find 'dotnet.exe' host for the 'X64' architecture.", '.NET for x64', 'X64'),
                ("a.c(3): fatal error C1083: Cannot open include file: 'emmintrin.h': No such file or directory", 'x86 code', 'only x64'),
                ("a.c:3:10: fatal error: 'immintrin.h' file not found", 'x86 code', 'only x64'),
                ('/usr/bin/sh: line 1: x86_64-w64-mingw32-g++: command not found', 'missing program', 'x86_64-w64-mingw32-g++'),
                ("\x1b[31;1mThe term 'winget' is not recognized as a name of a cmdlet", 'missing program', 'winget'),
                ('^[[1m^[[91merror^[[0m: failed to run custom build command for `asio-sys v0.2.6`', 'Rust package', 'asio-sys'),
                ('src/a.cpp(12,3): error C2065: undeclared identifier', 'compiler', 'build stopped'),
                (r'C:\s\a.csproj : error NETSDK1045: The current .NET SDK does not support targeting .NET 11.0.', 'compiler', 'build stopped'),
                (r'##[error]C:\Program Files\dotnet\Sdk.targets(197,5): error NETSDK1022: Duplicate items', 'compiler', 'build stopped'),
                ('x.targets(47,5): warning : Tailwind command failed with exit code -1073741819 [a]', 'crash', 'crashed'),
                ('##[error]No files were found with the provided path: out/app-arm64.zip. No artifacts will be uploaded.', 'nothing to save', 'out/app-arm64.zip')):
            with self.subTest(line=line):
                result = explain(log('Building', line, '##[error]Process completed with exit code 1.'))
                self.assertEqual(result['kind'], kind)
                self.assertIn(word, result['what'])
                self.assertEqual((result['step'], result['line']), ('Build', 2))

    def test_failed_tests(self):
        for lines, name in ((('FAILED tests/test_a.py::test_x - ValueError', '= 1 failed, 5 passed in 3.2s ='), 'tests/test_a.py::test_x'),
                            (('--- FAIL: TestMenu (0.1s)', 'FAIL', 'FAIL\tapp/menu\t0.083s'), 'TestMenu'),
                            (('89% tests passed, 2 tests failed out of 19', 'The following tests FAILED:', '\t  1 - loader (Failed)'), 'loader'),
                            (('running 3 tests', 'test a::b ... FAILED', 'test result: FAILED. 2 passed; 1 failed; 0 ignored'), 'a::b'),
                            (('01:56:18 [DBG]   Failed Closed(False) [5 s]', '01:56:18 [DBG] Failed!  - Failed:     1, Passed:   965'), 'Closed(False)')):
            with self.subTest(name=name):
                result = explain(log(*lines, step='Test'))
                self.assertEqual((result['kind'], result['names']), ('tests', [name]))

    def test_failed_tests_win_over_earlier_errors(self):
        failed = ('running 2 tests', 'sh: gcc: command not found', 'test a ... FAILED', 'test result: FAILED. 1 passed; 1 failed; 0 ignored')
        self.assertEqual(explain(log(*failed))['kind'], 'tests')
        self.assertEqual(explain(log('sh: gcc: command not found', *failed))['kind'], 'tests')

    def test_only_the_failed_step_counts(self):
        end = '##[error]Process completed with exit code 1.'
        failed = ('test result: FAILED. 2 passed; 1 failed; 0 ignored', end)
        link = ("a.obj : fatal error LNK1112: module machine type 'ARM64' conflicts with target machine type 'x64'", end)
        # A full log also has the steps that worked, so the job went on after the first error.
        full = '\n'.join((log('Preparing', step='Set up job'), log(*failed, step='Test'), log(*link, step='Build')))
        self.assertEqual(explain(full)['kind'], 'x64 target')
        only = '\n'.join((log(*failed, step='Test'), log('##[error]summary failed', step='Report')))
        self.assertEqual(explain(only)['kind'], 'tests')
        upload = log('##[error]No files were found with the provided path: out. No artifacts will be uploaded.', step='Upload')
        self.assertEqual(explain(log(*link) + '\n' + upload)['kind'], 'x64 target')
        self.assertEqual(explain(upload)['kind'], 'nothing to save')

    def test_steps_that_clean_up_after_a_failure(self):
        end = '##[error]Process completed with exit code 1.'
        lines = ('##[group]Run cargo test', '##[endgroup]', 'test result: FAILED. 2 passed; 1 failed; 0 ignored', end, '##[group]Run ./report', '##[endgroup]', 'Writing the report', end)
        self.assertEqual(explain(log(*lines, step='UNKNOWN STEP'))['kind'], 'tests')

    def test_failed_build_wins_over_the_tests_after_it(self):
        end = '##[error]Process completed with exit code 1.'
        build = log('##[group]Run make', '##[endgroup]', 'a.cpp(3,1): error C2065: x', end)
        self.assertEqual(explain(log('Preparing', step='Set up job') + '\n' + build + '\n' + log('0% tests passed, 3 tests failed out of 3', end, step='Test'))['kind'], 'compiler')
        self.assertEqual(explain(log('sh: ccache: command not found', 'src/a.c:3:5: error: use of undeclared identifier'))['kind'], 'compiler')

    def test_things_that_did_not_stop_the_build(self):
        error = 'a.cpp(3,1): error C2065: x: undeclared identifier'
        for line in ('100% tests passed, 0 tests failed out of 19', '===== 0 failed, 5 passed in 3.2s =====', '/bin/sh: ccache: command not found', '  ERROR: Failed building wheel for foo\nSuccessfully installed foo-1.0'):
            with self.subTest(line=line):
                self.assertEqual(explain(log(*line.split('\n'), error))['kind'], 'compiler')
        self.assertIsNone(explain(log('Failed to build installer'))['kind'])

    def test_hidden_characters_do_not_reach_the_screen(self):
        for text in ('\x1b]0;title\x07', '\x1b]8;;http://x\x1b\\y', '\x1b[?1049h', '\x9b2J', 'a\x08b', '\x1bPq', '\u202eabc', '\x1bc'):
            shown = render_explanation(explain(log(f'{text}x: error 7 {text}', step=f'Bu{text}ild')))
            self.assertIn('error 7', shown)
            self.assertNotRegex(shown, '[\x00-\x08\x0b-\x1f\x7f-\x9f\u202e]')

    def test_last_test_run_counts(self):
        first = ('  3 - test_old (Failed)', '90% tests passed, 1 tests failed out of 10')
        last = ('90% tests passed, 1 tests failed out of 10', '\t  4 - test_off (Disabled)', 'The following tests FAILED:', '\t  7 - test_ssl (Failed)')
        result = explain(log(*first, *(f'compiling {number}' for number in range(300)), *last))
        self.assertEqual(result['names'], ['test_ssl'])

    def test_messages_that_need_care(self):
        result = explain(log('a.obj : error LNK2019: unresolved external symbol "class std::string __cdecl berry::name(int)" (?name@berry@@YA) referenced in function main'))
        self.assertEqual(result['what'], "The linker didn't find berry::name.")
        self.assertEqual(explain(log("a.cpp(7,1): error C2220: the following warning is treated as an error"))['kind'], 'compiler')
        self.assertEqual(explain(log('CMake Error at CMakeLists.txt:3 (project):', '  Generator', '    Visual Studio 17 2022', '  could not find any instance of Visual Studio.'))['kind'], 'Visual Studio')
        self.assertIn('Could not find Foo', explain(log('CMake Error at CMakeLists.txt:3 (find_package):', '  Could not find Foo'))['evidence'])

    def test_commands_and_harmless_lines_are_left_out(self):
        result = explain(log('##[group]Run make', '\x1b[36;1mecho "gcc: command not found"\x1b[0m', 'env:', '##[endgroup]', '0 Error(s)', '-- Looking for strings.h - not found', 'test an_error ... ok', 'something odd: error 7'))
        self.assertIsNone(result['kind'])
        self.assertIsNone(explain(log('  Caused by: Failed to build a native library through cargo'))['kind'])
        self.assertEqual(result['evidence'], ['something odd: error 7'])

    def test_versions_that_pip_lists(self):
        text = render_explanation(explain(log('ERROR: Could not find a version that satisfies the requirement onnxruntime==1.20.1 (from versions: 1.24.2, 1.32.0)', 'ERROR: No matching distribution found for onnxruntime==1.20.1')))
        self.assertIn('onnxruntime==1.20.1', text)
        self.assertIn('1.32.0', text)

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'build.log')
            for encoding in ('utf-8', 'utf-8-sig', 'utf-16'):
                path.write_text('make: gcc: command not found\n', encoding=encoding)
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(main(['explain', str(path), '--json']), 0)
                self.assertEqual(json.loads(output.getvalue())['kind'], 'missing program')
            path.write_text('', encoding='utf-8')
            self.assertEqual(main(['explain', str(path)]), 1)


if __name__ == '__main__':
    unittest.main()
