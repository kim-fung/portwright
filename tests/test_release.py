"""Release mistakes that a finished build doesn't show. The examples follow what we met when we added Arm64 to real projects."""

import tempfile
import unittest
from pathlib import Path

from portwright.frameworks.release import release_findings
from portwright.sources import LocalSource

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

    def test_names_to_change_before_there_is_an_arm64_build(self):
        script = 'const portable = `sample_${version}_x64-portable.zip`;\n'
        found = self.found(targets=False, script=script)
        self.assertEqual(found['release-names-x64']['evidence'][0]['path'], 'scripts/release.mjs')
        self.assertEqual(self.found(targets=True, script=script), {})
        self.assertEqual(self.found(targets=False, script="const tool = 'https://example.com/tool-x64.zip';\n"), {})
        # A tool, and a project that already knows Windows on Arm.
        self.assertEqual(self.found(targets=False, script="const tool = 'redis-x64.zip';\n"), {})
        self.assertEqual(self.found(targets=False, script=script, workflow='jobs:\n  build:\n    runs-on: windows-11-arm\n'), {})

    def test_helper_without_windows_on_arm(self):
        self.assertIn('helper-without-arm64', self.found(rust=RUST.format('_ => None')))
        for line in ('("windows", "x86_64" | "aarch64") => None', '("windows", "aarch64") => Some("tunnel-windows-arm64.exe")'):
            self.assertNotIn('helper-without-arm64', self.found(rust=RUST.format(line)), line)
        for name in ('src/tunnel_test.rs', 'app_tests/tunnel.rs', 'tools/tunnel.rs'):
            (self.root / 'src/tunnel.rs').unlink(missing_ok=True)
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(RUST.format('_ => None'), encoding='utf-8')
            source = LocalSource(self.root)
            self.assertEqual(release_findings(source, source.files, 'sample', True), [])
        self.assertNotIn('helper-without-arm64', self.found(rust=RUST.format('_ => None').replace('fn asset', '#[cfg(test)]\nfn asset')))
        self.assertNotIn('helper-without-arm64', self.found(rust=RUST.format('_ => None').replace('"tunnel-windows', 'r"C:\\tunnel-windows')))
        # The app's own downloads.
        self.assertNotIn('helper-without-arm64', self.found(rust=RUST.format('_ => None').replace('tunnel-', 'sample-')))



if __name__ == '__main__':
    unittest.main()