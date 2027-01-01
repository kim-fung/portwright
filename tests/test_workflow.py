"""Copying a GitHub Actions job, or an entry in its build matrix, for Windows Arm64."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portwright.cli import main
from portwright.sources import LocalSource
from portwright.suggest import render_suggestion, suggest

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

    def test_a_32_bit_entry_is_no_model_outside_electron(self):
        text = ('jobs:\n  build:\n    runs-on: windows-latest\n    strategy:\n      matrix:\n        include:\n          - arch: win32\n            host: x64\n          - arch: x64\n            host: x64\n'
                '    steps:\n      - run: cmake -B build -A ${{ matrix.arch }} -T host=${{ matrix.host }}\n      - run: cmake --build build  # not for darwin\n      - uses: actions/upload-artifact@v4\n        with:\n          name: app-${{ matrix.arch }}\n          path: build/app.exe\n')
        self.write('.github/workflows/build.yml', text)
        self.assertIn('+          - arch: arm64\n', suggest(str(self.root))['diff'])

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def added(self, text, changes=(), **options):
        """The lines that the suggestion adds. It changes no line, except for `changes`."""
        self.write('.github/workflows/build.yml', text)
        result = suggest(str(self.root), **options)
        lines = result['diff'].splitlines()[2:]
        self.assertEqual([line[1:].strip() for line in lines if line.startswith('-')], list(changes), result['diff'])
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
        self.assertTrue(any('The job release waits for windows, and needs windows-arm64 under `needs` too' in step for step in steps), steps)

    def test_only_tested_project_changes_are_supported(self):
        solution = {'App.csproj': '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n    <OutputType>WinExe</OutputType>\n    <TargetFramework>net9.0-windows</TargetFramework>\n'
                                  '    <RuntimeIdentifiers>win-x64</RuntimeIdentifiers>\n  </PropertyGroup>\n</Project>\n'}
        framework = {'App.csproj': solution['App.csproj'].replace('net9.0-windows', 'net48').replace('    <RuntimeIdentifiers>win-x64</RuntimeIdentifiers>\n', '')}
        for files, options, support in (({}, {}, 'preview'), (solution, {}, 'preview'), (solution, {'ci': True}, 'preview'), (framework, {}, 'supported'), (framework, {'ci': True}, 'preview')):
            for name, text in files.items():
                (self.root / 'CMakeLists.txt').unlink(missing_ok=True)
                self.write(name, text)
            self.write('.github/workflows/build.yml', JOB.replace('cmake -B build -A x64', 'dotnet publish -r win-x64') if files else JOB)
            result = suggest(str(self.root), **options)
            self.assertEqual(result['support'], support)
            self.assertEqual(result['report']['app']['support'], 'preview')
            text = render_suggestion(result)
            self.assertIn(f'({support}, not applied)', text)
            self.assertEqual('This kind of suggestion is in preview' in text, support == 'preview')
            self.assertRegex(text, r'PORTWRIGHT CHECK .* \(preview\)\n')

    def test_go_with_c_code_needs_a_compiler(self):
        for name in ('CMakeLists.txt', 'main.c'):
            (self.root / name).unlink()
        self.write('go.mod', 'module example.com/app\n\ngo 1.26\n')
        job = JOB.replace('cmake -B build -A x64', 'go build -o build/Release/app.exe .')
        self.write('main.go', 'package main\n\nimport "C"\n\nfunc main() {}\n')
        steps = ' '.join(self.added(job)[1])
        self.assertIn('Go needs a C compiler for Windows Arm64 here, because of main.go', steps)
        self.assertNotIn('needs a C compiler', ' '.join(self.added(job.replace('      - run: go build', '      - run: ./get-llvm-mingw.ps1\n      - run: go build'))[1]))
        for text, needed in ((job.replace('on: push\n', "on: push\nenv:\n  CGO_ENABLED: '0'\n"), False), (job.replace('on: push\n', 'on: push\nenv:\n  CGO_ENABLED: 0\n').replace('      - run: go build', '      - run: CGO_ENABLED=1 go build'), True),
                             (job.replace('on: push\n', 'on: push\nenv:\n  CGO_ENABLED: 1\n'), True), (job.replace('      - run: go build', '      - run: CGO_ENABLED=0 go build'), False)):
            self.assertEqual('needs a C compiler' in ' '.join(self.added(text)[1]), needed, text)
        # The step that builds counts for more than its job, and the job for more than the workflow.
        workflow, in_job = ('on: push\n', 'on: push\nenv: { CGO_ENABLED: %s, GOFLAGS: -v }\n'), ('    steps:\n', '    env: { GOFLAGS: -v, CGO_ENABLED: "%s" }\n    steps:\n')
        build = '      - run: go build -o build/Release/app.exe .\n'
        in_step = (build, build + '        env:\n          CGO_ENABLED: %s\n')
        for values, needed in (((0, None, None), False), ((1, 0, None), False), ((0, 1, None), True), ((1, 1, 0), False), ((0, 0, 1), True), ((None, None, 0), False), ((None, 1, None), True)):
            text = job
            for (before, after), value in zip((workflow, in_job, in_step), values):
                self.assertIn(before, text)
                text = text if value is None else text.replace(before, after % value)
            self.assertEqual('needs a C compiler' in ' '.join(self.added(text)[1]), needed, text)
        for before, needed in (('      - run: go test ./...\n        env: {CGO_ENABLED: 1}\n', True), ('      - run: echo "CGO_ENABLED=0" >> $GITHUB_ENV\n', False)):
            self.assertEqual('needs a C compiler' in ' '.join(self.added(job.replace(build, before + build))[1]), needed, before)
        tests = '      - run: go test ./...\n        env: {CGO_ENABLED: 1}\n'
        self.assertNotIn('needs a C compiler', ' '.join(self.added(job.replace(build, tests + in_step[1] % 0))[1]))
        # A matrix can hold the value.
        listed = MATRIX.replace('NAME', 'app').replace('cmake', 'go build .  # cmake').replace('    steps:\n', '    env: {CGO_ENABLED: "${{ matrix.cgo }}"}\n    steps:\n')
        for value, needed in ((0, False), (1, True)):
            text = listed.replace('          - os: windows-latest\n', f'          - os: windows-latest\n            cgo: {value}\n')
            self.assertIn('cgo: ', text)
            self.assertEqual('needs a C compiler' in ' '.join(self.added(text, ['name: app-app'])[1]), needed, text)
        # MSYS2 brings a compiler for Arm64.
        setup = '      - uses: msys2/setup-msys2@v2\n        with:\n          msystem: MINGW64\n          install: mingw-w64-x86_64-gcc\n      - run: CC=x86_64-w64-mingw32-gcc go build'
        steps = ' '.join(self.added(job.replace('      - run: go build', setup))[1])
        self.assertNotIn('needs a C compiler', steps)
        self.assertNotIn('llvm-mingw', steps)
        self.assertIn('CLANGARM64 has Clang instead of GCC. Change what is still meant for GCC, such as `- run: CC=x86_64-w64-mingw32-gcc go build', steps)
        self.write('main.go', 'package main\n\nfunc main() {}\n')
        self.write('media_mac.go', '//go:build darwin && !ios\n\npackage main\n\nimport "C"\n')
        self.assertNotIn('needs a C compiler', ' '.join(self.added(job)[1]))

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
        self.assertIn("          name: app-windows${{ matrix.os == 'windows-11-arm' && '-arm64' || '' }}", self.added(MATRIX.replace('NAME', 'windows'), ['name: app-windows'])[0])
        self.assertFalse(any('its own name' in step for step in self.added(MATRIX.replace('NAME', '${{ runner.arch }}'))[1]))

    def test_matrix_list(self):
        text = 'jobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [ubuntu-latest, WINDOWS]\n    steps:\n      - run: cmake -B build\n'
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
        for name, wanted in (('app-setup.exe', True), ('app-x64-setup.exe', False), ('*.exe', True), ('*-arm64.exe', False), ('app-${{ runner.arch }}.exe', False), ('app-${{ github.ref_name }}.zip', True)):
            self.assertEqual(any('its own name' in step for step in self.added(text.format(name))[1]), wanted, name)

    def test_script_that_mentions_x64(self):
        self.write('tools/pack.ps1', 'Copy-Item x64\\Release\\app.exe .\n')
        self.assertTrue(any('tools/pack.ps1' in step for step in self.added('jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: tools/pack.ps1\n      - run: cmake .\n')[1]))

    def steps_job(self, *steps, runner='windows-2022', name='build'):
        return f'jobs:\n  {name}:\n    runs-on: {runner}\n    steps:\n' + ''.join(f'      - {step}\n' for step in steps)

    def test_visual_studio_of_the_arm_machine(self):
        # A missing vcvarsall.bat does not stop a cmd step, so CMake would go on with another compiler.
        for before, after in ((r'call "C:\Program Files\Microsoft Visual Studio\2022\Enterprise\VC\Auxiliary\Build\vcvarsall.bat" x64', r'call "C:\Program Files\Microsoft Visual Studio\18\Enterprise\VC\Auxiliary\Build\vcvarsall.bat" arm64'),
                              (r'call "C:\Program Files (x86)\Microsoft Visual Studio\2019\Enterprise\VC\x.bat"', r'call "C:\Program Files\Microsoft Visual Studio\18\Enterprise\VC\x.bat"'),
                              ('cmake -G "Visual Studio 17 2022" -A x64 .', 'cmake -G "Visual Studio 18 2026" -A ARM64 .')):
            lines, steps = self.added(self.steps_job('run: cmake .', f'run: {before}'))
            self.assertEqual(lines[-1].strip(), f'- run: {after}')
            self.assertTrue(any('only Visual Studio 2026' in step for step in steps), steps)
        for old in ('uses: ilammy/msvc-dev-cmd@v1\n        with:\n          vsversion: 2022', 'run: vswhere -version "[17.0,18.0)" -property installationPath'):
            self.assertTrue(any('asks for an older version in' in step for step in self.added(self.steps_job('run: cmake .', old))[1]), old)
        vswhere = r'run: \"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe\" -latest'
        self.assertFalse(any('only Visual Studio' in step for step in self.added(self.steps_job('run: cmake .', vswhere))[1]))

    def test_developer_prompt(self):
        prompt = 'uses: ilammy/msvc-dev-cmd@v1'
        self.assertEqual(self.added(self.steps_job(prompt, 'run: cmake -G Ninja .'))[0][-4:], [f'      - {prompt}', '        with:', '          arch: arm64', '      - run: cmake -G Ninja .'])
        self.assertEqual(self.added(self.steps_job(f'{prompt}\n        with:\n          toolset: 14.4', 'run: cmake -G Ninja .'))[0][-5:-1], [f'      - {prompt}', '        with:', '          arch: arm64', '          toolset: 14.4'])
        lines, steps = self.added(self.steps_job(f'{prompt}\n        with:\n          arch: amd64', 'run: cmake -G Ninja .'))
        self.assertEqual([line.strip() for line in lines if 'arch' in line], ['arch: arm64'])
        self.assertFalse(any('GCC for x64' in step for step in steps), steps)

    def test_compiler_that_cmake_finds(self):
        self.assertTrue(any('GCC for x64' in step for step in self.added(self.steps_job('run: cmake -G Ninja .'))[1]))
        for text in ('run: cmake -G Ninja -DCMAKE_C_COMPILER=clang-cl .', 'run: cmake -A x64 .'):
            self.assertFalse(any('GCC for x64' in step for step in self.added(self.steps_job(text))[1]), text)

    def test_which_job(self):
        build = self.steps_job('run: cmake .')
        def job(name, *steps, needs=''):
            return f'  {name}:\n    runs-on: windows-latest\n{needs}    steps:\n' + ''.join(f'      - {step}\n' for step in steps)
        upload = 'uses: actions/upload-artifact@v7\n        with:\n          name: {}'
        for other in (job('android-release', 'run: cmake .', upload.format('app')), job('publish-winget', 'run: cmake .', 'run: gh release create'), job('test', 'run: cmake .', upload.format('test results')),
                      job('package-release', 'run: cmake .', upload.format('installer'), needs='    needs: build\n')):
            lines, _ = self.added(build + job('build2', 'run: cmake .').replace('build2', 'lint2') + other if 'package' not in other else self.steps_job('run: cmake .', upload.format('app')) + other)
            self.assertIn('  build-arm64:', lines)

    def test_artifact_names(self):
        for name, wanted in (('Setup.exe', 'Setup-arm64.exe'), ('"my app"', '"my app-arm64"'), ('app-${{ env.RID }}', 'app-${{ env.RID }}'), ('app-${{ runner.arch }}', 'app-${{ runner.arch }}')):
            text = self.steps_job('run: cmake .', f'uses: actions/upload-artifact@v7\n        with:\n          name: {name}').replace('    steps:', '    env:\n      RID: win-x64\n    steps:')
            self.assertEqual(self.added(text)[0][-1].strip(), f'name: {wanted}')

    def test_jobs_that_make_no_app(self):
        upload = 'uses: actions/upload-artifact@v7\n        with:\n          name: app\n          path: {}'
        for step, path, reason in (('run: dotnet pack Lib.csproj', 'out', 'only packs'), ('run: dotnet build Lib.csproj', 'out/*.nupkg', 'only packs')):
            with self.subTest(step=step), self.assertRaisesRegex(ValueError, reason):
                self.added(self.steps_job('run: dotnet build', step, upload.format(path)))
        self.added(self.steps_job('run: dotnet build App.csproj', 'run: dotnet pack Lib.csproj', upload.format('App/bin')))
        self.added(self.steps_job('run: dotnet build App.sln', 'run: dotnet pack Lib.csproj', upload.format('App/bin')))
        with self.assertRaisesRegex(ValueError, 'only packs'):
            self.added(self.steps_job('run: dotnet build App.sln', 'name: Make packages\n        run: dotnet pack Lib.csproj', upload.format('out/*.nupkg'), upload.format('out/*.trx')))
        self.added(self.steps_job('run: cargo build --release', 'run: dotnet pack Lib.csproj', upload.format('target')))
        with self.assertRaisesRegex(ValueError, 'only builds and runs tests'):
            self.added(self.steps_job('run: cmake -S tests/host -B build', 'run: cmake --build build'))
        self.added(self.steps_job('run: dotnet pack Lib.csproj', 'run: dotnet publish App.csproj -o out', upload.format('out')))
        self.added(self.steps_job('run: cmake -S . -B build', 'run: cmake -S tests -B build2', upload.format('build')))

    def test_python_that_has_no_arm64_version(self):
        for version, new in (("'3.8'", "'3.11'"), ('3.10.4', "'3.11'"), ("'3.12'", "'3.12'"), ('${{ env.PY }}', '${{ env.PY }}')):
            with self.subTest(version=version):
                lines, steps = self.added(self.steps_job(f'uses: actions/setup-python@v6\n        with:\n          python-version: {version}', 'run: pyinstaller app.py'))
                self.assertIn(f'          python-version: {new}', lines)
                self.assertEqual(any('Python 3.11, the oldest' in step for step in steps), new != version and '11' in new)
                self.assertEqual(any('starts at version 3.11' in step for step in steps), 'env' in version)

    def test_build_tools_that_the_machine_lacks(self):
        self.write('App.vcxproj', '<Project><PropertyGroup><PlatformToolset>v143</PlatformToolset></PropertyGroup></Project>')
        self.write('make.bat', 'msbuild App.sln')
        for command, warned in (('make.bat', True), ('msbuild App.sln /p:Platform=x64', True), ('msbuild App.sln /p:PlatformToolset=v145', False), ('cmake --build .', False)):
            with self.subTest(command=command):
                _, steps = self.added(self.steps_job(f'run: {command}', 'run: cmake .'))
                self.assertEqual(any('MSB8020' in step for step in steps), warned)

    def test_visual_studio_component(self):
        lines, _ = self.added(self.steps_job('run: cmake .', 'run: vswhere -latest -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64'))
        self.assertEqual(lines[-1].strip(), '- run: vswhere -latest -requires Microsoft.VisualStudio.Component.VC.Tools.ARM64')

    def test_failed_installation_stops_the_job(self):
        stop = '          if ($LASTEXITCODE) { exit $LASTEXITCODE }'
        for commands, extra, wanted in ((('pip install -e .', 'pip install pyinstaller'), '', True), (('pip install -e .',), '', False), (('cd app', 'npm ci'), '', False), (('npm ci', 'if (-not $?) { echo no }', 'npm run build'), '', False), (('pip install `', '  x', 'robocopy a b'), '', False), (('pip install x', '  | Out-Null', 'robocopy a b'), '', False), (('pip install x', '# quiet', '  | Out-Null', 'robocopy a b'), '', False), (('dotnet nuget add source x', 'robocopy a b'), '', False),
                                        (('pip install -e .', 'pyinstaller app.py'), '\n        shell: bash', False), (('npm ci', 'if ($LASTEXITCODE) { exit 1 }', 'npm run build'), '', False)):
            with self.subTest(commands=commands, extra=extra):
                lines, steps = self.added(self.steps_job('run: |\n          ' + '\n          '.join(commands) + extra, 'run: pyinstaller app.py'))
                self.assertEqual(stop in lines, wanted, lines)
                self.assertEqual(any('PowerShell goes on' in step for step in steps), wanted)
                if wanted:
                    self.assertEqual(lines[lines.index(stop) - 1].strip(), commands[0])

    def test_recipe_for_both(self):
        self.write('app.x64.spec', '')
        lines, _ = self.added(self.steps_job('run: pyinstaller app.x64.spec', 'run: 7z a app-x64.zip dist'))
        self.assertIn('      - run: pyinstaller app.x64.spec', lines)
        self.assertIn('      - run: 7z a app-arm64.zip dist', lines)
        self.write('app.arm64.spec', '')
        self.assertIn('      - run: pyinstaller app.arm64.spec', self.added(self.steps_job('run: pyinstaller app.x64.spec'))[0])

    def test_msys2(self):
        lines, steps = self.added(self.steps_job('uses: msys2/setup-msys2@v2\n        with:\n          msystem: MINGW64\n          install: mingw-w64-x86_64-gcc', 'run: mingw32-make && cp /mingw64/bin/a.dll .'))
        self.assertIn('          msystem: CLANGARM64', lines)
        self.assertIn('          install: mingw-w64-clang-aarch64-gcc', lines)
        self.assertTrue(any('/clangarm64/bin/a.dll' in line for line in lines))
        self.assertFalse(any('uses GCC' in step for step in steps))

    def test_project_that_names_x64(self):
        (self.root / 'CMakeLists.txt').unlink()
        self.write('App.csproj', '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>WinExe</OutputType><TargetFramework>net9.0-windows</TargetFramework><UseWPF>true</UseWPF>\n'
                                 '<RuntimeIdentifier>win-x64</RuntimeIdentifier></PropertyGroup></Project>')
        for command, wanted, note in (('dotnet publish -c Release', 'dotnet publish -p:RuntimeIdentifier=win-arm64 -c Release', 'instead'), ('./build.ps1', './build.ps1', 'Pass `-p:RuntimeIdentifier'),
                                      ('dotnet publish -r win-x64', 'dotnet publish -r win-arm64', '')):
            with self.subTest(command=command):
                lines, steps = self.added(self.steps_job(f'run: {command}', 'uses: actions/upload-artifact@v7\n        with:\n          name: app\n          path: out'), ci=True)
                self.assertTrue(any(line.endswith(f'run: {wanted}') for line in lines), lines)
                self.assertEqual([step for step in steps if 'win-x64' in step and note in step] != [], bool(note))

    def test_check_before_the_app_is_saved(self):
        upload = "{}uses: actions/upload-artifact@v7\n        with:\n          name: app\n          path: {}"
        for path in ('app-x64.zip', 'out/app.exe', 'build/MyApp', '|\n            app-x64.zip'):
            with self.subTest(path=path):
                lines, _ = self.added(self.steps_job('run: cmake .', upload.format("if: github.ref == 'refs/heads/main'\n        ", path)))
                place = next(number for number, line in enumerate(lines) if 'kim-fung/portwright@' in line)
                self.assertEqual(lines[place - 1].strip(), "if: github.ref == 'refs/heads/main'")
                self.assertLess(place, next(number for number, line in enumerate(lines) if 'upload-artifact@' in line))
                self.assertEqual(lines[place + 2].strip(), f"path: '{path.split()[-1].replace('x64', 'arm64')}'")
        for path in ('dist/', 'out/*', 'app-setup.exe', 'app.msi', 'test-results', 'app.7z', 'out/my\n            app', '${{ steps.exe.outputs.path }}', '|\n            a.zip\n            b.zip'):
            with self.subTest(path=path):
                lines, steps = self.added(self.steps_job('run: cmake .', upload.format('', path)))
                self.assertFalse(any('kim-fung/portwright@' in line for line in lines))
                self.assertTrue(any('Add a step with `kim-fung/portwright`' in step for step in steps))
        for condition, copied in (('"if": github.event_name', True), ("if: github.event_name &&\n          github.ref", False), ('if: always()', False)):
            with self.subTest(condition=condition):
                lines, _ = self.added(self.steps_job('run: cmake .', upload.format(condition + '\n        ', 'app.zip')))
                self.assertEqual(any('kim-fung/portwright@' in line for line in lines), copied)
                self.assertEqual(sum(condition.splitlines()[0] in line for line in lines), 2 if copied else 1)

    def test_other_commands_in_an_installation_step_stay(self):
        lines, _ = self.added(self.steps_job('run: |\n          pip install x\n          robocopy a b\n          cmake --build b', 'run: cmake .'))
        place = lines.index('          pip install x')
        self.assertEqual([line.strip() for line in lines[place:place + 4]], ['pip install x', 'if ($LASTEXITCODE) { exit $LASTEXITCODE }', 'robocopy a b', 'cmake --build b'])

    def test_check_only_what_is_the_app(self):
        upload = 'uses: actions/upload-artifact@v7\n        with:\n          name: {}\n          path: {}'
        for paths, wanted in ((('publish', 'publish'), 1), (('publish', 'other'), 2), (('artifacts/pdb',), 0), (('App/AppPackages',), 0)):
            with self.subTest(paths=paths):
                lines, _ = self.added(self.steps_job('run: cmake .', *(upload.format(f'app{number}', path) for number, path in enumerate(paths))))
                self.assertEqual(sum('kim-fung/portwright@' in line for line in lines), wanted)

    def test_installation_in_windows_powershell(self):
        lines, _ = self.added(self.steps_job('run: |\n          pip install x\n          pytest\n        shell: powershell', 'run: cmake .'))
        self.assertIn('          if ($LASTEXITCODE) { exit $LASTEXITCODE }', lines)

    def test_actions_that_github_switched_off(self):
        for version, warned in (('v2', True), ('v3.1.0', True), ('v4', False), ('v7', False)):
            with self.subTest(version=version):
                _, steps = self.added(self.steps_job('run: cmake .', f'uses: actions/upload-artifact@{version}\n        with:\n          name: app\n          path: app'))
                self.assertEqual(any('switched off' in step for step in steps), warned)

    def test_switched_off_action_in_a_matrix(self):
        self.assertTrue(any('it can no longer run' in step for step in self.added(MATRIX + '      - uses: actions/upload-artifact@v3\n', ['name: app-NAME'])[1]))

    def test_signing_is_pointed_out(self):
        self.assertTrue(any('also signs' in step for step in self.added(self.steps_job('run: cmake .', 'run: signtool sign /a app.exe'))[1]))

    def test_publishing_steps_are_left_out(self):
        text = self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with:\n          name: app', 'name: Push to NuGet\n        run: dotnet nuget push out/*.nupkg --api-key ${{ secrets.NUGET }}',
                              'id: made\n        run: gh release create v1', 'run: echo ${{ steps.made.outputs.url }}', 'run: echo done')
        lines, steps = self.added(text)
        copy = '\n'.join(lines)
        for gone in ('nuget push', 'release create', 'steps.made'):
            self.assertNotIn(gone, copy)
        self.assertIn('echo done', copy)
        self.assertIn('leaves out `Push to NuGet`', steps[0])
        for command in ('git push origin HEAD', 'git tag v1', 'git tag -a v1', 'cargo publish', 'npm publish', 'twine upload dist/*', 'docker push x', 'gh release edit v1'):
            self.assertIn('leaves out', ' '.join(self.added(self.steps_job('run: cmake .', f'run: {command}'))[1]), command)
        for command in ('git tag --sort=-v:refname', 'git tag -l', 'gh release view'):
            self.assertNotIn('leaves out', ' '.join(self.added(self.steps_job('run: cmake .', f'run: {command}'))[1]), command)
        self.write('.github/workflows/build.yml', self.steps_job('run: cmake . && nuget push app.nupkg'))
        with self.assertRaisesRegex(ValueError, 'builds and publishes at once'):
            suggest(str(self.root))
        self.write('deploy.ps1', 'git push --force\n')
        self.assertTrue(any('deploy.ps1 seems to publish' in step for step in self.added(self.steps_job('run: cmake .', 'run: ./deploy.ps1'))[1]))
        # Entries of a matrix share their steps, so these can only be pointed out.
        self.assertIn('The job also publishes', self.steps_of(MATRIX + '      - run: cargo publish\n'))

    def test_copy_without_a_saved_app(self):
        self.assertTrue(any('doesn\'t save the app' in step for step in self.added(self.steps_job('run: cmake .', 'run: gh release create v1 app.exe'))[1]))

    def test_permissions_and_secrets(self):
        text = self.steps_job('run: cmake .')
        self.assertFalse(any('same permissions' in step for step in self.added(text)[1]))
        for more in ('    permissions:\n      contents: write\n', '    env:\n      KEY: ${{ secrets.KEY }}\n'):
            self.assertTrue(any('same permissions' in step for step in self.added(text.replace('    steps:', more + '    steps:'))[1]), more)

    def test_names_from_elsewhere_stay(self):
        text = ('env:\n  X64_FLAGS: /O2\njobs:\n  deps-x64:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo\n  build:\n    runs-on: windows-latest\n    needs: [deps-x64]\n    steps:\n'
                '      - uses: ./.github/actions/setup-x64\n      - id: x64_step\n        run: echo "x64_path=a" >> $GITHUB_OUTPUT\n      - run: cmake -A x64 -T host=x64 ${{ env.X64_FLAGS }} ${{ steps.x64_step.outputs.x64_path }}\n'
                '      - if: inputs.arch == \'x64\'\n        run: echo ${{ secrets.X64_CERT }} $env:X64_DIR %X64_DIR% /D_WIN64 WIN64=1 _WIN64\n')
        lines, _ = self.added(text)
        copy = '\n'.join(lines)
        for same in ('needs: [deps-x64]', './.github/actions/setup-x64', 'id: x64_step', '"x64_path=a"', '-A ARM64 -T host=x64 ${{ env.X64_FLAGS }} ${{ steps.x64_step.outputs.x64_path }}', "inputs.arch == 'x64'",
                     '${{ secrets.X64_CERT }} $env:X64_DIR %X64_DIR% /D_WIN64 WIN64=1 _WIN64'):
            self.assertIn(same, copy)
        block = text.replace('needs: [deps-x64]', 'needs:\n      - deps-x64')
        self.assertIn('      - deps-x64', self.added(block)[0])

    def test_unclear_workflows_stop(self):
        build = self.steps_job('run: cmake .')
        for text, reason in ((build + '  publish: &p\n    runs-on: ubuntu-latest\n', 'writes a job as'),
                             (build.replace('run: cmake .', 'run:\n          &first\n          cmake .'), 'anchor')):
            self.write('.github/workflows/build.yml', text)
            with self.assertRaisesRegex(ValueError, reason):
                suggest(str(self.root))
        lines, _ = self.added(build + '  "publish":\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo\n')
        self.assertNotIn('echo', '\n'.join(lines))
        self.write('.github/workflows/build.yml', build.replace('windows-2022', 'windows-latest-8-cores'))
        with self.assertRaisesRegex(ValueError, 'no GitHub Actions job'):
            suggest(str(self.root))

    def test_prompt_action_with_other_settings(self):
        for before, after in (('name: x\n        uses: ilammy/msvc-dev-cmd@v1\n        if: true\n        with:\n          # comment\n          sdk: 10', '          arch: arm64'),
                              ('uses: ilammy/msvc-dev-cmd@v1\n        with: { sdk: 10 }', '        with: { arch: arm64, sdk: 10 }')):
            self.assertIn(after, self.added(self.steps_job(before, 'run: cmake -G Ninja .'))[0])

    def test_download_named_x64(self):
        lines, _ = self.added(self.steps_job('run: curl -LO https://example.com/x64.zip', 'run: tar -xf x64.zip && cmake -A x64 .'))
        self.assertEqual(lines[-1].strip(), '- run: tar -xf x64.zip && cmake -A ARM64 .')

    def test_file_list_that_starts_with_a_star(self):
        lines, _ = self.added(self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with:\n          name: app\n          path: |\n            *-x64.zip'))
        self.assertEqual(lines[-1].strip(), '*-arm64.zip')

    def test_values_that_exist_only_for_x64(self):
        for before, after in (('cmake -G "Visual Studio 15 2017 Win64" .', 'cmake -G "Visual Studio 18 2026" -A ARM64 .'), ('vcpkg install zlib:x64-windows-release', 'vcpkg install zlib:arm64-windows'),
                              ('vcpkg install --triplet x64-windows-static-md-release zlib', 'vcpkg install --triplet arm64-windows-static-md zlib')):
            self.assertEqual(self.added(self.steps_job('run: cmake .', f'run: {before}'))[0][-1].strip(), f'- run: {after}')
        self.assertFalse(any('uses GCC' in step for step in self.added(self.steps_job('run: cmake .', 'run: aqt install-tool windows desktop win64_llvm_mingw'))[1]))

    def test_names_that_the_project_lacks(self):
        self.write('CMakePresets.json', '{"configurePresets": [{"name": "windows-x64-release"}]}')
        self.write('app-x64.iss', '')
        steps = self.added(self.steps_job('run: cmake --preset windows-x64-release', 'run: iscc app-x64.iss'))[1]
        self.assertTrue(any('uses windows-arm64-release, which the project doesn\'t have yet' in step for step in steps), steps)
        self.assertTrue(any('uses app-arm64.iss' in step for step in steps), steps)
        self.write('app-arm64.iss', '')
        self.assertFalse(any('app-arm64.iss, which' in step for step in self.added(self.steps_job('run: cmake .', 'run: iscc app-x64.iss'))[1]))

    def test_concurrency_and_names(self):
        text = self.steps_job('run: cmake .').replace('    steps:', '    name: Build Windows\n    concurrency:\n      group: ${{ github.workflow }}\n    steps:')
        lines, _ = self.added(text)
        self.assertIn('    name: Build Windows (Arm64)', lines)
        self.assertIn('      group: ${{ github.workflow }}-arm64', lines)
        self.assertIn('    concurrency: build-arm64', self.added(self.steps_job('run: cmake .').replace('    steps:', '    concurrency: build\n    steps:'))[0])

    def test_artifact_without_a_name(self):
        lines, _ = self.added(self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with:\n          path: out'))
        self.assertIn('          name: artifact-arm64', lines)
        self.assertIn('        with: { name: app-arm64, path: out }', self.added(self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with: { name: app, path: out }'))[0])

    def matrix_job(self, matrix, *steps, runner='${{ matrix.os }}'):
        return f'jobs:\n  build:\n    runs-on: {runner}\n    strategy:\n      matrix:\n' + ''.join(f'        {line}\n' for line in matrix.split('\n')) + '    steps:\n      - run: cmake .\n' + ''.join(f'      - {step}\n' for step in steps)

    def test_matrix_with_several_lists(self):
        # Another value in `os` would also add an x64 build on the Arm64 machine.
        self.assertEqual(self.added(self.matrix_job('os: [windows-latest]\narch: [x64, x86]'))[0], ['        include:', '          - os: windows-11-arm', '            arch: arm64'])
        starter = ('os: [ubuntu-latest, windows-latest]\nbuild_type: [Release]\nc_compiler: [gcc, clang, cl]\ninclude:\n  - os: windows-latest\n    c_compiler: cl\n    cpp_compiler: cl\n'
                   '  - os: ubuntu-latest\n    c_compiler: gcc\n    cpp_compiler: g++\nexclude:\n  - os: windows-latest\n    c_compiler: gcc\n  - os: windows-latest\n    c_compiler: clang\n  - os: ubuntu-latest\n    c_compiler: cl')
        self.assertEqual(self.added(self.matrix_job(starter))[0], ['          - os: windows-11-arm', '            build_type: Release', '            c_compiler: cl', '            cpp_compiler: cl'])
        for text in ('os: ${{ fromJson(needs.x.outputs.y) }}\narch: [x64]\ninclude:\n  - os: windows-latest', 'os:\n  - name: windows\n    label: [windows-latest]\narch: [x64]', 'os: [windows-latest]\narch: [x86]'):
            self.write('.github/workflows/build.yml', self.matrix_job(text))
            with self.assertRaisesRegex(ValueError, 'matrix'):
                suggest(str(self.root))

    def test_matrix_on_an_x64_machine(self):
        self.write('.github/workflows/build.yml', self.matrix_job('arch: [x64]', 'run: vcvarsall.bat ${{ matrix.arch }}', 'if: matrix.arch == \'x64\'\n        run: echo', runner='windows-latest'))
        steps = suggest(str(self.root))['steps']
        for wanted in ('needs `amd64_arm64`', 'can\'t start it', 'checks for the x64 machine or processor', 'fail-fast'):
            self.assertTrue(any(wanted in step for step in steps), (wanted, steps))

    def test_matrix_release_files(self):
        text = 'include:\n  - os: windows-latest\n    asset: {}\n    target: x64'
        upload = 'uses: softprops/action-gh-release@v3\n        with:\n          files: ${{ matrix.asset }}'
        self.assertTrue(any('can replace the x64 file' in step for step in self.added(self.matrix_job(text.format('app-windows.exe'), upload))[1]))
        self.assertFalse(any('can replace the x64 file' in step for step in self.added(self.matrix_job(text.format('app-x64.exe'), upload))[1]))

    def test_project_has_to_change_first(self):
        for name in ('CMakeLists.txt', 'main.c'):
            (self.root / name).unlink()
        self.write('App.csproj', '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>WinExe</OutputType><TargetFramework>net8.0-windows</TargetFramework><RuntimeIdentifiers>win-x64</RuntimeIdentifiers></PropertyGroup></Project>')
        self.assertIn('without --ci first', self.added(self.steps_job('run: dotnet publish -r win-x64'), ci=True)[1][0])

    def test_mixed_line_endings(self):
        text = self.steps_job('run: cmake .', 'run: echo').replace('- run: echo\n', '- run: echo\r\n')
        self.write('.github/workflows/build.yml', text)
        self.assertFalse([line for line in suggest(str(self.root))['diff'].splitlines()[2:] if line.startswith('-')])
        (self.root / '.github/workflows/build.yml').write_bytes(text.replace('cmake .', 'cmake . # \u00e9').encode('latin-1'))
        with self.assertRaisesRegex(ValueError, 'UTF-8'):
            suggest(str(self.root))

    def steps_of(self, text, **options):
        self.write('.github/workflows/build.yml', text)
        return ' '.join(suggest(str(self.root), **options)['steps'])

    def stops(self, text, reason):
        self.write('.github/workflows/build.yml', text)
        with self.assertRaisesRegex(ValueError, reason):
            suggest(str(self.root))

    def test_comment_inside_the_matrix(self):
        text = self.matrix_job('include:\n  - os: windows-latest\n    artifact: app-windows-x64\nCOMMENT\n    target: x86_64-pc-windows-msvc').replace('        COMMENT', '#            features: old')
        self.assertEqual(self.added(text)[0], ['          - os: windows-11-arm', '            artifact: app-windows-arm64', '#            features: old', '            target: aarch64-pc-windows-msvc'])

    def test_values_in_other_forms(self):
        build = self.steps_job('run: cmake .')
        self.assertIn('    concurrency: { group: win-arm64, cancel-in-progress: true }', self.added(build.replace('    steps:', '    concurrency: { group: win, cancel-in-progress: true }\n    steps:'))[0])
        self.stops(build.replace('    steps:', '    name: *title\n    steps:'), 'change safely')
        self.stops(self.matrix_job('include:\n  - &win { os: windows-latest, arch: x64 }'), 'anchor')
        self.assertIn('          "name": app-arm64', self.added(self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with:\n          "name": app\n          path: out'))[0])

    def test_settings_for_the_whole_workflow(self):
        text = 'env:\n  PLATFORM: x64\n  NAME: app # x64\n  VCPKG_DEFAULT_TRIPLET: x64-windows\n' + self.steps_job('run: cmake -A $env:PLATFORM .')
        lines, _ = self.added(text)
        self.assertEqual(lines[2:6], ['    runs-on: windows-11-arm', '    env:', '      PLATFORM: ARM64', '      VCPKG_DEFAULT_TRIPLET: arm64-windows'])
        lines, _ = self.added(text.replace('    steps:', '    env:\n        PLATFORM: x64\n    steps:'))
        self.assertEqual(lines[3:6], ['    env:', '        VCPKG_DEFAULT_TRIPLET: arm64-windows', '        PLATFORM: ARM64'])
        self.assertIn('The workflow sets `PLATFORM: x64` for every job', self.steps_of('env:\n  PLATFORM: x64\n' + self.matrix_job('os: [windows-latest]')))
        text = 'on:\n  workflow_dispatch:\n    inputs:\n      platform:\n        default: x64\n' + self.steps_job('run: cmake -A ${{ inputs.platform }} .')
        self.assertIn('an input with `default: x64`', self.steps_of(text))

    def test_builds_that_choose_x64(self):
        self.assertIn('sets up the compiler for x64', self.steps_of(self.matrix_job('os: [ubuntu-latest, windows-latest]', 'uses: ilammy/msvc-dev-cmd@v1')))
        self.assertIn('sets up the compiler for x64', self.steps_of(self.matrix_job('os: [windows-latest]', 'run: call vcvars64.bat')))
        self.write('app.sln', 'Release|x64 = Release|x64\nRelease|ARM64 = Release|ARM64\n')
        self.assertIn('MSBuild may choose x64', self.steps_of(self.steps_job('run: msbuild app.sln /p:Configuration=Release')))
        self.assertNotIn('MSBuild may choose x64', self.steps_of(self.steps_job('run: msbuild app.sln /p:Platform=x64')))
        self.write('app.sln', 'Release|Any CPU = Release|Any CPU\nRelease|x64 = Release|x64\n')
        self.assertNotIn('MSBuild may choose x64', self.steps_of(self.steps_job('run: msbuild app.sln')))
        for text in ('run: cmake -G Ninja -DCMAKE_TOOLCHAIN_FILE=C:/vcpkg/scripts/buildsystems/vcpkg.cmake .', 'uses: dtolnay/rust-toolchain@stable\n      - run: cmake -G Ninja .', 'run: meson setup build'):
            self.assertIn('GCC for x64', self.steps_of(self.steps_job(text)), text)
        self.assertNotIn('GCC for x64', self.steps_of(self.steps_job('run: cmake -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/clang.cmake .')))
        lines, steps = self.added(self.steps_job('run: dotnet publish -r win-x64 --source https://example.com/x64/feed'))
        self.assertEqual(lines[-1].strip(), '- run: dotnet publish -r win-arm64 --source https://example.com/x64/feed')
        self.assertNotIn('downloads', ' '.join(steps))
        for value in ('win64', 'x86_64', 'amd64'):
            self.assertIn('          arch: arm64', self.added(self.steps_job(f'uses: ilammy/msvc-dev-cmd@v1\n        with:\n          arch: {value}', 'run: cmake .'))[0])

    def test_files_in_a_release(self):
        text = self.steps_job('run: cmake .', 'uses: softprops/action-gh-release@v3\n        with:\n          files: |\n            app-x64.exe\n            {}')
        for name in ('latest.yml', 'SHA256SUMS.txt', 'out/RELEASES', 'app.msixbundle', 'app.pdb', 'app.whl'):
            self.assertIn('can replace the x64 file', self.steps_of(text.replace('{}', name)), name)
        self.assertNotIn('can replace the x64 file', self.steps_of(text.replace('{}', 'app-x64.zip').replace('files: |', 'body_path: notes.md\n          files: |')))
        release = 'uses: ncipollo/release-action@v1\n        with:\n          artifacts: app-x64.exe\n          allowUpdates: true'
        self.assertIn('deletes the files', self.steps_of(self.steps_job('run: cmake .', release + '\n          removeArtifacts: true')))
        self.assertNotIn('deletes the files', self.steps_of(self.steps_job('run: cmake .', release)))
        self.assertIn('leaves out', self.steps_of(self.steps_job('run: cmake .', release.replace('\n          allowUpdates: true', ''))))
        self.assertIn('Give each file its own name', self.steps_of(JOB))

    def test_more_ways_to_publish(self):
        for command in ('vpk upload github --publish', 'uv publish', 'poetry publish', 'Publish-Module -Name x', 'git -C site push', 'gh api repos/a/b/releases -f tag_name=v1', 'aws s3 cp app.zip s3://site/app.zip', 'rsync -a out/ me@example.com:/srv',
                        'cargo publish --token ${{ secrets.CARGO }}'):
            self.assertIn('leaves out', self.steps_of(self.steps_job('run: cmake .', f'run: {command}')), command)
        for action in ('mathieudutour/github-tag-action@v6', 'rickstaa/action-create-tag@v1', 'EndBug/add-and-commit@v9'):
            self.assertIn('leaves out', self.steps_of(self.steps_job('run: cmake .', f'uses: {action}')), action)
        self.stops(self.steps_job('uses: goreleaser/goreleaser-action@v7', 'run: go build'), 'GoReleaser builds every version')

    def test_trial_before_publishing(self):
        self.assertIn('leaves out', self.steps_of(self.steps_job('run: cmake .', 'run: |\n          cargo publish --dry-run\n          cargo publish')))

    def test_steps_that_only_sound_like_publishing(self):
        for step in ('name: Get git tag\n        run: git describe', 'run: aws s3 cp s3://deps/sdk.zip .', 'run: rsync -a build/ out/', 'uses: cycjimmy/semantic-release-action@v4\n        with:\n          dry_run: true', 'run: cargo publish --dry-run',
                     'run: |\n          git tag\n          echo done'):
            self.assertNotIn('leaves out', self.steps_of(self.steps_job('run: cmake .', step)), step)
        self.stops(self.steps_job('id: tag\n        run: git tag v1', 'run: cmake -DVERSION=${{ steps.tag.outputs.v }} .'), 'needs a value from')
        self.assertIn('also changes files or settings', self.steps_of(self.steps_job('run: cmake .', 'run: |\n          git push\n          echo "V=1" >> $env:GITHUB_ENV')))

    def test_caches(self):
        cache = 'uses: actions/cache@v6\n        with:\n          path: deps\n          key: {}'
        for key, wanted in (('windows-build-v1', 'arm64-windows-build-v1'), ('${{ runner.os }}-a', '${{ runner.os }}-${{ runner.arch }}-a'), ('"deps"', '"arm64-deps"'), ('x64-deps', 'arm64-deps')):
            self.assertIn(f'          key: {wanted}', self.added(self.steps_job('run: cmake .', cache.format(key)))[0], key)
        lines, _ = self.added(self.steps_job('run: cmake .', cache.format('a-b') + '\n          restore-keys: |\n            a-\n            ${{ runner.os }}-'))
        self.assertEqual(lines[-2:], ['            arm64-a-', '            ${{ runner.os }}-${{ runner.arch }}-'])
        self.assertIn('The cache name', self.steps_of(self.matrix_job('os: [windows-latest]', cache.format('${{ runner.os }}-a'))))
        self.assertNotIn('The cache name', self.steps_of(self.matrix_job('os: [windows-latest]', cache.format('${{ matrix.os }}-a'))))

    def test_cache_names_that_cannot_change(self):
        for cache in ('uses: actions/cache@v6\n        with:\n          path: deps\n          key: >-\n            deps-v1', 'uses: actions/cache@v6\n        with: { path: deps, key: deps-v1 }', 'uses: runs-on/cache@v4\n        with:\n          "key": deps-v1'):
            self.stops(self.steps_job('run: cmake .', cache), 'share the cache')
            self.assertIn('The cache name', self.steps_of(self.matrix_job('os: [windows-latest]', cache)))
        self.assertIn('          key: arm64-deps-v1 # arm64 later', self.added(self.steps_job('run: cmake .', 'uses: actions/cache@v6\n        with:\n          key: deps-v1 # arm64 later'))[0])

    def test_comments_at_the_start_of_a_line(self):
        shared = 'env:\n  PLATFORM: x64\n  TITLE: "x64 build #1"\n'
        job = self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with:\n#         note\n          path: out')
        lines, _ = self.added(shared + job.replace('    steps:', '    env:\n#     note\n      A: b\n    steps:'))
        for line in ('      PLATFORM: ARM64', '      TITLE: "arm64 build #1"', '          name: artifact-arm64'):
            self.assertIn(line, lines)
        self.stops('x: &e\n  A: b\n' + shared + job.replace('    steps:', '    env: *e\n    steps:'), 'writes `env`')
        self.assertIn('          "path": &p_arm64 out', self.added(self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with:\n          "path": &p out'))[0])

    def test_upload_steps_in_other_forms(self):
        self.assertIn('        with: { name: artifact-arm64, path: out }', self.added(self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with: { path: out }'))[0])
        lines, _ = self.added(self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with:\n          path: out\n        name: Save'))
        self.assertEqual(lines[-4:], ['        with:', '          name: artifact-arm64', '          path: out', '        name: Save'])

    def test_files_that_the_job_saved_itself(self):
        text = self.steps_job('run: cmake .', 'uses: actions/upload-artifact@v7\n        with:\n          name: unsigned\n          path: out', 'uses: actions/download-artifact@v8\n        with:\n          name: unsigned',
                              'uses: actions/download-artifact@v8\n        with:\n          name: tools-x64')
        lines, steps = self.added(text)
        self.assertEqual([line.strip() for line in lines if 'name:' in line], ['name: unsigned-arm64', 'name: unsigned-arm64', 'name: tools-x64'])

    def test_matrix_values(self):
        for values, wanted in (('triplet: [x64-windows-release]', 'triplet: arm64-windows'), ('msystem: [UCRT64]\narch: [x64]', 'msystem: CLANGARM64'), ('type: [Debug, Release]', 'type: Release')):
            lines, _ = self.added(self.matrix_job('os: [windows-latest]\n' + values))
            self.assertIn(wanted, [line.strip() for line in lines])
        self.write('CMakePresets.json', '{"configurePresets": [{"name": "windows-x64-release"}]}')
        self.assertIn('uses windows-arm64-release', self.steps_of(self.matrix_job('os: [windows-latest]\npreset: [windows-x64-release]')))
        self.assertIn('Run the Arm64 build on windows-11-arm', self.steps_of(self.matrix_job('arch: [x64]', 'run: pyinstaller app.py', runner='windows-latest')))
        artifact = 'uses: actions/upload-artifact@v7\n        with:\n          name: app-${{ runner.arch }}\n          path: out'
        self.assertIn('the same for both processors', self.steps_of(self.matrix_job('arch: [x64]', artifact, runner='windows-latest')))
        self.assertEqual(self.added(self.matrix_job('include:\n  - os: windows-latest\n    path: C:\\Program Files (x86)\\App'))[0][0], '          - os: windows-11-arm')

    def test_other_values(self):
        self.write('package.json', '{"scripts": {"build:x64": "x"}}')
        for before, after in (('cmake -Thost=x64 .', 'cmake -Thost=x64 .'), ('nasm -f win64 a.asm', 'nasm -f win64 a.asm'), ('npm run build:x64', 'npm run build:arm64'), (r'echo C:\msys64\ucrt64\bin', r'echo C:\msys64\clangarm64\bin')):
            lines, steps = self.added(self.steps_job('run: cmake .', f'run: {before}'))
            self.assertEqual(lines[-1].strip(), f'- run: {after}')
        self.assertIn('uses build:arm64, which', self.steps_of(self.steps_job('run: npm run build:x64')))

    def test_every_job_that_is_affected(self):
        text = JOB + '  notify:\n    needs: windows\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo\n  other:\n    runs-on: windows-latest\n    steps:\n      - run: cmake .\n      - uses: actions/upload-artifact@v7\n        with:\n          name: other\n'
        steps = self.steps_of(text)
        self.assertIn('The job release waits for windows', steps)
        self.assertNotIn('notify', steps)
        self.assertIn('The job other builds for Windows too', steps)

    def test_nothing_to_copy(self):
        for text in ('jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cmake .\n', 'jobs:\n  lint:\n    runs-on: windows-latest\n    steps:\n      - run: cmake .\n',
                     'jobs:\n  build:\n    uses: ./.github/workflows/other.yml\n', 'name: empty\n'):
            self.write('.github/workflows/build.yml', text)
            with self.assertRaisesRegex(ValueError, 'no GitHub Actions job'):
                suggest(str(self.root))
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    runs-on: windows-11-arm\n    steps:\n      - run: cmake .\n')
        with self.assertRaisesRegex(ValueError, 'already builds'):
            suggest(str(self.root))

    def test_anchors_of_the_job_get_names_of_their_own(self):
        text = JOB.replace('      - run: cmake -B build -A x64\n', '      - run: cmake -B build -A x64\n        env: &signing # secrets\n          TOKEN: x\n      - run: ./sign.ps1\n        env: *signing\n')
        text = text.replace('      - run: gh release create v1\n', '      - run: gh release create v1\n        env: *signing\n')
        lines, _ = self.added(text)
        self.assertEqual([line.strip() for line in lines if 'env:' in line], ['env: &signing_arm64 # secrets', 'env: *signing_arm64'])
        for before, after in (('steps:', 'steps: &steps'), ('- run: cmake .', '- &first\n        run: cmake .')):
            self.assertIn(after.split('\n')[0] + '_arm64', '\n'.join(self.added(self.steps_job('run: cmake .').replace(before, after))[0]))
        lines, _ = self.added(self.steps_job('run: |\n          cmake .\n          &signtool sign /a app.exe'))
        self.assertIn('          &signtool sign /a app.exe', lines)
        self.write('.github/workflows/build.yml', text.replace('TOKEN: x', 'TOKEN: x\n      - run: echo\n        env: &signing_arm64\n          A: b'))
        with self.assertRaisesRegex(ValueError, 'YAML anchor'):
            suggest(str(self.root))

    def test_anchors_with_other_characters_in_their_name(self):
        text = JOB.replace('      - run: cmake -B build -A x64\n', '      - run: cmake -B build -A x64\n        env: &sig.env\n          TOKEN: x\n      - run: ./sign.ps1\n        env: *sig.env\n')
        text = text.replace('      - run: gh release create v1\n', '      - run: gh release create v1\n        env: *sig.env\n')
        self.assertEqual([line.strip() for line in self.added(text)[0] if 'env:' in line], ['env: &sig.env_arm64', 'env: *sig.env_arm64'])

    def test_cmake_preset_that_is_fixed_to_x64(self):
        def presets(*configure, build='base'):
            return json.dumps({'version': 6, 'configurePresets': [{'name': 'base', 'hidden': True}, *configure], 'buildPresets': [{'name': 'ship', 'configurePreset': build}]})
        fixed = {'name': 'win', 'inherits': ['base'], 'cacheVariables': {'VCPKG_TARGET_TRIPLET': 'x64-windows'}}
        for command, included, stops in (
            ('cmake --preset win', presets(fixed), True),
            ('cmake --preset win-release', presets(fixed, {'name': 'win-release', 'inherits': 'win'}), True),
            ('cmake --build --preset ship', presets({'name': 'win', 'architecture': 'x64'}, build='win'), True),
            ('cmake --preset win', presets({'name': 'win', 'architecture': {'value': 'x64', 'strategy': 'external'}}), False),
            ('cmake --preset win', presets({'name': 'win', 'generator': 'Ninja'}), False),
            ('cmake --preset win', presets(fixed, {'name': 'win-arm', 'inherits': 'win', 'architecture': 'arm64'}), False),
            ('cmake --preset other', presets(fixed, {'name': 'other'}), False),
            ('cmake -B build', presets(fixed), False),
        ):
            with self.subTest(command=command, included=included):
                self.write('CMakePresets.json', '{ "version": 6, "include": ["cmake/windows.json"] }\n')
                self.write('cmake/windows.json', included)
                text = self.steps_job(f'run: {command}')
                if stops:
                    self.write('.github/workflows/build.yml', text)
                    with self.assertRaisesRegex(ValueError, 'CMake preset `.*cmake/windows.json, line 1, sets that to x64'):
                        suggest(str(self.root))
                else:
                    self.assertTrue(self.added(text)[0])

    def test_a_new_entry_does_not_hold_up_the_release(self):
        text = MATRIX.replace('NAME', '${{ matrix.target }}').replace('./sign.ps1', 'azuresigntool sign app.exe')
        lines, steps = self.added(text + '  release:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      - run: gh release create v1\n')
        self.assertIn("    continue-on-error: ${{ matrix.os == 'windows-11-arm' }}", lines)
        self.assertIn("        timeout-minutes: ${{ matrix.os == 'windows-11-arm' && 60 || 360 }}", lines)
        self.assertIn('unsigned Arm64 app', ' '.join(steps))
        lines, steps = self.added(text.replace('azuresigntool sign app.exe', './pack.ps1'))
        self.assertFalse([line for line in lines if 'continue-on-error' in line or 'timeout-minutes' in line])
        self.assertIn('`fail-fast: false`', ' '.join(steps))
        self.assertNotIn('unsigned', ' '.join(steps))
        # Signing for a Mac says nothing about Windows.
        steps = ' '.join(self.added(text.replace('run: azuresigntool sign app.exe', 'run: security find-identity -p codesigning "${{ matrix.target }}"'))[1])
        self.assertNotIn('unsigned', steps)
        for condition, held in (('always()', False), ('failure()', False), ("always() && needs.build.result == 'success'", True), ("github.ref_type == 'tag'", True)):
            with self.subTest(condition=condition):
                lines = ' '.join(self.added(text + f'  finish:\n    needs:\n      [\n        build,\n      ]\n    if: {condition}\n    runs-on: ubuntu-latest\n    steps:\n      - run: ./tell.sh\n')[0])
                self.assertEqual('timeout-minutes' in lines, held)

    def test_a_job_that_only_tells_people_holds_nothing_up(self):
        job = '  {}:\n    needs: {}\n    runs-on: ubuntu-latest\n    steps:\n      - run: {}\n'
        for jobs, held in ((job.format('notify-discord', 'build', 'curl x'), False), (job.format('notify', 'build', 'gh release edit v1 --draft=false'), True),
                           (job.format('notify', 'build', 'curl x') + job.format('publish', 'notify', 'gh release create v1'), True)):
            with self.subTest(jobs=jobs):
                self.assertEqual('timeout-minutes' in ' '.join(self.added(MATRIX + jobs, ['name: app-NAME'])[0]), held)

    def test_a_job_for_64_bit_comes_before_one_for_32_bit(self):
        job = '  windows-{}:\n    runs-on: windows-2022\n    steps:\n      - uses: actions/setup-python@v6\n        with:\n          architecture: {}\n      - run: cmake --build build\n      - uses: actions/upload-artifact@v7\n        with:\n          name: app-{}\n'
        lines, _ = self.added('jobs:\n' + job.format('32', 'x86', '32') + job.format('64', 'x64', '64'))
        self.assertIn('          architecture: arm64', lines)

    def test_a_later_job_with_its_own_list(self):
        later = MATRIX[MATRIX.index('  build:'):].replace('  build:', '  package:\n    needs: build', 1)
        self.assertIn('package has a list of its own with x64 Windows', self.steps_of(MATRIX + later))
        self.assertNotIn('of its own with x64', self.steps_of(MATRIX))

    def test_odd_cmake_presets_are_read_quickly(self):
        pairs = [{'name': f'{side}{number}', 'inherits': [f'a{number + 1}', f'b{number + 1}']} for number in range(40) for side in 'ab']
        for presets in ({'configurePresets': [{'name': 'win', 'inherits': ['a0', 'b0']}, *pairs]}, {'configurePresets': 5, 'include': 5}, {'configurePresets': [{'name': 'win', 'inherits': [['b']], 'configurePreset': 'win'}]}):
            with self.subTest(presets=str(presets)[:60]):
                self.write('CMakePresets.json', json.dumps(presets))
                self.assertTrue(self.added(self.steps_job('run: cmake --preset win'))[0])

    def test_node_names_for_windows_say_nothing_about_the_processor(self):
        text = ('jobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      fail-fast: false\n      matrix:\n        include:\n          - os: macos-15\n            node_platform: darwin\n'
                '          - os: windows-latest\n            node_platform: win32\n            file: desktop-windows\n    steps:\n      - run: cmake --build build\n      - uses: actions/upload-artifact@v7\n        with:\n          name: ${{ matrix.file }}\n')
        lines, steps = self.added(text)
        self.assertEqual(lines, ['          - os: windows-11-arm', '            node_platform: win32', '            file: desktop-windows-arm64'])
        self.assertFalse(any('its own name' in step for step in steps), steps)
        self.write('.github/workflows/build.yml', text.replace('node_platform: darwin', 'node_platform: x64'))
        with self.assertRaisesRegex(ValueError, 'no entry for 64-bit Windows'):
            suggest(str(self.root))

    def test_says_what_to_do_when_there_is_nothing_to_copy(self):
        linux = 'jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: '
        for files, expected in (
            ({}, 'No workflow builds the app for Windows'),
            ({'a.yml': linux + 'make\n'}, 'No workflow here builds the app for Windows. Add a job on `windows-11-arm`'),
            ({'a.yml': linux + 'make\n', 'tools/deploy-win.bat': 'nmake\n', 'tools/test-windows.ps1': 'x\n'}, 'tools/deploy-win.bat may show the steps'),
            ({'a.yml': linux + 'make\n', '.appveyor.yml': 'build_script: make\n'}, '.appveyor.yml builds the Windows app, on another service'),
            ({'a.yml': linux + 'make\n', '.gitlab-ci.yml': 'script: make\n'}, 'No workflow here'),
            ({'a.yml': linux + 'garden pynsist\n'}, 'The job build in .github/workflows/a.yml builds the Windows app on another system, with `pynsist`'),
            ({'a.yml': linux + 'x86_64-w64-mingw32-gcc main.c\n'}, 'llvm-mingw can build for it'),
            ({'a.yml': linux.replace('ubuntu-latest', '${{ matrix.os }}\n    strategy:\n      matrix: ${{ fromJSON(needs.pick.outputs.list) }}') + 'cmake --build . # windows\n      - if: runner.os == \'Windows\'\n        run: ./sign.ps1\n',
              'scripts/pick.py': '# windows-latest\nLIST = {"x64": "windows-latest"}\n'}, 'The job build in .github/workflows/a.yml takes its machines from `fromJSON\\(needs.pick.outputs.list\\)`. Add `windows-11-arm` next to the Windows machine in scripts/pick.py, line 2'),
            ({'a.yml': 'jobs:\n  build:\n    uses: some/where/.github/workflows/ci.yml@main\n    with:\n      test_matrix: |\n        { "os": ["windows-2022"] }\n', '.github/actions/publish/action.yml': 'runs:\n  steps:\n    - run: cmake --build .\n'},
             '.github/actions/publish/action.yml builds the app, on machines that a workflow chooses. Add `windows-11-arm` next to the Windows machine in .github/workflows/a.yml, line 6'),
        ):
            with self.subTest(expected=expected):
                paths = [name if '/' in name or name.startswith('.') else f'.github/workflows/{name}' for name in files]
                for path, text in zip(paths, files.values()):
                    self.write(path, text)
                with self.assertRaisesRegex(ValueError, expected):
                    suggest(str(self.root))
                for path in paths:
                    (self.root / path).unlink()

    def test_says_when_a_windows_job_is_not_recognised(self):
        text = 'jobs:\n  ship:\n    runs-on: windows-latest\n    steps:\n      - run: ./gradlew packageMsi\n'
        self.write('.github/workflows/a.yml', text)
        with self.assertRaisesRegex(ValueError, "The job ship in .github/workflows/a.yml uses a Windows machine, but Portwright can't tell if the app is built there"):
            suggest(str(self.root))

    def test_points_to_the_machines_of_the_release(self):
        self.write('.github/actions/publish/action.yml', 'runs:\n  steps:\n    - run: cmake --build .\n')
        lists = 'jobs:\n  build:\n    uses: some/where/.github/workflows/ci.yml@main\n    with:\n      custom_test_matrix: |\n        { "os": ["windows-2022"] }\n      %s: |\n        { "os": ["windows-2022"] }\n'
        for name, expected in (('custom_publish_matrix', 'in .github/workflows/a.yml, line 8'), ('other_matrix', 'in .github/workflows/a.yml, with')):
            with self.subTest(name=name):
                self.write('.github/workflows/a.yml', lists % name)
                with self.assertRaisesRegex(ValueError, expected):
                    suggest(str(self.root))

    def test_points_to_the_list_in_the_same_workflow_first(self):
        self.write('.github/workflows/a.yml', 'jobs:\n  lint:\n    strategy:\n      matrix:\n        os: [windows-latest]\n    runs-on: ${{ matrix.os }}\n    steps:\n      - run: ./lint\n')
        self.write('.github/workflows/b.yml', 'jobs:\n  app:\n    strategy:\n      matrix:\n        include: >-\n          ${{ fromJSON(inputs.all && \'[\n            {"os": "windows-latest"}\n          ]\') }}\n    runs-on: ${{ matrix.os }}\n    steps:\n      - run: cmake --build .\n')
        with self.assertRaisesRegex(ValueError, 'The job app in .github/workflows/b.yml takes its machines from .*next to the Windows machine in .github/workflows/b.yml, line 7'):
            suggest(str(self.root))

    def test_a_job_for_one_part_is_no_model_for_the_app(self):
        self.write('.github/workflows/helper.yml', JOB)
        self.write('.github/workflows/release.yml', 'jobs:\n  app:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix: ${{ fromJSON(inputs.machines) }}\n    steps:\n      - run: cmake --build .\n      - if: runner.os == \'Windows\'\n        run: ./sign.ps1\n')
        with self.assertRaisesRegex(ValueError, 'The job app in .github/workflows/release.yml takes its machines from'):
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
