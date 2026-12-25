import io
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
        for line in ('__asm { int 3 }', 'auto p = __readgsqword(0x60);', '__cpuid(info, 1);', 'context.Rip += 1;', 'ctx->Rsp = 0;'):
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
        # An ARM64 platform or identifier alone still gives an emulated .NET Framework app.
        self.write('App.csproj', csproj([*properties, '<Platforms>x64;ARM64</Platforms>', '<RuntimeIdentifiers>win-x64;win-arm64</RuntimeIdentifiers>']))
        self.assertEqual(self.check()['route'], 'setting')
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
        self.write('App/App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>'], sdk=False))
        self.write('App.sln', solution(('App\\App.csproj', '{1}')))
        report = self.check()
        self.assertEqual((report['route'], self.codes('action')), ('add-target', ['prefer-native-arm64', 'solution-without-anycpu']))
        self.assertIn('App.sln:', render_check(report))
        self.assertIn('Add Any CPU to the solution', suggest(str(self.root))['steps'][0])
        self.apply()
        self.assertEqual((self.check()['route'], self.codes('action')), ('add-target', ['solution-without-anycpu']))
        with self.assertRaisesRegex(ValueError, 'already on'):
            suggest(str(self.root))
        self.write('App/App.csproj', csproj(['<OutputType>WinExe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>'], sdk=False))
        for text in (solution(('App\\App.csproj', '{1}')).replace('Build.0 = Release|x64', 'Build.0 = Release|Any CPU'), solution(('Other.csproj', '{1}'))):
            self.write('App.sln', text)
            self.assertEqual((self.check()['route'], self.codes('action')), ('setting', ['prefer-native-arm64']))

    def test_framework_suggestion_refuses_what_the_build_would_reject(self):
        properties = ['<OutputType>WinExe</OutputType>', '<TargetFramework>net48</TargetFramework>']
        for extra, reason in (('<NoWin32Manifest>true</NoWin32Manifest>', 'NoWin32Manifest'), ("<Prefer32Bit Condition=\"'$(A)'==''\">true</Prefer32Bit>", 'its own condition')):
            self.write('App.csproj', csproj([*properties, extra]))
            with self.assertRaisesRegex(ValueError, reason):
                suggest(str(self.root))
        self.write('App.csproj', csproj(properties))
        self.write('Directory.Build.props', '<Project>\n  <PropertyGroup>\n    <Prefer32Bit>true</Prefer32Bit>\n  </PropertyGroup>\n</Project>\n')
        self.apply()
        self.assertIn('<Prefer32Bit>false</Prefer32Bit>', (self.root / 'App.csproj').read_text())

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
        group = ("  <PropertyGroup Condition=\"'$(Configuration)|$(Platform)' == 'Release|{0}'\">\n    <PlatformTarget>{0}</PlatformTarget>\n"
                 "    <Prefer32Bit>true</Prefer32Bit>\n  </PropertyGroup>\n")
        properties = ["<Platform Condition=\" '$(Platform)' == '' \">AnyCPU</Platform>", '<OutputType>WinExe</OutputType>', '<TargetFrameworkVersion>v4.8</TargetFrameworkVersion>']
        self.write('App.csproj', csproj(properties, group.format('AnyCPU').replace('    <Prefer32Bit>true</Prefer32Bit>\n', '') + group.format('x86'), sdk=False))
        self.assertIn('Prefer32Bit to false, PreferNativeArm64 to true', render_check(self.check()))
        self.assertIn('Release the AnyCPU build. The x86 build will still run emulated.', suggest(str(self.root))['steps'])
        self.apply()
        text = (self.root / 'App.csproj').read_text()
        self.assertEqual((text.count('<Prefer32Bit>false'), text.count('<Prefer32Bit>true')), (1, 1))
        # MSBuild stops with MSB9902 if the x86 build gets both settings.
        self.assertIn("<PreferNativeArm64 Condition=\"'$(Platform)' == 'AnyCPU'\">true</PreferNativeArm64>", text)
        self.assertEqual(self.check()['route'], 'publish')
        with self.assertRaisesRegex(ValueError, 'already targets Arm64'):
            suggest(str(self.root))
        self.write('App.csproj', csproj(properties, group.format('AnyCPU') + group.format('x86'), sdk=False))
        self.apply()
        text = (self.root / 'App.csproj').read_text()
        self.assertEqual((text.count('<Prefer32Bit>false'), text.count('<Prefer32Bit>true')), (2, 1))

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
        self.assertEqual((self.check()['route'], self.codes('blocker')), ('dependency', ['package-too-old']))
        self.write('App.csproj', csproj(properties, items.format('3.0.23.1')))
        self.assertEqual(self.codes('blocker'), [])
        self.write('App.csproj', csproj(properties, '  <ItemGroup><PackageReference Include="Magick.NET-Q16-x64" Version="14.0.0" /></ItemGroup>\n'))
        self.assertEqual(self.codes('blocker'), ['x64-only-package'])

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
            self.assertEqual(self.codes('blocker'), ['package-too-old'], package)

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
        self.assertEqual(self.check()['route'], 'dependency')
        self.write('.github/workflows/release.yml', '    - target: aarch64-pc-windows-msvc\n')
        self.assertEqual(self.check()['route'], 'publish')
        with self.assertRaisesRegex(ValueError, 'No automatic change for Rust'):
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

    def test_installer_that_lists_x64_files(self):
        self.write('App.csproj', csproj(['<OutputType>Exe</OutputType>', '<TargetFramework>net8.0</TargetFramework>']))
        self.write('Setup/Product.wxs', '<File Source="$(var.Out)Magick.Native-Q16-x64.dll" />\n<File Source="App.exe" />\n')
        self.assertEqual(self.codes('review'), ['installer-x64-files'])
        self.write('Setup/Product.wxs', '<File Source="App.exe" Platform="x64" />\n')
        self.assertEqual(self.codes('review'), [])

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

    def test_unreadable_project_files_do_not_stop_the_check(self):
        self.write('App.csproj', '<Project><PropertyGroup>')
        self.write('Bad.vcxproj', '<!DOCTYPE x [<!ENTITY a "b">]><Project/>')
        self.write('Cargo.toml', 'not = [toml')
        self.assertEqual(self.check()['route'], 'unknown')


if __name__ == '__main__':
    unittest.main()
