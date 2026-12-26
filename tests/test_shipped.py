"""Which app `check` looks at: the one that the release contains. No test uses the network."""

import io
import json
import time
import unittest
import zipfile
from unittest.mock import patch

from portwright.check import check
from portwright.sources import GitHubSource, release_state
from tests.pe_files import OPT_IN, make_pe
from tests.test_frameworks import csproj, vcxproj
from tests.test_lookups import LookupTests as Base, PublicSource, package

DESKTOP = csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>'])
CMAKE = 'project({0})\nadd_executable({0} main.cpp)\n'


def files(**content):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as archive:
        for name, value in content.items():
            archive.writestr(name, value)
    return data.getvalue()


class ShippedAppTests(Base):
    def app(self, report):
        return report['app']['app']

    def test_released_program_picks_the_project(self):
        self.write('Product.csproj', DESKTOP)
        self.write('src/Editor/Editor.csproj', DESKTOP)
        self.assertEqual(self.app(self.public()), 'Product.csproj')
        self.assertEqual(self.app(self.public(assets={'Sample-win-x64.zip': package(Editor=make_pe('x64'))})), 'src/Editor/Editor.csproj')
        # A person's own choice still wins.
        with patch('portwright.check.open_source', return_value=self.source):
            self.assertEqual(self.app(check('owner/sample', 'Product.csproj')), 'Product.csproj')

    def test_released_program_picks_the_technology(self):
        self.write('engine/CMakeLists.txt', CMAKE.format('product'))
        for index in range(9):
            self.write(f'engine/part{index}.cpp', 'int x;')
        self.write('src/Editor/Editor.csproj', DESKTOP)
        self.write('src/Editor/Main.cs', 'class Main {}')
        for name, chosen in (('Editor', 'src/Editor/Editor.csproj'), ('product', 'engine/CMakeLists.txt')):
            self.assertEqual(self.app(self.public(assets={'Sample-win-x64.zip': package(**{name: make_pe('x64')})})), chosen)

    def test_program_named_after_the_end_of_a_project(self):
        self.write('engine/CMakeLists.txt', CMAKE.format('core'))
        self.write('src/Company.Client.Editor/Company.Client.Editor.csproj', DESKTOP)
        self.assertEqual(self.app(self.public(assets={'Sample.zip': package(Editor=make_pe('x64'))})), 'src/Company.Client.Editor/Company.Client.Editor.csproj')

    def test_build_job_that_renames_the_program(self):
        self.write('Product/Product.csproj', DESKTOP)
        self.write('Product.New/Product.New.csproj', DESKTOP)
        assets = {'Sample.zip': package(Product=make_pe('x64'))}
        self.assertEqual(self.app(self.public(assets=assets)), 'Product/Product.csproj')
        self.write('.github/workflows/release.yml', 'jobs:\n  build:\n    steps:\n      - run: dotnet publish Product.New/Product.New.csproj -r win-x64\n')
        self.assertEqual(self.app(self.public(assets=assets)), 'Product.New/Product.New.csproj')

    def test_tool_with_a_similar_name(self):
        self.write('Product/Product.csproj', DESKTOP)
        self.write('Product.Cli/Product.Cli.csproj', DESKTOP)
        self.write('.github/workflows/release.yml', 'jobs:\n  build:\n    steps:\n      - run: dotnet publish Product.Cli/Product.Cli.csproj -r win-x64\n')
        self.assertEqual(self.app(self.public(assets={'Sample.zip': package(Product=make_pe('x64'))})), 'Product/Product.csproj')

    def test_other_programs_in_the_release(self):
        self.write('go.mod', 'module example.com/me/product/v2\n')
        self.write('main.go', 'package main\n')
        self.write('cmd/convert/main.go', 'package main\n')
        assets = {'Sample.zip': package(product=make_pe('x64') + b'\0' * 9000, convert=make_pe('x64'))}
        self.assertEqual(self.app(self.public(assets=assets)), 'main.go')

    def test_cmake_output_name(self):
        self.write('CMakeLists.txt', 'project(x)\nadd_subdirectory(gui)\n')
        self.write('gui/deep/CMakeLists.txt', 'add_executable(product-gui main.cpp)\nset_target_properties(product-gui PROPERTIES WIN32_EXECUTABLE ON OUTPUT_NAME "Product")\n')
        self.write('other/CMakeLists.txt', 'add_executable(converter main.cpp)\n')
        self.assertEqual(self.app(self.public(assets={'Sample.zip': package(Product=make_pe('x64'))})), 'gui/deep/CMakeLists.txt')

    def test_cmake_that_targets_arm64(self):
        self.write('app.vcxproj', vcxproj('x64'))
        self.write('CMakeLists.txt', CMAKE.format('app'))
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    steps:\n      - run: cmake -B build -A ARM64\n')
        self.assertEqual(self.app(self.public()), 'CMakeLists.txt')

    def test_main_download_comes_before_a_tool(self):
        self.write('Sample.csproj', DESKTOP)
        names = ('Tool-arm64.zip', 'Sample-cli-arm64.zip', 'Sample-arm64.zip')
        self.assertEqual(self.public(assets={name: package(Main=make_pe('arm64')) for name in names})['release']['inside']['file'], 'Sample-arm64.zip')

    def test_framework_files_in_the_release(self):
        # The engine has the same name as the Electron app that contains it.
        self.write('package.json', json.dumps({'name': 'sample', 'devDependencies': {'electron': '40.0.0', 'electron-builder': '26.0.0'}}))
        self.write('engine/Cargo.toml', '[package]\nname = "sample"\n')
        self.write('engine/src/main.rs', 'fn main() {}')
        electron = files(**{'Sample.exe': make_pe('x64'), 'resources/app.asar': b'', 'resources/sample.exe': make_pe('x64')})
        self.assertEqual(self.app(self.public(assets={'Sample-win-x64.zip': electron})), 'package.json')
        self.assertEqual(self.app(self.public(assets={'Sample-win-x64.zip': package(sample=make_pe('x64'))})), 'engine/Cargo.toml')

    def test_command_line_program_beside_the_app(self):
        self.write('Product/Product.csproj', DESKTOP)
        self.write('tools/Encode/Encode.csproj', DESKTOP)
        encoder = make_pe('x64', window=False) + b'\0' * 9000
        for others, chosen in (({}, 'Product/Product.csproj'), ({'Editor': make_pe('x64')}, 'src/Editor/Editor.csproj')):
            self.assertEqual(self.app(self.public(assets={'Sample.zip': package(Encode=encoder, **others)})), chosen if others else 'Product/Product.csproj')
            self.write('src/Editor/Editor.csproj', DESKTOP)

    def test_squirrel_package(self):
        assets = [{'name': name} for name in ('App-1.0.0-full.nupkg', 'App-1.0.0-delta.nupkg', 'App.dmg')]
        self.assertEqual(release_state({'assets': assets})['windows'], ['App-1.0.0-full.nupkg'])
        other = [{'name': f'App-1.0.0-{system}-arm64-full.nupkg'} for system in ('osx', 'linux')]
        self.assertEqual(release_state({'assets': assets + other})['arm64'], [])
        # The download has another program too, but this one belongs to the project.
        self.write('Viewer.csproj', DESKTOP)
        data = files(**{'lib/net48/Viewer.exe': make_pe('x86', clr=1, manifest=OPT_IN) + b'\0' * 9000, 'lib/net48/other.exe': make_pe('x64')})
        report = self.public(assets={'App-1.0.0-full.nupkg': data, 'App.dmg': b''})
        self.assertEqual((report['release']['inside']['arch'], report['route']), ('arm64', 'already-shipping'))

    def test_single_programs(self):
        self.write('App.csproj', DESKTOP)
        for data, route in ((make_pe('x64', hybrid=True), 'already-shipping'), (make_pe('arm64'), 'already-shipping'), (make_pe('x64'), 'add-target')):
            self.assertEqual(self.public(assets={'Sample-arm64.exe': data})['route'], route)


class CodeTests(Base):
    def route(self, code, **more):
        self.write('CMakeLists.txt', CMAKE.format('editor'))
        self.write('main.cpp', code)
        return check(str(self.root))['route']

    def test_processor_check_must_surround_the_code(self):
        use = 'int f() { return _mm_cvtsi128_si32(_mm_setzero_si128()); }\n'
        for code, route in (
            (use, 'code'),
            (use + '#ifdef __aarch64__\n#endif\n', 'code'),
            ('#ifdef _M_ARM64\nint g();\n#endif\n' + use, 'code'),
            ('#ifdef _WIN32\n' + use + '#endif\n#ifdef _M_ARM64\n#endif\n', 'code'),
            ('#ifndef MAIN_H\n#define MAIN_H\n' + use + '#endif\n#ifdef _M_ARM64\n#endif\n', 'code'),
            ('#ifdef _M_X64\n' + use + '#endif\n', 'add-target'),
            ('#ifdef _M_ARM64\nint f();\n#else\n' + use + '#endif\n', 'add-target'),
            ('#ifdef _WIN32\n#ifdef _M_X64\n' + use + '#endif\n#endif\n', 'add-target'),
            # Windows never compiles these.
            ('#ifndef _WIN32\n' + use + '#endif\n', 'add-target'),
            ('#ifdef _MSC_VER\nint f();\n#else\n' + use + '#endif\n', 'add-target'),
            ('#if defined(__GNUC__)\n' + use + '#endif\n', 'add-target'),
            ('#ifndef _WIN32\nint f();\n#else\n' + use + '#endif\n', 'code'),
            ('#if (!defined(_WIN32))\n' + use + '#endif\n', 'add-target'),
            ('#if defined(_WIN32) && !defined(_MSC_VER)\n' + use + '#endif\n', 'add-target'),
            ('#if _MSC_VER < 1300\n' + use + '#endif\n', 'add-target'),
            ('#if _MSC_VER >= 1900\n' + use + '#endif\n', 'code'),
            # A test in two lines.
            ('#if defined(_WIN32) && \\\n    (defined(_M_X64) || defined(_M_IX86))\n' + use + '#endif\n', 'add-target'),
            ('#if defined(_WIN32) && \\\r\n    defined(_M_X64)\r\n' + use + '#endif\r\n', 'add-target'),
            ('#if defined(_WIN32) && \\\n    defined(_M_X64)\n#define FAST\n#endif\n#ifdef FAST\n' + use + '#endif\n', 'add-target'),
            # This name stands for Windows, not for a processor.
            ('#ifdef _WIN32\n#define WINDOWS_CLOCK\n#endif\n#ifdef WINDOWS_CLOCK\n' + use + '#endif\n', 'code'),
            # A macro counts where it is used.
            ('#define ZERO() \\\n  _mm_setzero_si128()\n#ifdef _M_X64\nint f() { ZERO(); }\n#endif\n', 'add-target'),
            # The project's own name can stand for a processor.
            ('#ifdef _M_X64\n#define FAST\n#endif\n#ifdef FAST\n' + use + '#endif\n', 'add-target'),
            ('#ifdef _M_ARM64\n#include "sse2neon.h"\n#endif\n' + use, 'add-target'),
        ):
            with self.subTest(code=code):
                self.assertEqual(self.route(code), route)

    def test_file_for_one_processor(self):
        self.write('utils_avx512.h', '#include <immintrin.h>\n#ifdef __AVX512F__\n#endif\n')
        self.assertEqual(self.route('#ifdef _M_X64\n#include "utils_avx512.h"\n#endif\n'), 'add-target')

    def test_long_macro_test_is_fast(self):
        start = time.monotonic()
        self.route('#if ' + 'A_H' * 60 + '!\nint f() { __rdtsc(); }\n#endif\n')
        self.assertLess(time.monotonic() - start, 5)

    def test_more_processor_functions(self):
        for name in ('__rdtsc()', '_rdtsc()', '__rdtscp(&x)', '__cpuid_count(1, 0, a, b, c, d)'):
            self.assertEqual(self.route(f'unsigned x; int f() {{ return (int){name}; }}\n'), 'code', name)

    def test_long_build_command(self):
        self.write('App.csproj', DESKTOP)
        self.write('build.cmd', 'dotnet publish App.csproj ' + '-p:SomeLongProperty=value ' * 9 + '-r win-arm64')
        report = check(str(self.root))
        self.assertEqual(report['route'], 'publish')
        self.assertIn('win-arm64', report['targets'][0]['excerpt'])
        self.assertLessEqual(len(report['targets'][0]['excerpt']), 160)

    def test_address_of_a_download_is_not_a_target(self):
        self.write('App.csproj', DESKTOP)
        self.write('setup.iss', "Source: 'https://example.com/runtime-win-x64.exe', 'https://example.com/runtime-win-arm64.exe'")
        self.assertEqual(check(str(self.root))['route'], 'add-target')

    def test_compiler_command(self):
        self.write('src/main.c', 'int main() { return 0; }')
        self.assertEqual(check(str(self.root))['route'], 'unknown')
        self.write('.github/workflows/release.yml', 'on: push\njobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: cl /O2 src/main.c /Fe:app.exe\n')
        report = check(str(self.root))
        self.assertEqual((report['route'], report['app']['app']), ('add-target', '.github/workflows/release.yml'))
        self.write('src/main.c', '#include <immintrin.h>\nint main() { return 0; }')
        self.assertEqual(check(str(self.root))['route'], 'code')

    def test_commands_that_build_no_app(self):
        self.write('main.c', 'int main() { return 0; }')
        for line in ('cl conftest.c', 'cl bench.c', r'cl examples\demo.c', r'cl tests\smoke.c', 'gcc -o hello.exe hello.c', 'cl /LD hook.c', 'cl /c part.c', 'echo use cl main.c', 'findstr "cl foo.c" log.txt'):
            self.write('build.cmd', line)
            self.assertEqual(check(str(self.root))['route'], 'unknown', line)

    def test_unknown_packages_are_named(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>'],
                                        '<ItemGroup><PackageReference Include="Contoso.Engine" Version="1.0" /><PackageReference Include="Microsoft.Extensions.Http" Version="9.0.0" /><PackageReference Include="NLog" Version="5.0.0" /></ItemGroup>'))
        limits = ' '.join(check(str(self.root))['limits'])
        self.assertIn('Contoso.Engine', limits)
        self.assertNotIn('Microsoft.Extensions', limits)
        self.assertNotIn('NLog', limits)


class SubmoduleTests(Base):
    def source(self, modules, answers):
        source = GitHubSource.__new__(GitHubSource)
        source.repository, source.revision = 'owner/sample', 'a' * 40
        source.blobs, source.sizes, source.elsewhere = {'.gitmodules': 'x'}, {}, {}
        source.cache = {'.gitmodules': modules.encode()}
        source.commits = {'deps/bin': 'b' * 40}
        source.submodules = list(source.commits)
        source.look_up = lambda urls, raw=False: {url: answers[url] for url in urls if url in answers}
        return source

    def test_libraries_in_a_submodule(self):
        tree = {'tree': [{'type': 'blob', 'path': 'x64/a b.lib', 'sha': '1', 'size': 9}, {'type': 'blob', 'path': 'readme.md', 'sha': '2'}]}
        for url in ('https://github.com/other/bin.git', 'git@github.com:other/bin.git', '../../other/bin', 'https://github.com/other/bin'):
            source = self.source(f'[submodule "bin"]\n\tpath = deps/bin\n\turl = {url}\n', {f"https://api.github.com/repos/other/bin/git/trees/{'b' * 40}?recursive=1": tree})
            with self.subTest(url=url):
                self.assertEqual(source.linked_libraries(), ['deps/bin/x64/a b.lib'])
                self.assertEqual(source.elsewhere['deps/bin/x64/a b.lib'], f"https://raw.githubusercontent.com/other/bin/{'b' * 40}/x64/a%20b.lib")

    def test_library_that_cannot_be_downloaded(self):
        self.write('app.vcxproj', vcxproj('x64'))
        source = PublicSource(self.root)
        source.linked_libraries = lambda: ['deps/one.lib']
        source.sizes['deps/one.lib'] = 9
        source.read_bytes = lambda name, read=source.read_bytes: (_ for _ in ()).throw(LookupError(name)) if name == 'deps/one.lib' else read(name)
        source.prefetch = lambda names: [source.read_bytes(name) for name in names]
        with patch('portwright.check.open_source', return_value=source):
            self.assertEqual(check('owner/sample')['route'], 'add-target')

    def test_download_without_every_file(self):
        source = self.source('', {})
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            archive.writestr('sample/main.c', 'int x;')
        source.truncated, source.blobs, source.cache = False, {'main.c': '1', 'left-out.c': '2'}, {}
        source._open = lambda *_: data.getvalue()
        self.assertEqual((source.load_all(), source.load_all(), list(source.cache)), (True, True, ['main.c']))

    def test_code_file_that_cannot_be_downloaded(self):
        self.write('CMakeLists.txt', CMAKE.format('app'))
        self.write('main.cpp', 'int main() { return (int)__rdtsc(); }')
        self.write('gone.cpp', 'int x;')
        source = PublicSource(self.root)
        source.read_bytes = lambda name, read=source.read_bytes: (_ for _ in ()).throw(ValueError(name)) if name == 'gone.cpp' else read(name)
        source.prefetch = lambda names: [source.read_bytes(name) for name in names]
        with patch('portwright.check.open_source', return_value=source):
            report = check('owner/sample')
        self.assertEqual(report['route'], 'code')
        self.assertIn('1 of 2 C/C++ files were read', ' '.join(report['limits']))

    def test_unreadable_submodules(self):
        for modules in ('', '[submodule "bin"]\n\tpath = deps/bin\n', '[submodule "bin"]\n\tpath = deps/bin\n\turl = https://example.com/other/bin\n'):
            self.assertEqual(self.source(modules, {}).linked_libraries(), [])


del Base

if __name__ == '__main__':
    unittest.main()
