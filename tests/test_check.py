import io
import json
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from portwright import check as check_module, sources
from portwright.check import check, check_source, render_check
from portwright.cli import main
from portwright.frameworks.common import workflow_targets
from portwright.frameworks.electron import lockfile_findings
from portwright.sources import GitHubSource, LocalSource, release_state
from portwright.suggest import suggest


def codes(report: dict, level: str | None = None) -> list[str]:
    return [item["code"] for item in report["findings"] if level in (None, item["level"])]


def manifest(**extra) -> dict:
    return {"name": "fixture", "devDependencies": {"electron": "45.0.0", "electron-builder": "26.0.0"}, **extra}


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, name: str, value) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        text = value if isinstance(value, str) else json.dumps(value, indent=2) + "\n"
        path.write_bytes(text.encode("utf-8"))

    def lock(self, packages: dict) -> None:
        self.write("package-lock.json", {"lockfileVersion": 3, "packages": {
            f"node_modules/{name}": entry for name, entry in packages.items()
        }})

    def test_clean_app_is_a_packaging_gap(self):
        self.write("package.json", manifest())
        self.lock({"left-pad": {"version": "1.0.0"}})
        report = check(str(self.root))
        self.assertEqual((report["route"], codes(report)), ("add-target", ["add-electron-target"]))

    def test_local_source_cannot_claim_a_release_is_missing(self):
        self.write('package.json', manifest())
        output = render_check(check(str(self.root)))
        self.assertRegex(output, r'Release\s+not checked')

    def test_labelled_release_keeps_runtime_findings(self):
        self.write('package.json', manifest(dependencies={'ps-list': '9.0.0'}))
        source = LocalSource(self.root)
        source.release = {'tag_name': 'demo', 'assets': [{'name': 'demo-arm64.exe'}]}
        report = check_source(source)
        self.assertEqual(report['route'], 'already-shipping')
        self.assertNotIn('add-electron-target', codes(report))
        self.assertIn('A label can be wrong', render_check(report))
        self.assertIn('ps-list', render_check(report))

    def test_packages_with_arm64_files_only_in_test_versions(self):
        for version, codes in (('^8.1.6', ['x64-only-package']), ('^10.0.0-rc.3', [])):
            self.write('package.json', manifest(dependencies={'gl': version}))
            found = [item for item in check(str(self.root))['findings'] if item['level'] == 'blocker']
            self.assertEqual([item['code'] for item in found], codes, version)
            self.assertEqual('from 10.0.0-rc.1 on' in str(found), bool(codes))

    def test_partial_metadata_never_implies_a_clean_scan(self):
        self.write('package.json', manifest())
        for name in ('yarn.lock', 'bun.lock', 'pnpm-lock.yaml', 'package-lock.json'):
            with self.subTest(name=name):
                self.write(name, '{}')
                report = check(str(self.root))
                self.assertEqual(report['technologies'][0]['coverage'], 'partial')
                self.assertIn('Partial dependency coverage', render_check(report))
                (self.root / name).unlink()

    def test_a_file_that_is_not_plain_json_does_not_stop_the_app(self):
        self.write("package.json", manifest(build={"win": {"target": "nsis"}}))
        for text in ('{\n  // Remove these comments first.\n  "scripts": {}\n}', "", "[]", '{"scripts": [], "dependencies": "none", "devDependencies": {"electron": "1.0.0"}}'):
            with self.subTest(text=text):
                self.write("resources/skills/template/package.json", text)
                self.assertEqual(check(str(self.root))["app"]["app"], "package.json")
                self.assertEqual(suggest(str(self.root))["path"], "package.json")
        self.write("package-lock.json", "<<<<<<< HEAD\n")
        self.assertIn("package-lock.json could not be read", render_check(check(str(self.root))))

    def test_pnpm_requires_build_is_scoped_to_package(self):
        text = "packages:\n  '@sample/driver@1.2.3':\n    requiresBuild: true\n  next@2.0.0:\n    requiresBuild: false\n"
        _, found = lockfile_findings('pnpm-lock.yaml', text)
        self.assertEqual([x['package'] for x in found], ['@sample/driver'])
        self.assertEqual(found[0]['evidence']['line'], 3)

    def test_optional_accelerators_and_non_windows_scripts(self):
        self.write('package.json', manifest())
        self.lock({'@cbor-extract/cbor-extract-win32-x64': {'optional': True},
                   'mac-helper': {'hasInstallScript': True, 'os': ['darwin']}})
        report = check(str(self.root))
        self.assertEqual((report['route'], codes(report, 'review')), ('add-target', ['x64-only-package']))

    def test_existing_installer_policy_always_requires_review(self):
        for name, content in {
            'package.json': manifest(build={'win': {'target': 'nsis'}, 'nsis': {'artifactName': 'setup.exe', 'buildUniversalInstaller': False}}),
            'electron-builder.yml': 'win:\n  target:\n    - nsis\nnsis:\n  buildUniversalInstaller: true\n',
            'electron-builder.js': "module.exports = {\n  win: {target: 'nsis'}, nsis: {buildUniversalInstaller: true}}",
        }.items():
            with self.subTest(name=name):
                self.write('package.json', manifest())
                self.write(name, content)
                with self.assertRaisesRegex(ValueError, 'Existing buildUniversalInstaller'):
                    suggest(str(self.root))
                (self.root / name).unlink()

    def test_no_partial_script_edits(self):
        self.write('package.json', manifest())
        for expression in ("'nsis' + suffix", "['nsis', ...others]", "['zip', // 'nsis',\n'portable']",
                           "['nsis']}, artifactName: getName(), other: {a: 0", "['nsis'], target: ['zip']"):
            self.write('electron-builder.js', 'module.exports = {\n  win: {target: ' + expression + '}}')
            with self.assertRaises(ValueError):
                suggest(str(self.root))

    def test_ambiguous_yaml_refused(self):
        self.write('package.json', manifest())
        for value in ('win:\n  files:\n    - nsis\n  target: portable', 'win:\n  target:\n    - target: nsis\n      arch: *arches',
                      'win: {icon: a.ico}', 'win:\n    icon: a.ico', 'win:\n  "target": [nsis]\n  icon: a.ico',
                      'win:\n  target:\n    - nsis\nnsis: {oneClick: true}',
                      'win:\n  target:\n    - target: nsis\n      # keep\n      arch: [arm64]'):
            self.write('electron-builder.yml', value)
            with self.assertRaises(ValueError):
                suggest(str(self.root))

    def test_patch_is_applicable_and_diagnostics_are_separate(self):
        self.write('package.json', manifest(build={'win': {'target': 'nsis'}}, dependencies={'ps-list': '9.0.0'}))
        for ending in (b'\n', b''):
            p = self.root / 'package.json'
            p.write_bytes(p.read_bytes().rstrip() + ending)
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(['suggest', str(self.root), '--format', 'patch']), 0)
            self.assertIn('throws on Windows Arm64', err.getvalue())
            self.assertTrue(out.getvalue().startswith('--- a/'))
            subprocess.run(['git', 'apply', '--check', '-'], input=out.getvalue().encode(), cwd=self.root, check=True)

    def test_manifest_reads_use_one_commit_and_retry_transient_raw_failure(self):
        source = GitHubSource.__new__(GitHubSource)
        source.repository, source.revision = 'owner/repo', 'a' * 40
        source.blobs, source.cache, source.sizes, source.truncated = {'package.json': 'blob'}, {}, {}, True
        failure = ValueError('transient')
        failure.__cause__ = sources.urllib.error.HTTPError('url', 503, 'busy', {}, None)
        with patch.object(source, '_open', side_effect=failure) as raw, patch.object(source, '_api', return_value={'content': 'e30='}) as api:
            self.assertEqual(source.read('package.json'), '{}')
            self.assertEqual(source.read('package.json'), '{}')
            self.assertIn(source.revision, raw.call_args.args[0])
            api.assert_called_once_with('repos/owner/repo/git/blobs/blob')

    def test_rate_limit_says_when_to_try_again(self):
        for left, headers, wanted in ((590, {}, 'Try again in 10 minutes, or set GITHUB_TOKEN'), (-5, {'Authorization': 'Bearer secret'}, r'Try again in 1 minute\.$'), (None, {}, 'Try again later')):
            limits = {} if left is None else {'X-RateLimit-Reset': str(int(sources.time.time()) + left)}
            failure = sources.urllib.error.HTTPError('url', 403, 'limit', limits, io.BytesIO())
            with patch.object(sources.OPENER, 'open', side_effect=failure), self.assertRaisesRegex(ValueError, wanted):
                GitHubSource._open('https://api.github.com/a', headers)

    def test_token_is_not_sent_to_another_host(self):
        request = sources.urllib.request.Request('https://api.github.com/a', headers={'Authorization': 'Bearer secret'})
        for url, kept in (('https://api.github.com/b', True), ('https://example.com/b', False), ('http://api.github.com/b', False)):
            following = sources._SameHost().redirect_request(request, io.BytesIO(), 302, 'Found', {}, url)
            self.assertEqual(following.has_header('Authorization'), kept)

    def test_missing_lockfile_is_not_reported_as_clean(self):
        self.write("package.json", manifest())
        report = check(str(self.root))
        self.assertTrue(any("No JavaScript lockfile" in item for item in report["limits"]))

    def test_app_inside_a_packages_directory_is_found(self):
        self.write("packages/desktop/package.json", manifest())
        self.assertEqual(check(str(self.root))["app"]["app"], "packages/desktop/package.json")

    def test_x64_only_runtime_package_is_a_dependency_gap(self):
        self.write("package.json", manifest())
        self.lock({
            "@example/addon-win32-x64-msvc": {"version": "1.0.0", "optional": True},
            "@example/tool-win32-x64": {"version": "1.0.0", "dev": True, "optional": True},
        })
        report = check(str(self.root))
        self.assertEqual((report["route"], codes(report, "blocker")), ("dependency", ["x64-only-package"]))
        self.assertIn("@example/addon-win32-x64-msvc", report["findings"][0]["title"])

    def test_arm64_sibling_clears_the_blocker(self):
        text = "  '@example/addon-win32-x64-msvc@1.0.0':\n  '@example/addon-win32-arm64-msvc@1.0.0':\n"
        self.assertEqual(lockfile_findings("pnpm-lock.yaml", text), ([], []))

    def test_darwin_package_is_not_mistaken_for_windows(self):
        self.assertEqual(lockfile_findings("yarn.lock", '"@example/addon-darwin-x64@npm:1.0.0":\n')[0], [])

    def test_known_native_dependency_is_reported_without_npm_metadata(self):
        self.write("package.json", manifest(dependencies={"node-pty": "1.1.0"}))
        self.write("yarn.lock", "node-pty@1.1.0:\n")
        self.assertEqual(check(str(self.root))["technologies"][0]["native"], ["node-pty"])

    def test_indirect_native_dependency_is_found_in_pnpm_lockfile(self):
        self.write("package.json", manifest())
        self.write("pnpm-lock.yaml", "packages:\n  better-sqlite3@12.4.1:\n    resolution: {}\n")
        self.assertEqual(check(str(self.root))["technologies"][0]["native"], ["better-sqlite3"])

    def test_windows_target_counts_but_mac_target_and_exclusions_do_not(self):
        self.write("package.json", manifest())
        self.write("electron-builder.yml", "mac:\n  target:\n    - target: dmg\n      arch: [arm64]\n"
                   "win:\n  target: nsis\n  files:\n    - '!**/addon-win-arm64/**'\n")
        self.assertEqual(check(str(self.root))["targets"], [])
        self.write("electron-builder.yml", "win:\n  target:\n    - target: nsis\n      arch: [x64, arm64]\n")
        report = check(str(self.root))
        self.assertEqual((report["route"], report["targets"][0]["line"]), ("publish", 4))

    def test_build_script_flag_counts_as_configured(self):
        self.write("package.json", manifest(scripts={"dist:arm": "electron-builder --win --arm64"}))
        self.assertEqual(check(str(self.root))["route"], "publish")

    def test_workflow_requires_windows_and_arm64_in_one_leg(self):
        text = ("matrix:\n  include:\n    - os: windows-latest\n      arch: x64\n"
                "    - os: macos-latest\n      arch: arm64\n")
        self.assertEqual(workflow_targets("build.yml", text), [])
        self.assertEqual(len(workflow_targets("build.yml", text + "    - os: windows-11-arm\n")), 1)

    def test_release_labels(self):
        def state(*names):
            return release_state({"tag_name": "v1", "assets": [{"name": name} for name in names]})["state"]
        self.assertEqual(state("App-Setup.exe", "App-arm64.dmg"), "not-labelled")
        self.assertEqual(state("App-Setup-arm64.exe"), "labelled")
        self.assertEqual(state("app-aarch64-pc-windows-msvc.zip"), "labelled")
        self.assertEqual(state("App-arm64.dmg"), "no-windows-download")

    def test_unlabelled_release_states_its_limit(self):
        self.write("package.json", manifest())
        source = LocalSource(self.root)
        source.release = {"tag_name": "v1", "assets": [{"name": "Setup.exe"}]}
        with patch.object(check_module, "open_source", return_value=source):
            self.assertIn("can still contain Arm64 files", render_check(check("owner/repo")))

    def test_updater_warning(self):
        self.write("package.json", manifest(dependencies={"electron-updater": "6.0.0"}))
        self.assertIn("updater", codes(check(str(self.root)), "review"))

    def test_extra_files_and_pinned_flags_are_visible(self):
        self.write('package.json', manifest(build={'extraResources': [{'from': 'build/backend'}]},
                                            scripts={'dist': 'electron-builder --win nsis --x64'}))
        self.lock({'sample': {'version': '1'}})
        report = check(str(self.root))
        self.assertEqual(codes(report, 'review'), ['extra-files', 'pinned-x64-flag'])

    def test_package_that_refuses_arm64_is_not_reported_as_clean(self):
        self.write("package.json", manifest(dependencies={"ps-list": "^9.0.0"}))
        self.lock({"ps-list": {"version": "9.0.0"}})
        report = check(str(self.root))
        self.assertEqual((report["route"], codes(report, "blocker")), ("dependency", ["refuses-arm64"]))
        self.assertIn("throws on Windows Arm64", render_check(report))

    def test_check_does_not_write_and_control_characters_are_escaped(self):
        self.write("package.json", manifest())
        self.write("tools/x64/helper.exe", "fixture")
        before = sorted(path.name for path in self.root.rglob("*"))
        output = render_check({**check(str(self.root)), "target": "bad\x1b[31m"})
        self.assertNotIn("\x1b", output)
        self.assertIn("tools/x64/helper.exe", output)
        self.assertEqual(before, sorted(path.name for path in self.root.rglob("*")))

    def test_cli_json_and_invalid_target(self):
        self.write("package.json", manifest())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["check", str(self.root), "--json"]), 0)
        self.assertEqual(json.loads(output.getvalue())["schema_version"], 2)
        with redirect_stderr(io.StringIO()) as error:
            self.assertEqual(main(["check", "not a repository"]), 1)
        self.assertIn("owner/repository", error.getvalue())

    def test_suggest_package_json_keeps_other_targets_and_the_file(self):
        self.write("package.json", manifest(build={"win": {"target": ["nsis", "portable"]}}))
        before = (self.root / "package.json").read_bytes()
        result = suggest(str(self.root))
        self.assertIn('+            "arm64"', result["diff"])
        self.assertIn('+      "buildUniversalInstaller": false', result["diff"])
        self.assertIn('         "portable"', result["diff"])
        self.assertIsNone(result["combined_reason"])
        self.assertEqual(before, (self.root / "package.json").read_bytes())

    def test_suggest_avoids_two_installers_with_one_name(self):
        self.write("package.json", manifest(build={
            "win": {"target": "nsis"}, "nsis": {"artifactName": "${productName}-Setup.${ext}"},
        }))
        result = suggest(str(self.root))
        self.assertIn("overwrite", result["combined_reason"])
        self.assertNotIn("buildUniversalInstaller", result["diff"])

    def test_suggest_yaml_forms(self):
        for target, expected in (
            ("    - nsis\n", "+      arch: [x64, arm64]"),
            ("    - target: nsis\n      arch: [x64]\n", "+      arch: [x64, arm64]"),
            ("    - target: nsis\n      arch:\n        - x64\n", "+        - arm64"),
        ):
            with self.subTest(target=target):
                self.write("package.json", manifest())
                self.write("electron-builder.yml", "win:\n  target:\n" + target + "nsis:\n  oneClick: false\n")
                result = suggest(str(self.root))
                self.assertIn(expected, result["diff"])
                self.assertIn("+  buildUniversalInstaller: false", result["diff"])

    def test_suggest_reads_a_list_right_below_its_name(self):
        for target, expected in (('  - nsis\n', '+  - target: nsis\n+    arch: [x64, arm64]'), ('  - zip\n  - target: nsis\n    arch: [x64]\n', '+    arch: [x64, arm64]'),
                                 ('  - target: nsis\n    arch:\n      - x64\n  artifactName: "app-${arch}.exe"\n', '+      - arm64')):
            with self.subTest(target=target):
                self.write('package.json', manifest())
                self.write('electron-builder.yml', 'win:\n  target:\n' + target + '  icon: a.ico\n')
                self.assertIn(expected, suggest(str(self.root))['diff'])
        # The list names 32-bit too, so nothing gets lost.
        self.write('package.json', manifest(scripts={'dist': 'electron-builder --win --ia32'}))
        self.write('electron-builder.yml', 'win:\n  target:\n  - target: nsis\n    arch: [x64, ia32]\n')
        self.assertIn('+    arch: [x64, ia32, arm64]', suggest(str(self.root))['diff'])

    def test_suggest_says_when_the_installer_already_has_arm64(self):
        for target in ('    - target: nsis\n      arch: [x64, arm64]\n', '    - target: nsis\n      arch:\n        - x64\n        - arm64\n'):
            self.write('package.json', manifest())
            self.write('electron-builder.yml', 'win:\n  target:\n' + target)
            with self.assertRaisesRegex(ValueError, 'already has Arm64, so there is nothing to add'):
                suggest(str(self.root))
        (self.root / 'electron-builder.yml').unlink()
        self.write('package.json', manifest(build={'win': {'target': [{'target': 'nsis', 'arch': ['x64', 'arm64']}]}}))
        with self.assertRaisesRegex(ValueError, 'already has Arm64, so there is nothing to add'):
            suggest(str(self.root))

    def test_suggest_leaves_an_installer_from_a_ready_folder_alone(self):
        self.write('package.json', manifest(scripts={'release': 'electron-builder --win --x64 --prepackaged out/app-win32-x64'}, build={'win': {'target': 'nsis'}}))
        with self.assertRaisesRegex(ValueError, 'would hold the same app'):
            suggest(str(self.root))

    def test_arm64_script_that_no_workflow_runs(self):
        scripts = {'dist:x64': 'electron-builder --win --x64', 'dist:arm': 'electron-builder --win --arm64'}
        job = 'jobs:\n  build:\n    runs-on: windows-latest\n    steps:\n      - run: yarn {}\n'
        self.write('package.json', manifest(scripts=scripts))
        for command, found in (('dist:x64', True), ('dist:arm', False), ('dist:${{ matrix.arch }}', False), ('test', False)):
            self.write('.github/workflows/build.yml', job.format(command))
            report = check(str(self.root))
            self.assertEqual((report['route'], 'unused-arm64-script' in codes(report, 'action')), ('publish', found), command)
            self.assertEqual('Finish the Arm64 build' in report['smallest_change'], found)
        self.write('.github/workflows/build.yml', job.format('dist:x64'))
        self.assertIn('We found no workflow that runs the Arm64 scripts', render_check(check(str(self.root))))
        self.write('package.json', manifest(scripts={**scripts, 'dist:all': 'yarn dist:arm'}))
        self.assertNotIn('unused-arm64-script', codes(check(str(self.root))))
        self.write('package.json', manifest(scripts=scripts))
        for name, text in (('.github/actions/package/action.yml', 'runs:\n  using: composite\n  steps:\n    - run: yarn dist:arm\n      shell: bash\n'), ('release.sh', 'yarn dist:arm\n'), ('build.mjs', "run('yarn dist:arm')\n")):
            self.assertIn('unused-arm64-script', codes(check(str(self.root))), name)
            self.write(name, text)
            self.assertNotIn('unused-arm64-script', codes(check(str(self.root))), name)
            (self.root / name).unlink()

    def test_electron_left_over_in_a_tauri_app(self):
        left = {'name': 'sample', 'scripts': {'build': 'tauri build'}, 'devDependencies': {'electron': '23.1.3', '@tauri-apps/cli': '2.0.0'}, 'build': {'win': {'target': ['zip']}}}
        self.write('package.json', left)
        self.write('src-tauri/tauri.conf.json', {})
        self.write('src-tauri/Cargo.toml', '[package]\nname = "sample"\nversion = "1.0.0"\n')
        self.write('src-tauri/src/main.rs', 'fn main() {}\n')
        self.assertEqual([item['id'] for item in check(str(self.root))['technologies']], ['rust'])
        for extra in ({'scripts': {'start': 'electron .'}}, {'scripts': {'start': 'node_modules/.bin/electron .'}}, {'scripts': {'start': '.\\node_modules\\.bin\\electron.cmd .'}}, {'scripts': {'start': 'electron.cmd .'}},
                      {'scripts': {'start': 'node node_modules/electron/cli.js .'}}, {'devDependencies': {**left['devDependencies'], 'electron-builder': '26.0.0'}}):
            self.write('package.json', {**left, **extra})
            self.assertIn('electron', [item['id'] for item in check(str(self.root))['technologies']], extra)
        for command in ('echo electron-free', 'node tools/electron.js', 'node src/electron/notes.js'):
            self.write('package.json', {**left, 'scripts': {'build': command}})
            self.assertEqual([item['id'] for item in check(str(self.root))['technologies']], ['rust'], command)
        self.write('dev.js', "spawn('electron', ['.'])\n")
        self.assertIn('electron', [item['id'] for item in check(str(self.root))['technologies']])

    def test_suggest_protects_x64_users_of_self_updating_apps(self):
        build = {"win": {"target": "nsis"}}
        self.write("package.json", manifest(build=build, dependencies={"electron-updater": "^6.8.0"}))
        result = suggest(str(self.root))
        self.assertIn("x64 users", result["combined_reason"])
        self.assertNotIn("buildUniversalInstaller", result["diff"])
        build["win"]["artifactName"] = "${productName}-${version}-${arch}.${ext}"
        self.write("package.json", manifest(build=build, dependencies={"electron-updater": "^6.8.0"}))
        self.assertIsNone(suggest(str(self.root))["combined_reason"])
        self.write("package.json", manifest(build=build, dependencies={"electron-updater": "^6.6.2"}))
        with self.assertRaisesRegex(ValueError, "choose by processor"):
            suggest(str(self.root))

    def test_suggest_does_not_use_an_option_the_builder_lacks(self):
        for version in ("^25.1.8", "latest", "catalog:"):
            with self.subTest(version=version):
                self.write("package.json", manifest(
                    build={"win": {"target": "nsis"}}, devDependencies={"electron": "45.0.0", "electron-builder": version},
                ))
                self.assertNotIn("buildUniversalInstaller", suggest(str(self.root))["diff"])

    def test_custom_updater_is_not_reported_as_a_packaging_change(self):
        self.write("package.json", manifest())
        self.lock({"left-pad": {"version": "1.0.0"}})
        for line in ("const name = `app.setup.${version}.exe`;", "assets.filter((it) => it.name.endsWith('.exe'))"):
            with self.subTest(line=line):
                self.write("src/main/update.ts", f"fetch(releaseUrl);\n{line}\n")
                report = check(str(self.root))
                self.assertIn("custom-updater", codes(report, "action"))
                self.assertIn("src/main/update.ts:2", render_check(report))

    def test_updaters_that_are_safe_or_unrelated_are_not_flagged(self):
        self.write("package.json", manifest())
        self.lock({"left-pad": {"version": "1.0.0"}})
        for text in (
            "fetch(url);\nconst name = `app.${process.arch}.exe`;\n",
            "fetch(url);\nconst suffix = process.platform === 'win32' ? '.exe' : '';\n",
            "// fetch app.setup.exe\n",
            "fetch(url);\nspawn('powershell.exe');\nconst updater = path.join(root, 'Update.exe');\n",
            r'fetch(url); const file = `${systemRoot}\\powershell.exe`;' + '\n' + r'return /^Foo-.*\.Setup\.exe$/i.test(name);',
        ):
            with self.subTest(text=text):
                self.write("src/main/updater.ts", text)
                self.assertNotIn("custom-updater", codes(check(str(self.root))))

    def test_suggest_respects_a_custom_updater(self):
        self.write("package.json", manifest(build={"win": {"target": "nsis"}}))
        self.write("src/main/update.ts", "fetch(url);\nconst name = `app.${version}.exe`;\n")
        self.assertIn("x64 users", suggest(str(self.root))["combined_reason"])

    def test_suggest_javascript_forms(self):
        self.write("package.json", manifest())
        for target, expected in (
            ("target: 'nsis'", "target: [{ target: 'nsis', arch: ['x64', 'arm64'] }]"),
            ("target: ['nsis', 'zip']", "target: [{ target: 'nsis', arch: ['x64', 'arm64'] }, 'zip']"),
            ("target: [{ target: 'nsis' }, { target: 'portable' }]",
             "target: [{ target: 'nsis', arch: ['x64', 'arm64'] }, { target: 'portable' }]"),
            ("target: [{ target: 'nsis', arch: ['x64'] }]", "arch: ['x64', 'arm64']"),
        ):
            with self.subTest(target=target):
                self.write("electron-builder.config.js", "module.exports = {\n  mac: { target: ['dmg'] },\n  win: {\n    "
                           + target + ",\n    icon: 'a.ico'\n  },\n  nsis: {\n    oneClick: false\n  }\n};\n")
                result = suggest(str(self.root))
                self.assertIn(expected, result["diff"])
                self.assertIn("+    buildUniversalInstaller: false,", result["diff"])
                self.assertIn(" module.exports", result["diff"])

    def test_suggest_adds_the_default_installer_to_yaml(self):
        self.write("electron-builder.yml", "win: # Windows\n  # the name of the exe\n  executableName: sample\n  files:\n    - nsis\nnsis:\n  artifactName: ${name}-${version}-setup.${ext}\n")
        for command in ("electron-builder --win", "electron-builder --win --publish always", "electron-builder --win nsis", "electron-builder --dir"):
            with self.subTest(command=command):
                self.write("package.json", manifest(scripts={"dist": command}))
                self.assertEqual(self.applied("electron-builder.yml", keep=False).split("  # the name")[0], "win: # Windows\n  target:\n    - target: nsis\n      arch: [x64, arm64]\n")
        self.assertIn("no ${arch}", suggest(str(self.root))["combined_reason"])
        self.write("package.json", manifest(scripts={"dist": "electron-builder --win portable", "try": "electron-builder --win --dir"}))
        with self.assertRaisesRegex(ValueError, "doesn't make an NSIS installer. Run that command"):
            suggest(str(self.root))
        self.write("package.json", manifest(scripts={"x64": "electron-builder --win --x64 --dir", "arm64": "electron-builder --win --arm64 --dir"}))
        with self.assertRaisesRegex(ValueError, "already builds for Arm64"):
            suggest(str(self.root))

    def test_suggest_keeps_an_existing_combined_installer(self):
        target = [{"target": "nsis", "arch": ["x64", "ia32"]}]
        cases = {
            "package.json": manifest(build={"win": {"target": target}}),
            "electron-builder.yml": "win:\n  target:\n    - target: nsis\n      arch:\n        - x64\n        - ia32\n",
            "electron-builder.js": "module.exports = {\n  win: { target: [{ target: 'nsis', arch: ['x64', 'ia32'] }] }\n};\n",
        }
        for name, value in cases.items():
            with self.subTest(name=name):
                self.write("package.json", manifest())
                self.write(name, value)
                result = suggest(str(self.root))
                self.assertIn("already ships one installer", result["combined_reason"])
                self.assertNotIn("buildUniversalInstaller", result["diff"])
                (self.root / name).unlink()

    def applied(self, name: str, keep: bool = True) -> str:
        """The file after `suggest`, applied with Git."""
        diff, before = suggest(str(self.root))["diff"], (self.root / name).read_bytes()
        subprocess.run(["git", "apply", "-"], cwd=self.root, input=diff.encode("utf-8"), check=True, capture_output=True)
        after = (self.root / name).read_text(encoding="utf-8")
        if not keep:
            (self.root / name).write_bytes(before)
        return after

    def test_suggest_json_keeps_layout_and_comments(self):
        self.write("package.json", manifest())
        for target, expected in (
            ('"target": "nsis"', '"target": [{ "target": "nsis", "arch": ["x64", "arm64"] }]'),
            ('"target": ["nsis", "zip"]', '"target": [{ "target": "nsis", "arch": ["x64", "arm64"] }, "zip"]'),
            ('"target": [{ "target": "nsis" }]', '"target": [{ "target": "nsis", "arch": ["x64", "arm64"] }]'),
            ('"target": [{ "target": "nsis", "arch": "x64" }]', '"arch": ["x64", "arm64"]'),
            ('"target": [{ "target": "nsis", "arch": ["x64"] }]', '"arch": ["x64", "arm64"]'),
            ('"target": [\n      {\n        "target": "nsis",\n        "arch": [\n          "x64"\n        ]\n      }\n    ]', '          "x64",\n          "arm64"\n'),
            ('"icon": "a.ico"', '"target": [{ "target": "nsis", "arch": ["x64", "arm64"] }],\n    "icon"'),
        ):
            with self.subTest(target=target):
                self.write("electron-builder.json", '{\n  "files": ["dist/**/*", "!**/*.map"],\n  "win": {\n    ' + target + '\n  },\n  "nsis": { "oneClick": false }\n}\n')
                after = self.applied("electron-builder.json")
                self.assertIn(expected, after)
                self.assertIn('"files": ["dist/**/*", "!**/*.map"],', after)
                self.assertFalse(json.loads(after)["nsis"]["buildUniversalInstaller"])

    def test_suggest_json5(self):
        self.write("package.json", manifest())
        self.write("electron-builder.json5", "// See https://www.electron.build\n{\n  appId: 'it\\'s.app', /* the id */\n  win: {\n    target: [\n      {\n        target: 'nsis',\n"
                   "        arch: ['x64',],\n      },\n    ],\n    artifactName: '${name}_${version}_${arch}.${ext}', // \"quoted\"\n  },\n}\n")
        after = self.applied("electron-builder.json5")
        self.assertIn("        arch: ['x64', 'arm64',],\n", after)
        self.assertIn("\n  nsis: { buildUniversalInstaller: false },\n  win: {", after)
        self.assertIn("// See https://www.electron.build\n{\n  appId: 'it\\'s.app', /* the id */\n", after)

    def test_suggest_refuses_unclear_json(self):
        self.write("package.json", manifest())
        for text in ('{ "win": { "target": getTargets() } }', '{ "win": { "target": "nsis" }, "win": { "target": "zip" } }', '{ "win": { "target": "nsis" }',
                     '{ "extends": "./base.json", "win": { "target": "nsis" } }', '{ "win": { "target": [{ "target": "nsis", "arch": ["x64", "arm64"] }] } }'):
            with self.subTest(text=text):
                self.write("electron-builder.json", text)
                with self.assertRaises(ValueError):
                    suggest(str(self.root))

    def test_suggest_package_json_with_its_own_layout(self):
        self.write("package.json", '{\n  "devDependencies": { "electron": "45.0.0", "electron-builder": "26.0.0" },\n  "build": { "win": { "target": ["nsis"] } }\n}\n')
        after = self.applied("package.json")
        self.assertIn('"devDependencies": { "electron": "45.0.0", "electron-builder": "26.0.0" },', after)
        self.assertEqual(json.loads(after)["build"]["win"]["target"], [{"target": "nsis", "arch": ["x64", "arm64"]}])

    def test_suggest_finds_the_file_for_the_installer(self):
        installer = "win:\n  target:\n    - nsis\n"
        store = "extends: ./electron-builder.yml\nwin:\n  target:\n    - target: appx\n      arch: [x64]\n"
        self.write("package.json", manifest())
        self.write("electron-builder.yml", installer)
        self.write("electron-builder.store.yml", store)
        result = suggest(str(self.root))
        self.assertEqual(result["path"], "electron-builder.yml")
        self.assertIn("electron-builder.store.yml", result["steps"][-2])
        self.assertIn("website", result["steps"][-1])
        # Two files that both make installers: the release command decides.
        self.write("electron-builder.store.yml", installer)
        for command, expected in (("electron-builder --win", "electron-builder.yml"), ("electron-builder --win --config electron-builder.store.yml", "electron-builder.store.yml"),
                                  ("electron-builder -c ./electron-builder.store.yml", "electron-builder.store.yml")):
            with self.subTest(command=command):
                self.write("package.json", manifest(scripts={"dist": command, "mac": "electron-builder --mac --config other.yml", "postinstall": "electron-builder install-app-deps"}))
                self.assertEqual(suggest(str(self.root))["path"], expected)
        self.write("package.json", manifest(scripts={"a": "electron-builder --win", "b": "electron-builder --win --config electron-builder.store.yml"}))
        self.assertEqual(suggest(str(self.root))["path"], "electron-builder.yml")
        (self.root / "electron-builder.store.yml").rename(self.root / "electron-builder.release.yml")
        for scripts in ({}, {"a": "electron-builder --win", "b": "electron-builder --win --config electron-builder.release.yml"}, {"a": "electron-builder --config $CONFIG"}):
            with self.subTest(scripts=scripts):
                self.write("package.json", manifest(scripts=scripts))
                with self.assertRaisesRegex(ValueError, "Multiple candidate"):
                    suggest(str(self.root))

    def test_suggest_follows_every_way_to_name_a_settings_file(self):
        installer = "win:\n  target:\n    - nsis\n"
        self.write("electron-builder.yml", installer)
        self.write("electron-builder.release.yml", installer)
        self.write("package.json", manifest(scripts={"dist": "electron-builder", "release": "node release.js"}))
        step = ".github/workflows/release.yml"
        for command in ("npm run dist -- --config electron-builder.release.yml", "npx electron-builder@26 --win --config electron-builder.release.yml",
                        "npx electron-builder \\\n            --win --config electron-builder.release.yml", "npx electron-builder `\n            --win --config electron-builder.release.yml",
                        "npx electron-builder --win --config other/electron-builder.release.yml", "./node_modules/.bin/electron-builder --config electron-builder.release.yml",
                        "node node_modules/electron-builder/cli.js --config electron-builder.release.yml", "electron-builder.cmd --config electron-builder.release.yml"):
            with self.subTest(command=command):
                self.write(step, f"jobs:\n  a:\n    steps:\n      - run: |\n          {command}\n")
                with self.assertRaisesRegex(ValueError, "Multiple candidate"):
                    suggest(str(self.root))
        for path, text in ((step, "jobs:\n  a:\n    steps:\n      - run: >\n          npx electron-builder --win\n          --config electron-builder.release.yml\n"),
                           (step, "jobs:\n  a:\n    steps:\n      - uses: samuelmeuli/action-electron-builder@v1\n        with:\n          args: --config electron-builder.release.yml\n"),
                           (".github/actions/build/action.yml", "runs:\n  steps:\n    - run: npx electron-builder --config electron-builder.release.yml\n"),
                           ("appveyor.yml", "build_script:\n  - npx electron-builder --config electron-builder.release.yml\n"), ("Makefile", "dist:\n\tnpx electron-builder -c electron-builder.release.yml\n"),
                           ("packages/tools/src/release/publish.ts", "await exec('electron-builder', ['--config', 'electron-builder.release.yml']);\n"),
                           ("scripts/anything.js", "execSync('npx electron-builder --win --config electron-builder.release.yml');\n"),
                           ("scripts/release.js", "execSync(`npx electron-builder --win --config electron-builder.${channel}.yml`);\n"),
                           *((path, "npx electron-builder --win --config electron-builder.release.yml\n") for path in
                             (".travis.yml", "Jenkinsfile", "bitbucket-pipelines.yml", "gulpfile.js", "project.json", ".releaserc.json", "build/release.js", "installer/make.js"))):
            with self.subTest(path=path, text=text):
                (self.root / step).unlink(missing_ok=True)
                self.write(path, text)
                with self.assertRaisesRegex(ValueError, "Multiple candidate"):
                    suggest(str(self.root))
                (self.root / path).unlink()
        self.assertEqual(suggest(str(self.root))["path"], "electron-builder.yml")
        self.write("release.js", "require('electron-builder').build({ config: 'electron-builder.release.yml' });\n")
        with self.assertRaisesRegex(ValueError, "Multiple candidate"):
            suggest(str(self.root))

    def test_suggest_keeps_the_scripts_of_packages_apart(self):
        installer = "win:\n  target:\n    - nsis\n"
        self.write("package.json", {"name": "root"})
        self.write("packages/app/electron-builder.release.yml", installer)
        self.write("packages/app/electron-builder.yml", installer)
        self.write("packages/app/package.json", manifest(scripts={"build": "electron-builder --config electron-builder.release.yml"}))
        for command, clear in (("yarn build --minify", True), ("yarn workspace app build --config electron-builder.yml", False)):
            with self.subTest(command=command):
                self.write("packages/web/package.json", {"name": "web", "scripts": {"build": "vite build", "prod": command}})
                if clear:
                    self.assertEqual(suggest(str(self.root))["path"], "packages/app/electron-builder.release.yml")
                else:
                    with self.assertRaisesRegex(ValueError, "Multiple candidate"):
                        suggest(str(self.root))

    def test_suggest_checks_the_command_when_one_file_makes_an_installer(self):
        self.write("electron-builder.yml", "win:\n  target:\n    - msi\n")
        self.write("electron-builder.win7.yml", "win:\n  target:\n    - nsis\n")
        self.write("package.json", manifest(scripts={"dist": "electron-builder --win"}))
        with self.assertRaisesRegex(ValueError, "Multiple candidate"):
            suggest(str(self.root))
        self.write("package.json", manifest(scripts={"dist": "electron-builder --win --config electron-builder.win7.yml"}))
        self.assertEqual(suggest(str(self.root))["path"], "electron-builder.win7.yml")
        self.write("package.json", manifest(scripts={"dist": "electron-builder --win"}))
        for other, text in (("electron-builder.win7.yml", "win:\n  target:\n    - msi\n"), ("electron-builder.beta.yml", "win:\n  target:\n    - nsis\n")):
            with self.subTest(other=other):
                (self.root / "electron-builder.win7.yml").unlink(missing_ok=True)
                self.write("electron-builder.yml", "win:\n  target:\n    - nsis\n")
                self.write(other, text)
                self.write("package.json", manifest(scripts={"dist": "electron-builder --win", "other": f"electron-builder --win --config {other}"}))
                self.assertEqual(suggest(str(self.root))["path"], "electron-builder.yml")
                self.write("scripts/release.js", f"run('electron-builder --config {other}');\n")
                with self.assertRaisesRegex(ValueError, "Multiple candidate"):
                    suggest(str(self.root))
                (self.root / "scripts/release.js").unlink()

    def test_suggest_warns_when_a_command_names_the_installer(self):
        self.write("electron-builder.yml", "win:\n  target:\n    - nsis\n")
        for command, warns in (("electron-builder --win nsis", True), ("electron-builder --win portable nsis --x64", True), ("electron-builder -w nsis", True),
                               ("electron-builder --win", False), ("electron-builder --win --x64", False), ("electron-builder --win nsis --x64 --arm64", False), ("electron-builder --mac dmg", False)):
            with self.subTest(command=command):
                self.write("package.json", manifest(scripts={"dist": command}))
                self.assertEqual("ignores the architectures" in " ".join(suggest(str(self.root))["steps"]), warns)
        self.write("package.json", manifest(scripts={"dist": "electron-builder --win nsis:x64"}))
        self.assertIn("Remove `:x64` and add", " ".join(suggest(str(self.root))["steps"]))
        self.write("package.json", manifest(scripts={"dist": "electron-builder --win", "dev": "electron-builder --win nsis --config electron-builder.dev.yml"}))
        self.write("electron-builder.dev.yml", "win:\n  target:\n    - nsis\n")
        self.assertNotIn("ignores the architectures", " ".join(suggest(str(self.root))["steps"]))

    def test_suggest_warns_when_native_packages_are_not_prepared(self):
        for native, setting, warns in ((True, "npmRebuild: false", True), (True, "npmRebuild: true", False), (True, "# npmRebuild: false", False), (True, "extraMetadata: { npmRebuild: false }", False), (True, "npmRebuild: false\nbeforePack: ./rebuild.js", False), (False, "npmRebuild: false", False)):
            with self.subTest(native=native, setting=setting):
                self.write("package.json", manifest(**({"dependencies": {"better-sqlite3": "12.0.0"}} if native else {})))
                self.write("electron-builder.yml", f"{setting}\nwin:\n  target:\n    - nsis\n")
                self.assertEqual("`npmRebuild` is off" in " ".join(suggest(str(self.root))["steps"]), warns)

    def test_suggest_says_what_to_do_without_an_installer(self):
        self.write("package.json", manifest(build={"win": {"target": ["dir"]}}))
        self.write("setup.nsi", "OutFile setup.exe\n")
        with self.assertRaisesRegex(ValueError, "package.json asks for `dir`. .* setup.nsi seems to make the present one"):
            suggest(str(self.root))
        self.write("package.json", manifest(build={"win": {"target": ["msi", "zip"]}}))
        with self.assertRaisesRegex(ValueError, "package.json asks for `msi` and `zip`. Add arm64 to that target by hand"):
            suggest(str(self.root))
        self.write("package.json", {"name": "app", "devDependencies": {"electron": "45.0.0", "electron-packager": "17.1.2"}})
        self.write("tools/build-installer-windows.ts", "import type { ArchOption } from 'electron-packager';\n")
        self.write("tools/build-windows.ts", "import packager from 'electron-packager';\nawait packager({ platform: 'win32' });\n")
        with self.assertRaisesRegex(ValueError, "uses Electron Packager, in tools/build-windows.ts"):
            suggest(str(self.root))

    def test_suggest_lets_people_choose_the_settings(self):
        for folder in ("", "app/"):
            self.write(f"{folder}package.json", manifest(build={"win": {"target": "nsis"}}))
        with self.assertRaisesRegex(ValueError, "Multiple candidate.*package.json, app/package.json. .*`--app`"):
            suggest(str(self.root))
        for path in ("package.json", "app/package.json"):
            self.assertEqual(suggest(str(self.root), app=path)["path"], path)

    def test_suggest_changes_the_file_that_others_inherit_from(self):
        self.write("package.json", manifest(scripts={"dist": "electron-builder --win", "try": "electron-builder --win --config electron-builder.unsigned.json"}))
        self.write("electron-builder.json", '{ "win": { "target": "nsis" } }\n')
        self.write("electron-builder.unsigned.json", '{\n  "extends": "./electron-builder.json",\n  "win": { "forceCodeSigning": false }\n}\n')
        self.assertEqual(suggest(str(self.root))["path"], "electron-builder.json")
        self.write("electron-builder.unsigned.json", '{\n  "extends": "./electron-builder.json",\n  "win": { "target": "nsis" }\n}\n')
        with self.assertRaisesRegex(ValueError, "Multiple candidate"):
            suggest(str(self.root))

    def test_suggest_never_drops_the_32_bit_version(self):
        for command, target, stops in (("electron-builder --win --x64 --ia32", "nsis", True), ("./node_modules/.bin/build --windows --ia32", "nsis", True), ("electron-builder --linux --ia32", "nsis", False),
                                       ("electron-builder --win --x64 --ia32", [{"target": "nsis", "arch": ["x64", "ia32"]}], False)):
            with self.subTest(command=command, target=target):
                self.write("package.json", manifest(scripts={"dist": command}, build={"win": {"target": target}}))
                if stops:
                    with self.assertRaisesRegex(ValueError, "also builds for 32-bit PCs"):
                        suggest(str(self.root))
                else:
                    self.assertIn("arm64", suggest(str(self.root))["diff"])

    def test_suggest_finds_every_way_to_ask_for_32_bit(self):
        plain = {"win": {"target": "nsis"}}
        step = "jobs:\n  a:\n    steps:\n      - "
        for path, text, build, stops in (
            (".github/workflows/a.yml", step + "run: npm run dist -- --win --ia32\n", plain, True),
            (".github/workflows/a.yml", step + "uses: samuelmeuli/action-electron-builder@v1\n        with:\n          args: --win --ia32\n", plain, True),
            (".github/workflows/a.yml", step + "run: npm run dist -- --linux --ia32\n", plain, False),
            (".github/workflows/a.yml", step.replace("steps:", "strategy:\n      matrix:\n        arch: [x64, ia32]\n    steps:") + "run: npm run dist -- --${{ matrix.arch }}\n", plain, True),
            (".github/workflows/a.yml", step + "run: npm run dist\n      # - run: npm run dist -- --win --ia32\n", plain, False),
            ("scripts/build.js", "const { build, Arch, Platform } = require('electron-builder');\nbuild({ targets: Platform.WINDOWS.createTarget('nsis', Arch.x64, Arch.ia32) });\n", plain, True),
            ("scripts/build.js", "require('electron-builder').build({ win: [], ia32: true });\n", plain, True),
            ("scripts/build.js", "const { build, Arch, Platform } = require('electron-builder');\nbuild({ targets: Platform.WINDOWS.createTarget('nsis', Arch['x64'], Arch['ia32']) });\n", plain, True),
            ("scripts/hook.js", "const { Arch } = require('electron-builder');\nexports.default = (context) => { if (context.arch === Arch.ia32) return; exec('sign'); };\n", plain, False),
            ("scripts/build.cmd", "npx electron-builder --win --ia32\n", {"win": {"target": ["nsis", {"target": "portable", "arch": ["x64", "ia32"]}]}}, True),
        ):
            with self.subTest(path=path, text=text):
                self.write("package.json", manifest(scripts={"dist": "electron-builder"}, build=build))
                self.write(path, text)
                if stops:
                    with self.assertRaisesRegex(ValueError, "also builds for 32-bit PCs"):
                        suggest(str(self.root))
                else:
                    self.assertIn("arm64", suggest(str(self.root))["diff"])
                (self.root / path).unlink()

    def test_suggest_does_not_take_a_comment_for_the_32_bit_version(self):
        self.write("package.json", manifest(scripts={"dist": "electron-builder --win --x64 --ia32"}))
        for name, text in (("electron-builder.yml", "win:\n  # ia32 is gone\n  target:\n    - nsis\n"),
                           ("electron-builder.yml", "win:\n  target:\n    - target: nsis\n      arch: [x64]\n    - target: portable\n      arch: [ia32]\n"),
                           ("electron-builder.json5", "{ win: { target: [{ target: 'nsis', arch: ['x64'/*, 'ia32'*/] }] } }\n"),
                           ("electron-builder.js", "module.exports = {\n  win: {\n    target: [{ target: 'nsis', arch: ['x64'] }], // no ia32\n  },\n};\n")):
            with self.subTest(text=text):
                self.write(name, text)
                try:
                    with self.assertRaisesRegex(ValueError, "also builds for 32-bit PCs"):
                        suggest(str(self.root))
                finally:
                    (self.root / name).unlink()
        self.write("electron-builder.yml", "win:\n  target:\n    - target: nsis\n      arch:\n        - x64\n        - ia32\n")
        self.assertIn("arm64", suggest(str(self.root))["diff"])

    def test_suggest_stops_when_the_build_chooses_the_kind_of_package(self):
        self.write("package.json", manifest(scripts={"dist": "electron-builder"}))
        bare, named = "win:\n  icon: a.ico\n", "win:\n  target:\n    - nsis\n"
        for path, text, settings, stops in (
            (".github/workflows/a.yml", "npm run dist -- --win portable", bare, True), (".github/workflows/a.yml", "npm run dist -- --win portable", named, False),
            (".github/workflows/a.yml", "npm run dist -- '--win' 'portable'", bare, True), ("Makefile", "npm run dist -- -w msi", bare, True), (".github/workflows/a.yml", "npm run dist -- --win --x64", bare, False),
            (".github/workflows/a.yml", "npm run dist -- -c.win.target=portable", bare, True), (".github/workflows/a.yml", "npm run dist -- -c.win.target=portable", named, True),
            ("scripts/release.js", "require('electron-builder').build({ win: ['portable'] });", bare, True),
        ):
            with self.subTest(path=path, text=text, settings=settings):
                self.write("electron-builder.yml", settings)
                self.write(path, f"jobs:\n  a:\n    steps:\n      - run: {text}\n" if path.endswith(".yml") else f"dist:\n\t{text}\n" if path == "Makefile" else text + "\n")
                if stops:
                    with self.assertRaisesRegex(ValueError, "can choose (another kind|the kind of package)"):
                        suggest(str(self.root))
                else:
                    self.assertIn("arm64", suggest(str(self.root))["diff"])
                (self.root / path).unlink()

    def test_suggest_leaves_the_app_that_this_app_makes_alone(self):
        self.write("app/package.json", manifest(build={"win": {"target": "zip"}}))
        self.write("runtime/template/package.json", manifest(build={"win": {"target": "nsis"}}))
        with self.assertRaisesRegex(ValueError, "another app than app/package.json.*--app runtime/template/package.json"):
            suggest(str(self.root))
        self.assertEqual(suggest(str(self.root), app="runtime/template/package.json")["path"], "runtime/template/package.json")

    def test_a_package_json_that_cannot_be_read_is_named(self):
        self.write("package.json", "{\n  // The app\n  \"name\": \"app\"\n}\n")
        self.assertIn("package.json is not plain JSON, so it was not read.", check(str(self.root))["limits"])
        self.write("package.json", {})
        self.assertFalse([line for line in check(str(self.root))["limits"] if "plain JSON" in line])

    def test_a_build_script_with_a_tool_from_electron_is_no_app(self):
        self.write("scripts/upgrade/package.json", {"name": "app", "devDependencies": {"electron-builder": "26.0.0"}})
        self.assertIsNone(check(str(self.root))["app"])
        self.write("scripts/upgrade/package.json", manifest())
        self.assertEqual(check(str(self.root))["app"]["app"], "scripts/upgrade/package.json")

    def test_suggest_never_changes_only_the_store_file(self):
        self.write("package.json", manifest())
        self.write("electron-builder.yml", "win:\n  target:\n    - portable\n")
        self.write("electron-builder.store.yml", "win:\n  target:\n    - nsis\n")
        with self.assertRaisesRegex(ValueError, "Multiple candidate"):
            suggest(str(self.root))

    def test_suggest_says_when_the_build_rewrites_the_file(self):
        self.write("package.json", manifest())
        self.write("electron-builder.json", '{ "win": { "target": "nsis" } }\n')
        self.write(".github/workflows/build.yml", "jobs:\n  a:\n    steps:\n      - run: node -e \"fs.writeFileSync('electron-builder.json', text)\"\n")
        self.assertIn(".github/workflows/build.yml rewrites electron-builder.json", suggest(str(self.root))["steps"][0])

    def test_suggest_says_when_a_workflow_takes_the_first_installer(self):
        self.write("package.json", manifest())
        self.write(".github/workflows/build.yml", "jobs:\n  a:\n    steps:\n      - run: APP=$(find dist -name \"*.exe\" | grep -v setup | head -n 1)\n")
        for text, warns in (("win:\n  target:\n    - nsis\n", True), ("win:\n  target:\n    - nsis\nnsis:\n  artifactName: setup.${ext}\n", False)):
            with self.subTest(text=text):
                self.write("electron-builder.yml", text)
                self.assertEqual("build.yml, line 4, takes the first" in suggest(str(self.root))["steps"][0], warns)

    def test_suggest_refuses_computed_javascript(self):
        self.write("package.json", manifest())
        for body in ("target: getTargets()", "target: ['nsis'], artifactName: makeName()",
                     "target: [{ target: 'nsis', arch: ['arm64'] }]", "target: [{ target: 'nsis', arch: arches }]"):
            with self.subTest(body=body):
                self.write("electron-builder.config.js", "module.exports = {\n  win: { " + body + " }\n};\n")
                with self.assertRaises(ValueError):
                    suggest(str(self.root))

    def test_suggest_reads_settings_with_computed_parts(self):
        self.write("package.json", manifest())
        settings = """{
  // See https://www.electron.build
  appId: getId(), files: ['dist/**/*', `!${folder}/**`],
  fileAssociations: [{ ext: 'txt', role: isMac ? 'Editor' : "Viewer" }],
  afterPack: async (context) => { if (/win: {/.test(context.name)) { rename(context, { win: { target: 'zip' } }); } },
  beforeBuild(context) { return true; },
  // Windows
  win: {
    icon: icon(), // target: 'zip'
    target: [
      'portable',
      { target: 'nsis' },
    ],
    signtoolOptions: { ...signing, sign: (file) => run(`sign "${file}"`) },
  },
}"""
        for name, before, after in (("electron-builder.js", "module.exports = ", ";\n"), ("electron-builder.config.mjs", "import { signing } from './signing.js';\nexport default ", "\n"),
                                    ("electron-builder.config.js", "'use strict';\nconst config = ", ";\nif (beta) {\n  config.appId += '.beta';\n  config.win.icon = 'beta.ico';\n}\nmodule.exports = config;\n"),
                                    ("electron-builder.config.ts", "import type { Configuration } from 'electron-builder';\nconst config: Configuration = ", "\n\nexport default config\n"),
                                    ("electron-builder.ts", "export default ", " satisfies import_.Configuration;\n")):
            with self.subTest(name=name, before=before):
                self.write(name, before + settings + after)
                self.assertEqual(self.applied(name), before + settings.replace("{ target: 'nsis' }", "{ target: 'nsis', arch: ['x64', 'arm64'] }")
                                 .replace("},\n}", "},\n  nsis: { buildUniversalInstaller: false },\n}") + after)
                (self.root / name).unlink()

    def test_suggest_reads_settings_from_a_shared_file(self):
        self.write("package.json", manifest())
        own = "{\n  win: { target: [{ target: 'nsis' }] },\n  nsis: { artifactName: 'sample.setup.${version}.${ext}' }\n}"
        self.write("build/base.js", "const shared = { appId: 'x', win: { target: 'zip' }, artifactName: '${name}-${arch}.${ext}' };\nmodule.exports = shared;\n")
        for text in (f"const base = require('./base');\nmodule.exports = Object.assign({{}}, base, {own});\n", f"import base from './base.js';\nexport default {own.replace('{', '{ ...base,', 1)};\n"):
            with self.subTest(text=text):
                self.write("build/electron-builder.win.js", text)
                self.assertIn("no ${arch}", suggest(str(self.root))["combined_reason"])
        # The name in the other file counts when this one has none.
        self.write("build/electron-builder.win.js", "const base = require('./base');\nmodule.exports = { ...base, win: { target: 'nsis' } };\n")
        self.assertIn("nsis: { buildUniversalInstaller: false }", suggest(str(self.root))["diff"])
        for base, message in (("module.exports = { nsis: { oneClick: false } };", "`nsis` settings are in another file"), ("module.exports = { nsis: { buildUniversalInstaller: false } };", "Existing buildUniversalInstaller"),
                              ("module.exports = { extends: './more.js' };", "inherited"), ("module.exports = { artifactName: name() };", "works out `artifactName`"), ("module.exports = settings();", "works out its settings"),
                              ("const shared = {};\nshared.nsis = {};\nmodule.exports = shared;", "Line 2 uses `shared` again")):
            with self.subTest(base=base):
                self.write("build/base.js", base)
                with self.assertRaisesRegex(ValueError, message):
                    suggest(str(self.root))
        (self.root / "build/base.js").unlink()
        with self.assertRaisesRegex(ValueError, "can't tell what that holds"):
            suggest(str(self.root))

    def test_suggest_names_what_javascript_works_out(self):
        self.write("package.json", manifest())
        good = "{ win: { target: 'nsis' } }"
        for text, message in (
            ("module.exports = { win: { target: getTargets() } };", "`win.target` when it runs, in `getTargets\\(\\)`"),
            ("module.exports = { win: { target: ['nsis'], ...more } };", "`win` when it runs, in `...more`"),
            ("module.exports = { win: { target: ['nsis', ...more] } };", "`win.target`"),
            ("module.exports = { win: { target: [mac ? 'dmg' : 'nsis'] } };", "`win.target`"),
            ("module.exports = { win: { target: 'nsis' }, nsis: settings };", "`nsis` when it runs, in `settings`"),
            ("module.exports = { win: { target: 'nsis' }, artifactName: `app-${version}.exe` };", "`artifactName` when it runs"),
            ("module.exports = { win: { target: 'nsis' }, ...(beta && { win: {} }) };", "`...\\(beta && { win: {} }\\)` can change the Windows settings"),
            ("module.exports = { win: { target: 'nsis' }, [key]: {} };", "can change the Windows settings"),
            ("const base = {};\nmodule.exports = { win: { target: 'nsis' }, ...base };", "can change the Windows settings"),
            (f"const config = {good};\nconfig.win.target = 'zip';\nmodule.exports = config;", "Line 2 uses `config` again"),
            (f"const config = {good};\nconfig['win'].target = 'zip';\nmodule.exports = config;", "Line 2 uses `config` again"),
            (f"const config = {good};\nmodule.exports = config;\npatch(config);", "Line 3 uses `config` again"),
            (f"const config = {good};\nconst {{ win }} = config;\nmodule.exports = config;", "Line 2 uses `config` again"),
            (f"let config = {good};\nif (beta) config = {{}};\nmodule.exports = config;", "Line 2 uses `config` again"),
            (f"module.exports = {good};\nmodule.exports.win.target = 'zip';", "doesn't export its settings in one place"),
            (f"module.exports = {good};\nmodule['exports'].win.target = 'zip';", "doesn't export its settings in one place"),
            (f"module.exports = defineConfig({good});", "works out its settings in `defineConfig"),
            (f"module.exports = () => ({good});", "works out its settings"),
            (f"module.exports = {good} || other;", "works out its settings"),
            (f"module.exports = Object.assign({{}}, {good}, other);", "win: { target: 'nsis' } }`, which the file works out"),
            ("module.exports = { win: { target: 'nsis' } ", "can't read this file safely"),
            (f"const a = (b) / 2; const c = '/';\nmodule.exports = {good};", "can't read this file safely"),
        ):
            with self.subTest(text=text):
                self.write("electron-builder.config.js", text + "\n")
                with self.assertRaisesRegex(ValueError, message):
                    suggest(str(self.root))

    def test_suggest_reads_long_and_hostile_javascript(self):
        self.write("package.json", manifest())
        good = "{ win: { target: 'nsis' } }"
        for text, message in ((f"let i = 1, g = 1;\ni++ / 2; const c = {good}; 1 / g;\nmodule.exports = {good};", "can't read this file safely"),
                              (f"const c = {good};\nconst s = `${{c.win.target.push('zip')}}`;\nmodule.exports = c;", "Line 2 uses `c` again"),
                              (f"const c = {good};\nconst s = `${{'}}'}}${{c.win.target.push('zip')}}`;\nmodule.exports = c;", "Line 2 uses `c` again")):
            with self.subTest(text=text):
                self.write("electron-builder.config.js", text + "\n")
                with self.assertRaisesRegex(ValueError, message):
                    suggest(str(self.root))
        start = time.monotonic()
        self.write("electron-builder.config.js", f"const c = {good};\nconst s = `{'${a}' * 40_000}`;\nconst t = `in c.win, ${{c.appId}}`;\nmodule.exports = c;\n")
        self.assertIn("arm64", suggest(str(self.root))["diff"])
        self.assertLess(time.monotonic() - start, 20)

    def test_suggest_refuses_when_arm64_is_already_set(self):
        self.write("electron-builder.yml", "win:\n  target:\n    - target: nsis\n      arch: [x64, arm64]\n")
        with self.assertRaisesRegex(ValueError, "No supported app"):
            suggest(str(self.root))
        self.write("package.json", manifest())
        with self.assertRaisesRegex(ValueError, "already has Arm64"):
            suggest(str(self.root))


if __name__ == "__main__":
    unittest.main()
