import json
import tempfile
import unittest
from pathlib import Path

from portwright.web import Check, inspect
from tests.pe_files import make_pe

API = 'https://api.github.com/repos/owner/app'
RAW = 'https://raw.githubusercontent.com/owner/app/abc'


class WebTests(unittest.TestCase):
    """The page answers each request for files, then asks the checker to continue."""

    def finish(self, name, files, release=None, missing=()):
        tree = {'truncated': False, 'tree': [{'path': path, 'type': 'blob', 'sha': 'x', 'size': len(text)} for path, text in files.items()]}
        answers = {f'{API}/commits/HEAD': json.dumps({'sha': 'abc'}), f'{API}/git/trees/abc?recursive=1': json.dumps(tree),
                   **{f'{RAW}/{path}': text for path, text in files.items()}}
        if release:
            answers[f'{API}/releases/latest'] = json.dumps(release)
        check = Check(name)
        for step in range(20):
            reply = json.loads(check.step())
            if 'need' not in reply:
                return reply, step
            for url in reply['need']:
                self.assertTrue(url.startswith((API, RAW)), url)
                self.assertNotIn(url, check.responses, 'asked twice')
                check.add(url, 200 if url in answers and url not in missing else 404, answers.get(url, '').encode())
        self.fail('did not finish')

    def test_check_matches_the_command_line_rules(self):
        files = {'App.csproj': '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>WinExe</OutputType>'
                               '<TargetFramework>net48</TargetFramework></PropertyGroup></Project>', 'Program.cs': ''}
        reply, steps = self.finish('https://github.com/owner/app/tree/main', files)
        self.assertEqual((reply['report']['route'], reply['report']['revision']), ('setting', 'abc'))
        self.assertLessEqual(steps, 5)

    def test_lookups_may_fail(self):
        files = {'app.py': '', 'build.bat': 'pyinstaller app.py', 'requirements.txt': 'sample\n', 'README.md': 'https://apps.microsoft.com/detail/9ABCDEFGH123'}
        optional, check = set(), Check('owner/app')
        for _ in range(20):
            reply = json.loads(check.step())
            if 'need' not in reply:
                break
            for url in reply['need']:
                path = url.removeprefix(f'{RAW}/')
                answer = {f'{API}/commits/HEAD': json.dumps({'sha': 'abc'}), f'{API}/git/trees/abc?recursive=1': json.dumps(
                    {'tree': [{'path': name, 'type': 'blob', 'sha': 'x', 'size': len(text)} for name, text in files.items()]})}.get(url, files.get(path))
                if reply['optional']:
                    optional.add(url.split('/')[2])
                check.add(url, 0 if reply['optional'] else 404 if answer is None else 200, (answer or '').encode())
        self.assertEqual((reply['report']['route'], optional), ('add-target', {'pypi.org', 'displaycatalog.mp.microsoft.com'}))

    def test_list_of_releases_may_fail(self):
        latest, preview = ({'tag_name': tag, 'published_at': date, 'prerelease': tag == 'v2-beta', 'assets': [{'name': name}]}
                           for tag, date, name in (('v1', '2026-05-01T00:00:00Z', 'app-win-x64.zip'), ('v2-beta', '2026-06-01T00:00:00Z', 'app-win-arm64.zip')))
        go = {'go.mod': 'module app\n', 'main.go': 'package main\n'}
        for files, status, data, route in ((go, 200, [preview, latest], 'publish'), (go, 0, None, 'add-target'), (go, 403, None, 'add-target'), (go, 200, {'message': 'odd'}, 'add-target'), ({'a.txt': ''}, 200, [preview, latest], 'unknown')):
            tree = {'tree': [{'path': path, 'type': 'blob', 'sha': 'x', 'size': len(text)} for path, text in files.items()]}
            answers = {f'{API}/commits/HEAD': {'sha': 'abc'}, f'{API}/git/trees/abc?recursive=1': tree, f'{API}/releases/latest': latest}
            check = Check('owner/app')
            for _ in range(20):
                reply = json.loads(check.step())
                if 'need' not in reply:
                    break
                for url in reply['need']:
                    if 'per_page' in url:
                        # The page stops when a file that is not optional cannot be fetched.
                        self.assertTrue(reply['optional'])
                        check.add(url, status, json.dumps(data).encode())
                    else:
                        check.add(url, 200, (json.dumps(answers[url]) if url in answers else files[url.removeprefix(f'{RAW}/')]).encode())
            self.assertEqual(reply['report']['route'], route, (status, data))

    def test_code_is_read_when_the_project_is_small_enough(self):
        files = {'App.vcxproj': '<Project><ItemGroup><ProjectConfiguration Include="Release|x64"/></ItemGroup><PropertyGroup>'
                                '<ConfigurationType>Application</ConfigurationType></PropertyGroup></Project>', 'main.cpp': '__asm { nop }'}
        self.assertEqual(self.finish('owner/app', files)[0]['report']['route'], 'code')
        files.update({f'src/{number}.cpp': '' for number in range(500)})
        reply, _ = self.finish('owner/app', files)
        self.assertEqual(reply['report']['route'], 'add-target')
        self.assertTrue(any('0 of 501' in item for item in reply['report']['limits']))

    def test_errors_are_readable(self):
        self.assertIn('Enter a public', json.loads(Check('not a repository').step())['error'])
        check = Check('owner/app')
        check.add(f'{API}/commits/HEAD', 404, b'')
        self.assertIn('was not found', json.loads(check.step())['error'])
        check.add(f'{API}/commits/HEAD', 403, b'')
        self.assertIn('hourly limit', json.loads(check.step())['error'])
        files = {'App.csproj': '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType></PropertyGroup></Project>'}
        self.assertIn('App.csproj', self.finish('owner/app', files, missing=[f'{RAW}/App.csproj'])[0]['error'])

    def test_inspect(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'App.exe'
            path.write_bytes(make_pe('x64'))
            self.assertEqual(json.loads(inspect(str(path)))['report']['rows'], [['App.exe', 'x64', 'emulated']])
            path.write_bytes(b'nothing')
            self.assertIn('error', json.loads(inspect(str(path))))


if __name__ == '__main__':
    unittest.main()
