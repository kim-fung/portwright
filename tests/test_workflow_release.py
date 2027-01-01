"""What keeps a new Arm64 build from holding back, replacing or spoiling the x64 release."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portwright.suggest import suggest

BUILD = '''name: Release
on: push
jobs:
  linux:
    runs-on: ubuntu-latest
    steps:
      - run: make

  windows:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v7
      - name: Install
        run: vcpkg integrate install
      - run: cmake --build build
      - run: 7z a app-x64.zip build/app.exe
      - uses: actions/upload-artifact@v7
        with:
          name: app-windows-x64
          path: app-x64.zip
'''
LATER = '''
  release:
    needs: [linux, windows]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v7
        with:
          path: files
      - uses: softprops/action-gh-release@v3
        with:
          files: files/**/*
'''
TAURI = '''on: push
jobs:
  build:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        LIST
    steps:
      - uses: tauri-apps/tauri-action@v0
        with:
          tagName: v1
'''


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write('CMakeLists.txt', 'project(app)\nadd_executable(app WIN32 main.c)\n')
        self.write('main.c', 'int main(void) { return 0; }\n')

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def result(self, text):
        """The lines that the suggestion adds and removes, and what it says."""
        self.write('.github/workflows/build.yml', text)
        result = suggest(str(self.root), ci=True)
        lines = result['diff'].splitlines()[2:]
        return [line[1:] for line in lines if line.startswith('+')], [line[1:] for line in lines if line.startswith('-')], ' '.join(result['steps'])

    def test_a_copy_has_limits_and_the_release_waits_for_it(self):
        added, removed, steps = self.result(BUILD + LATER)
        text = '\n'.join(added)
        self.assertIn('    runs-on: windows-11-arm\n    # A failed Arm64 build doesn\'t hold back the release\n    continue-on-error: true\n    timeout-minutes: 120\n    steps:', text)
        self.assertIn('      - run: cmake --build build\n        timeout-minutes: 60\n', text)
        # Only the long step has a limit.
        self.assertEqual(text.count('timeout-minutes: 60'), 1)
        self.assertEqual(removed, ['    needs: [linux, windows]'])
        self.assertIn("    needs: [linux, windows, windows-arm64]\n    if: ${{ !cancelled() && needs.linux.result == 'success' && needs.windows.result == 'success' }}", text)
        self.assertIn('The job release now waits for windows-arm64 too, and still runs when only that one fails.', steps)
        self.assertNotIn("needs.windows-arm64.result", text)

    def test_nothing_is_added_when_nothing_is_released(self):
        added, removed, _ = self.result(BUILD)
        self.assertNotIn('continue-on-error', '\n'.join(added))
        self.assertNotIn('timeout-minutes', '\n'.join(added))
        self.assertEqual(removed, [])

    def test_limits_of_the_project_stay(self):
        text = BUILD.replace('    runs-on: windows-latest\n', '    runs-on: windows-latest\n    timeout-minutes: 40\n') + LATER
        added = '\n'.join(self.result(text)[0])
        self.assertIn('        timeout-minutes: 30', added)
        self.assertEqual(added.count('    timeout-minutes: 40'), 1)
        self.assertNotIn('120', added)
        added = '\n'.join(self.result(BUILD.replace('      - run: cmake --build build\n', '      - run: cmake --build build\n        timeout-minutes: 15\n') + LATER)[0])
        self.assertEqual(added.count('timeout-minutes'), 1)
        added = '\n'.join(self.result(BUILD.replace('    runs-on: windows-latest\n', '    runs-on: windows-latest\n    continue-on-error: false\n') + LATER)[0])
        self.assertNotIn('continue-on-error: true', added)

    def test_forms_of_needs_and_if(self):
        for before, after in (
            ('needs: windows', 'needs: [windows, windows-arm64]'), ('needs: ["linux", "windows"]', 'needs: ["linux", "windows", "windows-arm64"]'),
            ('needs:\n      - linux\n      - windows # the app', 'needs:\n      - linux\n      - windows # the app\n      - windows-arm64'),
        ):
            with self.subTest(before=before):
                self.write('.github/workflows/build.yml', BUILD + LATER.replace('needs: [linux, windows]', before))
                path, _, text = self.edits()
                self.assertIn(f'    {after}\n    if: ', text)
        for before, after in (
            ("github.ref_type == 'tag'", "needs.windows.result == 'success' && github.ref_type == 'tag' }}"),
            ("${{ github.ref_type == 'tag' || inputs.publish }}", "needs.windows.result == 'success' && (github.ref_type == 'tag' || inputs.publish) }}"),
            # A condition that checks the results already decides for itself.
            ("always() && needs.windows.result == 'success'", "if: always() && needs.windows.result == 'success'"),
        ):
            with self.subTest(before=before):
                self.write('.github/workflows/build.yml', BUILD + LATER.replace('    runs-on', f'    if: {before}\n    runs-on'))
                path, _, text = self.edits()
                self.assertIn(after, text.replace('\n      && ', ' && '))
                self.assertIn('needs: [linux, windows, windows-arm64]', text)

    def edits(self):
        """What the suggestion writes, as (path, before, after)."""
        from portwright import suggest as module
        found, diff = [], module._diff
        module._diff = lambda path, before, after: found.append((path, before, after)) or diff(path, before, after)
        try:
            suggest(str(self.root), ci=True)
        finally:
            module._diff = diff
        return found[-1]

    def test_a_release_that_has_to_be_changed_by_hand(self):
        for before, after, reason in (
            ('          files: files/**/*', '          files: files/**/*\n      - run: cp $(ls files/*setup*.exe | head -n 1) app.exe', 'It looks for files by itself'),
            ('          files: files/**/*', '          files: files/**/*\n      - run: cp $(ls files/*/*.zip | head -n 1) app.zip', 'still does the right thing with one more file'),
            ('          files: files/**/*', '          files: files/**/*\n      - run: cp files/*/*.zip app.zip', 'still does the right thing with one more file'),
            ('          files: files/**/*', '          files: files/**/*\n      - run: test $(ls files | wc -l) -eq 2', 'still does the right thing with one more file'),
            ('          files: files/**/*', '          files: files/**/*\n      - run: python scripts/release.py files', 'still does the right thing with one more file'),
            ('needs: [linux, windows]', 'needs:\n      [\n        linux,\n        windows,\n      ]', 'Its list of jobs is written in a form'),
            ('          files: files/**/*', '          files: files/**/*\n      - run: winget-create update', 'It also has to do with a package manager'),
            ('    runs-on', '    if: |\n      github.ref_type\n      == \'tag\'\n    runs-on', 'Its `if` is written in a form'),
            ('      - uses: actions/download-artifact@v7\n        with:\n          path: files\n', '', "can't tell how it gets the files"),
            ('          files: files/**/*', '          fail_on_unmatched_files: true\n          files: |\n            files/app-windows-x64/app-x64.zip', 'stops when a file is missing'),
        ):
            with self.subTest(reason=reason):
                added, removed, steps = self.result(BUILD + LATER.replace(before, after))
                self.assertEqual(removed, [])
                self.assertIn('The job release waits for windows, and needs windows-arm64 under `needs` too', steps)
                self.assertIn(reason, steps)

    def test_files_with_the_same_name_are_never_mixed(self):
        for path, name in (('dist/app.exe', 'dist/app.exe'), ('dist/*.exe', 'dist/*.exe'), ('dist', 'dist'), ('|\n            app-x64.zip\n            notes.zip', 'notes.zip')):
            with self.subTest(path=path):
                added, removed, steps = self.result(BUILD.replace('path: app-x64.zip', f'path: {path}') + LATER)
                self.assertEqual(removed, [])
                self.assertIn(f'Both builds can save a file with the same name, in `{name}`', steps)
                # The copy still can't hold back the release.
                self.assertIn('    continue-on-error: true', added)

    def test_the_job_lasts_longer_than_its_steps(self):
        two = BUILD.replace('      - run: cmake --build build\n', '      - run: cmake --build build\n      - run: msbuild app.sln\n')
        self.assertIn('    timeout-minutes: 180', self.result(two + LATER)[0])
        added = self.result(two.replace('    runs-on: windows-latest\n', '    runs-on: windows-latest\n    timeout-minutes: 40\n') + LATER)[0]
        self.assertEqual([line.strip() for line in added if 'timeout-minutes' in line], ['timeout-minutes: 70', 'timeout-minutes: 30', 'timeout-minutes: 30'])
        # GitHub stops every job after six hours.
        added = self.result(two.replace('    runs-on: windows-latest\n', '    runs-on: windows-latest\n    timeout-minutes: 350\n') + LATER)[0]
        self.assertIn('    timeout-minutes: 360', added)

    def test_many_steps_fit_in_the_longest_job(self):
        added = self.result(BUILD.replace('      - run: cmake --build build\n', '      - run: cmake --build build\n' * 8) + LATER)[0]
        limits = [int(line.split(':')[1]) for line in added if 'timeout-minutes' in line]
        self.assertEqual((limits[0], len(limits)), (360, 9))
        self.assertLess(sum(limits[1:]), 360)

    def test_a_failed_test_still_stops_the_release(self):
        text = BUILD.replace('    runs-on: windows-latest\n', '    needs: linux\n    if: ${{ always() }}\n    runs-on: windows-latest\n')
        _, removed, steps = self.result(text + LATER.replace('[linux, windows]', 'windows'))
        self.assertEqual(removed, [])
        self.assertIn('make sure that a failed test still stops the release', steps)

    def test_files_with_the_same_name_in_a_matrix(self):
        text = ("on: push\njobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [macos-latest, windows-latest]\n    steps:\n      - run: cmake --build build\n"
                "      - if: runner.os == 'Windows'\n        uses: actions/upload-artifact@v7\n        with:\n          name: windows\n          path: dist/App-Setup.exe\n" + LATER.replace('[linux, windows]', 'build'))
        self.assertIn('Both builds can save a file with the same name, in `dist/App-Setup.exe`, and release can then', self.result(text)[2])
        self.assertNotIn('with the same name', self.result(text.replace('App-Setup', 'App-${{ runner.arch }}'))[2])

    def test_a_step_that_runs_once_stays(self):
        text = "on: push\njobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [macos-latest, windows-latest]\n    steps:\n      - run: cmake --build build\n      - if: matrix.os == 'windows-latest'\n        run: ./deploy.ps1\n"
        self.assertNotIn("        if: matrix.os == 'windows-latest'", self.result(text)[1])

    def test_a_step_that_only_builds_runs_on_both(self):
        text = "on: push\njobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [macos-latest, windows-latest]\n    steps:\n      - run: npm run build\n      - if: matrix.os == 'windows-latest'\n        STEP\n"
        for step in ('run: dotnet publish App.csproj -o publish', 'run: npx electron-builder --publish never', 'uses: actions/upload-artifact@v7\n        with:\n          path: src/bin/publish'):
            with self.subTest(step=step):
                self.assertIn("      - if: matrix.os == 'windows-latest'", self.result(text.replace('STEP', step))[1])
        self.assertEqual(self.result(text.replace('STEP', 'run: dotnet publish App.csproj && ./deploy.ps1'))[1], ['        os: [macos-latest, windows-latest]'])

    def test_a_condition_of_an_earlier_job_that_stops_after_a_failure(self):
        text = BUILD.replace('    runs-on: windows-latest\n', '    needs: linux\n    if: ${{ success() }}\n    runs-on: windows-latest\n')
        self.assertIn('    needs: windows', self.result(text + LATER.replace('[linux, windows]', 'windows'))[1])

    def test_builds_that_replace_a_file_in_the_release(self):
        text = BUILD + '      - uses: softprops/action-gh-release@v3\n        with:\n          files: app.exe\n'
        _, removed, steps = self.result(text + '\n  open:\n    needs: windows\n    runs-on: ubuntu-latest\n    steps:\n      - run: gh release edit v1 --draft=false\n')
        self.assertEqual(removed, [])
        self.assertIn('Both builds can put a file with the same name into the release', steps)

    def test_an_environment_that_can_ask_for_approval(self):
        for given in ('environment: signing', 'environment:\n      name: signing'):
            self.assertIn('uses the environment `signing` of windows too', self.result(BUILD.replace('    runs-on: windows-latest\n', f'    runs-on: windows-latest\n    {given}\n') + LATER)[2])
        self.assertNotIn('environment', self.result(BUILD + LATER)[2])

    def test_the_same_advice_is_given_once(self):
        later = LATER.replace('          files: files/**/*', '          files: files/**/*\n      - run: winget-create update') + LATER.replace('  release:', '  other:').replace('      - uses: actions/download-artifact@v7\n        with:\n          path: files\n', '')
        steps = self.result(BUILD + later)[2]
        self.assertEqual(steps.count('under `needs` too'), 2)
        self.assertEqual(steps.count('Give each file its own name'), 1)

    def test_a_script_that_publishes_runs_once(self):
        text = "on: push\njobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [macos-latest, windows-latest]\n    steps:\n      - run: cmake --build build\n      - if: matrix.os == 'windows-latest'\n        run: COMMAND\n"
        for command, once in (('./tools/publish.ps1', True), ('./publish/push.ps1', True), ('dotnet publish -o publish', False), ('7z a app.zip ./publish', False), ('7z a out/publish.zip app', False)):
            with self.subTest(command):
                self.assertEqual("      - if: matrix.os == 'windows-latest'" not in self.result(text.replace('COMMAND', command))[1], once)

    def test_the_name_of_a_step_that_builds_with_dotnet_publish(self):
        text = "on: push\njobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [macos-latest, windows-latest]\n    steps:\n      - run: cmake --build build\n      - name: NAME\n        if: matrix.os == 'windows-latest'\n        run: dotnet publish -c Release\n"
        for name, once in (('Publish', False), ('Publish release build', False), ('Publish to store', True)):
            with self.subTest(name):
                self.assertEqual("        if: matrix.os == 'windows-latest'" not in self.result(text.replace('NAME', name))[1], once)

    def test_success_or_something_else_runs_after_a_failure(self):
        for condition, anyway in (("success() || github.event_name == 'push'", True), ("success() && inputs.a || inputs.b", True), ("(success() || inputs.a) && inputs.b", True), ("!success()", True),
                                  ("!cancelled()", True), ("success() && (inputs.a || inputs.b)", False), ("success() && !contains(github.ref, 'a')", False), ("inputs.a || inputs.b", False)):
            with self.subTest(condition):
                text = BUILD.replace('    runs-on: windows-latest\n', f"    needs: linux\n    if: ${{{{ {condition} }}}}\n    runs-on: windows-latest\n")
                _, removed, steps = self.result(text + LATER.replace('[linux, windows]', 'windows'))
                self.assertEqual(removed == [], anyway)
                self.assertEqual('make sure that a failed test still stops the release' in steps, anyway)

    def test_a_workflow_that_another_one_calls(self):
        self.assertIn('    continue-on-error: true', self.result(BUILD.replace('on: push', 'on: [push, workflow_call]'))[0])

    def test_a_script_that_only_writes_the_notes(self):
        for line in ('.github/scripts/release-notes.sh v1 > notes.md', 'python3 scripts/changelog.py > notes.md', 'curl -sSfL https://example.com/me/tool/install.sh -o tool'):
            with self.subTest(line=line):
                self.assertIn('    needs: [linux, windows, windows-arm64]', self.result(BUILD + LATER.replace('    steps:\n', f'    steps:\n      - run: {line}\n'))[0])

    def test_a_later_job_that_only_tests_stays(self):
        later = LATER.replace('  release:', '  test:').replace('      - uses: softprops/action-gh-release@v3\n        with:\n          files: files/**/*\n', '      - run: files/app.exe --version\n')
        added, removed, steps = self.result(BUILD + later)
        self.assertEqual(removed, [])
        self.assertIn("can't tell what it does with them", steps)

    def test_a_condition_that_linux_needs_too_stays(self):
        text = ("on: push\njobs:\n  build:\n    runs-on: ${{ matrix.image }}\n    strategy:\n      matrix:\n        include:\n          - image: ubuntu-latest\n            arch: amd64\n"
                "          - image: windows-latest\n            arch: amd64\n    steps:\n      - run: cmake --build build\n      - if: matrix.arch == 'amd64'\n        run: ctest\n")
        _, removed, steps = self.result(text)
        self.assertEqual(removed, [])
        self.assertIn('Decide what Arm64 needs there', steps)

    def test_builds_that_fill_the_release_themselves(self):
        text = BUILD + '      - uses: softprops/action-gh-release@v3\n        with:\n          files: app-x64.zip\n'
        later = '\n  after:\n    needs: windows\n    runs-on: ubuntu-latest\n    steps:\n      - run: {}\n'
        added, removed, steps = self.result(text + later.format('gh release edit v1 --draft=false'))
        self.assertEqual(removed, ['    needs: windows'])
        self.assertIn('    needs: [windows, windows-arm64]', added)
        added, removed, steps = self.result(text + later.format('./store.sh'))
        self.assertEqual(removed, [])
        self.assertNotIn('The job after', steps)

    def test_files_that_are_taken_by_name(self):
        later = LATER.replace('          path: files\n', '          name: app-windows-x64\n          path: files\n').replace('files: files/**/*', 'files: |\n            files/app-x64.zip')
        added, _, _ = self.result(BUILD + later)
        text = '\n'.join(added)
        self.assertIn('      - uses: actions/download-artifact@v7\n        continue-on-error: true # A failed Arm64 build has no files\n        with:\n          name: app-windows-arm64\n          path: files', text)
        self.assertIn('            files/app-arm64.zip', added)

    def test_conditions_and_artifacts_of_a_matrix(self):
        text = ('on: push\njobs:\n  build:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [ubuntu-latest, windows-latest]\n    steps:\n      - run: cmake --build build\n'
                "      - name: Pack\n        if: matrix.os == 'windows-latest'\n        run: ./pack.ps1\n      - name: Tools\n        if: matrix.os == 'windows-latest'\n        run: ./tools-x64.ps1\n"
                "      - uses: actions/upload-artifact@v7\n        if: runner.os == 'Windows'\n        with:\n          name: windows-x64-exe\n      - uses: actions/upload-artifact@v7\n        if: runner.os == 'Linux'\n        with:\n          name: linux-x64\n") + LATER.replace('[linux, windows]', 'build')
        added, removed, steps = self.result(text)
        self.assertEqual(removed, ['        os: [ubuntu-latest, windows-latest]', "        if: matrix.os == 'windows-latest'", '          name: windows-x64-exe'])
        self.assertIn("        if: runner.os == 'Windows'", added)
        self.assertIn("          name: windows-${{ matrix.os == 'windows-11-arm' && 'arm64' || 'x64' }}-exe", added)
        self.assertIn('`Pack` was only for the x64 machine, and now runs on every Windows machine.', steps)
        # The release job takes what is there. A missing x64 file must still stop it, so its condition stays.
        self.assertNotIn('needs.build.result', '\n'.join(added))

    def test_latest_json_is_written_by_one_build_at_a_time(self):
        self.write('src-tauri/Cargo.toml', '[package]\nname = "app"\nversion = "1.0.0"\n\n[dependencies]\ntauri = "2"\n')
        settings = {'productName': 'App', 'bundle': {'targets': 'all', 'createUpdaterArtifacts': True}, 'plugins': {'updater': {'endpoints': ['https://example.com/latest.json']}}}
        self.write('src-tauri/tauri.conf.json', json.dumps(settings))
        added, _, steps = self.result(TAURI.replace('LIST', 'os: [macos-latest, windows-latest]'))
        self.assertIn('      max-parallel: 1', added)
        self.assertIn('        os: [windows-11-arm, macos-latest, windows-latest]', added)
        self.assertIn('run one at a time, Arm64 first, because', steps)
        added, _, steps = self.result(TAURI.replace('LIST', 'include:\n          - os: macos-latest\n          - os: windows-latest').replace('      matrix:', '      max-parallel: 1\n      matrix:'))
        self.assertNotIn('      max-parallel: 1', added)
        self.assertIn('already makes the release public', steps)
        self.assertNotIn('already makes the release public', self.result(TAURI.replace('LIST', 'os: [macos-latest, windows-latest]').replace('tagName: v1', 'tagName: v1\n          releaseDraft: true'))[2])
        # Without a release, the action only builds.
        self.assertNotIn('      max-parallel: 1', self.result(TAURI.replace('LIST', 'os: [macos-latest, windows-latest]').replace('tagName: v1', 'args: --debug'))[0])
        # Without an updater, nothing reads the file.
        self.write('src-tauri/tauri.conf.json', json.dumps({'productName': 'App', 'bundle': {'targets': 'all'}}))
        added, _, steps = self.result(TAURI.replace('LIST', 'os: [macos-latest, windows-latest]'))
        self.assertNotIn('      max-parallel: 1', added)
        self.assertNotIn('latest.json', steps)

    def test_a_copied_tauri_job_runs_last(self):
        self.write('src-tauri/Cargo.toml', '[package]\nname = "app"\nversion = "1.0.0"\n\n[dependencies]\ntauri = "2"\n')
        self.write('src-tauri/tauri.conf.json', json.dumps({'productName': 'App', 'bundle': {'targets': 'all', 'createUpdaterArtifacts': True}}))
        job = '  {}:\n    runs-on: {}\n    steps:\n      - uses: tauri-apps/tauri-action@v0\n        with:\n          tagName: v1\n'
        added, _, steps = self.result('on: push\njobs:\n' + job.format('mac', 'macos-latest') + job.format('windows', 'windows-latest'))
        self.assertIn('    needs: [mac, windows]', added)
        self.assertIn('The Arm64 build now runs after the others, because', steps)

    def test_the_guide_has_the_part_that_messages_point_to(self):
        folder = Path(__file__).resolve().parents[1]
        named = set(re.findall(r'docs/([\w-]+\.md)#([\w-]+)', (folder / 'portwright/frameworks/workflow_release.py').read_text(encoding='utf-8')))
        self.assertEqual(named, {('release-arm64.md', 'tauri')})
        self.assertIn('\n## Tauri\n', (folder / 'docs/release-arm64.md').read_text(encoding='utf-8'))

    def test_old_qt(self):
        text = BUILD.replace('      - run: cmake --build build\n', '      - uses: jurplel/install-qt-action@v4\n        with:\n          version: VERSION\n          host: windows\n      - run: cmake --build build\n')
        added, _, steps = self.result(text.replace('VERSION', "'5.15.2'"))
        self.assertIn('The job installs Qt 5.15.2, which has no files for Windows Arm64.', steps)
        self.assertIn('can need changes in the code', steps)
        self.assertIn('          host: windows_arm64', added)
        self.assertIn('Use a newer version for Arm64.', self.result(text.replace('VERSION', '${{ env.QT }}').replace('jobs:', 'env:\n  QT: 6.5.3\njobs:'))[2])
        self.assertNotIn('which has no files', self.result(text.replace('VERSION', '6.8.*'))[2])
        self.assertIn("Qt's own files for Windows Arm64 are only for Visual Studio", self.result(text.replace('VERSION', '6.8.1\n          arch: win64_mingw'))[2])
        self.assertNotIn('only for Visual Studio', self.result(text.replace('VERSION', '6.8.1\n          arch: win64_msvc2022_64'))[2])

    def test_old_node(self):
        text = BUILD.replace('      - run: cmake --build build\n', '      - uses: actions/setup-node@v4\n        with:\n          node-version: VERSION\n      - run: cmake --build build\n')
        for version, old in (('18', True), ("'18.x'", True), ('v16.20.0', True), ('20', False), ('lts/*', False), ('${{ matrix.node }}', False)):
            self.assertEqual('which has no files for Windows Arm64. Those start at version 20' in self.result(text.replace('VERSION', version))[2], old, version)
        self.assertIn('installs Node.js 18, which', self.result(text.replace('VERSION', '${{ env.NODE }}').replace('jobs:', 'env:\n  NODE: 18.x\njobs:'))[2])

    def test_old_node_from_a_file(self):
        step = '      - uses: actions/setup-node@v4\n        with:\n          node-version-file: {}\n'
        for name, content, old in (('.nvmrc', 'v18.17.0\n', True), ('.nvmrc', '# ours\nlts/hydrogen\n', True), ('.nvmrc', 'lts/iron\n', False), ('.nvmrc', '22\n', False), ('.nvmrc', 'node\n', False),
                                   ('.tool-versions', 'python 3.12.1\nnodejs 16.20.0\n', True), ('web/package.json', '{"engines": {"node": "^18.2.0"}}', True),
                                   ('web/package.json', '{"engines": {"node": ">=18"}}', False), ('web/package.json', '{"volta": {"node": "22.1.0"}, "engines": {"node": "18"}}', False)):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(content, 'utf-8')
            steps = self.result(BUILD.replace('      - run: cmake --build build\n', step.format(name) + '      - run: cmake --build build\n'))[2]
            self.assertEqual(f'because of {name}, which has no files for Windows Arm64' in steps, old, (name, content))
        (self.root / '.nvmrc').write_text('18\n', 'utf-8')
        self.assertIn('because of .nvmrc', self.result(BUILD.replace('      - run: cmake --build build\n', '      - run: nvm install\n      - run: cmake --build build\n'))[2])
        (self.root / '.nvmrc').unlink()
        self.assertNotIn('Node.js', self.result(BUILD.replace('      - run: cmake --build build\n', step.format('.nvmrc') + '      - run: cmake --build build\n'))[2])

    def test_processors_from_a_list_that_something_else_makes(self):
        text = BUILD.replace('    runs-on: windows-latest\n', '    runs-on: windows-latest\n    strategy:\n      matrix:\n        arch: ${{ fromJSON(inputs.archs) }}\n').replace('- run: 7z', "- if: matrix.arch == 'x64'\n        run: 7z")
        with self.assertRaisesRegex(ValueError, 'Add ARM64 to that list instead'):
            self.result(text)

    def test_line_endings_stay(self):
        self.write('.github/workflows/build.yml', (BUILD + LATER).replace('\n', '\r\n'))
        _, before, after = self.edits()
        self.assertEqual(after.count('\n'), after.count('\r\n'))
        self.assertGreater(after.count('\n'), before.count('\n'))


if __name__ == '__main__':
    unittest.main()
