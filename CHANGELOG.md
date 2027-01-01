# Changelog

## Unreleased

- A `package.json` that isn't plain JSON, such as a template with comments, no longer stops `check` and `suggest`. If no app is found, the report names it. A lock file that can't be read is named too.
- `suggest` changes an `electron-builder.yml` that names no kind of Windows package. electron-builder then makes an NSIS installer. It stops when the build asks for something else, in `package.json`, a workflow or a script.
- `suggest` changes `electron-builder` files in JavaScript and TypeScript that also hold comments, functions or computed values, or that take settings from another file of the project. It never runs them. When the Windows settings themselves are worked out by code, it stops and names that code.
- `suggest` says when a workflow takes the first `.exe` that it finds, because that can now be the Arm64 one.
- Scripts with the same name in two packages are no longer mixed up when `suggest` looks for the settings file of the release.
- When `suggest` finds nothing to change, it says what it found and what to do: a job that takes its machines from a list elsewhere, an action or another service that builds the app, a build on Linux, Electron Packager, settings that make no installer, or a job on a Windows machine that Portwright doesn't recognize.
- With several electron-builder settings, `--app` chooses the ones in that folder. A file that only extends another one no longer counts as a choice.
- `suggest` stops when a command, a workflow or a build script also asks for a 32-bit version that the NSIS target doesn't list. A list of processors in the settings would have dropped that version.
- `suggest` stops when an option such as `-c.win.target` replaces the kind of package in the settings.
- A copied build job can hold YAML anchors. The copy gets names of its own for them.
- A build matrix that says `win32` for Windows and `darwin` for a Mac is no longer taken for a 32-bit build.
- `suggest` says when the copy of a job that signs can run at the same time as the original.
- `suggest` stops when the job builds with a CMake preset that is set to x64 and the project has none for Arm64. A copy of the job would have built for x64 again.
- For a new entry in a build matrix, `suggest` says when signing depends on the values in the list, and when a failed Arm64 build can hold up the x64 release. It also names later jobs with a list of their own that need Arm64 too.
- `suggest` no longer changes the settings of another Electron app in the repository, such as a template. `--app` still chooses it.
- The warning about electron-builder 26.15.0 to 26.15.5 also appears without a lock file, when `package.json` names that exact version.
- With Yarn 2 or later, `yarn workspace <name> publish` counts as a command that runs your `publish` script. In Yarn 1 it sends a package to npm.
- Release scripts in a `src` folder count too when `suggest` looks for the electron-builder file of the release.

## 0.11.0

- `suggest` works for apps made with **Electron Forge**. It adds an Arm64 build to GitHub Actions, and says which files would get the same name for x64 and Arm64.
- `suggest` changes `electron-builder.json` and `electron-builder.json5`, also when they have comments. The rest of the file stays as it is.
- When an app has several electron-builder files, such as one for the Microsoft Store, `suggest` looks at your build commands to find the one that builds the installer. It stops when they don't settle it, or when another part of the build mentions a different file.
- `suggest` says when a command such as `electron-builder --win nsis` ignores the architectures in the settings.
- `suggest` says when `npmRebuild: false` can put x64 files in the Arm64 app.
- A copied build job keeps file names such as `app-linux-x64`.

## 0.10.1

- [Which popular apps have an Arm64 version?](https://kim-fung.github.io/portwright/apps/) A page that is updated every week.
- The [guide](https://kim-fung.github.io/portwright/guide/) is on the website.
- `check` looks inside most Tauri installers that are labelled Arm64.
- The start test no longer fails by chance when a launcher closes just as it opens the app.

## 0.10.0

The install and start test is easier to add and explains more:

- [One job to copy](docs/start-test.md#use-it) into a workflow that already builds your app. It finds the installer, ZIP or 7z file inside the upload.
- It starts portable apps made with electron-builder.
- It shows the text of error messages in the log, not only in the picture.
- It fails when an Arm64 launcher opens an x64 app.
- It no longer takes the window of an unknown installer for the app.

## 0.9.0

- `check owner/name` reads the Electron installers in the latest release, and says when one leaves out the app on Arm PCs.
- `inspect` says what it found in an installer and what it didn't check. It no longer says that 0 of 1 files match for a good installer. In `--json`, the same sentences are in `summary`.
- A new, optional GitHub action installs your app on an Arm64 machine, starts it and saves a picture. [See how to use it](docs/start-test.md).
- When there is no Arm64 build yet, `check` lists the lines in build and release scripts that name the project's x64 files. Arm64 files need names of their own.

## 0.8.0

- `suggest` now also says when your electron-builder version can make an Arm64 installer that leaves out the app, and what to do before you build. `check` already did.
- `inspect` looks inside Electron installers made with electron-builder. It says which version of the app they contain, and finds Arm64 installers that leave out the app without an error. Strict mode and the GitHub Actions step fail when they find one.

## 0.7.0

- Portwright is now also one file, `portwright.pyz`. Python runs it without an installation.
- The experimental commands `init`, `analyze`, `plan`, `approve`, `migrate`, `stage`, `verify` and `status` are gone, and so is the `--workspace` option. Version 0.6.0 still has them.
- The README and the website start with the check of the app you built.

## 0.6.0

- The Arm64 job that `suggest` writes also checks the app before it saves it, and warns when it isn't Arm64. It does this when the job shows clearly which files are the app. Otherwise `suggest` tells you to add that step.
- `suggest` doesn't copy a job that only packs libraries or runs tests.
- It moves an old Python version to 3.11 in the copied job, because older ones don't exist for Windows Arm64.
- It warns when a project asks for Visual Studio build tools that GitHub's Arm64 machine doesn't have, and names the exact line when a script needs an x64 file.
- When a .NET project sets its runtime to `win-x64`, the copied job now asks for `win-arm64`. Before, it built an x64 app without an error.
- The copied job leaves out more steps that publish, such as `github-pages-deploy-action` and `create-pull-request`. `suggest` also points out steps that sign the app.
- It says when a job can't run because it uses a version of the artifact actions that GitHub has switched off.
- It switches the MSYS2 environment to Arm64 together with its packages.
- In PowerShell steps with several commands, the copied job stops when an installation such as `pip install` fails. PowerShell goes on otherwise, and the job can finish with an app that doesn't start.

## 0.5.2

- `check` starts from the program in the latest release, and looks for the project that builds it. Before, it could look at a bundled library or tool.
- It recognizes Electron and Flutter apps by the files in their release, and apps that a script compiles without a project file.
- It finds x64 libraries in Git submodules on GitHub.
- It judges a processor check by the code around it. A check somewhere else in the file no longer hides Intel-only code.
- It reads long build commands to the end.
- It names NuGet packages that it doesn't know.
- After a server error at GitHub, it could skip most C and C++ files. It now reads them.
- A very large source file no longer stops `check` with an error.
- When `inspect` can't read a DLL that the app needs, it no longer suggests listing it under `allow`.
- In a [new test](docs/validation-4.md) with 99 apps that we hadn't used before, `check` was right for 85. Version 0.5.1 was right for 83, and a simple rule of thumb for 78. These gaps are small enough to be luck. Version 0.5.2 also has fixes made after the test. On the same apps it gets 84.

## 0.5.1

- The GitHub Action and `inspect --strict` could pass an Arm64 app that comes with x64 DLLs or addons which it loads while it runs. They now fail, unless a separate helper program uses the DLL or you list the file under `allow`. The report shows every file it let through.
- They also fail when a folder holds several apps and none was chosen, even if `require` names a file.
- They fail when a DLL or addon can't be read, for example because it's damaged or encrypted.
- `inspect` follows the DLLs that a .NET app's own DLL needs, and the ones beside a file under `require`.

## 0.5.0

- New GitHub Action: `uses: kim-fung/portwright@v0.5.0` runs `inspect` after your build, and stops the job when the app isn't Arm64 or comes with DLLs that it can't load.
- `suggest` can write the GitHub Actions job that builds your app for Arm64. It copies your Windows job, or its entry in a build matrix, for CMake, Rust, Go, Python and other apps. `--ci` does the same for .NET and Visual Studio projects.
- `check` recognizes Flutter apps, in preview. It says when the Flutter version can only build x64 apps, and reads each Windows plugin on pub.dev to see if it has Arm64 files.
- `check` also covers Python apps that run from source. It compares exact versions with PyPI, and points out packages that a project leaves out on Arm64 although they work there now.
- An old package no longer counts as a blocker when a newer version has Arm64 files. `check` lists it as a change to make.
- `check` finds more parts that exist only for x64: Go modules and Rust crates with ready-made libraries, WinDivert's driver, and lists of downloads that leave out Windows on Arm.
- `check` warns about electron-builder 26.15.0 to 26.15.5, which can make installers that leave out the app itself.
- `check` follows workflows that call other workflows, no longer mistakes `cargo check` for a build, and understands download names such as `win64-arm` and `arm-64`.
- `check` tells you when a newer pre-release already has an Arm64 download.
- `check` leaves out Python packages that a project only needs for versions older than 3.11, and says that webrtcvad doesn't compile for Arm64 yet.
- In a [new test](docs/validation.md), `check` was right for 38 of 50 apps that we hadn't used before. Version 0.4.0 was right for 38 too, and a simple rule of thumb for 35.
- `suggest` adds ARM64 to `.slnx` solutions, and follows folder names such as `Release64`.
- `check` tells apart a project that has no release from one whose release has no Windows files.
- `check` warns when an installer has rules only for x64.
- `check` skips the build files of bundled libraries and CMake build folders, reads local projects several times faster, and tries again when GitHub's file server is busy.

## 0.4.0

- `check` opens the latest release of a public repository and says if the app inside is Arm64, x64 or x86. It notices downloads with a wrong Arm64 label, and Arm64 apps that no file name mentions.
- `check` finds Arm64 packages in the Microsoft Store through the link in the README.
- `check` finds more of what an app needs from other projects first: DLLs that .NET code loads, ready-made libraries that the build downloads, vcpkg libraries, and about 80 more NuGet and npm packages.
- For packaged Python apps, `check` reads lock files and looks up packages on PyPI. It says when a newer version has an Arm64 wheel.
- `check` warns about LibreHardwareMonitorLib, which crashes native Arm64 apps when CPU sensors are on, and about .NET apps that run machine code of their own and need an x64 process.
- In a [new test](docs/validation.md), `check` was right for 22 of 26 apps that we hadn't used before. Version 0.3.0 was right for 20 of them, and a simple rule of thumb for 18.
- Added checks in preview for Go and Wails apps, and for C++ apps with qmake, Meson, Premake, xmake, SCons or Make.
- `check` counts build jobs that run on a Windows Arm64 machine, such as `windows-11-arm`.
- `check` keeps working when GitHub's hourly limit is reached, and finds the right release when the newest one has no Windows files.
- Fixed .NET Framework targets written as `net4.8`, which were reported as an old .NET Core version.
- Checks of a local folder still work offline and send nothing.

## 0.3.0

Portwright is now for Windows apps in general, not only Electron.

- `check` recognizes C++ with Visual Studio, .NET, .NET Framework and Electron, with previews for Rust, Tauri, CMake and packaged Python apps. Each report starts with the smallest likely change.
- `suggest` can add ARM64 to Visual Studio C++ projects and solutions, turn on native Arm64 for .NET Framework apps, and add `win-arm64` to .NET projects.
- `suggest` works out the settings of the finished project before it offers a .NET Framework change. If it can't show that the app would become native and that other builds stay as they are, it says why and stops.
- `check` and `suggest` accept `--app` to choose another app in the same repository. The browser version has a picker.
- `suggest` also stops when the app uses a library or package that a native Arm64 app couldn't load.
- `check` reports releases that would never get a native build: a solution that doesn't release Any CPU, or an installer that lists x64 files by name.
- `check` finds x64 libraries kept in the repository, and x64 or x86 files that build scripts download.
- `check` no longer treats a download with Arm64 in its name as proof. It asks you to inspect what it contains.
- Added `inspect` for app folders, ZIPs and single EXE or DLL files. It recognizes AnyCPU .NET, Arm64EC and Arm64X files, and follows the DLLs that the app needs at startup. `--strict` fails a build when they don't fit.
- `inspect` reports .NET Framework apps that ask for native Arm64 in a form that Windows ignores. Some Visual Studio versions build them that way.
- Added a browser version of `check` and `inspect`. Files stay on your computer.
- Changed the `check --json` format. `schema_version` is now 2: `verdict` became `route`, and problems are in one `findings` list.

## 0.2.0

- Added `--version`, `suggest --format patch` and `init` for installed workflow resources.
- Pinned GitHub source reads to a commit; reported lockfile coverage and separated release labels from runtime evidence.
- Decline ambiguous JS edits and existing installer policies. Review `check` findings alongside each suggestion.
- Documented follow-up testing and the limits of imported Examiner results. Removed the unrelated exit-code fixture.

- Added `check`, a read-only Windows Arm64 readiness report for Electron apps.
- Added `suggest`, which prints an electron-builder change for Windows Arm64.
- `check` now warns when an app's own updater picks an installer without checking the processor.
- `suggest` supports simple JavaScript configs and keeps existing combined installers combined.
- Moved the full migration guide to `docs/workflow.md` and shortened the README.
- Added a lesson about dependencies that refuse to run on Windows Arm64.

## 0.1.0

Initial release.

- Added the route-first Windows on Arm migration workflow.
- Added analyze, plan, approve, migrate, stage, verify, and status commands.
- Added deterministic approval, identity, staging, and Examiner boundaries.
- Added Windows path and native toolchain safeguards.
- Added case-study evidence and patches for three application stacks.
- Added reviewed migration patterns and neutral schema examples.
- Added Windows and Windows Arm test workflows.
