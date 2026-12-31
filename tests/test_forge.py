import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from portwright.check import check, render_check
from portwright.suggest import suggest

MATRIX = """name: Release
on: push
jobs:
  build:
    strategy:
      fail-fast: false
      matrix:
        include:
          - os: macos-latest
            platform: darwin
            arch: arm64
          - os: windows-latest
            platform: win32
            arch: x64
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - run: npm ci
      - run: npx electron-forge make --platform=${{ matrix.platform }} --arch=${{ matrix.arch }}
      - uses: actions/upload-artifact@v4
        with:
          name: app-${{ matrix.platform }}-${{ matrix.arch }}
          path: out/make/**/*
"""
JOB = """name: Release
on: push
jobs:
  windows:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 18
      - run: npm ci
      - run: npm run release
      - uses: actions/upload-artifact@v4
        with:
          name: windows
          path: out/make/squirrel.windows/x64/*
"""


class ForgeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.package()
        self.write("forge.config.js", "module.exports = { makers: [new MakerSquirrel({})] };\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def package(self, **scripts):
        self.write("package.json", json.dumps({"name": "app", "devDependencies": {"electron": "45.0.0", "@electron-forge/cli": "7.11.0"}, "scripts": scripts}, indent=2))

    def result(self, workflow):
        """The suggestion, after checking that Git can apply it."""
        self.write(".github/workflows/release.yml", workflow)
        result = suggest(str(self.root))
        subprocess.run(["git", "apply", "--check", "-"], cwd=self.root, input=result["diff"].encode("utf-8"), check=True, capture_output=True)
        return result, " ".join(result["steps"])

    def test_adds_an_entry_although_node_calls_windows_win32(self):
        result, steps = self.result(MATRIX)
        self.assertIn("+          - os: windows-11-arm\n+            platform: win32\n+            arch: arm64\n", result["diff"])
        self.assertIn("Set `setupExe`", steps)
        self.assertIn("`RELEASES`", steps)
        self.assertNotIn("mention x64 or x86", steps)

    def test_copies_the_job_and_checks_the_app_not_its_installer(self):
        self.package(release="electron-forge publish --arch=x64")
        result, steps = self.result(JOB)
        self.assertIn("+          path: 'out/*-win32-arm64'\n", result["diff"])
        self.assertIn("+          path: out/make/squirrel.windows/arm64/*\n", result["diff"])
        self.assertIn("`release` publishes the release", steps)
        self.assertIn("`release` in package.json asks for x64", steps)
        self.assertIn("Node.js 18", steps)

    def test_finds_the_app_in_a_subfolder_and_not_in_a_folder_of_its_own(self):
        self.package(release="electron-forge make")
        workflow = JOB.replace("path: out/", "path: apps/desktop/out/")
        self.assertIn("path: 'apps/desktop/out/*-win32-arm64'", self.result(workflow)[0]["diff"])
        self.write("forge.config.js", "module.exports = { outDir: 'build', makers: [] };\n")
        self.assertNotIn("kim-fung/portwright@", self.result(workflow)[0]["diff"])

    def test_names_that_already_differ_need_no_advice(self):
        for config in ("setupExe: `App-${version}-${arch}.exe`", "x: result.arch"):
            with self.subTest(config=config):
                self.write("forge.config.js", "module.exports = { makers: [new MakerSquirrel({ " + config + " })] };\n")
                self.assertNotIn("setupExe", self.result(MATRIX)[1])
        self.write("forge.config.js", "module.exports = { makers: [new MakerSquirrel({ setupExe: 'App-x64.exe' })] };\n")
        self.assertIn("always calls the installer `'App-x64.exe'", self.result(MATRIX)[1])

    def test_old_node_gyp_matters_only_with_native_packages(self):
        self.write("pnpm-lock.yaml", "packages:\n  '@electron/node-gyp@10.2.0':\n    resolution: {}\n")
        self.assertNotIn("Visual Studio 2026", self.result(MATRIX)[1])
        self.write("pnpm-lock.yaml", "packages:\n  '@electron/node-gyp@10.2.0':\n    resolution: {}\n  better-sqlite3@12.0.0:\n    resolution: {}\n")
        self.assertIn("the project has 10.2", self.result(MATRIX)[1])
        self.write("pnpm-lock.yaml", "packages:\n  node-gyp@12.2.0:\n    resolution: {}\n  better-sqlite3@12.0.0:\n    resolution: {}\n")
        self.assertNotIn("Visual Studio 2026", self.result(MATRIX)[1])

    def test_warns_about_a_shared_update_file(self):
        self.write("forge.config.js", "const feed = 'latest.yml';\n")
        self.assertIn("first `.exe` in the list", self.result(MATRIX)[1])
        self.write("forge.config.js", "// no latest.yml here\n")
        self.assertNotIn("latest.yml", self.result(MATRIX)[1])

    def test_a_build_for_both_processors_is_left_alone(self):
        self.write(".github/workflows/release.yml", MATRIX.replace("--arch=${{ matrix.arch }}", "--arch=x64,arm64"))
        with self.assertRaisesRegex(ValueError, "already asks for x64 and Arm64"):
            suggest(str(self.root))
        both = JOB + "      - run: npx electron-forge make --platform=darwin --arch=x64,arm64\n"
        self.assertIn("windows-11-arm", self.result(both)[0]["diff"])

    def test_without_a_workflow_it_gives_the_command(self):
        with self.assertRaisesRegex(ValueError, "electron-forge make --platform=win32 --arch=arm64"):
            suggest(str(self.root))

    def test_electron_builder_settings_come_first(self):
        self.write(".github/workflows/release.yml", MATRIX)
        self.write("electron-builder.yml", "win:\n  target:\n    - nsis\n")
        self.assertEqual(suggest(str(self.root))["path"], "electron-builder.yml")

    def test_check_says_how_forge_builds(self):
        self.assertIn("Electron Forge builds for the processor it runs on", render_check(check(str(self.root))))


if __name__ == "__main__":
    unittest.main()
