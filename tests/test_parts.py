"""Parts that an app gets from other projects: Flutter plugins, Python packages, Go modules, crates, drivers and lists of downloads. No test uses the network."""

import gzip
import http.client
import io
import json
import tarfile
import time
from unittest.mock import patch

from portwright import sources
from portwright.check import check, render_check
from portwright.frameworks.flutter import _archive, plugin_problem
from portwright.sources import GitHubSource, release_state
from portwright.suggest import suggest
from tests.pe_files import make_pe
from tests.test_frameworks import csproj
from tests.test_lookups import LookupTests as Base, PublicSource, package, wheels

PLUGINS = 'list(APPEND FLUTTER_PLUGIN_LIST\n  {}\n)\n\nlist(APPEND FLUTTER_FFI_PLUGIN_LIST\n)\n'
LOCK = 'packages:\n  {0}:\n    dependency: "direct main"\n    description:\n      name: {0}\n      url: "https://pub.dev"\n    source: hosted\n    version: "{1}"\nsdks:\n  dart: ">=3.0.0"\n'
FLUTTER_JOB = '''on: push
jobs:
  windows:
    runs-on: windows-latest
    steps:
      - uses: subosito/flutter-action@v2
        with:
          flutter-version: {}
      - run: flutter build windows
      - uses: actions/upload-artifact@v4
        with:
          name: app-x64
          path: build/windows/x64/runner/Release
'''


def plugin(**files):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w:gz') as archive:
        for name, content in files.items():
            item = tarfile.TarInfo(name.replace('__', '/').replace('_dll', '.dll').replace('_txt', '.txt'))
            item.size = len(content)
            archive.addfile(item, io.BytesIO(content))
    return data.getvalue()


class PartTests(Base):
    # Only the tests of this class, not the ones that it inherits its helpers from.
    def flutter(self, name='player', version='1.0.0', job=''):
        self.write('pubspec.yaml', 'name: sample\n')
        self.write('windows/runner/main.cpp', 'int main() {}\n')
        self.write('windows/runner/CMakeLists.txt', 'add_executable(sample WIN32 main.cpp)\n')
        self.write('lib/main.dart', 'void main() {}\n')
        self.write('windows/flutter/generated_plugins.cmake', PLUGINS.format(name))
        self.write('pubspec.lock', LOCK.format(name, version))
        if job:
            self.write('.github/workflows/build.yml', job)

    def parts(self, report, code):
        return [(item['level'], item['title']) for item in report['findings'] if item['code'] == code]

    # Flutter

    def test_flutter_app(self):
        self.flutter(job=FLUTTER_JOB.format('3.50.4'))
        report = self.public()
        self.assertEqual((report['route'], report['app']['name'], list(self.levels(report))), ('add-target', 'Flutter', ['add-flutter-target']))
        self.flutter(job=FLUTTER_JOB.format('3.41.2'))
        self.assertEqual(self.parts(self.public(), 'flutter-too-old'), [('action', 'Flutter 3.41 builds only x64 apps for Windows')])
        self.flutter(job=FLUTTER_JOB.format('3.50.4').replace('windows-latest', 'windows-11-arm'))
        self.assertEqual(self.public()['route'], 'publish')

    def test_flutter_build_job(self):
        self.flutter(job=FLUTTER_JOB.format('3.50.4'))
        diff = suggest(str(self.root), ci=True)['diff']
        self.assertIn('+          git clone --depth 1 --branch "3.50.4" https://github.com/flutter/flutter.git', diff)
        self.assertIn('+          path: build/windows/arm64/runner/Release', diff)
        self.assertNotIn('+      - uses: subosito', diff)
        self.flutter(job=FLUTTER_JOB.format('3.29.x'))
        result = suggest(str(self.root), ci=True)
        self.assertIn('--branch "stable"', result['diff'])
        self.flutter(job=FLUTTER_JOB.format('3.29.3'))
        self.assertIn('Flutter 3.29.3, which has no Arm64 tools', ' '.join(suggest(str(self.root), ci=True)['steps']))
        # A version that is kept in another file cannot be cloned by name.
        self.flutter(job=FLUTTER_JOB.format('x').replace('flutter-version: x', 'flutter-version-file: pubspec.yaml'))
        result = suggest(str(self.root), ci=True)
        self.assertIn('+      - uses: subosito', result['diff'])
        self.assertIn('Flutter has no ready-made download', ' '.join(result['steps']))

    def test_flutter_plugins_from_the_package_site(self):
        self.flutter()
        old, new = (f'https://pub.dev/api/archives/player-{version}.tar.gz' for version in ('1.0.0', '2.0.0'))
        x64, both = plugin(windows__player_dll=make_pe('x64')), plugin(windows__x64__player_dll=make_pe('x64'), windows__arm64__player_dll=make_pe('arm64'))
        latest = {'https://pub.dev/api/packages/player': {'latest': {'version': '2.0.0'}}}
        self.addCleanup(setattr, type(self.public() and self.source), 'archives', False)
        type(self.source).archives = True
        for answers, route, code in (({old: both}, 'add-target', None), ({old: x64, new: x64, **latest}, 'dependency', 'plugin-without-arm64'),
                                     ({old: x64, new: both, **latest}, 'add-target', 'package-too-old'), ({}, 'add-target', None), ({old: b'not an archive'}, 'add-target', None)):
            with self.subTest(route=route, code=code):
                report = self.public(answers)
                self.assertEqual(report['route'], route)
                self.assertEqual({'plugin-without-arm64', 'package-too-old'} & set(self.levels(report)), {code} - {None})
        self.assertIn('It brings player.dll for x64 only.', render_check(self.public({old: x64, new: x64, **latest})))

    def test_flutter_plugin_that_is_no_longer_needed(self):
        self.flutter()
        self.addCleanup(setattr, type(self.public() and self.source), 'archives', False)
        type(self.source).archives = True
        old = {'https://pub.dev/api/archives/player-1.0.0.tar.gz': plugin(windows__player_dll=make_pe('x64'))}
        windows = {'flutter': {'plugin': {'platforms': {'windows': {}}}}}
        for data, level, said in (({'latest': {'version': '2.0.0', 'pubspec': windows}}, 'blocker', 'Ask its maintainers'), ({'latest': {'version': '2.0.0', 'pubspec': {}}}, 'action', 'Version 2.0.0 no longer brings'),
                                  ({'latest': {'version': '2.0.0', 'pubspec': windows}, 'replacedBy': 'tune'}, 'action', 'says that tune has replaced it'), ({'latest': 5}, 'blocker', 'Ask its maintainers')):
            report = self.public({**old, 'https://pub.dev/api/packages/player': data})
            item = next(item for item in report['findings'] if item['code'] == 'plugin-without-arm64')
            self.assertEqual((item['level'], report['route']), (level, 'dependency' if level == 'blocker' else 'add-target'), data)
            self.assertIn(said, item['fix'])

    def test_flutter_version_of_the_windows_job(self):
        # An old version in a comment, or in a job for another system, does not build the Windows app.
        for old in ("          # flutter-version: '3.29.3'\n", "  linux:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: subosito/flutter-action@v2\n        with:\n          flutter-version: 3.29.3\n"):
            self.flutter(job=FLUTTER_JOB.format('stable') + old)
            self.assertEqual(self.parts(self.public(), 'flutter-too-old'), [], old)

    def test_flutter_packages_from_other_servers(self):
        self.flutter('firebase_core', '3.0.0')
        for url, route in (('https://pub.flutter-io.cn', 'dependency'), ('https://pub.dartlang.org', 'dependency'), ('https://pub.dev.example.com', 'add-target')):
            self.write('pubspec.lock', LOCK.format('firebase_core', '3.0.0').replace('https://pub.dev', url))
            report = self.public()
            self.assertEqual((report['route'], any('not checked: firebase_core' in item for item in report['limits'])), (route, route == 'add-target'), url)

    def test_odd_versions_and_archives(self):
        self.flutter(version='1.0.0 beta')
        self.addCleanup(setattr, type(self.public() and self.source), 'archives', False)
        type(self.source).archives = True
        self.public()
        self.assertFalse([url for url in self.source.asked if ' ' in url])
        # A small file that unpacks to gigabytes, a damaged one, and links to other places.
        bomb, link = io.BytesIO(), io.BytesIO()
        with gzip.GzipFile(fileobj=bomb, mode='wb') as packed:
            for _ in range(160):
                packed.write(bytes(1_000_000))
        with tarfile.open(fileobj=link, mode='w:gz') as archive:
            item = tarfile.TarInfo('windows/a.dll')
            item.type, item.linkname = tarfile.SYMTYPE, '../../secret'
            archive.addfile(item)
        good = plugin(windows__a_dll=make_pe('x64'))
        for data in (bomb.getvalue(), link.getvalue(), good[:len(good) // 2], good[:20] + b'\xff' * 40 + good[60:], b''):
            self.assertEqual(_archive(data), {})

    def test_address_that_cannot_be_opened(self):
        source = GitHubSource.__new__(GitHubSource)
        with patch.object(sources.OPENER, 'open', side_effect=http.client.InvalidURL('control characters')):
            self.assertEqual(source.look_up(['https://pub.dev/api/archives/a b.tar.gz'], raw=True), {})

    def test_flutter_step_with_a_long_condition(self):
        job = FLUTTER_JOB.format('3.50.4').replace('      - uses: subosito/flutter-action@v2\n', "      - uses: subosito/flutter-action@v2\n        if: github.event_name == 'push' ||\n          github.ref == 'refs/heads/main'\n")
        self.flutter(job=job)
        diff = suggest(str(self.root), ci=True)['diff']
        self.assertIn('+      - uses: subosito', diff)
        self.flutter(job=job.replace(" ||\n          github.ref == 'refs/heads/main'", ''))
        self.assertIn("+        if: github.event_name == 'push'\n+        shell: pwsh", suggest(str(self.root), ci=True)['diff'])

    def test_flutter_plugins_without_the_network(self):
        self.flutter('firebase_core', '3.0.0')
        self.assertEqual(self.public()['route'], 'dependency')
        self.flutter('record_windows', '0.7.1')
        self.assertEqual(self.levels(self.public())['package-too-old'], 'action')
        self.flutter('record_windows', '1.0.0')
        self.assertNotIn('package-too-old', self.levels(self.public()))
        # One file can be replaced after the build, so nobody has to wait for a new version.
        self.flutter('media_kit_libs_windows_audio', '1.0.9')
        self.assertEqual(self.public()['route'], 'add-target')
        # A fork or a copy in the repository is not the version from the package site.
        self.flutter('firebase_core', '3.0.0')
        self.write('pubspec.lock', LOCK.format('firebase_core', '3.0.0').replace('source: hosted', 'source: git'))
        self.assertEqual(self.public()['route'], 'add-target')

    def test_plugin_in_the_repository(self):
        self.flutter()
        self.write('pubspec.lock', 'packages:\n  player:\n    dependency: "direct main"\n    description:\n      path: "packages/player"\n      relative: true\n    source: path\n    version: "1.0.0"\n')
        self.write('packages/player/windows/CMakeLists.txt', 'file(DOWNLOAD "https://example.com/player-win64.7z" player.7z)\n')
        self.assertEqual(self.parts(self.public(), 'plugin-without-arm64'), [('action', "The project's own plugin player supports only x64")])

    def test_what_makes_a_plugin_x64_only(self):
        for text, problem in (('target_link_libraries(p PRIVATE "${SDK}/libs/x64/sdk.lib")', 'such as sdk.lib'), ('set(LIBS "${ROOT}/x86_64")', 'x64 only'),
                              ('if(NOT x64)\nmessage(FATAL_ERROR "Only x64 is supported")\nendif()', 'stops on any other'),
                              ('file(DOWNLOAD https://a.b/mpv-dev-x86_64.7z x)', 'It downloads mpv-dev-x86_64.7z.'),
                              # A name that follows the processor, a build that knows Arm64, and a comment.
                              ('file(DOWNLOAD https://a.b/sdk-${ARCH}.zip x)', ''), ('set(LIBS "${ROOT}/x64")\nif(ARM64)\nset(LIBS "${ROOT}/arm64")\nendif()', ''), ('# libs/x64/sdk.lib', '')):
            with self.subTest(text=text):
                result = plugin_problem({'windows/CMakeLists.txt': text.encode()})
                self.assertTrue(problem in result if problem else not result, result)

    def test_flutter_plugin_project_is_not_an_app(self):
        self.write('pubspec.yaml', 'name: sample\n')
        self.write('windows/CMakeLists.txt', 'add_executable(sample_test test.cpp)\n')
        self.assertIsNone(self.public()['app'])

    # Python

    def test_python_app_that_runs_from_source(self):
        self.write('main.py', 'print(1)\n')
        self.write('requirements.txt', 'demo==1.0\n')
        ready = {'https://pypi.org/pypi/demo/json': wheels('1.0', 'win_amd64', 'win_arm64')}
        report = self.public(ready)
        self.assertEqual((report['route'], report['smallest_change'], report['app']['app']), ('setting', 'Run it with Arm64 Python', 'main.py'))
        report = self.public({'https://pypi.org/pypi/demo/json': wheels('2.0', 'win_amd64', 'win_arm64', older={'1.0': ['win_amd64']})})
        self.assertEqual(report['smallest_change'], 'Run it with Arm64 Python, and change 1 package')
        self.assertEqual(self.public({'https://pypi.org/pypi/demo/json': wheels('1.0', 'win_amd64')})['route'], 'dependency')
        self.assertEqual(self.public(ready, assets={'Sample-setup.exe': make_pe('x64')})['route'], 'add-target')
        # Helper scripts do not make a project written in another language a Python app.
        for number in range(3):
            self.write(f'src/{number}.kt', 'fun main() {}\n')
        self.assertEqual(self.public(ready)['route'], 'unknown')

    def test_packages_that_the_windows_app_does_not_need(self):
        self.write('build.py', 'import PyInstaller\n')
        for name, text in (('setup.py', 'DEVELOPMENT_REQUIREMENTS = [\n    "pytest",\n    "pyarrow>=14",\n]\nINSTALL = [\n    "{}",\n]\n'), ('Pipfile', '[dev-packages]\npyarrow = "*"\n\n[packages]\n{} = "*"\n')):
            self.write(name, text.format('requests'))
            self.assertEqual(self.public()['route'], 'add-target', name)
            self.write(name, text.format('PyQt5'))
            self.assertEqual(self.parts(self.public(), 'wheel-without-arm64'), [('blocker', 'PyQt5 has no Windows Arm64 wheel on PyPI')], name)
            (self.root / name).unlink()
        self.write('packaging/linux/requirements.txt', 'PyQt5==5.15.11\n')
        self.assertEqual(self.public()['route'], 'add-target')

    def test_requirement_for_an_older_python(self):
        # Those that lead to "setting" never apply on Windows Arm64, because python.org has had an Arm64 installer only since 3.11.
        self.write('main.py', 'print(1)\n')
        for marker, route in (('python_version <= "3.8"', 'setting'), ('python_version < "3.11"', 'setting'), ('python_version == "3.9"', 'setting'), ('python_full_version < "3.11.0"', 'setting'),
                              ('python_version ~= "3.8.0"', 'setting'), ('python_version == "2.*"', 'setting'), ('python_version >= "3.8" and python_version < "3.11"', 'setting'),
                              ('python_version ~= "3.8"', 'dependency'), ('python_version == "3.*"', 'dependency'), ('python_full_version < "3.11.3"', 'dependency'),
                              ('sys_platform == "win32" and (python_version < "3.9" or python_version >= "3.12")', 'dependency'),
                              ('python_version > "3.8"', 'dependency'), ('python_version < "3.13"', 'dependency'), ('python_version <= "3.11"', 'dependency'),
                              ('python_version < "3.9" or sys_platform == "win32"', 'dependency')):
            self.write('requirements.txt', f'PyQt5>=5.15 ; {marker}\nrequests\n')
            self.assertEqual(self.public()['route'], route, marker)

    def test_source_package_that_does_not_compile(self):
        self.write('main.py', 'print(1)\n')
        self.write('requirements.txt', 'webrtcvad-wheels\n')
        address = 'https://pypi.org/pypi/webrtcvad-wheels/json'
        report = self.public({address: wheels('2.0', 'win_amd64', sdist=True)})
        self.assertEqual(report['route'], 'dependency')
        self.assertIn('does not compile for Windows Arm64 yet', render_check(report))
        self.assertEqual(self.public({address: wheels('2.1', 'win_amd64', 'win_arm64', sdist=True)})['route'], 'setting')
        # Nothing is looked up for a local folder.
        self.assertRegex(render_check(check(str(self.root))), r'Checked \d+ \w+ \d+\. Its source does not compile')
        (self.root / 'requirements.txt').unlink()
        self.write('build.py', 'import PyInstaller\n')
        self.write('setup.py', 'setup(\n    install_requires=[\n        "webrtcvad",\n    ],\n)\n')
        self.assertEqual(self.public()['route'], 'dependency')

    def test_package_name_with_an_escape(self):
        self.write('main.py', 'print(1)\n')
        self.write('pyproject.toml', '[project]\nname = "sample"\ndependencies = ["py\\u0051t5"]\n')
        self.assertEqual(self.public()['route'], 'dependency')

    def test_exact_version_in_another_file(self):
        self.write('main.py', 'print(1)\n')
        self.write('pyproject.toml', '[project]\nname = "sample"\ndependencies = ["demo"]\n')
        self.write('app/requirements.txt', 'demo==1.0\n')
        report = self.public({'https://pypi.org/pypi/demo/json': wheels('2.0', 'win_amd64', 'win_arm64', older={'1.0': ['win_amd64']})})
        self.assertEqual(self.levels(report)['wheel-too-old'], 'action')

    def test_packages_that_the_project_leaves_out_on_arm64(self):
        self.write('main.py', 'print(1)\n')
        self.write('requirements.txt', 'demo; platform_machine != "ARM64"\nlinux_only; sys_platform == "linux"\n')
        address = 'https://pypi.org/pypi/demo/json'
        self.assertIn('wheel-now-available', self.levels(self.public({address: wheels('2.0', 'win_amd64', 'win_arm64')})))
        # A package that has no Windows files at all is not ready either.
        for platforms in (['win_amd64'], ['manylinux_2_28_x86_64']):
            report = self.public({address: wheels('2.0', *platforms)})
            self.assertEqual(self.parts(report, 'left-out-on-arm'), [('review', 'The project leaves out 1 package on Arm64: demo')])

    def test_library_that_a_python_app_downloads(self):
        self.write('main.py', 'print(1)\n')
        self.write('setup_files.py', 'url = (\n    f"https://github.com/maker/libdemo-py/releases/download/{tag}/"\n    f"libdemo-py_{version}_win64.zip"\n)\n')
        releases = 'https://api.github.com/repos/maker/libdemo-py/releases?per_page=6'
        self.assertEqual(self.public({releases: [{'assets': [{'name': 'libdemo-py_1_win64.zip'}, {'name': 'libdemo-py_1_macos-arm64.zip'}]}]})['route'], 'dependency')
        self.assertIn('arm64-download', self.levels(self.public({releases: [{'assets': [{'name': 'libdemo-py_1_win64.zip'}, {'name': 'libdemo-py_1_win-arm64.zip'}]}]})))

    # Rust and Go

    def test_checking_the_code_is_not_building_it(self):
        self.write('Cargo.toml', '[package]\nname = "sample"\nversion = "1.0.0"\n')
        self.write('src/main.rs', 'fn main() {}\n')
        job = 'jobs:\n  arm:\n    runs-on: windows-latest\n    steps:\n      - uses: dtolnay/rust-toolchain@stable\n        with:\n          targets: aarch64-pc-windows-msvc\n      - run: cargo {} --target aarch64-pc-windows-msvc\n'
        for command, route in (('check', 'add-target'), ('clippy', 'add-target'), ('build --release', 'publish')):
            self.write('.github/workflows/ci.yml', job.format(command))
            self.assertEqual(self.public()['route'], route, command)

    def test_crates_that_decide_the_matter(self):
        self.write('Cargo.toml', '[package]\nname = "sample"\nversion = "1.0.0"\n')
        self.write('src/main.rs', 'fn main() {}\n')
        for name, version, code, route in (('v8', '130.0.7', 'package-too-old', 'add-target'), ('v8', '145.0.0', None, 'add-target'), ('ring', '0.17.8', None, 'add-target'),
                                           ('ring', '0.16.20', 'package-too-old', 'add-target'), ('glslopt', '0.1.14', None, 'add-target')):
            self.write('Cargo.lock', f'[[package]]\nname = "{name}"\nversion = "{version}"\n')
            report = self.public()
            self.assertEqual((report['route'], {'package-too-old', 'package-without-arm64'} & set(self.levels(report))), (route, {code} - {None}), (name, version))

        lock = '[[package]]\nname = "{}"\nversion = "1.0.0"\ndependencies = [\n "{}",\n]\n\n[[package]]\nname = "{}"\nversion = "{}"\n'
        for user, needs, name, version, found in (('term', 'winapi 0.2.8', 'winapi', '0.2.8', True), ('winreg', 'winapi', 'winapi', '0.3.6', True), ('winreg', 'winapi', 'winapi', '0.3.7', False),
                                                  ('winreg', 'winapi', 'winapi', '0.3.9', False), ('kiddo', 'generator', 'generator', '0.8.8', True),
                                                  ('kiddo', 'generator', 'generator', '0.8.10', False), ('loom', 'generator', 'generator', '0.8.5', False),
                                                  ('sherpa-onnx', 'sherpa-onnx-sys', 'sherpa-onnx-sys', '1.13.4', True), ('sherpa-onnx', 'sherpa-onnx-sys', 'sherpa-onnx-sys', '2.0.0', False)):
            self.write('Cargo.lock', lock.format(user, needs, name, version))
            findings = [item for item in self.public()['findings'] if item['code'] == 'package-too-old']
            fix = f'Update {user} so that' if version == '0.2.8' else f'`cargo update -p {name}@{version}`'
            self.assertEqual([fix in item['fix'] for item in findings], [True] * found, (name, version))
        self.write('Cargo.lock', lock.format('sherpa-onnx', 'sherpa-onnx-sys', 'sherpa-onnx-sys', '1.13.4'))
        self.assertIn("sherpa-onnx-sys 1.13.4 can't download its library for Windows Arm64", str(self.public()['findings']))
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    runs-on: windows-latest\n    env:\n      SHERPA_ONNX_LIB_DIR: lib\n    steps:\n      - run: cargo build --release\n')
        self.assertNotIn('sherpa-onnx-sys', str(self.public()['findings']))

        self.write('Cargo.lock', '[[package]]\nname = "glslopt"\nversion = "0.1.14"\n')
        # Only build scripts use this one, so an x64 PC can still build the Arm64 app.
        self.assertEqual(self.parts(self.public(), 'build-on-x64'), [('review', 'glslopt 0.1.14 does not compile on Windows Arm64')])

    def test_manifests_with_unexpected_values(self):
        self.write('src/main.rs', 'fn main() {}\n')
        for text in ('bin = 5\n[package]\nname = "a"\n', '[package]\nname = "a"\n[workspace]\ndefault-members = 5\n[workspace.metadata.dist]\ntargets = 5\n', 'a = ' + '[' * 5000):
            self.write('Cargo.toml', text)
            self.assertIn(self.public()['route'], ('add-target', 'unknown'), text[:40])

    def test_builds_in_an_included_file(self):
        self.write('go.mod', 'module sample\n')
        self.write('main.go', 'package main\n\nfunc main() {}\n')
        self.write('.goreleaser.yaml', 'includes:\n  - from_file:\n      path: ./.goreleaser/common.yaml\ndockers:\n  - goos: linux\n')
        self.assertEqual(self.public()['route'], 'add-target')
        for system, route in (('darwin', 'add-target'), ('windows', 'publish')):
            self.write('.goreleaser/common.yaml', f'builds:\n  - goos: [{system}]\n    goarch: [arm64]\n')
            self.assertEqual(self.public()['route'], route)

    def test_go_module_with_an_x64_library(self):
        self.write('go.mod', 'module sample\n\nrequire (\n\tgithub.com/confluentinc/confluent-kafka-go/v2 v2.16.1\n)\n')
        self.write('main.go', 'package main\n\nfunc main() {}\n')
        self.write('.goreleaser.yml', 'builds:\n  - goos: [windows]\n    goarch: [arm64]\n')
        address = 'https://api.github.com/repos/confluentinc/confluent-kafka-go/contents/kafka/librdkafka_vendor'
        # "darwin_arm64" also ends in "win_arm64".
        self.assertEqual(self.public({address: [{'name': 'librdkafka_darwin_arm64.a'}, {'name': 'librdkafka_windows.a'}]})['route'], 'dependency')
        self.assertEqual(self.public({address: [{'name': 'librdkafka_windows_arm64.a'}]})['route'], 'publish')
        self.write('go.mod', 'module sample\n\nrequire github.com/confluentinc/confluent-kafka-go/v2 v2.16.1 // indirect\n')
        self.assertEqual(self.public()['route'], 'publish')

    # Drivers, lists of downloads and names

    def test_library_that_needs_its_own_driver(self):
        self.write('Makefile', 'sample.exe: main.c\n\tgcc main.c -lWinDivert\n')
        self.write('main.c', '#include "windivert.h"\nint main(void) { return 0; }\n')
        for name in ('one.c', 'two.c'):
            self.write(name, 'int value;\n')
        self.assertEqual((self.public()['route'], self.levels(self.public())['driver-without-arm64']), ('dependency', 'blocker'))
        releases = 'https://api.github.com/repos/basil00/windivert/releases?per_page=6'
        self.assertNotIn('driver-without-arm64', self.levels(self.public({releases: [{'assets': [{'name': 'WinDivert-3.0-arm64.zip'}]}]})))

    def test_uses_of_a_driver_library(self):
        self.write('go.mod', 'module sample\n')
        self.write('main.go', 'package main\n\nfunc main() {}\n')
        for name, text, found in (('requirements.txt', 'psutil\npydivert>=3.1\n', True), ('go.mod', 'module sample\n\nrequire github.com/imgk/divert-go v0.1.0\n', True),
                                  ('go.mod', 'module sample\n\nrequire github.com/imgk/divert-go v0.1.0 // indirect\n', False), ('net.cpp', '// #include <windivert.h>\n', False),
                                  ('net.cpp', '// Needs a driver.\n#include <windivert.h>\n', True), ('Makefile', '#LIBS = -lWinDivert\n', False)):
            before = (self.root / name).read_text() if (self.root / name).exists() else None
            self.write(name, text)
            # C++ files are only searched in a local folder.
            report = check(str(self.root)) if name == 'net.cpp' else self.public()
            self.assertEqual('driver-without-arm64' in self.levels(report), found, (name, text))
            self.write(name, before or '')

    def test_driver_library_of_another_python_package(self):
        self.write('main.py', 'print(1)\n')
        for said, level in (('', 'blocker'), ('    # via -r requirements.in\n', 'blocker'), ('    # via\n    #   sample (pyproject.toml)\n    #   mitmproxy\n', 'blocker'), ('    # via mitmproxy\n', 'review')):
            self.write('requirements.txt', 'pydivert==2.1.0\n' + said + 'pygments==2.19.1\n    # via rich\n')
            self.assertEqual(self.levels(self.public())['driver-without-arm64'], level, said)

    def test_server_that_sends_a_little_at_a_time(self):
        class Slow(io.BytesIO):
            def read1(self, size=-1):
                return b'a'

        source = GitHubSource.__new__(GitHubSource)
        for answer, seconds, limit in ((Slow(), -1, 5), (Slow(), 60, 3)):
            with patch.object(sources.OPENER, 'open', return_value=answer), patch.object(sources, 'MAX_SECONDS', seconds), self.assertRaisesRegex(ValueError, 'too l'):
                source._open('https://codeload.github.com/a', {}, limit)
        with patch.object(sources.OPENER, 'open', return_value=io.BytesIO(b'abc')):
            self.assertEqual(source._open('https://codeload.github.com/a', {}, 3), b'abc')
        for error in (TimeoutError('timed out'), ConnectionResetError('reset')):
            with patch.object(sources.OPENER, 'open', side_effect=error), self.assertRaisesRegex(ValueError, 'could not be reached'):
                source._open('https://codeload.github.com/a', {})

    def test_comment_in_a_makefile_is_not_a_target(self):
        self.write('go.mod', 'module sample\n')
        self.write('main.go', 'package main\n\nfunc main() {}\n')
        for text, route in (('# make ARCH=arm64 builds windows/arm64\nall:\n\tgo build\n', 'add-target'), ('all:\n\tGOOS=windows GOARCH=arm64 go build\n', 'publish')):
            self.write('Makefile', text)
            self.assertEqual(self.public()['route'], route)

    def test_driver_library_of_another_crate(self):
        self.write('Cargo.toml', '[package]\nname = "sample"\n[dependencies]\nnetwork = "1"\n')
        self.write('src/main.rs', 'fn main() {}\n')
        self.write('Cargo.lock', '[[package]]\nname = "windivert"\nversion = "0.6.0"\n')
        # The crate that brings it may leave it out on Arm64. A lock file does not say.
        self.assertEqual((self.public()['route'], self.levels(self.public())['driver-without-arm64']), ('add-target', 'review'))
        for section, level in (('[dependencies]', 'blocker'), ("[target.'cfg(windows)'.dependencies]", 'blocker'), ("[target.'cfg(all(windows, target_arch = \"x86_64\"))'.dependencies]", 'review')):
            for line in ('windivert = "0.6"', 'windivert-sys.workspace = true'):
                self.write('Cargo.toml', f'[package]\nname = "sample"\n{section}\n{line}\n')
                self.assertEqual(self.levels(self.public())['driver-without-arm64'], level, (section, line))

    def test_hostile_files_do_not_take_long(self):
        self.write('package.json', json.dumps({'devDependencies': {'electron': '1', 'electron-builder': '1'}, 'build': {'win': {'target': 'nsis'}}}))
        deep = {'win32-x64': 'https://a.b/c.zip', 'darwin-arm64': 'https://a.b/d.zip'}
        for _ in range(60):
            deep = {'name': 'a part', 'next': deep}
        self.write('deps.json', json.dumps(deep))
        self.write('pnpm-lock.yaml', '\n' * 100_000)
        self.write('requirements.txt', 'windivert\n' + '\n' * 100_000)
        self.write('scripts/get.js', 'fetch\n' + '://' * 30_000 + '\n"a-win64.zip"\n')
        self.write('.github/workflows/start.yml', 'jobs:\n  a:\n    runs-on: windows-11-arm\n    uses: ./.github/workflows/w0.yml\n')
        for number in range(40):
            self.write(f'.github/workflows/w{number}.yml', 'jobs:\n' + ''.join(f'  j{other}:\n    uses: ./.github/workflows/w{other}.yml\n' for other in range(40)))
        start = time.monotonic()
        self.public()
        plugin_problem({'windows/CMakeLists.txt': b'message(FATAL_ERROR ' * 30_000})
        self.assertLess(time.monotonic() - start, 10)

    def test_list_of_downloads(self):
        self.write('package.json', json.dumps({'name': 'sample', 'devDependencies': {'electron': '40.0.0', 'electron-builder': '26.0.0'}, 'build': {'win': {'target': 'nsis'}}}))
        def listed(address, **systems):
            return json.dumps({'native': {name.replace('_', '-'): {'url': f'{address}/{file}'} for name, file in systems.items()}})
        own, github = 'https://example.com', 'https://github.com/maker/part/releases/download/v1'
        releases = 'https://api.github.com/repos/maker/part/releases?per_page=6'
        for text, answers, code in (
            (listed(own, win32_x64='a.zip', darwin_arm64='b.zip'), {}, 'download-without-arm64'),
            (listed(own, win32_x64='a.zip', win32_arm64='c.zip', darwin_arm64='b.zip'), {}, None),
            (listed(own, win32_x64='a.zip', darwin_x64='b.zip'), {}, None),
            # Its releases show whether another project has one.
            (listed(github, win32_x64='a-win-x64.zip', darwin_arm64='b.zip'), {releases: [{'assets': [{'name': 'a-win-arm64.zip'}]}]}, 'listed-downloads'),
            (listed(github, win32_x64='a-win-x64.zip', darwin_arm64='b.zip'), {releases: [{'assets': [{'name': 'a-win-x64.zip'}]}]}, 'download-without-arm64'),
            # A separate program can run emulated.
            (listed(own, win32_x64='tool.exe', darwin_arm64='tool'), {}, 'listed-downloads'),
            (listed(own, win32_x64='node-v24.1.0-win-x64.zip', darwin_arm64='node-v24.1.0-darwin-arm64.tar.gz'), {}, 'listed-downloads'),
            ('{"win32-x64": "https://a.b", ', {}, None),
        ):
            with self.subTest(text=text):
                self.write('native.lock.json', text)
                self.assertEqual({'download-without-arm64', 'listed-downloads'} & set(self.levels(self.public(answers))), {code} - {None})

        (self.root / 'native.lock.json').unlink()
        for ending, code in (('', 'download-without-arm64'), ("const name = windows ? 'ffmpeg.exe' : 'ffmpeg';\n", 'listed-downloads')):
            self.write('scripts/fetch.js', "const hashes = {\n  'win32-x64': '04e1',\n  'darwin-arm64': 'a90e',\n};\nhttps.get(address);\n" + ending)
            self.assertEqual({'download-without-arm64', 'listed-downloads'} & set(self.levels(self.public())), {code})

    def test_installer_that_loses_its_programs(self):
        self.write('package.json', json.dumps({'name': 'sample', 'devDependencies': {'electron': '40.0.0', 'electron-builder': '^26.0.0'}, 'build': {'win': {'target': [{'target': 'nsis', 'arch': ['x64', 'arm64']}]}}}))
        locks = {'package-lock.json': '{{"lockfileVersion": 3, "packages": {{"node_modules/electron-builder": {{"version": "{}"}}}}}}',
                 'pnpm-lock.yaml': "packages:\n  electron-builder@{}:\n    resolution: {{}}\n", 'yarn.lock': 'electron-builder@^26.0.0:\n  version "{}"\n',
                 'bun.lock': '{{\n  "packages": {{\n    "electron-builder": ["electron-builder@{}", "", {{}}, ""],\n  }}\n}}\n'}
        for name, text in locks.items():
            for version, expected in (('26.15.3', True), ('26.15.6', False), ('26.14.0', False)):
                self.write(name, text.format(version))
                self.assertEqual('installer-loses-files' in self.levels(self.public()), expected, (name, version))
            self.write(name, text.format('26.15.3'))
            self.assertEqual(self.public(assets={'Sample-Setup-arm64.exe': make_pe('x86')})['route'], 'setting')
            self.assertEqual(self.public(assets={'Sample-arm64.zip': package(Sample=make_pe('arm64'))})['route'], 'already-shipping')
            (self.root / name).unlink()
        self.write('package.json', json.dumps(json.loads((self.root / 'package.json').read_text().replace(', "arm64"', '')), indent=2) + '\n')
        for version, expected in (('26.15.3', True), ('26.15.6', False)):
            self.write('package-lock.json', locks['package-lock.json'].format(version))
            self.assertEqual('ELECTRON_BUILDER_7Z_FILTER' in suggest(str(self.root))['steps'][0], expected, version)
        self.write('package-lock.json', locks['package-lock.json'].format('26.15.3'))
        self.write('.github/workflows/build.yml', 'env:\n  ELECTRON_BUILDER_7Z_FILTER: BCJ\n')
        self.assertNotIn('installer-loses-files', self.levels(self.public()))

    def test_installer_that_loses_its_programs_without_a_lock_file(self):
        for version, expected in (('26.15.3', True), ('26.15.6', False), ('^26.15.3', False)):
            self.write('package.json', json.dumps({'name': 'sample', 'devDependencies': {'electron': '40.0.0', 'electron-builder': version}, 'build': {'win': {'target': 'nsis'}}}))
            self.assertEqual('installer-loses-files' in self.levels(self.public()), expected, version)

    def test_names_of_arm64_downloads(self):
        for name, expected in (('app-win64-arm-1.0.exe', 'labelled'), ('App-1.0-windows-arm-64.zip', 'labelled'), ('app-windows-arm.exe', 'labelled'), ('app-win-arm64.exe', 'labelled'),
                               ('app-win64-army.exe', 'not-labelled'), ('app-win64.exe', 'not-labelled'), ('app-windows-armv7.exe', 'not-labelled'),
                               ('app-windows-arm-7.zip', 'not-labelled'), ('app-windows-arm32.zip', 'not-labelled'), ('app-win64-arm-7.2.exe', 'labelled')):
            self.assertEqual(release_state({'assets': [{'name': name}]})['state'], expected, name)

    def test_workflow_that_calls_another_one(self):
        self.write('CMakeLists.txt', 'project(sample)\nadd_executable(editor main.cpp)\n')
        self.write('main.cpp', 'int main() {}\n')
        self.write('.github/workflows/all.yml', 'jobs:\n  build:\n    strategy:\n      matrix:\n        os: [windows-latest, windows-11-arm]\n    uses: ./.github/workflows/one.yml\n    with:\n      os: ${{ matrix.os }}\n')
        self.assertEqual(self.public()['route'], 'add-target')
        self.write('.github/workflows/one.yml', "jobs:\n  build:\n    runs-on: ${{ inputs.os }}\n    steps:\n      - run: cmake -A x64 .\n        if: inputs.os == 'windows-latest'\n      - run: cmake -A $platform .\n        if: inputs.os == 'windows-11-arm'\n")
        self.assertEqual(self.public()['route'], 'publish')

    def test_graphics_card_switch_is_not_a_processor_test(self):
        self.write('CMakeLists.txt', 'project(sample)\nadd_executable(editor main.cpp)\n')
        self.write('main.cpp', '#ifdef INTEL_GPU\n#include "level_zero.h"\n#endif\n#include <immintrin.h>\nint main() { return _mm_cvtsi128_si32(_mm_setzero_si128()); }\n')
        self.assertEqual(self.public()['route'], 'code')
        self.write('main.cpp', '#ifdef __INTEL_COMPILER\n#include <immintrin.h>\n#endif\nint main() { return 0; }\n')
        self.assertEqual(self.public()['route'], 'add-target')

    def test_library_with_a_folder_for_each_processor(self):
        self.write('CMakeLists.txt', 'project(sample)\nadd_executable(editor main.cpp)\n')
        self.write('src/math/arch/AVX/Complex.h', '#include <immintrin.h>\n')
        self.assertEqual(self.public()['route'], 'code')
        self.write('src/math/arch/NEON/Complex.h', '#include <arm_neon.h>\n')
        self.assertEqual(self.public()['route'], 'add-target')

    def test_newer_preview_with_an_arm64_download(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>'], '  <ItemGroup><PackageReference Include="Grpc.Core" Version="2.46.6" /></ItemGroup>\n'))
        def releases(name, date, preview=True):
            source = GitHubSource.__new__(GitHubSource)
            source.repository = 'owner/sample'
            latest = {'tag_name': 'v1', 'published_at': '2026-05-01T00:00:00Z', 'assets': [{'name': 'Sample-win-x64.zip'}]}
            other = {'tag_name': 'v2-beta', 'published_at': date, 'prerelease': preview, 'assets': [{'name': name}]}
            source._api = lambda path: latest if path.endswith('/latest') else [other, latest]
            source._find_release()
            return source.release['tag_name'], source.preview
        for name, date, preview, found in (('Sample-win-arm64.exe', '2026-06-01T00:00:00Z', True, True), ('Sample-win-arm64ec.exe', '2026-06-01T00:00:00Z', True, True),
                                           ('Sample-win-x64.exe', '2026-06-01T00:00:00Z', True, False), ('Sample-win-arm64.exe', '2026-04-01T00:00:00Z', True, False),
                                           ('Sample-win-arm64.exe', '2026-06-01T00:00:00Z', False, False), ('Sample-linux-arm64.zip', '2026-06-01T00:00:00Z', True, False)):
            self.assertEqual((releases(name, date, preview)[0], bool(releases(name, date, preview)[1])), ('v1', found), (name, date, preview))
        shown = releases('Sample-win-arm64.exe', '2026-06-01T00:00:00Z')[1]
        with patch.object(PublicSource, 'preview', shown, create=True):
            report = self.public(assets={'Sample-win-x64.zip': package(Sample=make_pe('x64'))})
        self.assertEqual((report['route'], self.levels(report)['package-without-arm64']), ('publish', 'review'))
        self.assertIn('Pre-release v2-beta already has one', report['smallest_change'])
        self.assertIn('Preview   v2-beta: Sample-win-arm64.exe', render_check(report))

    def test_blockers_of_an_app_that_ships(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>'], '  <ItemGroup><PackageReference Include="Grpc.Core" Version="2.46.6" /></ItemGroup>\n'))
        self.assertEqual(self.public()['route'], 'dependency')
        report = self.public(assets={'Sample-arm64.zip': package(Sample=make_pe('arm64'))})
        self.assertEqual((report['route'], self.levels(report)['package-without-arm64']), ('already-shipping', 'review'))


for name in [name for name in dir(Base) if name.startswith('test_')]:
    setattr(PartTests, name, None)
del Base
