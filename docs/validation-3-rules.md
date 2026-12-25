# Selection rule for the 50 apps (written before any app was analysed)

Date of the selection: 2026-12-25. All searches use the GitHub search API, sorted by stars, highest first.

## 1. Who can be a candidate

A repository is a candidate when all of these are true:

1. It is an open source GitHub repository with 200 to 20,000 stars, is not archived, is not a GitHub fork and was pushed to on or after 2025-12-25.
2. One of its three newest non-draft releases that has files was published on or after 2024-12-25 and has at least one file for Windows. A file counts as "for Windows" when its name ends in `.exe`, `.msi`, `.msix`, `.msixbundle`, `.appinstaller`, `.nupkg` with a Squirrel/Velopack `Setup.exe` next to it, or ends in `.zip`, `.7z`, `.rar`, `.tar.gz`, `.tar.xz` or `.tar.zst` and its name (or, for a Windows-only app, the app itself) says it is for Windows.
3. The product is a Windows desktop program, with a window or for the command line. Not: libraries, SDKs, control toolkits, sample collections, browser extensions, plugins or mods for another program, drivers only, games without source, Android/iOS-only apps, script-only projects (PowerShell, batch, AutoHotkey), lists, docs, servers that are only used through a browser.
4. Its lowercase `owner/name` is not in `excluded.txt`, and it is not a fork or renamed copy of a project in that list.
5. The last hex digit of the SHA-256 of the lowercase `owner/name` (UTF-8) is odd: 1, 3, 5, 7, 9, b, d or f.

## 2. Groups and how many

| Group | Number | Extra condition |
|---|---|---|
| C/C++ | 14 | at least 5 built with CMake, at least 5 built with Visual Studio project files |
| .NET (C#, VB, F#) | 14 | |
| Electron | 8 | `electron` in package.json |
| Python | 6 | the release has a packaged program |
| Rust/Tauri | 5 | |
| Go | 3 | |

An app belongs to the group of the technology that its Windows program is built with. An app that shows up in a query of another group is skipped there.

## 3. Queries

Every query below is completed with ` stars:200..20000 archived:false fork:false pushed:>=2025-12-25 sort:stars-desc`. The first 200 results of each query are used.

C/C++ (in this order):

1. `topic:windows language:C++`
2. `topic:win32 language:C++`
3. `topic:qt language:C++`
4. `topic:emulator language:C++`
5. `topic:windows language:C`
6. `topic:video language:C++`
7. `topic:audio language:C++`
8. `topic:editor language:C++`
9. `topic:windows-desktop language:C++`
10. `topic:win32 language:C`
11. `topic:terminal language:C++`
12. `topic:download-manager language:C++`
13. `topic:emulator language:C`
14. `topic:qt6 language:C++`
15. `topic:reverse-engineering language:C++`
16. `topic:windows-app language:C++`

.NET (in this order):

1. `topic:wpf language:C#`
2. `topic:winforms language:C#`
3. `topic:avalonia language:C#`
4. `topic:winui language:C#`
5. `topic:windows language:C#`
6. `topic:windows-desktop language:C#`
7. `topic:emulator language:C#`
8. `topic:video language:C#`
9. `topic:audio language:C#`
10. `topic:editor language:C#`
11. `topic:download-manager language:C#`
12. `topic:windows language:"Visual Basic .NET"`
13. `topic:windows language:F#`
14. `topic:winui3 language:C#`
15. `topic:desktop-app language:C#`

Electron (in this order):

1. `topic:electron language:TypeScript`
2. `topic:electron language:JavaScript`
3. `topic:electron language:Vue`
4. `topic:electron-app`
5. `topic:electron topic:windows`
6. `topic:electron topic:desktop-app`
7. `topic:electron topic:video`
8. `topic:electron topic:audio`
9. `topic:electron topic:editor`
10. `topic:electron topic:terminal`

Python (in this order):

1. `topic:pyqt5 language:Python`
2. `topic:pyqt6 language:Python`
3. `topic:pyside6 language:Python`
4. `topic:windows language:Python`
5. `topic:tkinter language:Python`
6. `topic:pyinstaller language:Python`
7. `topic:video language:Python`
8. `topic:audio language:Python`
9. `topic:gui language:Python`
10. `topic:desktop-app language:Python`

Rust/Tauri (in this order):

1. `topic:tauri language:Rust`
2. `topic:tauri language:TypeScript`
3. `topic:windows language:Rust`
4. `topic:egui language:Rust`
5. `topic:tauri-app`
6. `topic:terminal language:Rust`
7. `topic:audio language:Rust`
8. `topic:video language:Rust`

Go (in this order):

1. `topic:windows language:Go`
2. `topic:wails`
3. `topic:gui language:Go`
4. `topic:desktop-app language:Go`
5. `topic:terminal language:Go`
6. `topic:download-manager language:Go`

## 4. Order

Within a group the queries are used in turn (round robin). In each round, every query gives its next repository in star order that was not looked at before. A repository is examined once; it is taken if it is a candidate (section 1), belongs to the group and does not break a quota (sections 2 and 5). This goes on until the group is full. An app is never skipped because its result looks hard, easy or unclear.

## 5. Quotas based on neutral facts

These facts are read before any app is analysed, from file names and project files only.

(a) At most 8 of the 50 apps may have a file in their newest release for Windows with `arm64` or `aarch64` in its name. To spread them: C/C++ 2, .NET 2, Electron 1, Python 1, Rust/Tauri 1, Go 1. When a group has used up its number, further such apps are skipped.

(b) At least 25 of the 50 apps must have at least one "native part" signal: `.dll`, `.lib`, `.exe` or `.sys` files committed to the repository; NuGet packages with native code; C/C++ dependencies from vcpkg, conan, submodules or FetchContent; build scripts that download ready-made Windows files; npm packages with native modules; Python packages with compiled code or DLLs; P/Invoke into DLLs that are not part of Windows. Minimum per group: C/C++ 10, .NET 6, Electron 5, Python 3, Rust/Tauri 1, Go 0. When the open places in a group are all needed for this minimum, apps without a signal are skipped.

(c) The same method is used for the CMake and Visual Studio minimums in C/C++. An app with both counts for the one that its Windows release is built with; if that is not clear, for CMake.

## 6. Pinning

Each app is pinned to the newest commit of its default branch on the day of selection. The newest release is the one that GitHub marks as latest; if there is none, the newest release with files (including pre-releases).

## 7. Replacements

If an app cannot be established with enough certainty, it is replaced by the next candidate of its group in the order above, and this is written down below as "replaced: could not be established", with no other reason.

## 8. Log of replacements and changes to this rule

Clarifications made while the candidates were examined, before any app was analysed:

- `excluded.txt` has some entries with a `cand_` prefix; the prefix is ignored, so these names are excluded too.
- "Open source" means that the source of the released program is in the repository. A repository that says that (part of) the program is closed source, or that only has the source of a much older version, is not a candidate.
- A release file that is clearly not built from the source in the repository does not count as a release of the app.
- A bundle of a script runtime with the app's Python source counts as a packaged program.
- A second copy of an app that is already chosen (for example a maintained fork that is not marked as a GitHub fork) is skipped.
- An `arm64` or `aarch64` file counts for quota (a) only when it is for Windows, not when it is for macOS or Linux.
- If the newest release has no file for Windows, the newest release that has one is used for looking at the shipped files.
- An app with neither CMake nor Visual Studio project files counts for neither of the two minimums.

Replacements:

- ogkalu2/comic-translate: replaced: could not be established. Next candidate of the Python group in the same order: sunnypatell/sunnify-spotify-downloader.
- Moekotori/ECHO: replaced: could not be established. Next candidate of the Electron group in the same order: sindresorhus/caprine.
