"""Updaters, lists of updates, and settings or files that only x64 has."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portwright.check import check
from portwright.suggest import suggest

CARGO = '[package]\nname = "app"\nversion = "1.0.0"\n'
LATEST = 'const API = "https://api.github.com/repos/me/app/releases/latest";\n'


class OnlyX64Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / 'app'
        self.root.mkdir()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def found(self, code):
        return [item for item in check(str(self.root))['findings'] if item['code'] == code]

    def rust(self, tauri=False):
        self.write('Cargo.toml', CARGO)
        self.write('src/main.rs', 'fn main() {}\n')
        if tauri:
            self.write('tauri.conf.json', '{"productName": "App"}\n')

    def test_updaters_without_a_choice_for_arm64(self):
        self.rust()
        for path, text, expected in (
            ('src/updater.rs', LATEST + 'let file = format!("App_{version}_x64-setup.exe");\n', 'Let it look at the processor'),
            ('src/update.rs', LATEST + 'if asset.name.ends_with(".msi") { return asset; }\n', 'takes a file by a part of its name'),
            ('src/UpdateChecker.cpp', LATEST + 'name = QLatin1String("App-Setup.exe");\n', 'Let it look at the processor'),
            ('install.ps1', '$url = "https://github.com/me/app/releases/latest/download/app-setup.exe"\n', 'or people with an Arm64 PC get the x64 app'),
            ('install.ps1', "$a = (irm https://api.github.com/repos/me/app/releases/latest).assets | ? { $_.name -like '*-setup.exe' } | select -First 1\n", '`arm64` comes before `x64`'),
            # The code already looks at the processor.
            ('src/updater.rs', LATEST + 'let arch = std::env::consts::ARCH;\nlet file = format!("App_{version}_{arch}-setup.exe");\n', None),
            # It gets a tool from another project, only names the system, or tests something.
            ('src/updater.rs', 'const API = "https://github.com/tools/helper/releases/latest/download/helper-windows-x64.exe";\n', None),
            ('src/updater.rs', LATEST + 'run("powershell.exe");\n', None),
            ('src/updater.rs', LATEST + '#[cfg(test)]\nmod tests { const NAME: &str = "App_1.0_x64-setup.exe"; }\n', None),
            ('src/updater.rs', LATEST + 'if !name.ends_with(".exe") { delete(name); }\n', None),
            ('scripts/update_release.py', LATEST + 'name = f"App_{version}_x64-setup.exe"\n', None),
            ('src/download.rs', LATEST + 'let file = "App-x64-setup.exe";\n', None),
        ):
            with self.subTest(path=path, text=text):
                self.write(path, text)
                found = self.found('updater-without-arm64')
                (self.root / path).unlink()
                self.assertEqual(bool(found), bool(expected))
                if expected:
                    self.assertIn(expected, found[0]['fix'])
                    self.assertEqual(found[0]['evidence'][0]['path'], path)

    def test_lists_of_updates(self):
        self.rust(tauri=True)
        entry = 'platforms["windows-x86_64"] = {"signature": sign(file), "url": url}\n'
        for path, text, expected in (
            ('scripts/latest.py', entry, True), ('.github/workflows/release.yml', f'jobs:\n  feed:\n    steps:\n      - run: |\n          {entry}', True),
            ('scripts/latest.py', entry + 'platforms["windows-aarch64"] = {}\n', False),
            # A name of a file, or a test that an entry is there, writes nothing.
            ('.github/workflows/release.yml', 'jobs:\n  a:\n    steps:\n      - run: jq -e \'.platforms | has("windows-x86_64")\' latest.json # signature\n', False),
            ('.github/workflows/release.yml', 'jobs:\n  a:\n    name: windows-x86_64 # signature\n', False),
            ('scripts/test_latest.py', entry, False), ('scripts/latest.py', 'names = {"windows-x86_64": "a.zip"}\n', False),
        ):
            with self.subTest(path=path, text=text):
                self.write(path, text)
                self.assertEqual(bool(self.found('update-list-without-arm64')), expected)
                (self.root / path).unlink()
        self.write('scripts/latest.py', entry)
        (self.root / 'tauri.conf.json').unlink()
        self.assertFalse(self.found('update-list-without-arm64'))

    def test_cargo_flags_are_copied_to_arm64(self):
        self.rust()
        self.write('.github/workflows/build.yml', 'jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: cargo build --release\n      - uses: actions/upload-artifact@v7\n        with:\n          name: app\n          path: target/release/app.exe\n')
        flags = 'rustflags = ["-C", "target-feature=+crt-static"]\n'
        section = f'[target.x86_64-pc-windows-msvc]\n{flags}'
        for text, expected in ((section, True), (f'# The app needs no runtime.\n{section}\n[alias]\nx = "run"\n', True), (section.rstrip('\n'), True), (section.replace('\n', '\r\n'), True),
                               (section + '\n' + section.replace('x86_64', 'aarch64'), False), (f"[target.'cfg(windows)']\n{flags}", False), (section + f"[target.'cfg(all(windows, debug_assertions))']\n{flags}", False),
                               ('[target.x86_64-pc-windows-msvc]\nlinker = "rust-lld.exe"\n', False), (section + 'linker = "rust-lld.exe"\n', False), (section.replace('"-C"', '"-C", "target-cpu=haswell", "-C"'), False)):
            with self.subTest(text=text):
                self.write('.cargo/config.toml', text)
                self.assertEqual(bool(self.found('x64-cargo-flags')), expected)
                result = suggest(str(self.root))
                self.assertEqual('+[target.aarch64-pc-windows-msvc]' in result['diff'], expected)
                self.assertEqual('.cargo/config.toml to Arm64' in result['effect'], expected)
                self.assertIn('windows-11-arm', result['diff'])
                if expected:
                    self.assertIn('+rustflags = ["-C", "target-feature=+crt-static"]', result['diff'])
        # Cargo only reads the settings above the folder that it builds in.
        self.write('.cargo/config.toml', '')
        self.write('tools/other/.cargo/config.toml', section)
        self.assertFalse(self.found('x64-cargo-flags'))

    def go(self):
        self.write('go.mod', 'module example.com/app\n\ngo 1.25\n')
        self.write('main.go', 'package main\n\nfunc main() {}\n')

    def test_go_files_for_x64_windows(self):
        self.go()
        for path, text, other, expected in (
            ('tray/menu.go', '//go:build windows && amd64\n\npackage tray\n', '', True), ('tray/menu_windows_amd64.go', 'package tray\n', '', True),
            ('tray/menu.go', '//go:build windows && amd64\n\npackage tray\n', '//go:build !(windows && amd64)\n\npackage tray\n', True),
            ('tray/menu.go', '//go:build windows && amd64\n\npackage tray\n', '//go:build windows && arm64\n\npackage tray\n', False),
            ('tray/menu.go', '//go:build windows && (amd64 || arm64)\n\npackage tray\n', '', False), ('tray/menu.go', '//go:build linux && amd64\n\npackage tray\n', '', False),
            ('tray/menu_test.go', '//go:build windows && amd64\n\npackage tray\n', '', False),
        ):
            with self.subTest(path=path, text=text, other=other):
                self.write(path, text)
                self.write('tray/other.go', other or 'package tray\n')
                self.assertEqual(bool(self.found('go-x64-files')), expected)
                (self.root / path).unlink()

    def test_goreleaser_rule_that_leaves_arm64_out(self):
        self.go()
        builds = 'builds:\n  - goos:\n      - linux\n      - windows\n    goarch:\n      - amd64\n      - arm64\n'
        pair, other = '      - goos: windows\n        goarch: arm64\n', '      - goos: linux\n        goarch: arm64\n'
        for rules, removed in ((f'    ignore:\n{pair}', 3), (f'    ignore:\n{other}{pair}', 2), (f'    ignore:\n{pair}{other}', 2)):
            with self.subTest(rules=rules):
                self.write('.goreleaser.yaml', builds + rules + 'archives:\n  - formats: [zip]\n')
                result = suggest(str(self.root))
                self.assertEqual(len([line for line in result['diff'].splitlines()[2:] if line.startswith('-')]), removed)
                self.assertFalse([line for line in result['diff'].splitlines()[2:] if line.startswith('+')])
                self.assertIn('removes the rule that leaves out Windows Arm64', result['effect'])
        self.write('.goreleaser.yaml', builds.replace('      - arm64\n', ''))
        with self.assertRaisesRegex(ValueError, 'Let .goreleaser.yaml build arm64 for Windows'):
            suggest(str(self.root))


if __name__ == '__main__':
    unittest.main()
