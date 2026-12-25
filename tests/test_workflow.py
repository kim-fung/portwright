"""Copying a GitHub Actions job, or an entry in its build matrix, for Windows Arm64."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portwright.cli import main
from portwright.sources import LocalSource
from portwright.suggest import suggest

JOB = '''name: Release
on: push
jobs:
  linux:
    runs-on: ubuntu-latest
    steps:
      - run: cmake -B build && cmake --build build

  # The Windows download
  windows:
    runs-on: windows-latest # keep this one
    steps:
      - uses: actions/checkout@v7
      - uses: actions/cache@v6
        with:
          path: deps
          key: ${{ runner.os }}-deps
      - run: cmake -B build -A x64
      - run: curl -LO https://example.com/tool-win64.zip && tar -xf tool-win64.zip && tool-win64/tool.exe
      - run: 7z a app-1.0-x64.zip build/Release/app.exe # x64
      - uses: actions/upload-artifact@v7
        with:
          name: windows
          path: app-1.0-x64.zip

  release:
    needs: [linux, windows]
    runs-on: ubuntu-latest
    steps:
      - run: gh release create v1
'''
MATRIX = '''jobs:
  build:
    strategy:
      matrix:
        include:
          - os: ubuntu-latest
            target: x86_64-unknown-linux-gnu
          - os: windows-latest
            target: i686-pc-windows-msvc
          - os: windows-latest
            target: x86_64-pc-windows-msvc

    runs-on: ${{ matrix.os }}
    steps:
      - run: cargo build --release --target ${{ matrix.target }}
      - if: matrix.os == 'windows-latest'
        run: ./sign.ps1
      - uses: actions/upload-artifact@v7
        with:
          name: app-NAME
'''


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write('CMakeLists.txt', 'project(app)\nadd_executable(app WIN32 main.c)\n')
        self.write('main.c', 'int main(void) { return 0; }\n')

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def added(self, text, **options):
        """The lines that the suggestion adds. It never removes or changes one."""
        self.write('.github/workflows/build.yml', text)
        result = suggest(str(self.root), **options)
        lines = result['diff'].splitlines()[2:]
        self.assertFalse([line for line in lines if line.startswith('-')], result['diff'])
        return [line[1:] for line in lines if line.startswith('+')], result['steps']

    def test_job_is_copied(self):
        lines, steps = self.added(JOB)
        text = '\n'.join(lines)
        for expected in ('  windows-arm64:', '    runs-on: windows-11-arm # keep this one', 'key: ${{ runner.os }}-${{ runner.arch }}-deps', 'cmake -B build -A ARM64', '7z a app-1.0-arm64.zip',
                         'name: windows-arm64', 'path: app-1.0-arm64.zip'):
            self.assertIn(expected, text)
        # A downloaded file keeps its name, because nobody knows whether an Arm64 version exists.
        self.assertIn('https://example.com/tool-win64.zip && tar -xf tool-win64.zip && tool-win64/tool.exe', text)
        self.assertTrue(any('downloads 1 file for x64' in step for step in steps), steps)
        self.assertTrue(any('The job release waits for windows. Add windows-arm64' in step for step in steps), steps)

    def test_line_endings_stay(self):
        self.write('.github/workflows/build.yml', JOB.replace('\n', '\r\n'))
        self.assertIn('runs-on: windows-11-arm', suggest(str(self.root))['diff'])
        self.write('.github/workflows/build.yml', JOB.rstrip('\n'))
        self.assertIn('runs-on: windows-11-arm', suggest(str(self.root))['diff'])

    def test_matrix_entry_is_copied(self):
        lines, steps = self.added(MATRIX.replace('NAME', '${{ matrix.target }}'))
        self.assertEqual(lines, ['          - os: windows-11-arm', '            target: aarch64-pc-windows-msvc'])
        self.assertTrue(any("matrix.os == 'windows-latest'" in step for step in steps), steps)
        self.assertFalse(any('its own name' in step for step in steps), steps)
        self.assertTrue(any('its own name' in step for step in self.added(MATRIX.replace('NAME', 'windows'))[1]))
        self.assertFalse(any('its own name' in step for step in self.added(MATRIX.replace('NAME', '${{ runner.arch }}'))[1]))

    def test_matrix_list(self):
        text = 'jobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [ubuntu-latest, WINDOWS]\n        exclude:\n          - os: windows-latest\n    steps:\n      - run: cmake -B build\n'
        self.write('.github/workflows/build.yml', text.replace('WINDOWS', '"windows-latest"'))
        diff = suggest(str(self.root))['diff']
        self.assertIn('+        os: [ubuntu-latest, "windows-latest", "windows-11-arm"]', diff)
        block = text.replace('os: [ubuntu-latest, WINDOWS]', 'os:\n          - ubuntu-latest\n          - windows-2022')
        self.assertEqual(self.added(block)[0], ['          - windows-11-arm'])

    def test_processor_list_on_one_machine(self):
        text = ('jobs:\n  build:\n    runs-on: windows-latest\n    strategy:\n      matrix:\n        include:\n          - platform: Win32\n            dir: Release\n'
                '          - platform: x64\n            dir: Release64\n    steps:\n      - run: cmake -A ${{ matrix.platform }} .\n')
        self.assertEqual(self.added(text)[0], ['          - platform: ARM64', '            dir: ReleaseARM64'])

    def test_known_values(self):
        for before, after in (('call vcvars64.bat', 'call vcvarsarm64.bat'), ('vcvarsall.bat amd64', 'vcvarsall.bat arm64'), ('rustup target add x86_64-pc-windows-msvc', 'rustup target add aarch64-pc-windows-msvc'),
                              ('vcpkg install zlib:x64-windows-static', 'vcpkg install zlib:arm64-windows-static'), ('arch: win64_msvc2022_64', 'arch: win64_msvc2022_arm64'), ('copy Setup-win64.exe out', 'copy Setup-win-arm64.exe out'),
                              ('$x64 = 1', '$x64 = 1'), ('rustup target add x86_64-pc-windows-gnu', 'rustup target add x86_64-pc-windows-gnu'), ('copy App-x86_64.exe out', 'copy App-aarch64.exe out')):
            lines, _ = self.added(f'jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: cmake .\n      - run: {before}\n')
            self.assertEqual(lines[-1].strip(), f'- run: {after}')

    def test_release_file_with_the_same_name(self):
        text = 'jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: cmake .\n      - uses: softprops/action-gh-release@v3\n        with:\n          files: dist/{}\n'
        for name, wanted in (('app-setup.exe', True), ('app-x64-setup.exe', False), ('*.exe', False), ('app-${{ github.ref_name }}.zip', True)):
            self.assertEqual(any('its own name' in step for step in self.added(text.format(name))[1]), wanted, name)

    def test_script_that_mentions_x64(self):
        self.write('tools/pack.ps1', 'Copy-Item x64\\Release\\app.exe .\n')
        self.assertTrue(any('tools/pack.ps1' in step for step in self.added('jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: tools/pack.ps1\n      - run: cmake .\n')[1]))

    def test_nothing_to_copy(self):
        for text in ('jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cmake .\n', 'jobs:\n  lint:\n    runs-on: windows-latest\n    steps:\n      - run: cmake .\n',
                     'jobs:\n  build:\n    uses: ./.github/workflows/other.yml\n', 'name: empty\n'):
            self.write('.github/workflows/build.yml', text)
            with self.assertRaisesRegex(ValueError, 'nothing to copy'):
                suggest(str(self.root))
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    runs-on: windows-11-arm\n    steps:\n      - run: cmake .\n')
        with self.assertRaisesRegex(ValueError, 'already builds'):
            suggest(str(self.root))

    def test_command(self):
        self.write('.github/workflows/build.yml', JOB)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(['suggest', str(self.root), '--ci', '--format', 'patch']), 0)
        self.assertTrue(output.getvalue().startswith('--- a/.github/workflows/build.yml'))

    def test_build_folder_is_left_out(self):
        self.write('out/CMakeCache.txt', '')
        self.write('out/app.vcxproj', '<Project />')
        self.write('out/deep/x.vcxproj', '<Project />')
        self.assertEqual(LocalSource(self.root).files, ['CMakeLists.txt', 'main.c'])
        self.write('CMakeCache.txt', '')
        self.assertIn('main.c', LocalSource(self.root).files)


if __name__ == '__main__':
    unittest.main()
