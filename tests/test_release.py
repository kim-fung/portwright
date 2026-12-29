"""Release mistakes that a finished build doesn't show. The examples follow what we met when we added Arm64 to real projects."""

import tempfile
import unittest
from pathlib import Path

from portwright.frameworks.release import release_findings
from portwright.sources import LocalSource

MATRIX = '''on: push
jobs:
  build:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        include:
          - os: windows-latest
            arch: x64
          - os: windows-11-arm
            arch: arm64
    steps:
      - run: cargo build --release
'''
RUST = '''fn asset() -> Option<&'static str> {{
    // https://github.com/other/tunnel/releases
    match (OS, ARCH) {{
        ("macos", "aarch64") => Some("tunnel-darwin-arm64.tgz"),
        ("windows", "x86_64") => Some("tunnel-windows-amd64.exe"),
        {}
    }}
}}
'''


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def found(self, targets=True, **files):
        for path in self.root.rglob('*'):
            if path.is_file():
                path.unlink()
        for name, text in files.items():
            path = self.root / {'workflow': '.github/workflows/release.yml', 'rust': 'src/tunnel.rs', 'script': 'scripts/release.mjs', 'powershell': 'pack.ps1'}[name]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        source = LocalSource(self.root)
        return {item['code']: item for item in release_findings(source, source.files, 'sample', targets)}

    def test_x64_name_in_an_arm64_job(self):
        for step, expected in (
            ('      - run: 7z a Sample-x64.zip target/release/sample.exe\n', True),
            ('      - run: Compress-Archive out Sample-windows-amd64.zip\n', True),
            ('      - run: 7z a Sample-${{ matrix.arch }}.zip out\n', False),
            ('      - run: 7z a Sample-${{ matrix.os }}-x64.zip out\n', False),
            ('      - if: matrix.arch == \'x64\'\n        run: 7z a Sample-x64.zip out\n', False),
            ('      - run: |\n          if ("${{ matrix.arch }}" -eq "arm64") { 7z a Sample-arm64.zip out }\n          else { 7z a Sample-x64.zip out }\n', False),
            ('      - run: curl -LO https://example.com/tool-x64.zip\n', False),
            ('      - run: 7z x nasm-2.16-win64.zip\n', False),
            ('      # 7z a Sample-x64.zip out\n', False)):
            with self.subTest(step=step):
                found = self.found(workflow=MATRIX + step)
                self.assertEqual('arm64-file-named-x64' in found, expected)
                if expected:
                    self.assertEqual((found['arm64-file-named-x64']['level'], found['arm64-file-named-x64']['evidence'][0]['line']), ('review', 14))

    def test_same_name_for_both_builds(self):
        upload = '      - uses: softprops/action-gh-release@v2\n        with:\n          files: {}\n'
        for name, expected in (('Sample-Setup.exe', True), ('Sample-${{ matrix.arch }}.exe', False), ('dist/*.exe', False), ('Sample-$ARCH.exe', False)):
            self.assertEqual('same-file-name' in self.found(workflow=MATRIX + upload.format(name)), expected, name)

    def test_fixed_list_of_release_files(self):
        release = '''  release:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: softprops/action-gh-release@v2
        with:
          files: |
            Sample-windows-x64.zip
            {}
'''
        for more, expected in (('Sample-linux-x64.tar.gz', True), ('Sample-windows-arm64.zip', False), ('*.zip', False)):
            self.assertEqual('release-list-without-arm64' in self.found(workflow=MATRIX + release.format(more)), expected, more)
        # Without an Arm64 build, nothing is missing from the list.
        self.assertNotIn('release-list-without-arm64', self.found(workflow=(MATRIX + release.format('')).replace('windows-11-arm', 'windows-2025').replace('arch: arm64', 'arch: x64')))

    def test_names_to_change_before_there_is_an_arm64_build(self):
        script = 'const portable = `sample_${version}_x64-portable.zip`;\n'
        found = self.found(targets=False, script=script)
        self.assertEqual(found['release-names-x64']['evidence'][0]['path'], 'scripts/release.mjs')
        self.assertEqual(self.found(targets=True, script=script), {})
        self.assertEqual(self.found(targets=False, script="const tool = 'https://example.com/tool-x64.zip';\n"), {})

    def test_helper_without_windows_on_arm(self):
        self.assertIn('helper-without-arm64', self.found(rust=RUST.format('_ => None')))
        for line in ('("windows", "x86_64" | "aarch64") => None', '("windows", "aarch64") => Some("tunnel-windows-arm64.exe")'):
            self.assertNotIn('helper-without-arm64', self.found(rust=RUST.format(line)), line)
        # The app's own downloads.
        self.assertNotIn('helper-without-arm64', self.found(rust=RUST.format('_ => None').replace('tunnel-', 'sample-')))

    def test_workflows_that_cannot_be_read(self):
        for text in ('', 'jobs:\n', 'jobs: {build: {runs-on: windows-latest}}\n', MATRIX.replace('include:', 'include: ${{ fromJSON(inputs.list) }}'), MATRIX.replace('          - os: windows-latest\n            arch: x64\n', '          - *base\n')):
            self.assertEqual(self.found(workflow=text), {})


if __name__ == '__main__':
    unittest.main()