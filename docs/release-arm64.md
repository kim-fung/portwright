# Release your first Arm64 version

You have a build, and [`inspect`](inspect.md) says it is Arm64. This page is about what can still go wrong between that build and the people who use your app. Most of it comes from Arm64 versions that we built and tested for about 60 open source apps.

You don't need everything here. Read the first two parts, then pick the ones that fit your app.

- [Keep the x64 release safe](#keep-the-x64-release-safe)
- [Give each file its own name](#give-each-file-its-own-name)
- [Updaters](#updaters)
- [Tauri](#tauri)
- [Things that are fixed to x64](#things-that-are-fixed-to-x64)
- [C and C++ code](#c-and-c-code)
- [Test it](#test-it)

## Keep the x64 release safe

Most people use your x64 version. A new Arm64 build should never stop it or change it. In GitHub Actions, that takes three settings:

```yaml
  build-arm64:
    runs-on: windows-11-arm
    continue-on-error: true      # 1. A failed Arm64 build doesn't stop the release
    timeout-minutes: 120         # 3. Higher than the limit of the step
    steps:
      - run: ./build.ps1
        timeout-minutes: 60      # 2. A build that hangs counts as failed
```

Why two limits? When a *step* takes too long, GitHub counts it as failed, and `continue-on-error` covers that. When the whole *job* takes too long, GitHub counts it as cancelled. `continue-on-error` doesn't cover that, and later jobs are skipped. So let the step stop first.

If a later job makes the release, let it wait for the Arm64 build too. Then tell it to go on without Arm64, but never without anything else:

```yaml
  release:
    needs: [linux, windows, build-arm64]
    if: ${{ !cancelled() && needs.linux.result == 'success' && needs.windows.result == 'success' }}
```

`suggest` writes these lines for you when it can do so safely. Otherwise it says what is left to do.

**One job that builds everything from a list?** Then the release job sees only one result for all of them. Set `continue-on-error` for the Arm64 entry, and a limit on its long steps. That covers builds that fail or hang. Don't let the release job accept `cancelled` unless it also checks that every x64 file is there.

**Two jobs that both make a release?** They can make two drafts when they run at the same moment. Let one job make the release, and the others only add files to it.

## Give each file its own name

- Keep the name of the x64 file. Links, updaters and package managers use it. Put `arm64` only in the new name.
- If both files have the same name, the second one replaces the first. That includes files inside differently named artifacts.
- Look for commands that take the first match, such as `find . -name "*setup.exe" | head -n 1`. In a sorted list, `arm64` comes before `x64`, so they now take the wrong file.
- A list of files in the release job needs the Arm64 file too. Make sure that a missing Arm64 file doesn't stop the release.
- **WinGet, Scoop and Chocolatey:** look at the pattern that picks the installer. A pattern such as `.*\.exe` now finds two. Limit it to the x64 name first, and add Arm64 to the package when you're ready.

## Updaters

Try this with a test release before the real one. Versions that people already have can't be fixed later.

- **An updater of your own:** does it ask for a fixed file name, or for the first `.exe`? Then an Arm64 app replaces itself with the x64 version, or an x64 app gets the Arm64 file. Let it look at the processor.
- **electron-updater:** before version 6.6.8, the app takes the first installer in `latest.yml`. `suggest` keeps one installer for both processors when your app needs that.
- **Install scripts** such as `install.ps1` need the same choice.

Then install the last release, update it, and look in Task Manager: an x64 app should still be x64, and an Arm64 app should still be Arm64.

## Tauri

Apps with Tauri's updater read one file, `latest.json`. Each build adds its own part to it: it downloads the file, adds its entry, and uploads it again. When two builds do that at the same moment, one entry is lost, and those apps find no update. This has happened in a real release.

**The simple way: one at a time.** This is what `suggest` writes. It needs no other change, but the release takes longer.

```yaml
    strategy:
      max-parallel: 1
```

**The faster way: add Arm64 at the end.** The Arm64 build leaves the file alone:

```yaml
      - uses: tauri-apps/tauri-action@v0
        with:
          includeUpdaterJson: ${{ matrix.platform != 'windows-11-arm' }}
```

A job that runs after all builds adds the entry. This example is for the NSIS installer of Tauri 2. `TAG` has to be the tag of the release that the builds fill.

```yaml
  updater-arm64:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - name: Add Windows Arm64 to latest.json
        env:
          GH_TOKEN: ${{ github.token }}
          GH_REPO: ${{ github.repository }}
          TAG: ${{ github.ref_name }}
        run: |
          gh release download "$TAG" -p latest.json -p '*_arm64-setup.exe.sig'
          sig=$(ls *_arm64-setup.exe.sig)
          jq --rawfile sig "$sig" --arg url "https://github.com/$GH_REPO/releases/download/$TAG/${sig%.sig}" \
            '.platforms["windows-aarch64", "windows-aarch64-nsis"] = {signature: $sig, url: $url}' latest.json > new.json
          mv new.json latest.json
          gh release upload "$TAG" latest.json --clobber
```

Before you publish, open `latest.json` and check that it has `windows-x86_64` *and* `windows-aarch64`. If Arm64 is missing, the Arm64 app gets an error instead of an update. The x64 app isn't affected.

If a script of your own writes the file, add `windows-aarch64` there.

## Things that are fixed to x64

`check` finds many of these. It can't see all of them, so search your code for `x64`, `amd64` and `win64`.

- **Tools that the app downloads when it runs,** such as ffmpeg, yt-dlp or a local AI model runner. A separate EXE can stay x64, because Windows on Arm runs it with emulation. A DLL can't: an Arm64 app can only load Arm64 DLLs.
- **Apps that start a compiler.** `vcvarsall.bat x64` needs to be `arm64` there.
- **Plugins.** An Arm64 app can't load x64 plugins. If yours has plugins made by others, tell people, and keep the x64 version.
- **Renaming or deleting a program right after it ends.** Windows on Arm can keep the files of an emulated program open for a moment. Try again after a short wait.
- **Paths in later steps.** electron-builder puts the Arm64 app in `win-arm64-unpacked`, not in `win-unpacked`.
- **Qt 5** has no official files for Windows Arm64. Qt 6.8 and later do.
- **The Visual C++ runtime.** A ZIP needs the Arm64 version of these DLLs next to the app, or people get an error at the start. `inspect` tells you when they're missing.

## C and C++ code

- Error C1128 (too many sections) needs the option `/bigobj`.
- Old copies of small audio libraries, such as dr_libs and miniaudio, may not compile with Visual Studio for Arm64. Try a newer version first.
- Clang can join a multiplication and an addition into one step on Arm64. The result is a tiny bit different. If your app compares sound or pictures exactly, try `-ffp-contract=off`.

## Test it

A window that opens is a good start, not a test. Do the one thing that people use your app for: convert a file, play a song, save a document.

Without an Arm PC, GitHub's `windows-11-arm` machine can do part of this. Know its limits:

- **It has no graphics driver.** An app that needs OpenGL may not start there, even if it works on a real PC. Put a software version of OpenGL next to the app, only for the test.
- **It has no sound device.** An app may say that it can't play anything.
- **Start your released x64 version there too.** If both show the same error, the machine is the reason, not your Arm64 build.

On a real PC, also try these:

- Install the Arm64 version over the x64 version. Are the settings still there? Is there still only one entry in the list of installed apps?
- Compare the result with the x64 version: the same file in, the same file out.
- Update from the last release.

Nobody on your team has an Arm PC? Say so in the release notes, call the Arm64 version a preview, and ask people to tell you how it goes.
