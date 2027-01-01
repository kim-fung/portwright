import io
import struct
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from portwright.check import check, check_source, render_check
from portwright.cli import main
from portwright.sources import LocalSource
from portwright.suggest import suggest
from tests.pe_files import make_pe

PLATFORM = "'$(Configuration)|$(Platform)'=='Release|{}'"


def vcxproj(*platforms, body='', settings='<Link><TargetMachine>MachineX64</TargetMachine></Link>'):
    names = ''.join(f'    <ProjectConfiguration Include="Release|{name}">\n      <Configuration>Release</Configuration>\n'
                    f'      <Platform>{name}</Platform>\n    </ProjectConfiguration>\n' for name in platforms)
    groups = ''.join(f'  <PropertyGroup Condition="{PLATFORM.format(name)}" Label="Configuration">\n'
                     '    <ConfigurationType>Application</ConfigurationType>\n  </PropertyGroup>\n'
                     f'  <ItemDefinitionGroup Condition="{PLATFORM.format(name)}">\n    {settings}\n  </ItemDefinitionGroup>\n' for name in platforms)
    return ('<?xml version="1.0" encoding="utf-8"?>\n<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">\n'
            f'  <ItemGroup Label="ProjectConfigurations">\n{names}  </ItemGroup>\n{groups}{body}</Project>\n')


def solution(*projects):
    entries = ''.join(f'Project("{{0}}") = "{path}", "{path}", "{identifier}"\nEndProject\n' for path, identifier in projects)
    builds = ''.join(f'\t\t{identifier}.Release|x64.{kind} = Release|x64\n' for _, identifier in projects for kind in ('ActiveCfg', 'Build.0'))
    return f'{entries}Global\n\t\tRelease|x64 = Release|x64\n{builds}EndGlobal\n'


def csproj(properties, items='', sdk=True):
    head = '<Project Sdk="Microsoft.NET.Sdk">' if sdk else '<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">'
    lines = ''.join(f'    {line}\n' for line in properties)
    return f'{head}\n  <PropertyGroup>\n{lines}  </PropertyGroup>\n{items}</Project>\n'


class FrameworkTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else value.encode())
        return path

    def check(self):
        return check(str(self.root))

    def codes(self, level=None):
        return [item['code'] for item in self.check()['findings'] if level in (None, item['level'])]

    def apply(self):
        """The suggested patch must apply exactly, and the target must be unchanged until then."""
        before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        diff = suggest(str(self.root))['diff']
        self.assertEqual(before, {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()})
        subprocess.run(['git', 'apply', '-'], input=diff.encode(), cwd=self.root, check=True)

    def test_multiplication_that_only_x64_has(self):
        self.write('App.vcxproj', vcxproj('x64'))
        call = 'low = _umul128(a, b, &high);\n'
        function = 'static unsigned __int64 _umul128(unsigned __int64 a, unsigned __int64 b,\n    unsigned __int64* high)\n{\n    return a * b;\n}\n'
        for text, found in (
                (call, 'x86-code'), ('#ifdef _MSC_VER\n' + call + '#endif\n', 'x86-code'), ('#if defined(FAST)\n' + call + '#endif\n', 'guarded-x86-code'),
                ('#if defined(_M_X64)\n' + call + '#endif\n', None), ('#if defined(_MSC_VER) && \\\n    defined(_M_X64)\n' + call + '#else\nlow = a * b;\n#endif\n', None),
                ('#ifdef _M_ARM64\nlow = a * b;\n#else\n' + call + '#endif\n', None), ('#if _MSC_VER >= 1900 && !defined(_M_ARM64)\n' + call + '#endif\n', None),
                ('#if defined(_M_X64) || defined(_M_ARM64)\n' + call + '#endif\n', 'guarded-x86-code'),
                ('#if defined(_M_X64)\n#define HAS_UMUL 1\n#else\n#define HAS_UMUL 0\n#endif\n#if HAS_UMUL\n' + call + '#endif\n', None),
                ('#ifdef _M_X64\n#define FAST_X64\n#endif\n#ifdef FAST_X64\n#define FAST\n#endif\n#if defined(FAST) && !defined(SLOW)\n' + call + '#endif\n', None),
                ('#ifdef _MSC_VER\n#define FAST\n#endif\n#ifdef FAST\n' + call + '#endif\n', 'x86-code'),
                (function + call, None), ('#ifdef _M_ARM64\n' + function + '#endif\n' + call, None), ('#define _umul128(a, b, high) multiply(a, b, high)\n' + call, None),
                ('#ifdef _M_IX86\n' + function + '#endif\n' + call, 'x86-code'), ('#ifdef OWN_MATH\n' + function + '#endif\n' + call, 'x86-code'),
                ('#ifdef __aarch64__\n' + function + '#endif\n' + call, 'x86-code'), ('#if defined(_MSC_VER) && defined(_M_ARM64) && !defined(__clang__)\n' + function + '#endif\n' + call, None),
                ('#ifdef _M_X64\n#include <intrin.h>\n#else\n' + function + '#endif\n' + call, None), ('#ifndef MULTIPLY_H\n#define MULTIPLY_H\n' + function + '#endif\n' + call, None),
                ('extern "C" unsigned __int64 _umul128(unsigned __int64, unsigned __int64, unsigned __int64*);\n' + call, 'x86-code'),
                ('if (_umul128(a, b, &high)) { }\n', 'x86-code'), ('low = _mul128(a, b, &high);\n' + function, 'x86-code')):
            self.write('main.cpp', text)
            self.assertEqual([code for code in self.codes() if 'x86' in code], [found] if found else [], text)
        # The function can be in another file of the project, but not in a library that brings its own.
        self.write('main.cpp', call)
        self.write('vendor/fast/multiply.h', function)
        self.assertIn('x86-code', self.codes())
        self.write('src/multiply.h', function)
        self.assertNotIn('x86-code', self.codes())

    # C++ with Visual Studio

    def test_cpp_without_arm64(self):
        self.write('App/App.vcxproj', vcxproj('Win32', 'x64'))
        report = self.check()
        self.assertEqual((report['route'], report['app']['id']), ('add-target', 'msbuild'))
        self.assertIn('App/App.vcxproj:', render_check(report))

    def test_cpp_with_arm64_reports_the_remaining_work(self):
        self.write('App.vcxproj', vcxproj('x64', 'ARM64', settings='<Link><AdditionalDependencies>zlib\\zlib.lib;user32.lib</AdditionalDependencies></Link>'))
        report = self.check()
        self.assertEqual((report['route'], [item['code'] for item in report['findings']]), ('publish', ['missing-native-input']))
        self.assertIn('Finish the Arm64 build', report['smallest_change'])
        self.write('zlib/zlib.lib', b'!<arch>')
        self.assertEqual(self.codes(), [])
        self.write('App.sln', 'Global\n\t\tRelease|x64 = Release|x64\nEndGlobal\n')
        self.assertEqual(self.codes(), ['solution-without-arm64'])

    def test_x86_only_code_is_a_blocker_and_guarded_code_is_not(self):
        self.write('App.vcxproj', vcxproj('x64'))
        self.write('src/fast.cpp', '#include <immintrin.h>\n__m128i a = _mm_setzero_si128();\n')
        report = self.check()
        self.assertEqual(report['route'], 'code')
        self.assertIn('src/fast.cpp:1', render_check(report))
        self.write('src/fast.cpp', '#if defined(_M_X64)\n#include <immintrin.h>\n#endif\n')
        self.assertEqual(self.check()['route'], 'add-target')
        self.write('third_party/lib/fast.cpp', '#include <emmintrin.h>\n')
        self.assertEqual(self.check()['route'], 'add-target')

    def test_other_x86_only_code(self):
        self.write('App.vcxproj', vcxproj('x64'))
        for line in ('__asm { int 3 }', 'auto p = __readgsqword(0x60);', '__cpuid(info, 1);', 'low = _mul128(a, b, &high);', 'context.Rip += 1;', 'ctx->Rsp = 0;'):
            self.write('main.cpp', line + '\n')
            self.assertEqual(self.codes('blocker'), ['x86-code'], line)
        for line in ('context.Response = 1;', 'my__asm();', '// nothing'):
            self.write('main.cpp', line + '\n')
            self.assertEqual(self.codes('blocker'), [], line)

    def test_platforms_in_a_shared_property_sheet(self):
        self.write('build/shared.props', vcxproj('Win32', 'x64'))
        self.write('App.sln', 'Global\nEndGlobal\n')
        self.write('app/App.vcxproj', '<Project><Import Project="$(SolutionDir)build\\shared.props" /><PropertyGroup><ConfigurationType>Application</ConfigurationType></PropertyGroup></Project>')
        report = self.check()
        self.assertEqual((report['route'], report['app']['app']), ('add-target', 'app/App.vcxproj'))
        self.assertIn('build/shared.props:', render_check(report))
        with self.assertRaisesRegex(ValueError, 'build/shared.props'):
            suggest(str(self.root))

    def test_assembly_in_the_build(self):
        self.write('App.vcxproj', vcxproj('x64', body='  <ItemGroup><MASM Include="hook.asm" /></ItemGroup>\n'))
        self.assertEqual(self.codes('blocker'), ['x64-assembly'])

    def test_cpp_suggestion_copies_x64_only(self):
        for newline, mark in (('\n', ''), ('\r\n', '\ufeff')):
            with self.subTest(newline=newline):
                extra = ('  <ItemGroup>\n    <ClCompile Include="a.cpp">\n      <Optimization Condition="' + PLATFORM.format('x64') +
                         '">Disabled</Optimization>\n    </ClCompile>\n  </ItemGroup>\n  <!-- Release|x64 stays in comments -->\n')
                settings = '<ClCompile>\n      <EnableEnhancedInstructionSet>AdvancedVectorExtensions</EnableEnhancedInstructionSet>\n    </ClCompile>\n    <Link>\n      <TargetMachine>MachineX64</TargetMachine>\n    </Link>'
                text = (mark + vcxproj('Win32', 'x64', body=extra, settings=settings)).replace('\n', newline)
                self.write('App.vcxproj', text)
                self.write('App.sln', solution(('App.vcxproj', '{1}'), ('Setup.vdproj', '{2}')).replace('\n', newline))
                self.apply()
                changed = (self.root / 'App.vcxproj').read_bytes().decode()
                self.assertEqual(changed.count('|ARM64'), 4)
                self.assertEqual(changed.count('MachineARM64'), 1)
                self.assertEqual(changed.count('EnableEnhancedInstructionSet>'), 4)
                self.assertEqual(changed.count('Release|x64'), text.count('Release|x64'))
                changed = (self.root / 'App.sln').read_text(encoding='utf-8')
                self.assertIn('{1}.Release|ARM64.Build.0 = Release|ARM64', changed)
                # A project without ARM64 stays in the solution but is not built for it.
                self.assertIn('{2}.Release|ARM64.ActiveCfg = Release|x64', changed)
                self.assertNotIn('{2}.Release|ARM64.Build.0', changed)
                self.assertEqual(self.check()['route'], 'publish')

    def test_cpp_suggestion_refuses_combined_conditions(self):
        body = '''  <PropertyGroup Condition="'$(Platform)'=='x64' Or '$(Platform)'=='Win32'"><A>1</A></PropertyGroup>\n'''
        self.write('App.vcxproj', vcxproj('x64', body=body))
        with self.assertRaisesRegex(ValueError, 'Configuration Manager'):
            suggest(str(self.root))

    def test_cpp_suggestion_keeps_arm64_output_apart(self):
        body = ''.join(f'  <PropertyGroup Condition="{PLATFORM.format("x64")}">\n    <OutDir>{out}</OutDir>\n    <IntDir>{temp}</IntDir>\n  </PropertyGroup>\n'
                       for out, temp in (('bin\\x64\\', 'obj\\release\\'), ('$(SolutionDir)$(Platform)\\', '$(OutDir)obj\\')))
        self.write('App.vcxproj', vcxproj('x64', body=body))
        self.apply()
        changed = (self.root / 'App.vcxproj').read_text()
        for value in ('<OutDir>bin\\ARM64\\<', '<IntDir>obj\\release\\ARM64\\<'):
            self.assertEqual(changed.count(value), 1, value)
        self.assertEqual(changed.count('<OutDir>$(SolutionDir)$(Platform)\\<'), 2)

    def test_cpp_suggestion_never_shares_a_folder_silently(self):
        for tag, value, expected in (('OutDir', '$(SolutionDir)', '$(SolutionDir)ARM64\\'), ('OutDir', '$(SolutionDir)$(Configuration)', '$(SolutionDir)ARM64\\$(Configuration)'),
                                     ('OutDir', '$(Root)$(Configuration)\\', '$(Root)$(Configuration)\\ARM64\\'), ('OutDir', '$(Root)', '$(Root)\\ARM64\\'),
                                     ('OutDir', 'bin\\$(PlatformToolset)\\', 'bin\\$(PlatformToolset)\\ARM64\\'), ('OutDir', '$(Configuration)', 'ARM64\\$(Configuration)'),
                                     ('OutDir', 'bin\\$(Configuration)64\\', 'bin\\$(Configuration)ARM64\\'), ('IntDir', 'obj\\Release_64', 'obj\\Release_ARM64'),
                                     ('OutDir', 'bin64\\release\\', 'binARM64\\release\\'), ('OutDir', 'out\\base64\\', 'out\\base64\\ARM64\\')):
            with self.subTest(value=value):
                self.write('App.vcxproj', vcxproj('x64', body=f'  <PropertyGroup Condition="{PLATFORM.format("x64")}">\n    <{tag}>{value}</{tag}>\n  </PropertyGroup>\n'))
                self.assertFalse([step for step in suggest(str(self.root))['steps'] if 'own output folder' in step])
                self.apply()
                self.assertIn(f'<{tag}>{expected}</{tag}>', (self.root / 'App.vcxproj').read_text())
        self.write('App.vcxproj', vcxproj('x64', settings='<ClCompile>\n      <ObjectFileName>.\\Rel64/</ObjectFileName>\n    </ClCompile>'))
        self.apply()
        self.assertIn('<ObjectFileName>.\\Rel64/ARM64\\<', (self.root / 'App.vcxproj').read_text())

        def warned():
            return [step for step in suggest(str(self.root))['steps'] if 'own output folder' in step]
        self.write('App.vcxproj', vcxproj('x64', body='  <PropertyGroup><OutDir>bin\\</OutDir></PropertyGroup>\n'))
        self.assertIn('such as bin\\', warned()[0])
        self.write('Out.props', '<Project><PropertyGroup><OutDir>..\\out\\</OutDir></PropertyGroup></Project>')
        self.write('App.vcxproj', vcxproj('x64', body='  <Import Project="Out.props" />\n'))
        self.assertIn('such as ..\\out\\', warned()[0])
        self.write('Out.props', '<Project><PropertyGroup><OutDir>..\\out\\$(PlatformShortName)\\</OutDir></PropertyGroup></Project>')
        self.assertEqual(warned(), [])

    def test_cpp_suggestion_reports_a_machine_fixed_for_every_platform(self):
        machine = '<Link><TargetMachine>MachineX64</TargetMachine></Link>'
        self.write('App.vcxproj', vcxproj('x64', settings='', body=f'  <ItemDefinitionGroup>{machine}</ItemDefinitionGroup>\n'))
        self.assertTrue(any('LNK1112' in step for step in suggest(str(self.root))['steps']))
        self.write('App.vcxproj', vcxproj('x64', settings=machine))
        self.assertFalse(any('LNK1112' in step for step in suggest(str(self.root))['steps']))

    def library(self, path, machine, anonymous=False):
        members = [('/', bytes(9)), ('//', b'name'), ('/0', (struct.pack('<HHHH', 0, 0xFFFF, 1, machine) if anonymous else struct.pack('<H', machine)) + bytes(20))]
        data = b'!<arch>\n'
        for name, body in members:
            data += name.encode().ljust(48) + str(len(body)).encode().ljust(10) + b'`\n' + body + b'\n' * (len(body) % 2)
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_bytes(data)

    def test_libraries_in_the_repository_need_an_arm64_version(self):
        folder = ('<Link><AdditionalDependencies>one.lib;core_$(Platform).lib;%(AdditionalDependencies)</AdditionalDependencies>'
                  '<AdditionalLibraryDirectories>$(OutDir);{};%(AdditionalLibraryDirectories)</AdditionalLibraryDirectories></Link>')
        self.write('app/main.cpp', '#ifdef _DEBUG\n# pragma comment(lib, "two.lib")\n#endif\n')
        self.library('lib/unused.lib', 0x8664)
        self.library('lib/one.lib', 0x8664)
        self.library('lib/two.lib', 0x8664, anonymous=True)
        self.library('lib/old.lib', 0x14C)
        for place, route, level in (('$(SolutionDir)lib', 'dependency', 'blocker'), ('..\\lib', 'dependency', 'blocker'), ('$(SolutionDir)other', 'add-target', 'review')):
            self.write('app/App.vcxproj', vcxproj('x64', settings=folder.format(place)))
            report = self.check()
            item = next(item for item in report['findings'] if item['code'] == 'x64-library')
            self.assertEqual((report['route'], item['level'], [e['path'] for e in item['evidence']]), (route, level, ['lib/one.lib', 'lib/two.lib', *(['lib/unused.lib'] if level == 'review' else [])]))
        self.write('app/App.vcxproj', vcxproj('x64', settings=folder.format('$(SolutionDir)libs\\$(Platform)')))
        for name in ('one', 'two'):
            (self.root / f'lib/{name}.lib').unlink()
        self.library('libs/x64/one.lib', 0x8664)
        self.assertEqual(self.check()['route'], 'dependency')
        self.library('libs/arm64/one.lib', 0xAA64)
        self.assertEqual(self.check()['route'], 'add-target')
        (self.root / 'libs/x64/two.lib').write_bytes(b'version https://git-lfs.github.com/spec/v1')
        self.assertEqual(self.check()['route'], 'add-target')
        self.write('app/App.vcxproj', vcxproj('x64', settings=folder.format('$(SolutionDir)libs')))
        self.library('libs/core_x64.lib', 0x8664)
        self.assertEqual(self.check()['route'], 'dependency')
        self.library('libs/core_arm64.lib', 0xAA64)
        self.assertEqual(self.check()['route'], 'add-target')

    def test_ways_to_link_a_library(self):
        self.library('lib/core_x64.lib', 0x8664)
        settings = '<Link><AdditionalDependencies>$(CoreLibraryDependencies);{};%(AdditionalDependencies)</AdditionalDependencies><AdditionalLibraryDirectories>lib;$(OutDir)</AdditionalLibraryDirectories></Link>'
        for name, body, code, linked in (('', '', '', False), ('core_x64.lib', '', '', True), ('lib\\core_$(Platform).lib', '', '', True), ('$(Prefix)_x64.lib', '', '', True),
                                         ('', '  <ItemGroup>\n    <Library Include="lib\\core_x64.lib" />\n  </ItemGroup>\n', '', True), ('', '', '#pragma comment(lib, "core_x64")\n', True)):
            self.write('App.vcxproj', vcxproj('x64', settings=settings.format(name), body=body))
            self.write('main.cpp', code)
            self.assertEqual('x64-library' in self.codes('blocker'), linked, (name, body, code))
        # The browser reads only some files of a large project, so it cannot rule this library out.
        self.write('App.vcxproj', vcxproj('x64', settings=settings.format('')))
        self.write('main.cpp', '#pragma comment(lib, "core_x64")\n')
        source = LocalSource(self.root)
        source.chosen, source.load_all = None, lambda: False
        self.assertIn("1 library in the project's library folders is x64 only", [item['title'] for item in check_source(source)['findings'] if item['level'] == 'blocker'])
        # An Arm64 copy only helps a build that asks for it.
        self.library('lib/core_arm64.lib', 0xAA64)
        for name, linked in (('core_x64.lib', True), ('core_$(Platform).lib', False)):
            self.write('App.vcxproj', vcxproj('x64', settings=settings.format(name)))
            self.write('main.cpp', '')
            self.assertEqual('x64-library' in self.codes('blocker'), linked, name)

    def test_x64_files_that_the_build_downloads(self):
        self.write('App.vcxproj', vcxproj('x64'))
        host = 'https://example.com'
        for line, wanted in ((f'curl -LO {host}/runtime-win-x64.zip', 1), (f'curl -LO {host}/runtime-linux-amd64.tar.gz', 0), (f'curl -LO {host}/cmake-3.30-windows-x86_64.zip', 0),
                             (f'curl -LO {host}/runtime-win-x64.zip\ncurl -LO {host}/runtime-win-arm64.zip', 0), ('$name = "gtk-x86-windows.7z"\ncurl -LO $base$name', 1),
                             ('if (Test-Path "out-x64.zip") { }\ncurl -LO $base', 0), (f'# curl {host}/runtime-win-x64.zip', 0)):
            self.write('build.ps1', line + '\n')
            self.assertEqual(len([item for item in self.check()['findings'] if item['code'] == 'x64-download']), wanted, line)

    def test_settings_from_files_that_are_easy_to_miss(self):
        app = ['<OutputType>Exe</OutputType>', '<TargetFramework>net48</TargetFramework>']
        x86 = '<Project>\n  <PropertyGroup>\n    <PlatformTarget>x86</PlatformTarget>\n  </PropertyGroup>\n</Project>\n'
        root = '<Project>\n  <PropertyGroup>\n    <RepoRoot>$(MSBuildThisFileDirectory)</RepoRoot>\n  </PropertyGroup>\n</Project>\n'
        above = '$([MSBuild]::GetDirectoryNameOfFileAbove($(MSBuildThisFileDirectory), repo.props))\\repo.props'
        cases = (({'directory.build.props': x86}, '', 'names a processor'), ({'Directory.Build.props': root, 'eng/common.props': x86}, '$(RepoRoot)eng\\common.props', 'names a processor'),
                 ({'repo.props': x86}, above, 'names a processor'), ({'src/build/cpu.props': x86}, 'build\\*.props', 'depend'), ({}, '$(MSBuildProjectDirectory)\\..\\..\\outside.props', 'depend'),
                 ({'Directory.Build.rsp': '-p:PlatformTarget=x86\n'}, '', 'depend'))
        for files, name, reason in cases:
            for path, text in files.items():
                self.write(path, text)
            for extra in ([], ['<PreferNativeArm64>true</PreferNativeArm64>']):
                self.write('src/App.csproj', csproj([*app, *extra], f'  <Import Project="{name}" />\n' if name else ''))
                self.assertNotIn('already targets Arm64', self.check()['smallest_change'], name)
                if not extra:
                    self.assertNotIn('can write this', render_check(self.check()))
                    with self.assertRaisesRegex(ValueError, reason):
                        suggest(str(self.root))
            for path in files:
                (self.root / path).unlink()
        # The same file above the folder that was given.
        self.write('Directory.Build.props', x86)
        self.write('src/App.csproj', csproj(app))
        self.assertIn('parent folder', render_check(check(str(self.root / 'src'))))
        with self.assertRaisesRegex(ValueError, 'depend'):
            suggest(str(self.root / 'src'))

    def test_standard_and_optional_imports_do_not_hide_the_answer(self):
        imports = ('$(MSBuildExtensionsPath)\\$(MSBuildToolsVersion)\\Microsoft.Common.props', '..\\packages\\Fody.6.0.0\\build\\Fody.targets', '$(MSBuildToolsPath)\\Microsoft.CSharp.targets')
        optional = '  <Import Project="local.props" Condition="Exists(\'local.props\')" />\n'
        self.write('Directory.Build.props', "<Project>\n  <Import Project=\"$([MSBuild]::GetPathOfFileAbove('Directory.Build.props', '$(MSBuildThisFileDirectory)../'))\" />\n</Project>\n")
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>'],
                                        optional + ''.join(f'  <Import Project="{name}" />\n' for name in imports), sdk=False))
        self.assertIn('can write this', render_check(self.check()))
        self.apply()
        self.assertEqual(self.check()['route'], 'publish')

    def test_an_app_keeps_what_it_loads_today(self):
        app = ['<OutputType>Exe</OutputType>', '<TargetFramework>net48</TargetFramework>', '<PlatformTarget>AnyCPU</PlatformTarget>']
        uses = '  <ItemGroup>\n    <ProjectReference Include="..\\{0}\\{0}.csproj" />\n  </ItemGroup>\n'
        library = lambda cpu, more='': csproj(['<TargetFramework>net48</TargetFramework>', f'<PlatformTarget>{cpu}</PlatformTarget>'], more)
        self.write('App/App.csproj', csproj(app, uses.format('Core')))
        self.write('Core/Core.csproj', library('AnyCPU', uses.format('Deep')))
        self.write('Deep/Deep.csproj', library('x86'))
        report = self.check()
        self.assertEqual((report['route'], self.codes('action')), ('add-target', ['prefer-native-arm64', 'pinned-library']))
        self.assertNotIn('can write this', render_check(report))
        with self.assertRaisesRegex(ValueError, 'Deep/Deep.csproj: .*only for x86'):
            suggest(str(self.root))
        self.write('Deep/Deep.csproj', library('AnyCPU'))
        self.apply()
        self.write('App/App.csproj', csproj(app, '  <ItemGroup>\n    <PackageReference Include="System.Data.SQLite.Core" Version="1.0.119" />\n  </ItemGroup>\n'))
        with self.assertRaisesRegex(ValueError, 'has no Windows Arm64 files'):
            suggest(str(self.root))

    def test_libraries_that_a_native_app_cannot_load(self):
        app = ['<OutputType>Exe</OutputType>', '<TargetFramework>net48</TargetFramework>', '<PlatformTarget>AnyCPU</PlatformTarget>']
        uses = '  <ItemGroup>\n    <ProjectReference Include="..\\Core\\Core.csproj" />\n  </ItemGroup>\n'
        library = ['<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>']
        group = "  <PropertyGroup Condition=\"'$(Configuration)|$(Platform)' == 'Release|{0}'\">\n    <PlatformTarget>{0}</PlatformTarget>\n  </PropertyGroup>\n"

        def refused(reason, folder=''):
            self.assertNotIn('can write this', render_check(check(str(self.root / folder))))
            with self.assertRaisesRegex(ValueError, reason):
                suggest(str(self.root / folder))

        # An own library without an AnyCPU platform.
        self.write('App/App.csproj', csproj(app, uses))
        self.write('Core/Core.csproj', csproj(library, group.format('x86'), sdk=False))
        refused('Core/Core.csproj: .*only for x86')
        refused('Core.csproj, which is outside this folder', 'App')
        # A solution that builds an AnyCPU library for x64.
        self.write('Core/Core.csproj', csproj(library, group.format('AnyCPU') + group.format('x64'), sdk=False))
        self.assertIn('diff', suggest(str(self.root)))
        entries = ''.join(f'Project("{{0}}") = "{name}", "{name}\\{name}.csproj", "{{{name}}}"\nEndProject\n' for name in ('App', 'Core'))
        for platform in ('x64', 'Any CPU'):
            self.write('App.sln', f'{entries}Global\n\t\t{{App}}.Release|Any CPU.Build.0 = Release|Any CPU\n\t\t{{Core}}.Release|Any CPU.Build.0 = Release|{platform}\nEndGlobal\n')
            if platform == 'x64':
                refused('App.sln:7: builds Core/Core.csproj for x64')
            else:
                self.assertIn('diff', suggest(str(self.root)))
        (self.root / 'App.sln').unlink()
        # A project that was not downloaded, for example a submodule.
        (self.root / 'Core/Core.csproj').unlink()
        self.assertTrue(any('Check that Core/Core.csproj can run' in step for step in suggest(str(self.root))['steps']))
        # A DLL kept in the repository.
        for tag in ('<Reference Include="Codec">\n      <HintPath>..\\libs\\Codec.dll</HintPath>\n    </Reference>', '<Reference Include="..\\libs\\Codec.dll" />'):
            self.write('App/App.csproj', csproj(app, f'  <ItemGroup>\n    {tag}\n  </ItemGroup>\n'))
            for arch in ('x86', 'x64'):
                self.write('libs/Codec.dll', make_pe(arch))
                refused(r'Codec\.dll')
            self.write('libs/Codec.dll', make_pe('x86', clr=1))
            self.assertIn('diff', suggest(str(self.root)))
        # Files that cannot be read from here. NuGet restores its own.
        for tag, step in (('<HintPath>..\\..\\shared\\Core.dll</HintPath>', '../../shared/Core.dll'), ('<HintPath>..\\Core\\bin\\Release\\Core.dll</HintPath>', '../Core/bin/Release/Core.dll'),
                          ('<HintPath>..\\packages\\Core.1.0\\lib\\net48\\Core.dll</HintPath>', None), ('<HintPath>..\\libs\\Old.dll</HintPath>\n      <EmbedInteropTypes>True</EmbedInteropTypes>', None)):
            self.write('libs/Old.dll', make_pe('x86'))
            self.write('App/App.csproj', csproj(app, f'  <ItemGroup>\n    <Reference Include="Core">\n      {tag}\n    </Reference>\n  </ItemGroup>\n'))
            checks = [text for text in suggest(str(self.root))['steps'] if text.startswith('Check that ') and 'can run on Arm64' in text]
            self.assertEqual([step in text for text in checks], [True] if step else [], tag)
        (self.root / 'libs/Old.dll').unlink()
        beside = '  <ItemGroup Condition="Exists(\'..\\..\\Beside\\Beside.csproj\')">\n    <ProjectReference Include="..\\..\\Beside\\Beside.csproj" />\n  </ItemGroup>\n'
        self.write('App/App.csproj', csproj(app, beside))
        self.assertIn('Check that ../Beside/Beside.csproj', ' '.join(suggest(str(self.root))['steps']))
        # The app loads these when it calls them.
        for tag in ('<Content Include="..\\native\\x64\\codec.dll">\n      <CopyToOutputDirectory>Always</CopyToOutputDirectory>\n    </Content>', '<None Update="..\\native\\**\\*.dll" CopyToOutputDirectory="PreserveNewest" />'):
            self.write('App/App.csproj', csproj(app, f'  <ItemGroup>\n    {tag}\n  </ItemGroup>\n'))
            self.write('native/x64/codec.dll', make_pe('x64'))
            refused('native/x64/codec.dll: the app ships this x64 DLL')
            self.write('native/arm64/codec.dll', make_pe('arm64'))
            self.assertIn('diff', suggest(str(self.root)))
            (self.root / 'native/arm64/codec.dll').unlink()
        self.write('native/' + 'a' * 150 + '.dll', make_pe('arm64'))
        self.write('App/App.csproj', csproj(app, '  <ItemGroup>\n    <None Include="..\\native\\*a*a*a*a*a*a*b.dll" CopyToOutputDirectory="Always" />\n  </ItemGroup>\n'))
        start = time.monotonic()
        suggest(str(self.root))
        self.assertLess(time.monotonic() - start, 5)
        self.write('App/App.csproj', csproj(app))
        self.write('native/x64/codec.dll', make_pe('x64'))
        self.assertIn('This repository has native/x64/codec.dll.', suggest(str(self.root))['steps'][-1])

    def test_only_the_release_configuration_of_a_solution_counts(self):
        group = ''.join(f"  <PropertyGroup Condition=\"'$(Configuration)|$(Platform)' == 'Release|{name}'\">\n    <PlatformTarget>{name}</PlatformTarget>\n  </PropertyGroup>\n" for name in ('AnyCPU', 'x86'))
        app = ["<Platform Condition=\" '$(Platform)' == '' \">AnyCPU</Platform>", '<OutputType>Exe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>']
        self.write('App.csproj', csproj(app, group, sdk=False))
        old = 'Project("{{0}}") = "App", "App.csproj", "{{1}}"\nEndProject\nGlobal\n\t\t{{1}}.Debug|Any CPU.Build.0 = Debug|Any CPU\n\t\t{{1}}.Release|Any CPU.Build.0 = Release|{}\nEndGlobal\n'
        new = '<Solution>\n  <Configurations>\n    <Platform Name="Any CPU" />\n  </Configurations>\n  <Project Path="App.csproj">\n    <Platform Solution="{}|*" Project="x86" />\n  </Project>\n</Solution>\n'
        for name, text, wanted in (('App.sln', old.format('x86'), True), ('App.sln', old.format('Any CPU'), False), ('App.slnx', new.format('Release'), True), ('App.slnx', new.format('Debug'), False)):
            self.write(name, text)
            self.assertEqual('solution-without-anycpu' in self.codes('action'), wanted, text)
            (self.root / name).unlink()
        # A .NET project stays Any CPU when the solution only has x64 and says nothing else.
        self.write('App.slnx', '<Solution>\n  <Configurations>\n    <Platform Name="x64" />\n  </Configurations>\n  <Project Path="App.csproj" />\n</Solution>\n')
        self.assertNotIn('solution-without-anycpu', self.codes())

    def test_arm64_that_the_release_does_not_use(self):
        group = "  <PropertyGroup Condition=\"'$(Configuration)' == '{}'\">\n    <PlatformTarget>{}</PlatformTarget>\n  </PropertyGroup>\n"
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>'], group.format('Debug', 'ARM64') + group.format('Release', 'x86'), sdk=False))
        self.assertEqual(self.check()['route'], 'setting')
        modern = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>']
        self.write('App.csproj', csproj([*modern, '<Platforms>x64;ARM64</Platforms>', '<RuntimeIdentifier>win-x64</RuntimeIdentifier>']))
        self.assertIn('RuntimeIdentifier is fixed to win-x64', render_check(self.check()))
        self.write('App.csproj', csproj([*modern, '<PlatformTarget>x64</PlatformTarget>']))
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: dotnet publish App.csproj -r win-arm64\n')
        self.assertIn('PlatformTarget is fixed to x64', render_check(self.check()))
        self.write('App.csproj', csproj(modern))
        self.write('tool/Tool.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net9.0</TargetFramework>']))
        self.assertEqual(self.check()['route'], 'publish')
        for command in ('dotnet publish tool/Tool.csproj -r win-arm64', 'dotnet publish ./tool -r win-arm64', 'Remove-Item out/win-arm64 # dotnet', 'dotnet publish App.csproj -r win-x64 # win-arm64 fails'):
            self.write('.github/workflows/build.yml', f'jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - name: Build win-arm64 app\n        run: {command}\n')
            self.assertEqual(self.check()['route'], 'add-target', command)
        self.write('build/Tool.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net9.0</TargetFramework>']))
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: dotnet build -r win-arm64\n')
        self.assertEqual(check(str(self.root), app='App.csproj')['route'], 'publish')

    def test_long_script_lines_are_read_quickly(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net48</TargetFramework>']))
        self.write('build.ps1', f"$icon = '{'iVBORw0KGgo/+x64' * 12000}'\n{'-x64' * 20000}\nInvoke-WebRequest https://example.com/codec-x64.zip\n")
        start = time.monotonic()
        self.assertIn('x64-download', self.codes())
        self.assertLess(time.monotonic() - start, 5)

    def test_long_conditions_are_read_quickly(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net48</TargetFramework>', f"<A Condition=\"'|{' ' * 60000}x\">1</A>"]))
        start = time.monotonic()
        self.check()
        self.assertLess(time.monotonic() - start, 5)

    def test_suggest_needs_a_local_folder(self):
        with self.assertRaisesRegex(ValueError, 'Clone the repository'):
            suggest('owner/repository')

    def test_an_unknown_manifest_leaves_the_result_open(self):
        # two.manifest is used only when the build sets Other, so nobody can tell from the files which one applies.
        extra = "  <PropertyGroup Condition=\"'$(Other)' == '1'\">\n    <ApplicationManifest>two.manifest</ApplicationManifest>\n  </PropertyGroup>\n"
        for name in ('one', 'two'):
            self.write(f'{name}.manifest', '<assembly xmlns="urn:schemas-microsoft-com:asm.v1">\n</assembly>\n')
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net48</TargetFramework>', '<ApplicationManifest>one.manifest</ApplicationManifest>',
                                         '<PreferNativeArm64>true</PreferNativeArm64>'], extra))
        self.assertIn('native-setting-unclear', self.codes('review'))

    def test_cpp_suggestion_lists_what_it_did_not_copy(self):
        def steps():
            return ' '.join(suggest(str(self.root))['steps'])
        self.write('Feature.props', '<Project><ItemDefinitionGroup Condition="\'$(Platform)\'==\'x64\'"><ClCompile><PreprocessorDefinitions>FAST</PreprocessorDefinitions></ClCompile></ItemDefinitionGroup></Project>')
        self.write('App.vcxproj', vcxproj('x64', body='  <Import Project="Feature.props" />\n  <ItemDefinitionGroup><PostBuildEvent><Command>copy app.exe ..\\dist</Command></PostBuildEvent></ItemDefinitionGroup>\n'))
        self.write('App.slnx', '<Solution><Configurations><Platform Name="x64" /></Configurations><Project Path="App.vcxproj" /></Solution>')
        text = steps()
        for expected in ('x64 settings in Feature.props', 'build events in App.vcxproj', 'ARM64 platform to App.slnx'):
            self.assertIn(expected, text)

    def test_cpp_suggestion_changes_a_slnx_solution(self):
        for name, platforms in (('App', ('x64', 'Win32')), ('Tool', ('Win32',)), ('AppTests', ('x64',))):
            self.write(f'{name}/{name}.vcxproj', vcxproj(*platforms))
        head = '<Solution>\n  <Configurations>\n    <Platform Name="x64" />\n    <Platform Name="x86" />\n  </Configurations>\n'
        for end in ('\n', '\r\n'):
            before = (head + '  <Project Path="App/App.vcxproj" />\n  <Project Path="AppTests\\AppTests.vcxproj">\n    <BuildType Project="Release" />\n  </Project>\n'
                      '  <Project Path="Tool/Tool.vcxproj">\n    <Platform Solution="*|x64" Project="Win32" />\n  </Project>\n'
                      '  <Project Path="Net/Net.csproj">\n    <Platform Solution="*|x64" Project="x64" />\n  </Project>\n</Solution>\n').replace('\n', end)
            self.write('App.slnx', '')
            (self.root / 'App.slnx').write_bytes(before.encode())
            result = suggest(str(self.root), 'App/App.vcxproj')
            added = [line[1:].strip() for line in result['diff'].split('+++ b/App.slnx')[1].splitlines() if line.startswith('+')]
            self.assertEqual(added, ['<Platform Name="ARM64" />', '<Build Solution="*|ARM64" Project="false" />', '<Platform Solution="*|ARM64" Project="Win32" />',
                                     '<Build Solution="*|ARM64" Project="false" />', '<Platform Solution="*|ARM64" Project="x64" />'])
            self.assertNotIn('\n-', result['diff'].split('+++ b/App.slnx')[1])
            self.assertEqual(result['support'], 'preview')
            self.assertTrue(any('leaves out AppTests, Net for ARM64' in step for step in result['steps']), result['steps'])

    def test_newer_cpp_changes_are_in_preview(self):
        folder = "  <PropertyGroup Condition=\"'$(Platform)'=='x64'\">\n    <OutDir>{}\\</OutDir>\n  </PropertyGroup>\n"
        for name, support in (('Release64', 'preview'), ('x64', 'supported')):
            self.write('App.vcxproj', vcxproj('x64', body=folder.format(name)))
            result = suggest(str(self.root))
            self.assertEqual((result['support'], 'ARM64\\</OutDir>' in result['diff']), (support, True), name)
            self.assertNotIn('tested', result)

    def test_cpp_suggestion_leaves_an_unusual_slnx_alone(self):
        self.write('App.vcxproj', vcxproj('x64'))
        self.write('App.slnx', '<Solution>\n  <!-- by hand -->\n  <Configurations>\n    <Platform Name="x64" />\n  </Configurations>\n  <Project Path="App.vcxproj" />\n</Solution>\n')
        result = suggest(str(self.root))
        self.assertNotIn('App.slnx', result['diff'])
        self.assertTrue(any('ARM64 platform to App.slnx' in step for step in result['steps']))
    def test_cpp_suggestion_reports_other_conditions(self):
        self.write('App.vcxproj', vcxproj('x64', body='  <PropertyGroup Condition="\'$(PlatformTarget)\'==\'x64\'"><A>1</A></PropertyGroup>\n'))
        self.assertIn('x64 settings in App.vcxproj', ' '.join(suggest(str(self.root))['steps']))
        self.assertNotIn('stay the same', suggest(str(self.root))['effect'])

    def test_code_that_only_a_32_bit_or_excluded_build_uses(self):
        body = '  <ItemGroup><MASM Include="hook.asm">{}</MASM></ItemGroup>\n'
        self.write('App.vcxproj', vcxproj('Win32', 'x64', body=body.format(f'<ExcludedFromBuild Condition="{PLATFORM.format("x64")}">true</ExcludedFromBuild>')))
        self.assertEqual(self.codes('blocker'), [])
        self.write('App.vcxproj', vcxproj('Win32', 'x64', body=body.format(f'<ExcludedFromBuild Condition="{PLATFORM.format("Win32")}">true</ExcludedFromBuild>')))
        self.assertEqual(self.codes('blocker'), ['x64-assembly'])
        self.write('App.vcxproj', vcxproj('Win32', 'x64'))
        for text, blocked in (('#ifndef _WIN64\n__asm nop\n#endif\n', False), ('#ifdef _WIN64\nf();\n#else\n__asm nop\n#endif\n', False), ('#if !defined(_WIN64)\n#if A\n__asm nop\n#endif\n#endif\n', False),
                              ('#ifdef _WIN64\n__readgsqword(0x60);\n#endif\n', True), ('#ifndef _WIN64\n#else\n__readgsqword(0x60);\n#endif\n', True), ('#ifndef _WIN64\n#endif\n__asm nop\n', True)):
            self.write('main.cpp', text)
            self.assertEqual(self.codes('blocker'), ['x86-code'] if blocked else [], text)

    def test_cpp_suggestion_refuses_an_x64_build_step(self):
        # A second target with the same name would silently replace the x64 one.
        self.write('App.vcxproj', vcxproj('x64', body=f'  <Target Name="Sign" Condition="{PLATFORM.format("x64")}"><Message Text="a" /></Target>\n'))
        with self.assertRaisesRegex(ValueError, 'runs only for x64'):
            suggest(str(self.root))

    def test_cpp_suggestion_drops_x64_only_values_and_warns_about_old_toolsets(self):
        body = (f'  <PropertyGroup Condition="{PLATFORM.format("x64")}">\n    <PlatformToolset>v141_xp</PlatformToolset>\n    <VcpkgTriplet>x64-windows-static</VcpkgTriplet>\n  </PropertyGroup>\n'
                f'  <ItemDefinitionGroup Condition="{PLATFORM.format("x64")}">\n    <Midl>\n      <TargetEnvironment>X64</TargetEnvironment>\n    </Midl>\n  </ItemDefinitionGroup>\n')
        self.write('App.vcxproj', vcxproj('x64', body=body))
        self.assertIn('old-toolset', self.codes('review'))
        self.assertTrue(any('v141_xp' in step for step in suggest(str(self.root))['steps']))
        self.apply()
        changed = (self.root / 'App.vcxproj').read_text()
        self.assertEqual((changed.count('TargetEnvironment>X64'), changed.count('>arm64-windows-static<')), (1, 1))

    def test_x86_names_in_comments_and_strings_are_not_code(self):
        self.write('App.vcxproj', vcxproj('x64'))
        self.write('main.cpp', '// __asm int 3\n/* _mm_loadu_si128(p)\n*/\nconst char *k = "__asm __assume";\n')
        self.assertEqual(self.codes('blocker'), [])
        self.write('fast_sse.h', '#ifndef FAST_SSE_H\n#define FAST_SSE_H\n\n#include <emmintrin.h>\n#endif\n')
        found = self.check()['findings'][0]
        self.assertEqual((found['code'], found['level'], found['evidence'][0]['line']), ('x86-code', 'blocker', 4))
        self.write('fast_sse.h', '#ifdef ARCH_X86_64\n#include <emmintrin.h>\n#endif\n')
        self.assertEqual(self.codes('blocker'), [])

    # .NET

    def test_runtimes_without_arm64_need_a_retarget_first(self):
        for target, name in (('<TargetFrameworkVersion>v3.5</TargetFrameworkVersion>', '.NET Framework 3.5'), ('<TargetFramework>net20</TargetFramework>', '.NET Framework 2.0'),
                             ('<TargetFramework>netcoreapp3.1</TargetFramework>', '.NET Core 3.1')):
            with self.subTest(target=target):
                self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', target]))
                report = self.check()
                self.assertEqual((report['route'], report['findings'][0]['title']), ('runtime', f'{name} has no Windows Arm64 version'))
                with self.assertRaisesRegex(ValueError, 'no automatic change'):
                    suggest(str(self.root))
        for targets in ('net8.0-windows;netcoreapp3.1', 'net35;net48'):
            self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', f'<TargetFrameworks>{targets}</TargetFrameworks>']))
            self.assertNotEqual(self.check()['route'], 'runtime', targets)

    def test_other_systems_are_not_windows_targets(self):
        for identifiers, line in (('win-x64;osx-arm64;linux-arm64', ''), ('win-x64', 'dotnet publish -r osx-arm64 -p:Platform=arm64'), ('win-x64', 'pack --name app-darwin-arm64')):
            with self.subTest(identifiers=identifiers, line=line):
                self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>', f'<RuntimeIdentifiers>{identifiers}</RuntimeIdentifiers>']))
                self.write('.github/workflows/build.yml', f'jobs:\n  a:\n    steps:\n      - run: {line}\n')
                self.assertEqual(self.check()['route'], 'add-target')

    def test_framework_app_is_only_native_when_windows_reads_the_setting(self):
        properties = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>']
        # The .NET SDK turns an ARM64 platform or identifier into a native app. A fixed PlatformTarget or an older project type does not.
        for extra, sdk, route in ((['<Platforms>x64;ARM64</Platforms>'], True, 'publish'), (['<RuntimeIdentifiers>win-x64;win-arm64</RuntimeIdentifiers>'], True, 'publish'),
                                  (['<RuntimeIdentifiers>win-x64;win-arm64</RuntimeIdentifiers>', '<PlatformTarget>AnyCPU</PlatformTarget>'], True, 'setting'),
                                  (['<Platforms>x64;ARM64</Platforms>'], False, 'setting')):
            self.write('App.csproj', csproj([*properties, *extra], sdk=sdk))
            self.assertEqual(self.check()['route'], route, (extra, sdk))
        self.write('App.csproj', csproj([*properties, '<PlatformTarget>ARM64</PlatformTarget>']))
        self.assertEqual(self.check()['route'], 'publish')
        self.write('App.csproj', csproj([*properties, '<PreferNativeArm64>true</PreferNativeArm64>', '<Prefer32Bit>true</Prefer32Bit>']))
        self.assertEqual(self.codes('action'), ['native-setting-conflict'])
        self.write('App.csproj', csproj([*properties, '<ApplicationManifest>app.manifest</ApplicationManifest>', '<PreferNativeArm64>true</PreferNativeArm64>']))
        inside = '<supportedArchitectures xmlns="{}">amd64 arm64</supportedArchitectures>'
        for body, expected in ((inside.format('http://schemas.microsoft.com/SMI/2005/WindowsSettings'), ['native-setting-ignored']), ('', ['native-setting-ignored']),
                               (inside.format('http://schemas.microsoft.com/SMI/2024/WindowsSettings'), [])):
            self.write('app.manifest', '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">\n  <application xmlns="urn:schemas-microsoft-com:asm.v3">\n'
                       f'    <windowsSettings>\n      {body}\n    </windowsSettings>\n  </application>\n</assembly>\n')
            self.assertEqual(self.codes('action'), expected, body)

    def test_framework_suggestion_says_when_x64_pcs_change_too(self):
        properties = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>']
        self.write('App.csproj', csproj(properties))
        self.assertIn('x64 PCs run it as before', suggest(str(self.root))['effect'])
        self.write('App.csproj', csproj([*properties, '<Prefer32Bit>true</Prefer32Bit>']))
        self.assertIn('from 32-bit to 64-bit on x64 PCs', suggest(str(self.root))['effect'])
        self.assertIn('also becomes 64-bit on x64 PCs', render_check(self.check()))

    def test_framework_setting_must_reach_the_release(self):
        # File Converter: the project has an AnyCPU build, but its solution and installer only use x64.
        x64 = "  <PropertyGroup Condition=\"'$(Platform)' == 'x64'\">\n    <PlatformTarget>x64</PlatformTarget>\n  </PropertyGroup>\n"
        x64 = x64.replace('x64', 'AnyCPU') + x64
        app = ["<Platform Condition=\" '$(Platform)' == '' \">AnyCPU</Platform>", '<OutputType>WinExe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>']
        self.write('App/App.csproj', csproj(app, x64, sdk=False))
        self.write('App.sln', solution(('App\\App.csproj', '{1}')))
        report = self.check()
        self.assertEqual((report['route'], self.codes('action')), ('add-target', ['prefer-native-arm64', 'solution-without-anycpu']))
        self.assertIn('App.sln:', render_check(report))
        self.assertIn('Add Any CPU to the solution', suggest(str(self.root))['steps'][0])
        self.apply()
        self.assertEqual((self.check()['route'], self.codes('action')), ('add-target', ['solution-without-anycpu']))
        with self.assertRaisesRegex(ValueError, 'already on'):
            suggest(str(self.root))
        # The platform can keep the name x64 and still build AnyCPU, as our change to File Converter does.
        native = x64.replace('>x64<', '>AnyCPU<').replace('  </P', '    <Prefer32Bit>false</Prefer32Bit>\n    <PreferNativeArm64>true</PreferNativeArm64>\n  </P')
        self.write('App/App.csproj', csproj(app, native, sdk=False))
        self.assertEqual((self.check()['route'], self.codes('action')), ('publish', []))
        self.write('App/App.csproj', csproj(app, x64, sdk=False))
        for text in (solution(('App\\App.csproj', '{1}')).replace('Build.0 = Release|x64', 'Build.0 = Release|Any CPU'), solution(('Other.csproj', '{1}'))):
            self.write('App.sln', text)
            self.assertEqual((self.check()['route'], self.codes('action')), ('setting', ['prefer-native-arm64']))

    def test_framework_suggestion_refuses_what_the_build_would_reject(self):
        properties = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>']
        for extra, reason in (('<NoWin32Manifest>true</NoWin32Manifest>', 'NoWin32Manifest'), ("<Prefer32Bit Condition=\"'$(A)'==''\">true</Prefer32Bit>", 'its own condition')):
            self.write('App.csproj', csproj([*properties, extra]))
            with self.assertRaisesRegex(ValueError, reason):
                suggest(str(self.root))
            self.assertEqual('give the app a manifest' in render_check(self.check()).lower(), reason == 'NoWin32Manifest')
        debug = "  <PropertyGroup Condition=\"'$(Configuration)' == 'Debug'\">\n    <NoWin32Manifest>true</NoWin32Manifest>\n  </PropertyGroup>\n"
        self.refused('MSB9903', properties, debug)
        self.write('App.csproj', csproj([*properties, '<PreferNativeArm64>true</PreferNativeArm64>'], debug))
        self.assertEqual(self.check()['route'], 'publish')
        self.write('App.csproj', csproj([*properties, '<PreferNativeArm64>true</PreferNativeArm64>', '<NoWin32Manifest>true</NoWin32Manifest>']))
        self.assertEqual((self.check()['route'], self.codes('action')), ('setting', ['native-setting-conflict']))
        self.write('App.csproj', csproj(properties))
        self.write('Directory.Build.props', '<Project>\n  <PropertyGroup>\n    <Prefer32Bit>true</Prefer32Bit>\n  </PropertyGroup>\n</Project>\n')
        self.apply()
        self.assertIn('<Prefer32Bit>false</Prefer32Bit>', (self.root / 'App.csproj').read_text())

    def refused(self, reason, properties, items='', sdk=True):
        self.write('App.csproj', csproj(properties, items, sdk=sdk))
        with self.assertRaisesRegex(ValueError, reason):
            suggest(str(self.root))

    def test_framework_suggestion_is_proven_on_the_finished_project(self):
        app = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>']
        group = "  <PropertyGroup Condition=\"'$(Configuration)|$(Platform)' == '{}'\">\n    {}\n  </PropertyGroup>\n"
        self.refused('Win32Resource', [*app, '<Win32Resource>app.res</Win32Resource>'])
        # Only the debug build is AnyCPU.
        self.refused('names a processor', app, group.format('Release|AnyCPU', '<PlatformTarget>x86</PlatformTarget>') + group.format('Debug|AnyCPU', '<PlatformTarget>AnyCPU</PlatformTarget>'))
        self.refused('names a processor', app, '  <Choose><When Condition="true"><PropertyGroup><PlatformTarget>x64</PlatformTarget></PropertyGroup></When></Choose>\n')
        self.refused('cannot be proven', app, "  <PropertyGroup Condition=\"'$(Vendor)' == 'x'\"><PlatformTarget>x64</PlatformTarget></PropertyGroup>\n")
        self.refused('turned off again', app, '  <PropertyGroup><PreferNativeArm64>false</PreferNativeArm64></PropertyGroup>\n')
        self.write('Late.props', '<Project><PropertyGroup><Prefer32Bit>true</Prefer32Bit></PropertyGroup></Project>')
        self.refused('Late.props: turns on Prefer32Bit', app, '  <Import Project="Late.props" />\n')
        self.write('Directory.Build.targets', '<Project><PropertyGroup><PlatformTarget>x86</PlatformTarget></PropertyGroup></Project>')
        self.refused('names a processor', app)

    def test_framework_suggestion_edits_the_right_place(self):
        head = '<Project Sdk="Microsoft.NET.Sdk">\n  <!-- <OutputType>Exe</OutputType> -->\n'
        self.write('App.csproj', head + '  <PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net48</TargetFramework></PropertyGroup>\n</Project>\n')
        self.apply()
        self.assertIn('<OutputType>Exe</OutputType>\n  <PreferNativeArm64>true</PreferNativeArm64><TargetFramework>', (self.root / 'App.csproj').read_text())
        self.assertEqual(self.check()['route'], 'publish')
        # Each configuration can have its own manifest.
        manifest = '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">\n</assembly>\n'
        group = "  <PropertyGroup Condition=\"'$(Configuration)|$(Platform)' == '{0}|AnyCPU'\">\n    <ApplicationManifest>{0}.manifest</ApplicationManifest>\n  </PropertyGroup>\n"
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net48</TargetFramework>'], group.format('Debug') + group.format('Release')))
        for name in ('Debug', 'Release'):
            self.write(f'{name}.manifest', manifest)
        self.apply()
        self.assertTrue(all('supportedArchitectures' in (self.root / f'{name}.manifest').read_text() for name in ('Debug', 'Release')))

    def test_framework_suggestion_keeps_mixed_line_endings(self):
        text = csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net48</TargetFramework>'])
        for mixed in (text.replace('\n', '\r\n', 1), text.replace('\n', '\r\n').replace('\r\n', '\n', 1), text.replace('\n', '\r\n')):
            self.write('App.csproj', mixed)
            self.assertEqual([line for line in suggest(str(self.root))['diff'].splitlines()[3:] if line.startswith('-')], [])
            self.apply()

    def test_framework_settings_are_read_for_the_release(self):
        app = ['<OutputType>WinExe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>']
        group = "  <PropertyGroup Condition=\"'$(Configuration)|$(Platform)' == '{}|AnyCPU'\">\n    {}\n  </PropertyGroup>\n"
        self.write('App.csproj', csproj(app, group.format('Release', '') + group.format('Debug', '<PreferNativeArm64>true</PreferNativeArm64>'), sdk=False))
        self.assertEqual(self.codes('action'), ['prefer-native-arm64'])
        # Turning it off for debug builds says nothing about the release.
        self.write('App.csproj', csproj(app, group.format('Release', '') + group.format('Debug', '<Prefer32Bit>false</Prefer32Bit>'), sdk=False))
        self.assertIn('also becomes 64-bit on x64 PCs', render_check(self.check()))
        self.assertIn('from 32-bit to 64-bit', suggest(str(self.root))['effect'])
        # .NET Framework 4.0 has no Prefer32Bit, so those apps are 64-bit already.
        self.write('App.csproj', csproj(app, sdk=False).replace('v4.8', 'v4.0'))
        self.assertIn('x64 PCs run it as before', suggest(str(self.root))['effect'])
        # The manifest opts in, but the app is still built as 32-bit.
        self.write('app.manifest', '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0"><application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>'
                   '<supportedArchitectures xmlns="http://schemas.microsoft.com/SMI/2024/WindowsSettings">amd64 arm64</supportedArchitectures></windowsSettings></application></assembly>')
        self.write('App.csproj', csproj([*app, '<ApplicationManifest>app.manifest</ApplicationManifest>'], sdk=False))
        self.assertEqual(self.codes('action'), ['native-setting-conflict'])
        self.apply()
        self.assertEqual(self.check()['route'], 'publish')

    def test_packages_that_turn_a_framework_app_into_x86(self):
        app = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>']
        items = '  <ItemGroup><PackageReference Include="Newtonsoft.Json" Version="13.0.3" /></ItemGroup>\n'
        self.write('App.csproj', csproj(app, items))
        self.assertEqual(self.codes('review'), ['package-can-force-x86'])
        self.assertTrue(any('is not x86' in step for step in suggest(str(self.root))['steps']))
        self.write('App.csproj', csproj([*app, '<PlatformTarget>AnyCPU</PlatformTarget>'], items))
        self.assertEqual(self.codes('review'), [])

    def test_modern_net_steps_that_would_fail(self):
        app = ['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0-windows</TargetFramework>']
        self.refused('names a processor', [*app, '<RuntimeIdentifiers>win-x64</RuntimeIdentifiers>', '<PlatformTarget>x64</PlatformTarget>'])
        self.write('App.csproj', csproj([app[0], '<TargetFrameworks>netstandard2.0;net8.0;net8.0-windows</TargetFrameworks>']))
        self.assertIn('dotnet publish -c Release -f net8.0-windows -r win-arm64', suggest(str(self.root))['steps'][0])
        self.assertIn('dotnet publish -f net8.0-windows -r win-arm64', render_check(self.check()))
        for listed in ('<RuntimeIdentifiers>win-x64;win-arm64</RuntimeIdentifiers>', '<Platforms>x64;ARM64</Platforms>'):
            self.write('App.csproj', csproj([*app, listed, '<PlatformTarget>x64</PlatformTarget>']))
            self.assertEqual((self.check()['route'], self.codes('action')), ('add-target', ['native-setting-conflict']), listed)

    def test_old_console_apps_can_still_be_published(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>netcoreapp3.1</TargetFramework>']))
        self.assertEqual((self.check()['route'], self.codes()), ('add-target', ['add-win-arm64', 'old-runtime']))
        self.assertIn('--self-contained', suggest(str(self.root))['steps'][0])

    def test_scripts_must_build_what_they_name(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0-windows</TargetFramework>']))
        job = 'jobs:\n  a:\n    runs-on: windows-latest\n    strategy:\n      matrix:\n'
        lines = {
            job + '        rid: [win-x64, win-arm64]\n': 'publish', job + '        include:\n          - rid: win-x64\n          - rid: win-arm64\n': 'publish',
            '      - run: dotnet publish -r win-arm64\n': 'publish', '      - run: if ($env:X) { dotnet publish -r win-arm64 }\n': 'publish',
            job + '        exclude:\n          - rid: win-arm64\n        other: 1\n': 'add-target', job + '        exclude:\n        - os: a\n          rid: win-arm64\n': 'add-target',
            "      - if: matrix.rid != 'win-arm64'\n        run: dotnet test\n": 'add-target', '      - run: Write-Host "win-arm64 is not supported yet"\n': 'add-target',
            'jobs:\n  a:\n    runs-on: macos-14\n    steps:\n      - run: dotnet build -p:Platform=arm64\n': 'add-target',
            'jobs:\n  a:\n    runs-on: macos-14\n    steps:\n      - run: dotnet build\n  b:\n    runs-on: windows-latest\n    steps:\n      - run: msbuild App.sln /p:Platform=ARM64\n': 'publish',
        }
        for text, route in lines.items():
            self.write('.github/workflows/build.yml', text)
            self.assertEqual(self.check()['route'], route, text)
        (self.root / '.github/workflows/build.yml').unlink()
        self.write('setup.ps1', '$tool = "win-arm64"\nInvoke-WebRequest "https://example.com/$tool.zip"\n')
        self.assertEqual(self.check()['route'], 'add-target')

    def test_packages_that_the_app_does_not_use(self):
        old = '  <ItemGroup><PackageReference Include="VideoLAN.LibVLC.Windows" Version="3.0.20" {}/></ItemGroup>\n'
        app = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net8.0-windows</TargetFramework>']
        self.write('App/App.csproj', csproj(app))
        self.write('Media/Media.csproj', csproj(['<TargetFramework>net8.0-windows</TargetFramework>'], old.format('')))
        self.assertEqual((self.check()['route'], self.codes('review')), ('add-target', ['package-too-old']))
        self.write('App/App.csproj', csproj(app, '  <ItemGroup><ProjectReference Include="..\\Media\\Media.csproj" /></ItemGroup>\n'))
        report = self.check()
        self.assertEqual((report['route'], report['smallest_change'], self.codes('blocker')), ('add-target', 'Add an Arm64 build target, and change 1 package', []))
        self.assertIn('package-too-old', self.codes('action'))
        self.write('Media/Media.csproj', csproj(['<TargetFramework>net8.0-windows</TargetFramework>'], old.format("Condition=\"'$(RuntimeIdentifier)' != 'win-arm64'\" ")))
        self.assertNotIn('package-too-old', self.codes('action'))

    def test_odd_property_layouts(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        self.write('Core/Core.csproj', csproj(['<TargetFramework>net8.0</TargetFramework>', '<PlatformTarget\n      Condition="true">x64</PlatformTarget>']))
        self.assertEqual(self.codes('review'), ['pinned-library'])
        # Only the extra x64 configuration names a processor. The AnyCPU build does not.
        group = "  <PropertyGroup Condition=\"'$(Configuration)|$(Platform)' == 'Release|{}'\">\n    <{}>\n  </PropertyGroup>\n"
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>'],
                                        group.format('AnyCPU', 'Prefer32Bit>false</Prefer32Bit') + group.format('x64', 'PlatformTarget>x64</PlatformTarget'), sdk=False))
        self.assertNotIn('PlatformTarget from', render_check(self.check()))

    def test_framework_app_needs_one_setting(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFrameworkVersion>v4.7.2</TargetFrameworkVersion>'], sdk=False))
        report = self.check()
        self.assertEqual((report['route'], report['app']['name']), ('setting', '.NET Framework (v4.7.2)'))
        self.assertIn('Prefer32Bit to false, PreferNativeArm64 to true', render_check(report))
        self.apply()
        text = (self.root / 'App.csproj').read_text()
        self.assertIn('    <Prefer32Bit>false</Prefer32Bit>\n    <PreferNativeArm64>true</PreferNativeArm64>\n', text)
        self.assertEqual(self.check()['route'], 'publish')

    def test_only_the_anycpu_configuration_changes(self):
        group = ''.join(f"  <PropertyGroup Condition=\"'$(Configuration)|$(Platform)' == '{name}|{{0}}'\">\n    <PlatformTarget>{{0}}</PlatformTarget>\n"
                        "    <Prefer32Bit>true</Prefer32Bit>\n  </PropertyGroup>\n" for name in ('Debug', 'Release'))
        properties = ["<Platform Condition=\" '$(Platform)' == '' \">AnyCPU</Platform>", '<OutputType>WinExe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>']
        self.write('App.csproj', csproj(properties, group.format('AnyCPU').replace('    <Prefer32Bit>true</Prefer32Bit>\n', '') + group.format('x86'), sdk=False))
        self.assertIn('Prefer32Bit to false, PreferNativeArm64 to true', render_check(self.check()))
        self.assertIn('Release the AnyCPU build. The x86 build will still run emulated.', suggest(str(self.root))['steps'])
        self.apply()
        text = (self.root / 'App.csproj').read_text()
        self.assertEqual((text.count('<Prefer32Bit>false'), text.count('<Prefer32Bit>true')), (1, 2))
        # MSBuild stops with MSB9902 if the x86 build gets both settings.
        self.assertIn("<PreferNativeArm64 Condition=\"'$(Platform)' == 'AnyCPU'\">true</PreferNativeArm64>", text)
        self.assertEqual(self.check()['route'], 'publish')
        with self.assertRaisesRegex(ValueError, 'already targets Arm64'):
            suggest(str(self.root))
        self.write('App.csproj', csproj(properties, group.format('AnyCPU') + group.format('x86'), sdk=False))
        self.apply()
        text = (self.root / 'App.csproj').read_text()
        self.assertEqual((text.count('<Prefer32Bit>false'), text.count('<Prefer32Bit>true')), (3, 2))

    def test_framework_app_with_its_own_manifest(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>',
                                         '<ApplicationManifest>app.manifest</ApplicationManifest>']))
        manifest = ('<assembly xmlns="urn:schemas-microsoft-com:asm.v1">\n  <!-- <windowsSettings> -->\n'
                    '  <application xmlns="urn:schemas-microsoft-com:asm.v3">\n    <windowsSettings>\n    </windowsSettings>\n  </application>\n</assembly>\n')
        self.write('app.manifest', manifest)
        self.apply()
        self.assertNotIn('PreferNativeArm64', (self.root / 'App.csproj').read_text())
        changed = (self.root / 'app.manifest').read_text()
        self.assertEqual(changed.count('supportedArchitectures'), 2)
        self.assertEqual(self.check()['route'], 'publish')

    def test_framework_app_pinned_to_x86_is_left_to_a_person(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net472</TargetFramework>', '<PlatformTarget>x86</PlatformTarget>']))
        self.assertIn('PlatformTarget from x86 to AnyCPU', render_check(self.check()))
        with self.assertRaisesRegex(ValueError, 'names a processor'):
            suggest(str(self.root))

    def test_modern_net(self):
        self.write('src/App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<UseWPF>true</UseWPF>', '<RuntimeIdentifiers>win-x64;win-x86</RuntimeIdentifiers>']))
        self.write('Directory.Build.props', '<Project>\n  <PropertyGroup>\n    <TargetFramework>net9.0-windows</TargetFramework>\n  </PropertyGroup>\n</Project>\n')
        report = self.check()
        self.assertEqual((report['route'], report['app']['name']), ('add-target', '.NET (WPF, net9.0-windows)'))
        self.apply()
        self.assertIn('win-x64;win-x86;win-arm64', (self.root / 'src/App.csproj').read_text())
        self.assertEqual(self.check()['route'], 'publish')

    def test_imported_net_properties(self):
        self.write('Common.props', '<Project><PropertyGroup><TargetFramework>net48</TargetFramework></PropertyGroup></Project>')
        self.write('src/App.csproj', '<Project Sdk="Microsoft.NET.Sdk"><Import Project="..\\Common.props" /><PropertyGroup><OutputType>WinExe</OutputType></PropertyGroup></Project>')
        self.assertEqual((self.check()['route'], self.check()['app']['name']), ('setting', '.NET Framework (net48)'))

    def test_modern_net_without_identifiers_needs_no_project_change(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        result = suggest(str(self.root))
        self.assertEqual(result['diff'], '')
        self.assertIn('dotnet publish -c Release -r win-arm64', result['steps'][0])
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            self.assertEqual(main(['suggest', str(self.root), '--format', 'patch']), 1)
        self.assertEqual(output.getvalue(), '')

    def test_packages_without_arm64(self):
        items = ('  <ItemGroup>\n    <PackageReference Include="VideoLAN.LibVLC.Windows" Version="{}" />\n'
                 '    <PackageReference Include="Microsoft.Win32.SystemEvents" Version="9.0.0" />\n  </ItemGroup>\n')
        properties = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>']
        self.write('App.csproj', csproj(properties, items.format('3.0.20')))
        self.assertEqual((self.check()['route'], self.codes('blocker')), ('add-target', []))
        self.assertIn('package-too-old', self.codes('action'))
        self.assertIn('Make the package changes listed above', suggest(str(self.root))['steps'][0])
        self.write('App.csproj', csproj(properties, items.format('3.0.23.1')))
        self.assertNotIn('package-too-old', self.codes())
        self.write('App.csproj', csproj(properties, '  <ItemGroup><PackageReference Include="Magick.NET-Q16-x64" Version="14.0.0" /></ItemGroup>\n'))
        self.assertEqual(self.codes('blocker'), ['x64-only-package'])

    def test_packages_with_arm64_files_only_in_some_versions(self):
        for package, version, codes in (('SharpSevenZip', '2.0.135', ['package-too-old']), ('SharpSevenZip', '2.0.137', []), ('ppy.SDL2-CS', '1.0.82', ['package-without-arm64']),
                                        ('ppy.SDL2-CS', '1.0.200-alpha', ['package-without-arm64']), ('ppy.SDL2-CS', '1.0.741-alpha', [])):
            self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>'],
                                            f'  <ItemGroup><PackageReference Include="{package}" Version="{version}" /></ItemGroup>\n'))
            found = [item for item in self.check()['findings'] if item['needs'] == 'dependency']
            self.assertEqual([item['code'] for item in found], codes, (package, version))
            self.assertEqual('from 1.0.256-alpha on' in str(found), 'package-without-arm64' in codes)

    def test_anycpu_libraries_in_the_repository_are_not_a_problem(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        self.write('lib/managed.dll', make_pe('x86', clr=1))
        self.write('bin/Release/App.exe', make_pe('x64'))
        self.assertNotIn('bundled-binary', self.codes())
        self.write('lib/native.dll', make_pe('x64'))
        found = [item for item in self.check()['findings'] if item['code'] == 'bundled-binary'][0]
        self.assertEqual([(item['path'], item['excerpt']) for item in found['evidence']], [('lib/native.dll', 'x64')])

    def test_packages_for_framework_apps(self):
        for package, version in (('CefSharp.Wpf', '120.1.80'), ('System.Data.SQLite', '1.0.119')):
            self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>'],
                                            f'  <ItemGroup><PackageReference Include="{package}" Version="{version}" /></ItemGroup>\n'))
            self.assertIn('package-too-old', self.codes('action'), package)
            with self.assertRaisesRegex(ValueError, 'The app works today because it runs emulated'):
                suggest(str(self.root))

    # Choosing the app

    def test_the_app_is_chosen_over_its_helpers(self):
        app = csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>'])
        for name in ('src/Editor.Linux/Editor.Linux.csproj', 'src/Editor.Updater/Editor.Updater.csproj', 'src/EditorTests/EditorTests.csproj', 'src/Editor.Desktop/Editor.Desktop.csproj'):
            self.write(name, app)
        self.write('src/Phone/Phone.csproj', app.replace('net8.0', 'net8.0-android'))
        report = self.check()
        self.assertEqual(report['app']['app'], 'src/Editor.Desktop/Editor.Desktop.csproj')
        self.assertIn('choose with --app', render_check(report))
        self.assertEqual(check(str(self.root), 'src/Editor.Linux/Editor.Linux.csproj')['app']['app'], 'src/Editor.Linux/Editor.Linux.csproj')
        with self.assertRaisesRegex(ValueError, 'not an app'):
            check(str(self.root), 'src/None.csproj')

    def test_the_repository_name_points_to_the_app(self):
        for name in ('Expander', 'Mount', 'Formatter'):
            text = vcxproj('x64')
            self.write(f'src/{name}/{name}.vcxproj', text.replace('</Project>', '<PropertyGroup><TargetName>Vault</TargetName></PropertyGroup></Project>') if name == 'Mount' else text)
        source = LocalSource(self.root)
        source.label = 'owner/Vault'
        self.assertEqual(check_source(source)['app']['app'], 'src/Mount/Mount.vcxproj')

    def test_own_apps_in_a_packages_folder_are_found(self):
        self.write('packages/desktop/src-tauri/Cargo.toml', '[package]\nname = "demo"\nversion = "1.0.0"\n')
        self.write('packages/desktop/src-tauri/src/main.rs', '')
        self.write('packages/desktop/src-tauri/tauri.conf.json', '{}')
        self.write('packages/Old.Library.1.2.3/tools/Old.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        report = self.check()
        self.assertEqual((report['app']['name'], [item['app'] for item in report['technologies'] if item['id'] == 'dotnet']), ('Tauri (Rust)', [None]))

    def test_electron_stays_the_app_beside_a_larger_backend(self):
        self.write('package.json', '{"name": "demo", "devDependencies": {"electron": "45.0.0", "electron-builder": "26.0.0"}}')
        self.write('backend/Backend.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        for number in range(30):
            self.write(f'backend/File{number}.cs', '')
        self.assertEqual(self.check()['app']['id'], 'electron')

    def test_electron_stays_the_app_beside_a_large_engine(self):
        self.write('apps/desktop/package.json', '{"name": "demo", "devDependencies": {"electron": "45.0.0", "electron-builder": "26.0.0"}}')
        self.write('Engine.vcxproj', vcxproj('x64'))
        for number in range(80):
            self.write(f'src/file{number}.cpp', '')
        self.assertEqual(self.check()['app']['id'], 'electron')

    def test_an_app_in_an_example_folder_can_be_changed(self):
        self.write('docs/App.vcxproj', vcxproj('x64'))
        self.assertIn('docs/App.vcxproj', suggest(str(self.root))['diff'])

    def test_app_path_is_matched_like_windows_does(self):
        for name in ('A/A.csproj', 'B/B.csproj'):
            self.write(name, csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        for path in ('./B/B.csproj', 'b\\b.csproj', 'A/../B/B.csproj'):
            self.assertEqual(check(str(self.root), path)['app']['app'], 'B/B.csproj', path)

    def test_a_setup_program_is_not_the_app(self):
        app = csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net8.0-windows</TargetFramework>'])
        self.write('Player.App/Player.App.csproj', app)
        self.write('PlayerInstaller/PlayerInstaller.csproj', app)
        self.write('build.ps1', 'msbuild PlayerInstaller\\PlayerInstaller.csproj\n')
        self.assertEqual(self.check()['app']['app'], 'Player.App/Player.App.csproj')

    # Rust, CMake and Python

    def test_rust_programs_and_documentation_targets(self):
        self.write('Cargo.toml', '[package]\nname = "demo"\nversion = "1.0.0"\n[package.metadata.docs.rs]\ntargets = ["aarch64-pc-windows-msvc"]\n')
        self.write('src/bin/demo.rs', 'fn main() {}\n')
        self.assertEqual(self.check()['route'], 'add-target')
        self.write('Cargo.toml', '[package]\nname = "demo"\nversion = "1.0.0"\n[workspace.metadata.dist]\ntargets = ["aarch64-pc-windows-msvc"]\n')
        self.assertEqual(self.check()['route'], 'publish')

    def test_python_requirements_for_other_systems(self):
        self.write('app.py', 'print(1)\n')
        self.write('requirements.txt', 'pyinstaller\npyaudio; sys_platform == "linux"\nPyQt5; sys_platform != "win32"\n')
        self.assertEqual(self.codes(), ['build-on-arm'])

    def test_rust(self):
        self.write('Cargo.toml', '[package]\nname = "demo"\nversion = "1.0.0"\n')
        self.write('src/main.rs', 'fn main() {}\n')
        self.write('.github/workflows/release.yml', 'jobs:\n  x:\n    - target: x86_64-pc-windows-msvc\n')
        self.assertEqual((self.check()['route'], self.codes()), ('add-target', ['add-rust-target']))
        self.write('Cargo.lock', '[[package]]\nname = "ring"\nversion = "0.16.20"\n')
        self.assertEqual((self.check()['route'], self.codes('action')), ('add-target', ['add-rust-target', 'package-too-old']))
        self.write('.github/workflows/release.yml', '    - target: aarch64-pc-windows-msvc\n')
        self.assertEqual(self.check()['route'], 'publish')
        with self.assertRaisesRegex(ValueError, 'already builds for Windows Arm64'):
            suggest(str(self.root))

    def test_library_is_not_an_app(self):
        self.write('Cargo.toml', '[package]\nname = "demo"\nversion = "1.0.0"\n')
        self.write('src/lib.rs', '')
        report = self.check()
        self.assertEqual((report['route'], report['app']), ('unknown', None))
        self.assertIn('no Windows app project', render_check(report))

    def test_cmake(self):
        self.write('CMakeLists.txt', 'project(demo)\nadd_executable(editor main.cpp)\n')
        self.write('main.cpp', 'int main(){}\n')
        self.write('.github/workflows/build.yml', 'run: cmake -B build -A x64\n')
        self.assertEqual((self.check()['route'], self.codes()), ('add-target', ['add-arm64-generator']))
        self.write('.github/workflows/build.yml', 'run: cmake -B build -A ARM64\n')
        self.assertEqual(self.check()['route'], 'publish')

    def test_python(self):
        self.write('app.py', 'print(1)\n')
        self.write('requirements.txt', 'requests==2.0\nPyQt5>=5.15\npyinstaller\n')
        self.assertEqual((self.check()['route'], self.codes()), ('dependency', ['wheel-without-arm64', 'build-on-arm']))

    # Shared rules

    def test_inno_setup_that_refuses_arm(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        for value, expected in (('x64', True), ('x64os', True), ('x64compatible', False), ('x64 arm64', False), ('{#Arch}', False)):
            self.write('setup.iss', f'[Setup]\nArchitecturesAllowed={value}\n')
            self.assertEqual('installer-refuses-arm' in self.codes(), expected, value)

    def test_build_files_of_a_bundled_library_do_not_count(self):
        self.write('CMakeLists.txt', 'project(app)\nadd_executable(app WIN32 main.c)\n')
        self.write('main.c', 'int main(void) { return 0; }\n')
        self.write('vendor/png/.appveyor.yml', 'build_script:\n  - cmake -A ARM64 .\n')
        self.assertFalse(self.check()['targets'])
        self.write('.appveyor.yml', 'build_script:\n  - cmake -A ARM64 .\n')
        self.assertTrue(self.check()['targets'])

    def test_many_files_are_read_at_once(self):
        for number in range(60):
            self.write(f'src/{number}.txt', str(number))
        source = LocalSource(self.root)
        source.prefetch(source.files + ['missing.txt'])
        self.assertEqual(len(source.cache), 60)
        self.assertEqual(source.read('src/7.txt'), '7')

    def test_installer_that_lists_x64_files(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        self.write('Setup/Product.wxs', '<File Source="$(var.Out)Magick.Native-Q16-x64.dll" />\n<File Source="App.exe" />\n')
        self.assertEqual(self.codes('review'), ['installer-x64-files'])
        self.write('Setup/Product.wxs', '<File Source="App.exe" Platform="x64" />\n')
        self.assertEqual(self.codes('review'), [])

    def test_installer_with_rules_only_for_x64(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        rule = '<?if $(var.Platform) = "x64" ?>\n<?define Folder = "ProgramFiles64Folder" ?>\n<?else ?>\n<?define Folder = "ProgramFilesFolder" ?>\n<?endif ?>\n'
        package = '<Package>\n  <Identity Name="App" ProcessorArchitecture="{}" Version="1.0.0.0" />\n</Package>\n'
        for name, text, wanted in (('Setup/Setup.wxs', rule, True), ('Setup/Setup.wxs', rule + '<?if $(var.Platform) = "arm64" ?>\n<?endif ?>\n', False),
                                   ('Setup/Setup.wxs', '<!-- <?if $(var.Platform) = "x64" ?> -->\n', False), ('Setup/v4.wxs', '<?if $(sys.BUILDARCH) = x64 ?>\n<?endif ?>\n', True),
                                   ('Setup/AppXManifest.xml.in', package.format('x64'), True), ('Setup/AppxManifest.xml', package.format('neutral'), False),
                                   ('third_party/tool/Setup.wxs', rule, False)):
            with self.subTest(name=name, text=text):
                self.write(name, text)
                self.assertEqual('installer-x64-rules' in self.codes('review'), wanted)
                (self.root / name).unlink()

    def test_driver_without_arm64(self):
        self.write('App.vcxproj', vcxproj('x64'))
        self.write('driver/tap.inf', '[Manufacturer]\n%A%=B,NTamd64\n[Files]\ntap.sys\n')
        # It may only point to a driver that Windows already has.
        self.assertEqual((self.check()['route'], self.codes('review')), ('add-target', ['driver-package']))
        self.write('driver/tap.vcxproj', vcxproj('x64').replace('Application', 'Driver'))
        self.assertEqual((self.check()['route'], self.codes('blocker')), ('code', ['kernel-driver']))

    def test_release_decides_even_when_the_source_does_not_show_it(self):
        self.write('App.vcxproj', vcxproj('x64'))
        source = LocalSource(self.root)
        source.release = {'tag_name': 'v1', 'assets': [{'name': 'app-arm64.zip'}]}
        report = check_source(source)
        self.assertEqual((report['route'], report['findings']), ('already-shipping', []))
        source.release['assets'].append({'name': 'app-macos-x64.zip'})
        self.assertEqual(check_source(source)['release']['state'], 'no-windows-download')

    def test_hostile_files_are_read_quickly(self):
        files = {'App.csproj': '<Import ' * 100_000, 'packages.config': '<package ' * 50_000, 'CMakeLists.txt': '\n' * 200_000, 'Deep.vcxproj': '<a>' * 100_000}
        for name, text in files.items():
            self.write(name, text)
        started = time.monotonic()
        self.assertEqual(self.check()['route'], 'unknown')
        self.assertLess(time.monotonic() - started, 10)
        for name in files:
            (self.root / name).unlink()
        space = ' ' * 200_000
        self.write('driver.inf', 'NTamd64\n' + 'a' * 200_000)
        self.write('App.vcxproj', vcxproj('x64', settings=f'<Link>{space}</Link>'))
        self.write('App.sln', solution(('App.vcxproj', '{1}')) + space + 'x\n' + '\t\t{1}.Release|x64.Build.0 =' + space + 'x\n')
        self.write('Bad.csproj', '<Project><PropertyGroup><A>1</A>' + '<A>$(A)$(A)$(A)$(A)</A>' * 30_000 + '</PropertyGroup></Project>')
        started = time.monotonic()
        suggest(str(self.root))
        self.assertLess(time.monotonic() - started, 10)
        self.write('package.json', '[' * 200_000)
        with redirect_stderr(io.StringIO()) as error:
            self.assertEqual(main(['check', str(self.root)]), 1)
        self.assertIn('nested too deeply', error.getvalue())

    def test_suggestion_cannot_control_the_terminal(self):
        self.write('App.vcxproj', vcxproj('x64'))
        self.write('App.sln', '# \x1b]0;owned\x07\n' + solution(('App.vcxproj', '{1}')))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['suggest', str(self.root)]), 0)
        self.assertNotIn('\x1b', output.getvalue())

    def test_old_line_endings(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']).replace('\n', '\r'))
        self.assertIn('<TargetFramework>', self.check()['findings'][0]['evidence'][0]['excerpt'])

    def test_unreadable_project_files_do_not_stop_the_check(self):
        self.write('App.csproj', '<Project><PropertyGroup>')
        self.write('Bad.vcxproj', '<!DOCTYPE x [<!ENTITY a "b">]><Project/>')
        self.write('Cargo.toml', 'not = [toml')
        self.assertEqual(self.check()['route'], 'unknown')


    # Go, and C++ with other build systems

    def test_go(self):
        self.write('go.mod', 'module example.com/sample\n')
        self.write('cmd/helper/main.go', 'package main\n')
        self.write('cmd/widget/widget.go', '// Package main is the app.\npackage main\n')
        self.write('cmd/widget/help.go', 'package main\n')
        self.write('internal/main.go', 'package internal\n')
        report = self.check()
        self.assertEqual((report['route'], report['app']['app'], report['other_apps']), ('add-target', 'cmd/widget/widget.go', ['cmd/helper/main.go']))
        for text, route in (('builds:\n  - goos: [windows, linux]\n    goarch: [amd64, arm64]\n', 'publish'), ('builds:\n  - goos: [windows]\n    goarch: [amd64]\n', 'add-target'),
                            ('builds:\n  - main: ./cmd/widget\n', 'publish'), ('builds:\n  - goos: [linux, darwin]\n', 'add-target'),
                            ('builds:\n  - targets:\n      - windows_amd64\n      - linux_arm64\n', 'add-target'), ('builds:\n  - targets:\n      - windows_arm64\n', 'publish'), ('builds:\n  - skip: true\n', 'add-target'),
                            ('builds:\n  - id: linux\n    goos:\n      - linux\n    goarch:\n      - arm64\n  - id: windows\n    goos:\n      - windows\n    goarch:\n      - amd64\n', 'add-target'),
                            ('builds:\n  - goos: [windows, linux]\n    goarch: [amd64, arm64]\n    ignore:\n      - goos: windows\n        goarch: arm64\n', 'add-target')):
            self.write('.goreleaser.yml', text)
            self.assertEqual(self.check()['route'], route, text)
        (self.root / '.goreleaser.yml').unlink()
        self.write('Makefile', 'release:\n\tGOOS=windows GOARCH=arm64 go build ./cmd/widget\n')
        self.assertEqual(self.check()['route'], 'publish')
        self.write('build.bat', 'set GOOS=windows&& set GOARCH=arm64&& go build ./cmd/widget\n')
        self.assertEqual(self.check()['route'], 'publish')
        (self.root / 'build.bat').unlink()
        self.write('Makefile', 'release:\n\tGOOS=windows GOARCH=amd64 go build ./cmd/widget && GOOS=darwin GOARCH=arm64 go build ./cmd/widget\n')
        self.assertEqual(self.check()['route'], 'add-target')
        self.write('Makefile', 'release:\n\tGOOS=windows GOARCH=arm64 go build ./cmd/widget\n')
        self.write('cmd/widget/native.go', 'package main\n\n// #include <a.h>\nimport "C"\n')
        self.assertIn('cgo', self.codes('review'))

    def test_cpp_with_other_build_systems(self):
        for name in ('main.cpp', 'window.cpp', 'window.h'):
            self.write(f'src/{name}', 'int x;\n')
        for name, text in (('app.pro', 'TEMPLATE = app\nSOURCES += src/main.cpp\n'), ('meson.build', "executable('app', 'src/main.cpp')\n"), ('premake5.lua', 'project "app"\n  kind "WindowedApp"\n')):
            self.write(name, text)
            report = self.check()
            self.assertEqual((report['route'], report['app']['app'], report['app']['support']), ('add-target', name, 'recognized'))
            self.assertIn('(recognized only)', render_check(report))
            (self.root / name).unlink()
        self.assertEqual(self.check()['route'], 'unknown')
        self.write('app.pro', 'TEMPLATE = app\n')
        self.write('.github/workflows/build.yml', 'jobs:\n  windows:\n    runs-on: windows-11-arm\n    steps:\n      - run: qmake && jom\n')
        self.assertEqual(self.check()['route'], 'publish')

    def test_jobs_on_windows_arm_runners(self):
        self.write('Cargo.toml', '[package]\nname = "app"\n')
        self.write('src/main.rs', '')
        job = 'jobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cargo clippy\n  arm:\n    runs-on: windows-11-arm\n    steps:\n      - run: %s\n'
        for command, route in (('cargo build --release', 'publish'), ('cargo build --target x86_64-pc-windows-msvc', 'add-target'), ('echo hello', 'add-target')):
            self.write('.github/workflows/build.yml', job % command)
            self.assertEqual(self.check()['route'], route)
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    strategy:\n      matrix:\n        os: [windows-latest, windows-11-arm]\n        exclude:\n          - os: windows-11-arm\n    steps:\n      - run: cargo build\n')
        self.assertEqual(self.check()['route'], 'publish')

    def test_tauri_part_of_a_larger_app(self):
        self.write('ui/Cargo.toml', '[package]\nname = "app-ui"\n')
        self.write('ui/src/main.rs', '')
        self.write('app/App.vcxproj', vcxproj('x64', 'ARM64'))
        self.write('app/main.cpp', '')
        self.write('app/window.cpp', '')
        for active, app in (('true', 'ui/Cargo.toml'), ('false', 'app/App.vcxproj')):
            self.write('ui/tauri.conf.json', '{"bundle": {"active": %s}}' % active)
            self.assertEqual(self.check()['app']['app'], app)

    # .NET apps and native DLLs

    def test_framework_version_with_dots(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net4.8</TargetFramework>']))
        self.assertEqual(self.check()['route'], 'setting')

    def test_native_library_that_the_code_loads(self):
        self.write('App/App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>'],
                                            '  <ItemGroup>\n    <ProjectReference Include="$(SourceFolder)/Core/Core.csproj" />\n  </ItemGroup>\n'))
        self.write('src/Core/Core.csproj', csproj(['<TargetFramework>net48</TargetFramework>']))
        self.write('src/Core/x64/engine.dll', make_pe('x64'))
        self.write('src/Core/Unused.dll', make_pe('x64'))
        self.assertEqual(self.check()['route'], 'setting')
        for code in ('[DllImport("engine")] static extern void Run();', 'const string Name = "engine.dll"; [LibraryImport(Name)] static partial void Run();', 'LoadLibrary(folder + "\\\\x64\\\\engine.dll");'):
            self.write('src/Core/Native.cs', code)
            report = self.check()
            self.assertEqual((report['route'], report['findings'][0]['code']), ('dependency', 'native-library'), code)
        self.assertIn('engine.dll', report['findings'][0]['title'])
        self.assertNotIn('Unused', report['findings'][0]['title'])
        self.write('src/Core/engineARM64.dll', make_pe('arm64'))
        self.assertEqual(self.check()['route'], 'setting')
        (self.root / 'src/Core/engineARM64.dll').unlink()
        self.write('src/Core/arm64/engine.dll', make_pe('arm64'))
        self.assertEqual(self.check()['route'], 'setting')
        (self.root / 'src/Core/arm64/engine.dll').unlink()
        self.write('src/Core/Native.cs', '// [DllImport("engine")] static extern void Run();')
        self.assertEqual(self.check()['route'], 'setting')

    def test_settings_from_outside_the_repository_are_not_guessed(self):
        self.write('App/App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>'], '  <Import Project="$(CompanyRoot)\\build\\common.props" />\n'))
        self.write('templates/new/build/common.props', '<Project><PropertyGroup><Company>x</Company></PropertyGroup></Project>')
        with self.assertRaisesRegex(ValueError, 'an imported file'):
            suggest(str(self.root))

    def test_app_that_only_runs_as_an_x64_process(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>']))
        guard = 'if (RuntimeInformation.ProcessArchitecture != Architecture.X64)\n{\n    throw new PlatformNotSupportedException();\n}\n'
        for code, level in ((guard + 'VirtualAlloc(size);', 'blocker'), (guard.replace('!=', 'is not') + 'VirtualAlloc(size);', 'blocker'),
                            # Without machine code of its own, it can be one optional part.
                            (guard, 'review'), ('// ' + guard.replace('\n', ''), None), (guard.replace('throw', 'return'), None),
                            (guard.replace('X64)', 'X64 && !arm)'), None), ('if (RuntimeInformation.ProcessArchitecture == Architecture.Arm64) return;\n' + guard, None)):
            self.write('NativeRunner.cs', code)
            report = self.check()
            self.assertEqual(([item['level'] for item in report['findings'] if item['code'] == 'x64-process-only'], report['route']), ([level] if level else [], 'code' if level == 'blocker' else 'add-target'), code)

    def test_sensor_library(self):
        self.write('App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>'],
                                        '  <ItemGroup>\n    <PackageReference Include="LibreHardwareMonitorLib" Version="0.9.6" />\n  </ItemGroup>\n'))
        for code, route in (('new Computer { IsGpuEnabled = true };', 'add-target'), ('// new Computer { IsCpuEnabled = true };', 'add-target'), ('new Computer { IsCpuEnabled = true };', 'dependency')):
            self.write('Sensors.cs', code)
            report = self.check()
            self.assertEqual((report['route'], self.codes().count('sensor-library')), (route, 1))
        self.assertEqual([item['path'] for item in report['findings'][0]['evidence']], ['App.csproj', 'Sensors.cs'])
        # A win-arm64 build that exists already would crash too.
        self.write('App.csproj', (self.root / 'App.csproj').read_text().replace('</TargetFramework>', '</TargetFramework><RuntimeIdentifiers>win-x64;win-arm64</RuntimeIdentifiers>'))
        self.assertEqual((self.check()['route'], self.codes('blocker')), ('publish', ['sensor-library']))

    def test_package_with_separate_arm64_files(self):
        items = '  <ItemGroup>\n    <PackageReference Include="OpenCvSharp4.runtime.win" Version="4.13.0" />\n%s  </ItemGroup>\n'
        app = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net9.0-windows</TargetFramework>']
        self.write('App.csproj', csproj(app, items % ''))
        self.assertEqual((self.check()['route'], self.codes('action')), ('add-target', ['add-win-arm64', 'separate-arm64-package']))
        self.write('App.csproj', csproj(app, items % '    <PackageReference Include="OpenCvSharp4.runtime.win-arm64" Version="4.13.0" />\n'))
        self.assertEqual(self.codes('action'), ['add-win-arm64'])


if __name__ == '__main__':
    unittest.main()
