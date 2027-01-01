# Inspect a built Windows app

`inspect` answers one question about files you already have: **will this app and its DLLs run natively together on Windows on Arm?** It reads headers and import tables. It never runs, loads or extracts anything.

If you downloaded the single file, type `py portwright.pyz` instead of `portwright`. You can also [inspect a ZIP, EXE or DLL in your browser](https://kim-fung.github.io/portwright/).

```powershell
portwright inspect C:\builds\MyApp
portwright inspect .\MyApp-1.4-win-arm64.zip
portwright inspect .\engine.dll
```

Pass an app folder, a ZIP, or one EXE, DLL, `.node` or `.pyd` file. An installer's own architecture doesn't describe the app inside. Portwright can look inside Electron installers made with electron-builder. For any other installer, install or unpack it first. `msiexec /a "MyApp.msi" TARGETDIR="C:\unpacked"` unpacks an MSI.

## Check an Electron installer

```powershell
portwright inspect .\MyApp-Setup-arm64.exe
```

This usually tells you which version of the app the installer contains. It also finds a serious bug: **electron-builder 26.15.0 to 26.15.5 can make an Arm64 installer that leaves out the app.** It reports no error, and the PC ends up with a shortcut to a program that isn't there. [Read the bug report](https://github.com/electron-userland/electron-builder/issues/9983). Early test versions of electron-builder 27, up to alpha.5, have it too. To fix it, update electron-builder to 26.15.6 or later and build the installer again.

We compared the result with real installs on Windows 11 Arm64 machines. 21 installs finished, and Portwright was right about all of them: 11 left out the app and 10 installed it. The 11 include the newest releases of eight apps. One more installer crashed, for a reason that Portwright doesn't look for. [See the installs](https://github.com/kim-fung/portwright-builds/actions/workflows/install.yml). For `check owner/name`, we ran 38 projects: it named all eight broken ones and none of the other 30. [See the list](release-checks.md). We also installed the apps of 11 of those projects, and the result was the same.

For a public GitHub project, you don't need to download anything. `portwright check owner/name` reads the installers in its latest release and tells you if they leave out the app. It downloads only the parts it needs, usually about 5 MB. When it can't read an installer, it says so and doesn't guess.

The DLLs inside aren't checked, also in a strict check or in GitHub Actions. Install the app and inspect its folder for that. If you know about a broken installer and want to ignore it, list it with `--allow`.

## Read the result

```text
PORTWRIGHT INSPECT
MyApp.exe is a .NET Framework AnyCPU app; Windows on Arm runs it as emulated x64 by default

Next: Set PreferNativeArm64 to true in the project and rebuild. ...

  AnyCPU  main      emulated      MyApp.exe
```

| Result | Meaning |
| --- | --- |
| `ok` | This file fits the process it belongs to. |
| `emulated` | The app runs through emulation on an Arm PC. |
| `mismatch` | The app's architecture isn't the one you passed to `--expect`. |
| `cannot load` | The app needs this file, and this copy has the wrong architecture. |
| `review` | The architecture differs. A separate helper EXE can run emulated, so it doesn't fail a strict check. A DLL or addon does, because the app may load it while it runs. |
| `not readable` | This isn't a complete Windows file. A DLL like this fails a strict check. Addons for macOS or Linux don't. |
| `for a helper` | A separate program links to this DLL, or has it in its own folder. The app itself can't load it. |
| `allowed` | You listed this file with `--allow`. |
| `has Arm64 app` | This installer contains the Arm64 app. With `--expect`, it names the version you asked for. |
| `has another version` | This installer contains the app, but only for another processor. |
| `processor unknown` | The app is in this installer, but its processor couldn't be read. |
| `contents unknown` | Portwright can't look inside this installer or uninstaller. |
| `leaves out app` | On an Arm PC, this installer doesn't install the app. It fails a strict check. |
| `runtime file` | `vcruntime140_1.dll`, which is Arm64EC even in Microsoft's Arm64 package. |
| `has another copy` | Another architecture's copy is there too, for example `lib/x64` beside `lib/arm64`. Shown only in `--json`. |
| `uses Windows copy` | Windows skips this copy and uses its own, for example `version.dll`. Shown only in `--json`. |

Portwright follows the import tables from the app's EXE through the DLLs beside it. Windows skips a DLL built for another processor and keeps searching, so the app starts only if a matching copy is installed somewhere else. Don't rely on that: ship the right one. When the app needs the Visual C++ runtime and its files aren't in the app's folder, the report says so. That doesn't fail a strict check, because your installer may install them. To also check the DLLs that an addon or plug-in needs, list it with `--require`:

```powershell
portwright inspect .\dist\win-arm64-unpacked --require 'resources\addon.node' --strict
```

## Why the processor field isn't enough

Windows files have a processor field, but it can mislead. These rules were tested on a Windows 11 Arm64 PC by building each kind of file and loading it by path:

| File | Processor field says | In an Arm64 app | In an Arm64EC app |
| --- | --- | --- | --- |
| Arm64 | Arm64 | loads | fails |
| Arm64X | Arm64 | loads | loads |
| Arm64EC | x64 | fails | loads |
| x64 | x64 | fails | loads, emulated |
| .NET library, AnyCPU | x86 | loads | not tested |
| .NET library built for x64 | x64 | fails | not tested |

A **.NET Framework AnyCPU EXE** is a special case. It runs as emulated x64 unless the project sets [`PreferNativeArm64`](https://devblogs.microsoft.com/visualstudio/how-to-run-net-apps-natively-on-arm64-devices/), which adds an entry to its manifest and needs Windows 11 24H2 or later. We saw the same code switch from x64 to Arm64 with that change alone. [See the pattern](../patterns/net-framework-arm64-manifest.md).

Check the result even after you turn the setting on. Some Visual Studio versions [write it in the wrong place](https://github.com/dotnet/msbuild/issues/15543) when the app has its own manifest. The build succeeds and the app stays emulated. `inspect` reports that case.

We also compared the classifier with Microsoft's `dumpbin` on 366 files from Windows, .NET, PowerShell, Git and 7-Zip. All 366 agreed. [Run the comparison](../scripts/compare_dumpbin.py) on your own PC.

## Use it in GitHub Actions

Add this step after your build. The job fails when the app has the wrong architecture, or comes with a DLL or addon that it can't load or that can't be read. The result also appears on the run's summary page.

```yaml
- uses: kim-fung/portwright@v0.12.0
  with:
    path: dist/*arm64*.zip
```

| Setting | What it does |
| --- | --- |
| `path` | The app you built: a folder, a ZIP, or one EXE or DLL. Wildcards work, and every match is checked. |
| `main` | The app's EXE. Needed only when a folder holds several. |
| `require` | Addons and plug-ins that the app loads while it runs. The DLLs they need are checked too. One path per line. |
| `allow` | DLLs and addons for another processor that you ship on purpose, such as a plug-in for an x64 program. One path per line. Wildcards work. |
| `expect` | `arm64` (default), `arm64ec`, `x64` or `x86`. |
| `fail` | Set it to `'false'` to only show a warning. |

The step needs Python 3.11 or newer, which GitHub's own machines have. It never runs your app and sends nothing anywhere. Its `passed` output is `true` or `false`. [Copy a complete example](../examples/inspect-step.yml).

## Use it in another build system

Add `--strict` to stop a build when the app, or a DLL or addon shipped with it, is wrong. Use `--allow` for files that you ship on purpose. It never excuses a file that the app links to.

| Exit code | Meaning |
| --- | --- |
| 0 | Report completed. Without `--strict`, this includes reports with problems. |
| 1 | The input couldn't be checked, or `--strict` found no app, or several and no `--main`. |
| 2 | Invalid command options. |
| 3 | `--strict` found an installer that leaves out the app or contains only another architecture, the wrong architecture in the app, or in a DLL or addon shipped with it, or couldn't read one of them. |

- `--main 'My App.exe'` picks the app when a folder holds several.
- `--expect` accepts `arm64` (default), `arm64ec`, `x64` or `x86`. The x64 and x86 rules describe Intel PCs.
- `--json` prints every file. `--markdown` prints a table for a job summary.

## Limits

A clean report doesn't prove that the app works. The [install and start test](start-test.md) goes one step further. Portwright doesn't check signatures, .NET assembly references, delay-loaded DLLs, nested archives, ASAR contents or features. Links and junctions inside the folder are skipped. ZIP members over 512 MB are skipped. Finish by running the app's main tasks on a Windows on Arm device.
