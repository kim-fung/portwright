# Release your first Arm64 version

You have a build, and [`inspect`](inspect.md) says it is Arm64. This page is about what can still go wrong between that build and the people who use your app. Most of it comes from Arm64 versions that we built and tested for about 60 open source apps.

Read the first two parts, then only the ones that fit your app.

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
    timeout-minutes: 120         # 2. Higher than the limits of all steps together
    steps:
      - run: ./build.ps1
        timeout-minutes: 60      # 3. A build that hangs counts as failed
```

Why two limits? A *step* that takes too long counts as failed, and `continue-on-error` covers that. A whole *job* that takes too long counts as cancelled, and GitHub then skips later jobs. So let the step stop first.

If a later job makes the release, let it wait for the Arm64 build too. Then tell it to go on without Arm64, but never without anything else:

```yaml
  release:
    needs: [linux, windows, build-arm64]
    if: ${{ !cancelled() && needs.linux.result == 'success' && needs.windows.result == 'success' }}
```

`suggest` writes these lines for you when it can do so safely. Otherwise it says what is left to do.

**One job that builds everything from a list?** Set `continue-on-error` for the Arm64 entry, and a limit on its long steps. Don't let the release job accept `cancelled`, or it could publish without an x64 file.

**Two jobs that both make a release?** They can make two drafts when they run at the same moment. Let one job make the release, and the others only add files to it.

**Did only the Arm64 build fail?** Think before you run it again:

- A job that publishes at once may also replace x64 files that people already have. Then wait for the next release.
- A draft that you update keeps the Arm64 file of the last try. Delete that file if the new build failed.
- A workflow that you start by hand for an older tag uses the files of that tag. A new step can't rely on a setting that you added later.

## Give each file its own name

- Keep the name of the x64 file. Links, updaters and package managers use it. Put `arm64` only in the new name.
- If both files have the same name, the second one replaces the first. That includes files inside differently named artifacts.
- **Look for everything that takes the first match:** your website, download scripts, and commands such as `find . -name "*setup.exe" | head -n 1`. GitHub lists release files by name. There, `App-arm64.exe` comes before `App.exe` and `App-x64.exe`, so every visitor with an x64 PC could get the Arm64 file. Try each pattern on the full list of files, and choose a name that it doesn't match.
- Add the Arm64 file to the list of files in the release job, in a way that allows it to be missing.
- **WinGet, Scoop and Chocolatey:** a pattern such as `.*\.exe` now finds two installers. Limit it to the x64 name first, and add Arm64 to the package when you're ready.

## Updaters

Try this with a test release before the real one. Versions that people already have can't be fixed later.

- **An updater of your own:** does it ask for a fixed file name, or for the first `.exe`? Then an Arm64 app replaces itself with the x64 version, or an x64 app gets the Arm64 file. Let it look at the processor.
- **electron-updater:** since version 6.6.4, the app looks in `latest.yml` for an installer with `x64` or `arm64` in its name. If there is none, it takes the first one, and older versions always do. So an x64 installer without `x64` in its name isn't safe next to an Arm64 one. `suggest` keeps one installer for both processors when your app needs that.
- **Install scripts** such as `install.ps1` need the same choice.

Then install the last release, update it, and look in Task Manager: an x64 app should still be x64, and an Arm64 app should still be Arm64.

## Tauri

Apps with Tauri's updater read one file, `latest.json`. Each build downloads it, adds its own entry, and uploads it again. When two builds do that at the same moment, one entry is lost, and those apps find no update. This has happened in a real release.

**The simple way: one at a time.** This is what `suggest` writes. It needs no other change, but the release takes longer.

```yaml
    strategy:
      max-parallel: 1
```

**The faster way: add Arm64 at the end.** The Arm64 build leaves the file alone. In version 1 of the action, the setting is called `uploadUpdaterJson`:

```yaml
      - uses: tauri-apps/tauri-action@v0
        with:
          includeUpdaterJson: ${{ matrix.platform != 'windows-11-arm' }}
```

A job that runs after all builds adds the entry. If another job publishes the release, let that one wait for this job. This example is for the NSIS installer of Tauri 2. `TAG` has to be the tag of the release that the builds fill.

```yaml
  updater-arm64:
    needs: build
    runs-on: ubuntu-latest
    continue-on-error: true      # Without an Arm64 build, there is nothing to add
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
- **Renaming or deleting an x64 program right after it ends.** Windows on Arm can keep its files open for a moment. Wait and try again.
- **Paths in later steps.** electron-builder puts the Arm64 app in `win-arm64-unpacked`, not in `win-unpacked`.
- **Qt 5** has no official files for Windows Arm64. Qt 6.8 and later do.
- **The Visual C++ runtime.** Does the x64 ZIP contain `vcruntime140.dll`? Then the Arm64 ZIP needs the Arm64 version, or the app doesn't start on some PCs. GitHub's machines always have these files, so a test there can't show that they're missing. `inspect` says when the app needs them and they aren't there, or are for x64.

## C and C++ code

- Error C1128 (too many sections) needs the option `/bigobj`.
- Old copies of small audio libraries, such as dr_libs and miniaudio, may not compile with Visual Studio for Arm64. Try a newer version first.
- Clang rounds some calculations a tiny bit differently on Arm64. If your app compares sound or pictures exactly, try `-ffp-contract=off`.

## Test it

A window that opens is a good start, not a test. Do the one thing that people use your app for: convert a file, play a song, save a document.

Without an Arm PC, GitHub's `windows-11-arm` machine can do part of this. It has no graphics driver and no sound device. An app that needs OpenGL may only start there with a software version of OpenGL next to it. Start your released x64 version there too: if both show the same error, your Arm64 build isn't the reason.

On a real PC, also try these:

- Install the Arm64 version over the x64 version. Are the settings still there? Is there still only one entry in the list of installed apps?
- Compare the result with the x64 version: the same file in, the same file out.
- Update from the last release.

Nobody on your team has an Arm PC? Say so in the release notes, call the Arm64 version a preview, and ask people to tell you how it goes.
