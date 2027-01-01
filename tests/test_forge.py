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
        self.assertIn("`npm run release` publishes the release", steps)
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

    def test_leaves_the_check_out_when_the_app_is_somewhere_else(self):
        for text in ('{"buildIdentifier": "beta"}', '{"outDir": "build"}'):
            with self.subTest(text=text):
                self.write("package.json", json.dumps({"devDependencies": {"electron": "45.0.0", "@electron-forge/cli": "7.11.0"}, "scripts": {"release": "electron-forge make"},
                                                       "config": {"forge": json.loads(text)}}))
                self.assertNotIn("kim-fung/portwright@", self.result(JOB)[0]["diff"])

    def test_a_copied_job_keeps_the_files_of_other_systems(self):
        self.package(release="electron-forge make")
        lines = ["rm -rf bins/linux-x64", "rm -rf bins/mac-x64", "rm -rf bins/linux-x64-cuda", "ls bins/win-x64"]
        diff = self.result(JOB.replace("      - run: npm ci\n", "      - run: npm ci\n" + "".join(f"      - run: {line}\n" for line in lines)))[0]["diff"]
        for line in (*lines[:3], "ls bins/win-arm64"):
            self.assertIn(f"+      - run: {line}\n", diff)

    def test_names_fixed_paths_in_the_settings_and_the_files_they_load(self):
        self.write("forge.config.js", "const copy = require('./scripts/copy');\nmodule.exports = { makers: [] };\n")
        self.write("scripts/copy.js", "// a comment about win32-x64\nconst folder = 'out/App-win32-x64';\n")
        self.assertIn("The x64 name is fixed in scripts/copy.js, line 2, in", self.result(MATRIX)[1])

    def test_a_name_for_each_processor_is_not_a_fixed_path(self):
        for text in ("const names = {\n  x64: 'win32-x64',\n  arm64: 'win32-arm64',\n};\n", "if (process.env.TARGET === 'win32-x64') run();\n"):
            with self.subTest(text=text):
                self.write("forge.config.js", text)
                self.assertNotIn("The x64 name is fixed", self.result(MATRIX)[1])

    def test_only_the_settings_decide_where_the_app_is(self):
        self.package(release="electron-forge make")
        self.write("forge.config.js", "const copy = require('./scripts/copy');\nmodule.exports = { makers: [new MakerSquirrel({})] };\n")
        self.write("scripts/copy.js", "const outDir = 'x'; const name = process.arch;\n")
        result, steps = self.result(JOB)
        self.assertIn("path: 'out/*-win32-arm64'", result["diff"])
        self.assertIn("Set `setupExe`", steps)

    def test_finds_a_job_that_publishes_and_prefers_it_to_a_test(self):
        self.package(publish="electron-forge publish", release="npm run publish", test="node test.js")
        self.write(".github/workflows/ci.yml", JOB.replace("  windows:", "  test:").replace("npm run release", "npm run make"))
        for command in ("npm run publish", "yarn run release"):
            with self.subTest(command=command):
                result, steps = self.result(JOB.replace("npm run release", command))
                self.assertEqual(result["path"], ".github/workflows/release.yml")
                self.assertIn("publishes the release", steps)

    def test_a_test_or_a_library_is_no_release(self):
        self.package(**{"make": "electron-forge make", "publish": "electron-forge publish", "test:e2e": "npm run make && playwright test"})
        self.write(".github/workflows/a.yml", JOB.replace("  windows:", "  e2e:").replace("npm run release", "npm run test:e2e").replace("name: windows", "name: traces"))
        self.assertEqual(self.result(JOB.replace("npm run release", "npm run publish"))[0]["path"], ".github/workflows/release.yml")
        (self.root / ".github/workflows/a.yml").unlink()
        for command in ("npm publish", "yarn publish", "pnpm publish --access public"):
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, "found no GitHub Actions job"):
                self.result(JOB.replace("npm run release", command).replace("out/make/squirrel.windows/x64/*", "library.tgz"))

    def test_new_yarn_runs_the_publish_script_of_a_workspace(self):
        self.package(publish="electron-forge publish")
        workflow = JOB.replace("npm run release", "yarn workspace app publish").replace("out/make/squirrel.windows/x64/*", "app.zip")
        with self.assertRaisesRegex(ValueError, "found no GitHub Actions job"):
            self.result(workflow)
        self.write(".yarnrc.yml", "nodeLinker: node-modules\n")
        result, steps = self.result(workflow)
        self.assertIn("+      - run: yarn workspace app publish\n", result["diff"])
        self.assertIn("`yarn workspace app publish` publishes the release", steps)
        (self.root / ".yarnrc.yml").unlink()
        for version, known in (("yarn@4.5.0", True), ("yarn@1.22.22", False)):
            with self.subTest(version=version):
                self.write("package.json", json.dumps({"packageManager": version, "devDependencies": {"electron": "45.0.0", "@electron-forge/cli": "7.11.0"}, "scripts": {"publish": "electron-forge publish"}}))
                if known:
                    self.assertIn("publishes the release", self.result(workflow)[1])
                else:
                    with self.assertRaisesRegex(ValueError, "found no GitHub Actions job"):
                        self.result(workflow)

    def test_odd_package_settings(self):
        self.write("package.json", json.dumps({"devDependencies": {"electron": "45.0.0", "@electron-forge/cli": "7.11.0"}, "config": ["x"], "scripts": {"release": "electron-forge make"}}))
        self.assertIn("windows-11-arm", self.result(JOB)[0]["diff"])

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

    def test_another_tool_reads_the_build_entry(self):
        from portwright.frameworks.electron_forge import uses_forge
        from portwright.sources import LocalSource
        for packages, scripts, expected in (({'@electron-forge/cli': '8'}, {'make': 'electron-forge make'}, True), ({'@electron-forge/cli': '8', 'electron-builder': '26'}, {}, False),
                                            ({'@electron-forge/cli': '8'}, {'dist': 'npx electron-builder --win'}, False)):
            with self.subTest(packages=packages, scripts=scripts):
                self.write('package.json', json.dumps({'name': 'app', 'build': {'publish': 'never'}, 'scripts': scripts, 'devDependencies': packages}))
                source = LocalSource(self.root)
                self.assertEqual(uses_forge(source, source.files), expected)

    def test_check_says_how_forge_builds(self):
        self.assertIn("Electron Forge builds for the processor it runs on", render_check(check(str(self.root))))


if __name__ == "__main__":
    unittest.main()
