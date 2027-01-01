# Guide

[Install Portwright](../README.md#install) first, or [use it in your browser](https://kim-fung.github.io/portwright/). The commands below start with `portwright`. If you downloaded the single file, type `py portwright.pyz` instead.

Already have a build? Go straight to [inspecting it](#3-build-it-then-inspect-it).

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

For C++ projects with Visual Studio, read the steps after the patch. They tell you if ARM64 and x64 would write to the same folder, and which x64 settings were not copied.

### Let GitHub build it for you

This part is in preview, for every kind of app. Treat the job as a first draft, and expect to fix something after the first run.

For CMake, Flutter, Rust, Go and Python apps, the processor is usually set in the build command. So `suggest` changes the GitHub Actions job that builds your Windows app: it adds a copy that builds for Arm64 on GitHub's `windows-11-arm` machine. If the job already builds a list of versions, it adds one for Arm64. Your other jobs stay as they are, except for a release job that has to wait for the new build.

If your workflow makes a release, the change also keeps your x64 version safe: a failed or very slow Arm64 build doesn't stop the release.

For .NET projects, and C++ projects in Visual Studio, `suggest` changes the project first. Add `--ci` to get the build job as well:

```powershell
portwright suggest . --ci
```

The steps after the patch list what to check by hand, such as an x64 file that the job downloads, or a job that has to collect the new file. Always [inspect](#3-build-it-then-inspect-it) the result. A build can succeed on an Arm64 machine and still produce an x64 app.

This works when the job runs on a machine from GitHub and calls the build tools itself. If your build is in a shared workflow or on another service, `suggest` changes nothing. When it can tell what builds the app, it says where to add Arm64.

## 3. Build it, then inspect it

```powershell
portwright inspect C:\src\my-app\dist
```

This reads the built files and tells you if the app and its DLLs can run together as Arm64. [Learn more about `inspect`](inspect.md).

To check every build from now on, [add one step to GitHub Actions](inspect.md#use-it-in-github-actions).

## 4. Try it on a real device

No Arm PC? The [install and start test](start-test.md) starts the app on GitHub's Arm64 machine and saves a picture. It can't replace trying the features yourself.

Start the app on a Windows on Arm PC and use its main features. In Task Manager's **Details** tab, add the **Architecture** column. It should show Arm64. Then test an update from an older version, if your app has them.

## 5. Release it

A new file in your release can confuse updaters, package managers and scripts that expect only one. [Release your first Arm64 version](release-arm64.md) shows what to look for, and how to keep the x64 release safe.

## Coverage

- **Supported:** tested with many generated projects, and no change failed without a warning. That doesn't mean that nothing needs fixing: for 243 of the 508 generated C++ changes, `suggest` warned about a problem. Your app may still need other changes. Today only changes to C++ projects in Visual Studio, and .NET Framework projects, are supported. They must [pass our new test](leaving-preview.md) too.
- **Preview:** worth a try, but not tested enough. Expect to fix something yourself. `check` and the build jobs for GitHub Actions are in preview for every kind of app.
- **Recognized only:** Portwright sees which tool builds the app, but doesn't read its build files.

[See how often `check` was right](validation.md#by-kind-of-app).

| Your app | What `check` reads | What `suggest` changes |
| --- | --- | --- |
| **C++ with Visual Studio** | **Preview.** `.vcxproj` and solution platforms, shared property sheets, precompiled header settings, assembly files, old toolsets, x64 libraries and library paths, x86-only code | **Supported.** Copies x64 settings to ARM64 in projects and `.sln` files. **Preview** for `.slnx` files and output folders such as `Release64`, which are newer than our tests |
| **Modern .NET** | **Preview.** Target frameworks, runtime identifiers, platform settings, publish scripts, NuGet packages known to lack Arm64 files, x64 and x86 DLLs that the code loads | **Preview.** Adds `win-arm64` to the project's runtime identifiers |
| **.NET Framework** | **Preview.** The same, plus the settings that decide if Windows runs the app natively, and whether the solution builds the app that way | **Supported.** Turns on the native Arm64 setting, or edits the app's manifest |
| **Electron** | **Preview.** Build targets, GitHub Actions, lockfiles, native packages, updaters | **Preview.** Adds Arm64 to electron-builder NSIS settings in JSON, JSON5, YAML, JavaScript and TypeScript files. It never runs a file, so it stops when the Windows settings are worked out by code. For Electron Forge, it adds an Arm64 build in GitHub Actions |
| **Flutter** | **Preview.** Build jobs, the Flutter version, and whether each Windows plugin has Arm64 files | **Preview.** Copies the build job in GitHub Actions, and sets up a Flutter version that builds for Arm64 |
| **Rust and Tauri** | **Preview.** Cargo files and settings, release targets, Tauri's list of updates, a few crates known to matter | **Preview.** Copies the build job in GitHub Actions, and Cargo's setting for the C++ runtime |
| **C++ with CMake** | **Preview.** Presets, build scripts, compiler flags, x86-only code | **Preview.** Copies the build job in GitHub Actions |
| **C++ with qmake, Meson, Premake, xmake, SCons or Make** | **Recognized only.** It still reads build scripts and looks for x86-only code | **Preview.** Copies the build job in GitHub Actions |
| **Python** | **Preview.** PyInstaller and similar scripts, or the app's start script, and packages without an Arm64 wheel, from requirement and lock files | **Preview.** Copies the build job in GitHub Actions |
| **Go and Wails** | **Preview.** GoReleaser settings, build scripts, C code used from Go, files only for x64 Windows, modules that bring x64 libraries | **Preview.** Copies the build job in GitHub Actions, or removes the GoReleaser rule that leaves out Arm64 |

For C++ apps, `check` also knows which vcpkg libraries can't be built for Windows Arm64.

For public repositories, it opens the latest release to see if the app inside is Arm64, x64 or x86. It reads ZIP, MSIX and NuGet packages, single EXE files, Electron installers made with electron-builder, and Inno Setup and most Tauri installers with Arm64 in their name. Most other installers are not opened. The browser version can't open release files.

For every app, `check` also looks for Windows binaries kept in the repository, x64 and x86 files that build scripts download, lists of downloads without Windows on Arm, drivers without an Arm64 version, installers that list x64 files by name or have rules only for x64, and Inno Setup scripts that refuse to install on Arm. It also says when the app's own updater or an install script has no choice for Arm64.

When a project has no Arm64 build yet, `check` also lists the lines in its build and release scripts that name its x64 files, because an Arm64 build needs names of its own. When we tested it on new projects, 37 of 40 of these warnings were right. [See the list](release-checks.md). We tried four more warnings about releases and left them out, because they were wrong too often or never found anything.

## Limits

- Portwright doesn't run MSBuild, CMake or your scripts, so it can miss settings that are computed or that come from a package.
- It doesn't look inside Git submodules on GitHub, or inside most installers.
- It can miss dependencies that need an Arm64 version first. In [our test on 50 apps](validation.md), it found three of the six apps like that, one of them for the wrong reason.
- Package lists are a snapshot. The report shows when a package was checked.
- Very large repositories are only partly read. The report says so.

A good result is a starting point. Only a test on a device shows that your app works.
