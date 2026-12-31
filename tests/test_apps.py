"""The page that shows which popular apps have an Arm64 version. A wrong answer there is unfair to a project."""

import contextlib
import io
import json
import lzma
import struct
import sys
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from portwright.downloads import _in_nsis
from portwright.installers import NSIS
from portwright.sources import release_state

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import app_page
import app_status


def program(machine, library=False):
    header = b'PE\0\0' + struct.pack('<H16xH', machine, 0x2022 if library else 0x22)
    return b'MZ'.ljust(60, b'\0') + struct.pack('<I', 64) + header + bytes(9000)


def installer(*files, size=1 << 23):
    data = b''.join(struct.pack('<I', len(file)) + file for file in (b'script' * 50, *files))
    packed = lzma.compress(data, lzma.FORMAT_RAW, filters=[{'id': lzma.FILTER_LZMA1, 'lc': 3, 'lp': 0, 'pb': 2, 'dict_size': size}])
    stream = io.BytesIO(program(0x14C) + NSIS + bytes(8) + b'\x5d' + struct.pack('<I', size) + packed)
    stream.downloaded = 0
    return stream


X86, X64, ARM64 = 0x14C, 0x8664, 0xAA64


class Installers(unittest.TestCase):
    def test_app_after_plugins_and_helpers(self):
        self.assertEqual('arm64', _in_nsis(installer(program(X86, True), program(X86), program(ARM64), program(X64))))
        self.assertEqual('x64', _in_nsis(installer(program(X86, True), program(X64), b'text')))

    def test_no_answer(self):
        self.assertIsNone(_in_nsis(installer(program(X64), program(ARM64))))
        self.assertIsNone(_in_nsis(installer(program(ARM64, True), program(X86), b'')))
        self.assertIsNone(_in_nsis(installer(program(ARM64), size=1 << 28)))
        other = io.BytesIO(NSIS + bytes(8) + b'\x26\x6a\x00\x80\xed' + bytes(500))
        other.downloaded = 0
        self.assertIsNone(_in_nsis(other))

    def test_many_small_files_take_little_time(self):
        began = time.monotonic()
        self.assertIsNone(_in_nsis(installer(*[b''] * 2_000_000)))
        self.assertIsNone(_in_nsis(installer(*[bytes(1024)] * 40_000)))
        self.assertLess(time.monotonic() - began, 10)

    def test_unfinished_download(self):
        whole = installer(program(X64), bytes(range(256)) * 400).getvalue()
        cut = io.BytesIO(whole[:whole.find(NSIS) + len(NSIS) + 20])
        cut.downloaded = 0
        self.assertIsNone(_in_nsis(cut))


def judge(names, inside=None, installers=(), store=None, preview=None, opened=None, archive=(), mac=False):
    release = {'tag_name': 'v1', 'assets': [{'name': name, 'browser_download_url': 'https://github.com/x', 'size': 1} for name in names]}
    report = {'release': {**release_state(release), 'inside': inside, 'installers': list(installers), 'store': store, 'preview': preview}}
    with mock.patch.object(app_status, 'look_inside', return_value=opened), mock.patch.object(app_status, 'arm_files', **archive if isinstance(archive, dict) else {'return_value': list(archive)}), mock.patch.object(app_status, 'for_mac', return_value=mac):
        return app_status.judge(SimpleNamespace(release=release), report)


def inside(file, arch, certain=True):
    return {'file': file, 'program': 'app.exe', 'arch': arch, 'certain': certain, 'main': True}


class Answers(unittest.TestCase):
    def test_what_is_in_the_file_counts(self):
        self.assertEqual('native', judge(['app-win-arm64.zip'], inside('app-win-arm64.zip', 'arm64'))[0])
        self.assertEqual('unclear', judge(['app-win-arm64.zip'], inside('app-win-arm64.zip', 'x64'))[0])

    def test_name_is_used_only_when_it_is_clear(self):
        status, reason = judge(['app-arm64-setup.exe', 'app-x64-setup.exe'])
        self.assertEqual('native', status)
        self.assertIn('could not look inside', reason)
        # GitHub Desktop: this ZIP is for the Mac.
        self.assertEqual('unclear', judge(['App-arm64.zip', 'AppSetup-x64.exe'])[0])

    def test_unusual_names_are_opened(self):
        # Shotcut and Moonlight name their Arm64 downloads like this.
        for name in ('app-win_ARM-26.zip', 'AppPortable-arm64-6.2.zip'):
            names = [name, 'app-win64-26.exe', 'app-26.dmg']
            self.assertEqual('native', judge(names, opened=inside(name, 'arm64'))[0], name)
            self.assertEqual('unclear', judge(names)[0], name)

    def test_none_needs_proof(self):
        self.assertEqual('none', judge(['app-x64.msi', 'app-x86.exe'])[0])
        self.assertEqual('unclear', judge(['AppSetup.exe'])[0])
        self.assertEqual('none', judge(['AppSetup.exe', 'app-win.zip'], inside('app-win.zip', 'x64'))[0])
        self.assertEqual('unclear', judge(['AppSetup.exe', 'app-win.zip'], inside('app-win.zip', 'x64', certain=False))[0])
        self.assertEqual('unclear', judge(['app.dmg'])[0])

    def test_program_for_arm_beside_the_main_one(self):
        # Ventoy
        self.assertEqual('unclear', judge(['app-windows.zip'], inside('app-windows.zip', 'x86'), archive=['alt/App_ARM64.exe'])[0])

    def test_doubt_is_not_none(self):
        x64 = inside('app-win.zip', 'x64')
        self.assertEqual('unclear', judge(['app-win.zip'], x64, archive={'side_effect': OSError('busy')})[0])
        self.assertIn('AppSetup.exe', judge(['AppSetup.exe', 'app-win.zip'], x64)[1])
        self.assertEqual('unclear', judge(['AppSetup.exe', 'app-cli-win.zip'], inside('app-cli-win.zip', 'x64'))[0])

    def test_installer_in_an_archive_is_not_the_app(self):
        # PixiEditor
        self.assertEqual('unclear', judge(['app-setup64-win.zip'], inside('app-setup64-win.zip', 'x86'))[0])

    def test_part_of_the_project_is_not_the_app(self):
        # Zed
        names = ['app-remote-server-windows-arm64.zip', 'App-aarch64.exe']
        status, reason = judge(names, inside(names[0], 'arm64'))
        self.assertEqual('native', status)
        self.assertIn('App-aarch64.exe is labelled', reason)

    def test_mac_download_is_not_mentioned(self):
        self.assertNotIn('arm64.zip', judge(['App-1-arm64.zip', 'AppSetup.exe', 'app.dmg'], mac=True)[1])

    def test_store_and_preview(self):
        self.assertEqual('native', judge(['app-x64.exe'], store={'arm64': True})[0])
        self.assertIn('v2-beta', judge(['app-x64.exe'], preview={'tag': 'v2-beta'})[1])

    def test_programs_in_an_archive(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            for name in ('App.exe', 'alt/App_ARM64.exe', 'alarm.exe', 'lib/pip/_vendor/distlib/t64-arm.exe'):
                archive.writestr(name, b'')
        source = SimpleNamespace(release={'assets': [{'name': 'app.zip', 'browser_download_url': '', 'size': 1}]})
        with mock.patch.object(app_status, 'RangeFile', return_value=data):
            self.assertEqual(['alt/App_ARM64.exe'], app_status.arm_files(source, 'app.zip'))


ANSWER = {'status': 'native', 'reason': 'r', 'version': 'v1', 'link': 'l', 'date': '2026-12-01'}


class Updates(unittest.TestCase):
    def update(self, looks, before=(), apps=None):
        apps = apps or [{'repo': f'a/{number}', 'name': str(number), 'about': 'x'} for number in range(len(looks))]
        answers = dict(zip((app['repo'] for app in apps), looks))

        def look(app):
            if isinstance(answers[app['repo']], Exception):
                raise answers[app['repo']]
            return dict(answers[app['repo']])

        with mock.patch.object(app_status, 'look', look), contextlib.redirect_stdout(io.StringIO()) as self.log:
            return app_status.update(apps, {'apps': list(before)}, '2026-12-30')['apps']

    def test_problem_is_shown_only_after_the_project_knows(self):
        found = {**ANSWER, 'status': 'problem', 'reason': 'The installer finishes without installing the app.'}
        app = self.update([found])[0]
        self.assertEqual('unclear', app['status'])
        self.assertNotIn('without installing', app['reason'])
        self.assertIn('Tell the project', self.log.getvalue())
        known = {'repo': 'a/b', 'name': 'b', 'about': 'x', 'report': 'https://github.com/a/b/issues/1'}
        self.assertEqual('problem', self.update([found], apps=[known])[0]['status'])

    def test_lost_arm64_download_waits_for_a_person(self):
        gone = {**ANSWER, 'status': 'none'}
        first = self.update([gone], [{'repo': 'a/0', **ANSWER}])
        self.assertEqual('unclear', first[0]['status'])
        self.assertEqual('unclear', self.update([gone], first)[0]['status'])

    def test_errors_keep_the_last_answer(self):
        looks = [ValueError('busy')] + [ANSWER] * 9
        apps = self.update(looks, [{'repo': 'a/0', **ANSWER, 'version': 'v0', 'checked': '2026-12-20'}])
        self.assertEqual(('v0', '2026-12-20'), (apps[0]['version'], apps[0]['checked']))
        self.assertEqual(9, len(self.update(looks)))
        with self.assertRaises(SystemExit):
            self.update([ValueError('busy')] * 2 + [ANSWER] * 8)


class Page(unittest.TestCase):
    def test_text_from_a_release_is_escaped(self):
        app = {'repo': 'a/b', 'name': 'b', 'about': 'x', 'group': 'AI', 'stars': 5, **ANSWER, 'reason': '<script>.exe', 'version': '"><b>', 'checked': '2026-12-30'}
        page = app_page.render({'checked': '2026-12-30', 'apps': [app]}, '{{TOTAL}} {{NATIVE}} {{DATE}} {{FILTERS}} {{ROWS}}')
        self.assertIn('30 December 2026', page)
        self.assertNotIn('<script>', page)
        self.assertNotIn('"><b>', page)

    def test_one_part_of_a_project(self):
        # Bitwarden
        def item(tag, prerelease=False):
            return {'tag_name': tag, 'draft': False, 'prerelease': prerelease}

        class Source:
            def look_up(self, urls):
                return {urls[0]: [item('web-v3'), item('desktop-v3', True), item('desktop-v2'), item('desktop-v1')]}

        self.assertEqual('desktop-v2', app_status.newest(Source(), 'o/r', 'desktop-')['tag_name'])
        self.assertIsNone(app_status.newest(Source(), 'o/r', 'cli-'))

    def test_answer_from_a_person_is_for_one_version(self):
        given = {'version': 'v1', 'status': 'none', 'reason': 'r'}
        self.assertEqual(given, app_page.answer({'version': 'v1'}, {'answer': given}))
        self.assertEqual({}, app_page.answer({'version': 'v2'}, {'answer': given}))
        self.assertEqual({'status': 'native'}, app_page.answer({'version': 'v2'}, {'answer': {'status': 'native'}}))
        self.assertEqual({}, app_page.answer({'version': 'v2'}, {}))

    def test_published_answers(self):
        apps = json.loads((ROOT / 'apps' / 'list.json').read_text(encoding='utf-8'))
        data = json.loads((ROOT / 'apps' / 'status.json').read_text(encoding='utf-8'))
        self.assertEqual(len(apps), len({app['repo'].lower() for app in apps}))
        self.assertLessEqual({app['repo'] for app in data['apps']}, {app['repo'] for app in apps})
        for app in apps:
            self.assertLessEqual({'repo', 'name', 'about', 'group', 'stars'}, set(app), app['repo'])
        listed = {app['repo']: app for app in apps}
        data['apps'] = [{**app, **listed[app['repo']]} for app in data['apps']]
        for app in data['apps']:
            self.assertTrue(app['status'] != 'problem' or app.get('report'), app['repo'])
            self.assertTrue(app['link'].startswith('https://github.com/'), app['link'])
        page = app_page.render(data, (ROOT / 'site' / 'apps' / 'index.html').read_text(encoding='utf-8'))
        self.assertNotIn('{{', page.replace('{{HEADER}}', ''))
        self.assertEqual(len(data['apps']), page.count('<tr data-status='))


if __name__ == '__main__':
    unittest.main()