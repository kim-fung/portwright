"""Settings that a Visual Studio project gives x64 and not ARM64."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portwright.frameworks.vcxproj import missing_arm64_settings

PROJECT = """<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
<ItemGroup><ProjectConfiguration Include="Release|x64" /><ProjectConfiguration Include="Release|ARM64" /></ItemGroup>
<ItemDefinitionGroup Condition="'$(Configuration)|$(Platform)'=='Release|ARM64'"><ClCompile><PrecompiledHeader>Use</PrecompiledHeader></ClCompile>
<Link><AdditionalDependencies>lib\\a.lib;user32.lib</AdditionalDependencies></Link></ItemDefinitionGroup>
<ItemGroup><ClCompile Include="pch.cpp"><PrecompiledHeader Condition="'$(Configuration)|$(Platform)'=='Release|x64'">Create</PrecompiledHeader></ClCompile></ItemGroup>
</Project>"""


class ProjectTests(unittest.TestCase):
    def test_missing_settings(self):
        header, library = missing_arm64_settings('app/app.vcxproj', PROJECT, {'app/app.vcxproj'})
        self.assertEqual((header['code'], header['evidence'][0]['line']), ('arm64-pch-metadata', 5))
        self.assertEqual((library['code'], library['evidence'][0]['line']), ('missing-native-input', 4))
        self.assertEqual([item['code'] for item in missing_arm64_settings('app/app.vcxproj', PROJECT, {'app/lib/a.lib'})], ['arm64-pch-metadata'])
        self.assertEqual(missing_arm64_settings('app/app.vcxproj', PROJECT.replace('ARM64', 'x64'), {'app/lib/a.lib'}), [])


if __name__ == '__main__':
    unittest.main()
