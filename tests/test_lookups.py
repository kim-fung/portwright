"""Facts that `check` looks up for a public repository: release files, the Microsoft Store and package indexes. No test uses the network."""

import io
import json
import lzma
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from portwright import check as check_module
from portwright import downloads, sources
from portwright.check import check, render_check
from portwright.frameworks.python import _outside
from portwright.frameworks.vcpkg import applies
from portwright.sources import LocalSource
from tests.installer_files import ARM64, BCJ, make_installer
from tests.pe_files import make_pe
from tests.test_frameworks import csproj
from tests.test_installers import STUB, app


class PublicSource(LocalSource):
    """A folder that behaves like a public GitHub repository."""

    remote, repository = True, 'owner/sample'

    def __init__(self, root, answers=None, assets=None):
        super().__init__(root)
        self.answers, self.asked, self.cache = answers or {}, [], {}
        self.release = {'tag_name': 'v1', 'assets': [{'name': name, 'size': len(data), 'browser_download_url': f'https://github.com/owner/sample/releases/download/v1/{name}'}
                                                     for name, data in (assets or {}).items()]} if assets is not None else None
        self.files_by_name = assets or {}

    def look_up(self, urls, raw=False):
        self.asked += urls
        return {url: self.answers[url] for url in urls if url in self.answers}

    def open(self, request, timeout=None):
        """What GitHub's file server answers to a request for a part of a file."""
        data = self.files_by_name[request.full_url.rsplit('/', 1)[1]]
        first, last = map(int, request.headers['Range'].removeprefix('bytes=').split('-'))
        response = io.BytesIO(data[first:last + 1])
        response.status = 206
        return response


def package(**programs):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in programs.items():
            archive.writestr(name.replace('__', '/') + '.exe', content)
    return data.getvalue()


def inno_setup(*files):
    """An x86 loader followed by Inno Setup's data: a marker, one byte for the dictionary size and an LZMA2 stream."""
    packed = lzma.compress(b''.join(files), lzma.FORMAT_RAW, filters=[{'id': lzma.FILTER_LZMA2, 'dict_size': 1 << 20}])
    return make_pe('x86') + b'Inno Setup Setup Data (6.4.0)' + b'\0' * 100 + b'zlb\x1a' + bytes([16]) + packed


def wheels(version, *platforms, sdist=False, older=None):
    def listed(names):
        return [{'filename': f'sample-{version}-cp313-cp313-{name}.whl'} for name in names]
    files = listed(platforms) + ([{'filename': f'sample-{version}.tar.gz'}] if sdist else [])
    return {'info': {'version': version}, 'urls': files, 'releases': {version: files, **{name: listed(items) for name, items in (older or {}).items()}}}


class LookupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else value.encode())

    def public(self, answers=None, assets=None):
        self.source = PublicSource(self.root, answers, assets)
        with patch.object(check_module, 'open_source', return_value=self.source), patch.object(downloads.OPENER, 'open', self.source.open):
            return check('owner/sample')

    def levels(self, report):
        return {item['code']: item['level'] for item in report['findings']}

    # What the latest release contains

    def test_main_program_inside_a_release(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>']))
        arm, x64, x86 = make_pe('arm64'), make_pe('x64'), make_pe('x86')
        for name, files, arch, route in (
            ('Sample-arm64.zip', {'Sample': arm, 'crash_helper': x64 + b'\0' * 9000}, 'arm64', 'already-shipping'),
            ('Sample-arm64.zip', {'Sample': x64, 'tool_arm64': arm}, 'x64', 'add-target'),
            # No name says so, but the app is there.
            ('Sample-portable.zip', {'ARM64__Sample': arm, 'x64__Sample': x64}, 'arm64', 'already-shipping'),
            ('Sample-portable.zip', {'Sample': x64}, 'x64', 'add-target'),
            # An updater puts a small x86 program with the same name beside the real one.
            ('Sample-arm64.zip', {'Sample': x86, 'Update': x86, 'current__Sample': arm}, 'arm64', 'already-shipping'),
            # Two programs, and neither is named after the project: too uncertain to contradict the label.
            ('Sample-arm64.zip', {'first': x64, 'second': x64}, 'x64', 'already-shipping'),
        ):
            with self.subTest(name=name, files=list(files), arch=arch):
                report = self.public(assets={name: package(**files)})
                self.assertEqual((report['release']['inside']['arch'], report['route']), (arch, route))
        self.assertIn('Contains  x64 app first.exe in Sample-arm64.zip', render_check(report))

    def electron(self, version='26.15.6'):
        self.write('package.json', json.dumps({'name': 'sample', 'devDependencies': {'electron': '40.0.0', 'electron-builder': version}, 'build': {'win': {'target': 'nsis'}}}))
        self.write('package-lock.json', json.dumps({'lockfileVersion': 3, 'packages': {'node_modules/electron-builder': {'version': version}}}))

    def test_released_installer_that_leaves_out_the_app(self):
        broken, works, intel = (make_installer(STUB, app(*kind)) for kind in (('arm64', ARM64), ('arm64', BCJ), ('x64', BCJ)))
        both = make_installer(STUB, app('x64', BCJ), app('arm64', ARM64))
        for version in ('26.15.3', '26.15.6'):
            self.electron(version)
            for name, data, state, route in (
                ('Sample-Setup-arm64.exe', broken, 'leaves-out-app', 'setting'),
                ('Sample-Setup-arm64.exe', works, 'arm64', 'already-shipping'),
                ('Sample-Setup-arm64.exe', STUB, 'unknown', 'setting' if version == '26.15.3' else 'already-shipping'),
                ('Sample-Setup-arm64.exe', broken[:-40], 'unknown', 'setting' if version == '26.15.3' else 'already-shipping'),
                ('Sample-Setup-arm64.exe', make_installer(STUB, app(None, BCJ)), 'app', 'already-shipping'),
                ('Sample Setup.exe', both, 'leaves-out-app', 'setting'),
                ('Sample Setup.exe', intel, 'other', 'add-target' if version == '26.15.6' else None)):
                with self.subTest(version=version, name=name, state=state):
                    report = self.public(assets={name: data})
                    self.assertEqual([item['state'] for item in report['release']['installers']], [state])
                    if route:
                        self.assertEqual(report['route'], route)
                    levels = self.levels(report)
                    self.assertEqual('installer-leaves-out-app' in levels, state == 'leaves-out-app')
                    if state == 'leaves-out-app':
                        # One finding for one problem, with the line that names the version.
                        self.assertNotIn('installer-loses-files', levels)
                        self.assertIn('It leaves out the app itself', render_check(report))
                    if state == 'arm64':
                        self.assertNotEqual(levels.get('installer-loses-files'), 'action')

    def test_released_installer_beside_other_downloads(self):
        broken, works = (make_installer(STUB, app('x64', BCJ), app('arm64', kind)) for kind in (ARM64, BCJ))
        arm, x64 = package(Sample=make_pe('arm64')), package(Sample=make_pe('x64'))
        self.electron('26.15.3')
        for assets, route in (
            ({'Sample-arm64-win.zip': arm, 'Sample-win.zip': x64, 'Sample Setup.exe': broken}, 'setting'),
            ({'Sample-win.zip': x64, 'Sample Setup.exe': broken}, 'setting'),
            ({'Sample-win.zip': x64, 'Sample Setup.exe': works}, 'already-shipping')):
            with self.subTest(assets=list(assets), route=route):
                report = self.public(assets=assets)
                self.assertEqual((report['route'], report['release']['inside']['arch']), (route, 'arm64'))
                # A working installer shows that the version of electron-builder is no problem here.
                self.assertEqual(self.levels(report).get('installer-loses-files'), 'review' if route == 'already-shipping' else None)
        # The x64 installer is no reason to doubt a file labelled Arm64 that nobody could read.
        intel = make_installer(STUB, app('x64', BCJ))
        self.electron()
        for name, data in (('Sample-arm64.msi', b'no'), ('Sample-win-arm64.7z', b'no'), ('Sample-Setup-arm64.exe', STUB), ('Sample-Setup-arm64.exe', make_installer(STUB, app(None, BCJ)))):
            with self.subTest(name=name, size=len(data)):
                report = self.public(assets={name: data, 'Sample Setup.exe': intel})
                self.assertEqual((report['route'], 'wrong-label' in self.levels(report)), ('already-shipping', False))
        # Only the first three are read, and the others are not forgotten.
        report = self.public(assets={**{f'Sample-{number}-arm64.exe': works for number in range(3)}, 'Sample-3-arm64.exe': broken})
        self.assertEqual([item['state'] for item in report['release']['installers']], ['arm64'] * 3 + ['unknown'])
        self.assertIn('Sample-3-arm64.exe: contents unknown', render_check(report))

    def test_released_installer_that_says_only_what_it_knows(self):
        self.electron()
        broken = make_installer(STUB, app('arm64', ARM64))
        # A portable EXE is not an installer, and another framework's installer is not opened.
        self.assertEqual(self.public(assets={'Sample-portable-arm64.exe': broken})['release']['installers'], [])
        report = self.public(assets={'Sample-Setup-arm64.exe': inno_setup(make_pe('arm64'))})
        self.assertEqual((report['release']['installers'][0]['state'], report['route']), ('unknown', 'already-shipping'))
        self.assertIn('Installer Sample-Setup-arm64.exe: contents unknown', render_check(report))
        # Too large to read in full, and a server that stops answering.
        with patch.object(downloads, 'MAX_DOWNLOAD', 100):
            self.assertEqual(self.public(assets={'Sample-Setup-arm64.exe': broken})['release']['installers'][0]['state'], 'unknown')
        (self.root / 'package.json').unlink()
        (self.root / 'package-lock.json').unlink()
        self.assertEqual(self.public(assets={'Sample Setup.exe': broken})['release']['installers'], [])

    def test_wrong_label_is_reported(self):
        report = self.public(assets={'Sample-arm64.zip': package(Sample=make_pe('x64'))})
        self.assertEqual((report['route'], self.levels(report)), ('add-target', {'wrong-label': 'action'}))
        self.assertIn('contains an x64 app', report['smallest_change'])
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>']))
        self.assertEqual(self.levels(self.public(assets={'Sample-arm64.zip': package(Sample=make_pe('x64'))}))['wrong-label'], 'action')

    def test_inno_setup_installer(self):
        for files, arch in (([make_pe('x64')], 'x64'), ([make_pe('x64'), b'text' * 5000, make_pe('arm64')], 'arm64'), ([b'no program'], None)):
            report = self.public(assets={'Sample-setup-arm64.exe': inno_setup(*files)})
            self.assertEqual((report['release']['inside'] or {}).get('arch'), arch)
        # Unpacking takes time, so it is only done to check a label.
        self.assertIsNone(self.public(assets={'Sample-setup.exe': inno_setup(make_pe('x64'))})['release']['inside'])

    def test_unreadable_release_files_are_skipped(self):
        for data in (b'', b'PK\x03\x04 not a package', b'MZ' + b'\0' * 100, package(Sample=b'MZ')):
            for name in ('Sample-arm64.zip', 'Sample-arm64.exe', 'Sample-arm64-setup.exe'):
                self.assertIsNone(self.public(assets={name: data})['release']['inside'])
        # A dictionary size that would use gigabytes of memory.
        self.assertIsNone(self.public(assets={'Sample-arm64-setup.exe': inno_setup(make_pe('x64')).replace(b'zlb\x1a\x10', b'zlb\x1a\x28')})['release']['inside'])
        with patch.object(downloads, 'MAX_DOWNLOAD', 10):
            self.assertIsNone(self.public(assets={'Sample-arm64.zip': package(Sample=make_pe('x64'))})['release']['inside'])

    def test_x64_helper_does_not_contradict_the_label(self):
        # Only a helper was recognized in the package.
        self.assertEqual(self.public(assets={'Sample-arm64.zip': package(helper=make_pe('x64'))})['route'], 'already-shipping')
        self.assertIsNone(self.public(assets={'Sample-setup-1.0-arm64.exe': make_pe('x64')})['release']['inside'])
        # An installer stores a helper first, and the rest of it is too long to read.
        noise = lzma.compress(b'', lzma.FORMAT_RAW, filters=[{'id': lzma.FILTER_LZMA2, 'dict_size': 1 << 20}])
        endless = inno_setup(make_pe('x64')).removesuffix(noise)
        self.assertIsNone(self.public(assets={'Sample-setup-arm64.exe': endless[:-1]})['release']['inside'])

    def test_compression_that_can_reserve_gigabytes_is_not_opened(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w', zipfile.ZIP_LZMA) as archive:
            archive.writestr('Sample.exe', make_pe('x64'))
        self.assertIsNone(self.public(assets={'Sample-arm64.zip': data.getvalue()})['release']['inside'])

    def test_microsoft_store_package(self):
        url = 'https://displaycatalog.mp.microsoft.com/v7.0/products/9ABCDEFGH123?market=US&languages=en-us'
        self.write('README.md', '[Store](https://apps.microsoft.com/detail/9abcdefgh123?hl=en)')

        def listing(title, *architectures):
            return {url: {'Product': {'LocalizedProperties': [{'ProductTitle': title}], 'DisplaySkuAvailabilities': [
                {'Sku': {'Properties': {'Packages': [{'Architectures': [name], 'PackageFullName': 'x'} for name in architectures]}}}]}}}

        self.assertEqual(self.public(listing('Sample: a tool', 'x64', 'arm64'))['route'], 'already-shipping')
        self.assertEqual(self.public(listing('Sample: a tool', 'x64'))['release']['store']['arm64'], False)
        # A link to some other app.
        self.assertIsNone(self.public(listing('Another app', 'arm64'))['release']['store'])
        # The owner's name in it proves nothing.
        self.assertIsNone(self.public(listing('Owner Performance Analyzer', 'arm64'))['release']['store'])

    # Packages

    def test_wheels_on_pypi(self):
        self.write('build.bat', 'pyinstaller app.py\n')
        self.write('app.py', '')
        self.write('requirements.txt', 'alone==1.0\nbuildable\nready\nolder==1.0\npurejava ; sys_platform == "linux"\nnvidia-sample-cu12\n')
        address = 'https://pypi.org/pypi/{}/json'.format
        answers = {address('alone'): wheels('2.0', 'win_amd64'), address('buildable'): wheels('2.0', 'win_amd64', sdist=True), address('ready'): wheels('2.0', 'win_amd64', 'win_arm64'),
                   address('older'): wheels('2.0', 'win_amd64', 'win_arm64', older={'1.0': ['win_amd64']}), address('nvidia-sample-cu12'): wheels('2.0', 'win_amd64')}
        report = self.public(answers)
        found = {item['title'].split()[0]: (item['code'], item['level']) for item in report['findings'] if item['code'].startswith('wheel')}
        self.assertEqual(found, {'alone': ('wheel-without-arm64', 'blocker'), '1': ('wheel-from-source', 'review'), 'older': ('wheel-too-old', 'action'), 'nvidia-sample-cu12': ('wheel-without-arm64', 'review')})
        self.assertEqual(report['route'], 'dependency')
        self.assertNotIn(address('purejava'), self.source.asked)

    def test_general_wheel_without_the_windows_library(self):
        for names, code in ((['py3-none-any', 'py3-none-win_amd64'], 'wheel-without-library'), (['py3-none-any', 'py3-none-win_amd64', 'py3-none-win_arm64'], None),
                            # The compiled part only makes this one faster.
                            (['py3-none-any', 'cp313-cp313-win_amd64'], None)):
            self.write('build.bat', 'pyinstaller app.py\n')
            self.write('app.py', '')
            self.write('requirements.txt', 'speller\n')
            files = [{'filename': f'speller-1.0-{name}.whl'} for name in names]
            report = self.public({'https://pypi.org/pypi/speller/json': {'info': {'version': '1.0'}, 'urls': files, 'releases': {'1.0': files}}})
            self.assertEqual((report['route'], [item for item in self.levels(report) if item.startswith('wheel')]), ('add-target', [code] if code else []))

    def test_optional_python_packages(self):
        self.write('app.py', '')
        self.write('pyproject.toml', '[project]\nname = "sample"\ndependencies = ["ready"]\n[project.optional-dependencies]\ngpu = ["alone"]\nall = ["alone"]\n')
        address = 'https://pypi.org/pypi/{}/json'.format
        answers = {address('alone'): wheels('2.0', 'win_amd64'), address('ready'): wheels('2.0', 'win_amd64', 'win_arm64')}
        for command, level in (('pyinstaller app.py', 'review'), ('pip install .[gpu]\npyinstaller app.py', 'blocker'), ('uv sync --extra gpu\npyinstaller app.py', 'blocker'), ('uv sync --all-extras\npyinstaller app.py', 'blocker'),
                               ('poetry install --extras "other gpu"\npyinstaller app.py', 'blocker'), ('uv sync --group gpu\npyinstaller app.py', 'blocker')):
            self.write('build.bat', command + '\n')
            self.assertEqual(self.levels(self.public(answers)).get('wheel-without-arm64'), level, command)

    def test_long_script_lines_are_read_quickly(self):
        self.write('app.py', '')
        self.write('requirements.txt', 'ready\n')
        self.write('build.bat', 'pyinstaller app.py\nrem ' + 'pip ' * 25_000 + '\n')
        start = time.perf_counter()
        check(str(self.root))
        self.assertLess(time.perf_counter() - start, 5)

    def test_unusual_python_files_do_not_stop_the_check(self):
        self.write('build.bat', 'pyinstaller app.py\n')
        self.write('app.py', '')
        for name, text in (('pyproject.toml', 'project = "text"\n'), ('uv.lock', '[[package]]\nname = "sample"\nsource = { virtual = "." }\ndependencies = [{ version = "1" }]\n')):
            self.write(name, text)
            self.assertEqual(check(str(self.root))['route'], 'add-target')

    def test_a_local_folder_is_never_looked_up(self):
        self.write('build.bat', 'pyinstaller app.py\n')
        self.write('app.py', '')
        self.write('requirements.txt', 'secret-company-package\n')
        with patch('portwright.sources.OPENER.open', side_effect=AssertionError('a local check used the network')):
            self.assertEqual(check(str(self.root))['route'], 'add-target')

    def test_lock_file_names_every_wheel(self):
        self.write('build.bat', 'pyinstaller app.py\n')
        self.write('app.py', '')

        def entry(name, *platforms, needs='', source='registry = "https://pypi.org/simple"'):
            files = ', '.join(f'{{ url = "https://files.example/{name}-1.0-cp313-cp313-{item}.whl" }}' for item in platforms)
            return f'[[package]]\nname = "{name}"\nversion = "1.0"\nsource = {{ {source} }}\ndependencies = [{needs}]\nwheels = [{files}]\n'

        self.write('uv.lock', entry('sample', needs='{ name = "middle" }, { name = "mac", marker = "sys_platform == \'darwin\'" }', source='virtual = "."')
                   + entry('middle', 'win_amd64', 'win_arm64', needs='{ name = "deep" }') + entry('deep', 'win_amd64') + entry('mac', 'win_amd64') + entry('unused', 'win_amd64'))
        blockers = [item for item in check(str(self.root))['findings'] if item['level'] == 'blocker']
        self.assertEqual([item['title'].split()[0] for item in blockers], ['deep'])
        self.assertEqual(blockers[0]['evidence'][0]['path'], 'uv.lock')

    def test_environment_markers(self):
        for marker, outside in (("sys_platform == 'darwin'", True), ("sys_platform != 'win32'", True), ("sys_platform == 'win32'", False), ("platform_machine != 'ARM64'", True),
                                ("sys_platform == 'linux' or sys_platform == 'win32'", False), ("python_version < '3.12'", False), ('', False), ("os_name == 'nt' and platform_machine == 'x86_64'", True)):
            self.assertEqual(_outside(marker), outside, marker)

    def test_vcpkg(self):
        self.write('CMakeLists.txt', 'project(Widget)\nadd_executable(Widget WIN32 main.cpp)\n')
        self.write('main.cpp', '')
        self.write('vcpkg.json', json.dumps({'dependencies': ['zlib', 'minhook', {'name': 'gtk', 'platform': '!arm64'}, {'name': 'easyhook', 'platform': 'windows'}, {'name': 'gtk', 'host': True}]}))
        report = check(str(self.root))
        self.assertEqual((report['route'], [item['title'].split()[4] for item in report['findings'] if item['level'] == 'blocker']), ('dependency', ['easyhook', 'minhook']))
        # The command can stand at the start of a very long line.
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    steps:\n      - run: vcpkg install minhook ' + 'zlib ' * 60 + '--triplet x64-windows\n')
        self.assertIn('minhook', str(check(str(self.root))['findings']))
        for expression, value in (('!(arm & windows)', False), ('windows & !arm', False), ('x64 | arm64', True), ('!uwp', True), ('(windows & x64) | (linux & arm64)', False), ('((', True), ('', True)):
            self.assertEqual(applies(expression), value, expression)

    # Files from other projects

    def test_bundle_from_another_project(self):
        self.write('CMakeLists.txt', 'project(Widget)\nadd_executable(Widget WIN32 main.cpp)\n')
        self.write('main.cpp', '')
        self.write('scripts/fetch.sh', 'BASE=https://github.com/other/sample-deps/releases/download/v1\nFILE_win=sample-deps-win-x86_64.tar.gz\ncurl -L $BASE/$FILE_win\n')
        url = 'https://api.github.com/repos/other/sample-deps/releases?per_page=6'

        def released(*names):
            return {url: [{'assets': [{'name': name} for name in names]}]}

        for answers, code, level in ((released('sample-deps-win-x86_64.tar.gz', 'sample-deps-macos-arm64.tar.gz'), 'download-without-arm64', 'blocker'),
                                     (released('sample-deps-win-x86_64.tar.gz', 'sample-deps-win-arm64.tar.gz'), 'arm64-download', 'review'), ({}, 'x64-download', 'review')):
            self.assertEqual(self.levels(self.public(answers)).get(code), level)
        # A separate program can run emulated.
        self.write('scripts/fetch.sh', 'curl -LO https://github.com/other/sample-deps/releases/download/v1/converter-win-x64.zip\n'.replace('sample-deps', 'converter'))
        self.assertEqual(self.levels(self.public({url.replace('sample-deps', 'converter'): [{'assets': [{'name': 'converter-win-x64.zip'}]}]})).get('x64-download'), 'review')

    def test_install_script_without_windows_arm64(self):
        self.write('package.json', json.dumps({'devDependencies': {'electron': '1', 'electron-builder': '1'}}))
        table = "const files = {\n  'win32-x64': 'win-x64',\n  'linux-arm64': 'linux-arm64',\n%s};\nhttps.get(files[key]);\n"
        self.write('scripts/postinstall.js', table % '')
        self.assertEqual(self.levels(check(str(self.root)))['download-without-arm64'], 'blocker')
        self.write('scripts/postinstall.js', table % "  'win32-arm64': 'win-arm64',\n")
        self.assertNotIn('download-without-arm64', self.levels(check(str(self.root))))

    # GitHub itself

    def test_rate_limit_falls_back_to_the_zip_download(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            archive.comment = b'c' * 40
            archive.writestr('sample-main/App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>']))
            archive.writestr('sample-main/node_modules/skip.js', '')

        def answer(url, headers, limit=0):
            if 'codeload' in url:
                return data.getvalue()
            raise sources.RateLimited("GitHub's rate limit was reached. Try again later.")

        with patch.object(sources.GitHubSource, '_open', side_effect=answer):
            report = check('owner/sample')
        self.assertEqual((report['route'], report['revision'], report['release']['state']), ('setting', 'c' * 40, 'unknown'))
        self.assertTrue(any('release was not checked' in item for item in report['limits']))

    def test_busy_file_server(self):
        source = sources.GitHubSource.__new__(sources.GitHubSource)
        source.repository, source.revision, source.truncated = 'owner/sample', 'c' * 40, False
        source.blobs, source.sizes, source.cache = {'a': '1', 'b': '2'}, {}, {}
        asked = []

        def answer(url, headers, limit=0):
            asked.append(url)
            error = ValueError('busy')
            error.__cause__ = sources.urllib.error.HTTPError(url, 503, 'busy', {}, None)
            raise error

        with patch.object(source, '_open', side_effect=answer), patch.object(source, '_api', return_value={'content': 'e30='}), patch.object(sources.time, 'sleep'):
            self.assertEqual((source.read('a'), source.read('b')), ('{}', '{}'))
        # Four tries for each file, and one download of everything.
        self.assertEqual((len(asked), sum('codeload' in url for url in asked)), (9, 1))

    def test_release_with_windows_files_is_found(self):
        def release(tag, name, preview=False):
            return {'tag_name': tag, 'prerelease': preview, 'assets': [{'name': name}]}

        mac, stable, preview = release('v3', 'app.dmg'), release('v2', 'app-setup.exe'), release('v4', 'app-arm64-setup.exe', True)
        for latest, recent, tag in ((stable, None, 'v2'), (mac, [preview, mac, stable], 'v2'), (None, [preview], 'v4'), (mac, [mac], 'v3'), (None, [], None)):
            source = sources.GitHubSource.__new__(sources.GitHubSource)
            source.repository, source.release = 'owner/sample', None

            def answer(path):
                result = latest if path.endswith('/latest') else recent
                if result is None:
                    raise LookupError(path)
                return result

            with patch.object(source, '_api', side_effect=answer):
                source._find_release()
            self.assertEqual(source.release.get('tag_name'), tag)

    def test_project_without_releases(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>', '<RuntimeIdentifiers>win-arm64</RuntimeIdentifiers>']))
        for release, state, line, change in ({}, 'no-release', 'none on GitHub', 'Publish the Arm64 build'), (None, 'unknown', 'not checked', 'None in the project'):
            source = PublicSource(self.root)
            source.release = release
            with patch.object(check_module, 'open_source', return_value=source):
                report = check('owner/sample')
            self.assertEqual(report['release']['state'], state)
            self.assertRegex(render_check(report), rf'Release\s+{line}')
            self.assertIn(change, report['smallest_change'])


if __name__ == '__main__':
    unittest.main()
