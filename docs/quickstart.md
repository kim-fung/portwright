# Guide

[Install Portwright](../README.md#install) first, or [use it in your browser](https://kim-fung.github.io/portwright/). The commands below use `portwright`. If you installed it as the README shows, type `& $pw` instead.

## 1. Check your project

```powershell
portwright check C:\src\my-app
portwright check owner/repo
```

The first line of the report is the answer:

| Smallest likely change | What it means |
| --- | --- |
| Probably none. The latest release has a download labelled Arm64 | Inspect what it contains, because a label can be wrong. Then test it. |
| Publish the Arm64 build. The source already targets it | The build exists but the latest release doesn't seem to include it. |
| Turn on one project setting | A .NET Framework app that Windows runs through emulation by default. |
| Add an Arm64 build target | No large obstacle was found. Add the target and see what the build says. |
| Move to a newer .NET version first | The app targets a .NET version that never ran on Arm64, such as .NET Framework 3.5. |
| Get Arm64 versions of the dependencies below first | A library or package has no Arm64 version, or refuses to run. |
| Find out if the release uses the Arm64 setting it already has | The project decides with something Portwright can't read. Inspect the built app. |
| Write an Arm64 path for processor-specific code | Some code uses x86 instructions, assembly or a kernel driver. |
| Not assessed | No supported Windows app was found. |

Below it you'll find:

- **Fix first**: a native build or a feature is unlikely to work until this is solved.
- **Change**: the edit itself.
- **Review**: something that may or may not matter. You know your app best.

If the report picked the wrong app, choose another one with `--app path/to/project`. The report lists the ones it found.

Checks of a GitHub repository read the default branch and the latest release. The two may not match. Set `GITHUB_TOKEN` if you reach GitHub's hourly limit.

**What goes over the network:** for a public repository, `check` also reads the app's Microsoft Store page, looks up its Python packages on PyPI, and reads the release lists of projects that it downloads files from. For a folder on your PC, it works offline: it sends nothing and skips the release.

Add `--json` for scripts. `check` exits with 0 whenever it produces a report, even if it found problems.

## 2. Get a patch

```powershell
portwright suggest C:\src\my-app
```

This prints the change and what to do next. It never edits your files. To save the patch, run this inside your project in PowerShell 7.4 or newer:

```powershell
portwright suggest . --format patch > arm64.diff
git apply --check arm64.diff
```

If a project is too unusual to change safely, `suggest` says why and stops. For .NET Framework apps it first works out the settings of the changed project, and only offers a change that turns on native Arm64 for the release build. It also stops if the app uses a library or package that a native app couldn't load.

For C++ projects, read the steps after the patch. They tell you if ARM64 and x64 would write to the same folder, and which x64 settings were not copied.

## 3. Build it, then inspect it

```powershell
portwright inspect C:\src\my-app\dist
```

This reads the built files and tells you if the app and its DLLs can run together as Arm64. [Learn more about `inspect`](inspect.md).

## 4. Try it on a real device

Start the app on a Windows on Arm PC and use its main features. In Task Manager's **Details** tab, add the **Architecture** column. It should show Arm64. Then test an update from an older version, if your app has them.

## Coverage

| Your app | What `check` reads | What `suggest` changes |
| --- | --- | --- |
| **C++ with Visual Studio** | `.vcxproj` and solution platforms, shared property sheets, precompiled header settings, assembly files, old toolsets, x64 libraries and library paths, x86-only code | Copies x64 settings to ARM64 in projects and `.sln` files |
| **.NET** | Target frameworks, runtime identifiers, platform settings, publish scripts, NuGet packages known to lack Arm64 files, x64 and x86 DLLs that the code loads | Adds `win-arm64` to the project's runtime identifiers |
| **.NET Framework** | The same, plus the settings that decide if Windows runs the app natively, and whether the solution builds the app that way | Turns on the native Arm64 setting, or edits the app's manifest |
| **Electron** | Build targets, GitHub Actions, lockfiles, native packages, updaters | Adds Arm64 to electron-builder NSIS settings in JSON, YAML and simple JavaScript files. No Forge changes. |
| **Rust and Tauri** (preview) | Cargo files, release targets, a few crates known to matter | |
| **C++ with CMake** (preview) | Presets, build scripts, compiler flags, x86-only code | |
| **C++ with qmake, Meson, Premake, xmake, SCons or Make** (preview) | Build scripts and x86-only code. The build files are only recognized. | |
| **Packaged Python** (preview) | PyInstaller and similar scripts, and packages without an Arm64 wheel, from requirement and lock files | |
| **Go and Wails** (preview) | GoReleaser settings, build scripts, C code used from Go | |

For C++ apps, `check` also knows which vcpkg libraries can't be built for Windows Arm64.

For public repositories, it opens the latest release to see if the app inside is Arm64, x64 or x86. It reads ZIP, MSIX and NuGet packages, single EXE files, and Inno Setup installers with Arm64 in their name. Most other installers are not opened. The browser version can't open release files.

For every app, `check` also looks for Windows binaries kept in the repository, x64 and x86 files that build scripts download, drivers without an Arm64 version, installers that list x64 files by name, and Inno Setup scripts that refuse to install on Arm.

## Limits

- Portwright doesn't run MSBuild, CMake or your scripts, so it can miss settings that are computed or that come from a package.
- It doesn't look inside Git submodules on GitHub, or inside most installers.
- It can miss dependencies that need an Arm64 version first. In [our test on 26 apps](validation.md), it found two of the four apps like that.
- Package lists are a snapshot. The report shows when a package was checked.
- Very large repositories are only partly read. The report says so.

A good result is a starting point. Only a test on a device shows that your app works.
