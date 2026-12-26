# Rules for the fourth test (written before any app was chosen)

Written on 2026-12-26. 100 apps that Portwright was never tried on. The third test had 50.

## 1. What is compared

| Name | Source |
|---|---|
| v0.5.1 | tag `v0.5.1`, fingerprint `fc8d5cce2e42` |
| new | commit `fa70c51`, fingerprint `14b9974f783a` |
| rule of thumb | "already shipping" when a Windows file in the newest release has `arm64` or `aarch64` in its name, otherwise "add a target" |

The fingerprint is the SHA-256 of all Python files of the engine. Each version runs once on every app, at the pinned commit, on the same day. A crash counts as wrong. A run is repeated only when GitHub could not be reached, for both versions alike.

## 2. Who can be a candidate

1. It is an open source GitHub repository with 200 to 20,000 stars, is not archived, is not a GitHub fork and was pushed to on or after 2025-12-25.
2. One of its three newest non-draft releases that has files was published on or after 2024-12-25 and has at least one file for Windows. A file counts as "for Windows" when its name ends in `.exe`, `.msi`, `.msix`, `.msixbundle`, `.appinstaller`, `.nupkg` with a Squirrel/Velopack `Setup.exe` next to it, or ends in `.zip`, `.7z`, `.rar`, `.tar.gz`, `.tar.xz` or `.tar.zst` and its name (or, for a Windows-only app, the app itself) says it is for Windows.
3. The product is a Windows desktop program, with a window or for the command line. Not: libraries, SDKs, control toolkits, sample collections, browser extensions, plugins or mods for another program, drivers only, games without source, Android/iOS-only apps, script-only projects (PowerShell, batch, AutoHotkey), lists, docs, servers that are only used through a browser.
4. Its lowercase `owner/name` is not in the list of 1,500 projects that were used before in any way, and it is not a fork or renamed copy of one of them.
5. The last hex digit of the SHA-256 of the lowercase `owner/name` is even: 0, 2, 4, 6, 8, a, c or e. The third test used the odd ones.

The clarifications in section 8 of the third test's rules also apply.

## 3. Groups, order and quotas

The same as in the third test, with every number doubled, so that the results can be compared.

| Group | Number | At most with an `arm64` file for Windows | At least with a native part |
|---|---|---|---|
| C/C++ (at least 10 CMake and 10 Visual Studio) | 28 | 4 | 20 |
| .NET | 28 | 4 | 12 |
| Electron | 16 | 2 | 10 |
| Python | 12 | 2 | 6 |
| Rust/Tauri | 10 | 2 | 2 |
| Go | 6 | 2 | 0 |

Within a group the queries are used in turn. In each round, every query gives its next repository in star order. An app is never skipped because its result looks hard, easy or unclear. When a group runs out of candidates, the open places stay empty and this is reported.

Every query is completed with ` stars:200..20000 archived:false fork:false pushed:>=2025-12-25 sort:stars-desc`. The first 300 results are used.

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

## 4. The right answers

Two different AI models work out every answer on their own, from the source, the release files and the packages. They don't see each other's answers, and they are not told about Portwright or its results. Where they agree, that is the answer. Where they don't, a third model gets both sets of facts, checks the disputed ones itself and decides. An app that still can't be decided is listed as "undecided" and left out of the score for all three.

The answers are fingerprinted before any version runs. They don't change afterwards. If a mistake is found later, it is reported next to the score.

Cases that were unclear in the third test:

1. **The Arm64 download exists, but installing it does not give a working Arm64 app.** With solid evidence, such as a confirmed bug report or a missing file, the answer is the change that fixes it, not "already shipping".
2. **Only a pre-release has an Arm64 version:** "publish".
3. **A library without Arm64 files:** "add a target" when an official newer version, or a ready-made replacement that needs no more than small changes, has them, or when the app's own build compiles it without changes. "Dependency" when somebody has to build or port it first, or when the replacement means rewriting a part of the app.
4. **A Python package without an Arm64 wheel:** "add a target" when pip builds its source for Windows Arm64 without changes. Otherwise "dependency".
5. **The app's own source:** "code" when it has instructions, registers, assembly or machine code for x86 or x64 that the main program needs and that has no other path. General 64-bit or compiler fixes are part of "add a target".
6. **A feature that can be left out:** not a blocker when the app is still useful without it. It is a blocker when it is what people use the app for.
7. **ARM64EC** counts as an Arm64 version, and is noted.

## 5. Scoring

- **The score:** the number of apps where the main answer is the agreed one.
- Also reported: the score without the apps that have an `arm64` file, with every answer that a fair expert could defend, by group and by answer, and how often the right app in the repository was looked at.
- **"Better than v0.5.1"** may only be said when the new version gets more apps right and a one-sided exact McNemar test on the same apps gives p < 0.05. Otherwise the result is "no proven difference".
- The same test decides whether a version is better than the rule of thumb.
- If the new version gets fewer apps right than v0.5.1, it is not released.
- The result is published in full, whatever it is.

## 6. Log

- 2026-12-26: the 100 apps were chosen and pinned, before any answer was worked out. [See the list](validation-4-apps.txt). SHA-256 `9880a31e8bae8c2bb434ce9736a9f8819719044bab0e0a4ea697f6e408ffcd30`. All groups are full and all quotas are kept.
- AerialWindows/Aerial has an Arm64 `.scr` file, a kind of file that section 2 does not name. It counts as an app without an `arm64` file, for the quota and for the rule of thumb.
- Windows Defender blocked the downloads of pgkt04/defender-control, ION28/BLUESPAWN and indiff/qttabbar. Their answers come from the source.
- pgkt04/defender-control is a program that turns off Windows Defender. One of the two models declined to answer for it, so it is "undecided" and left out of the score. This was decided before any version ran.
- The answers are finished and locked, before any version ran. The two models agreed on 91 of 99 apps, and the third one decided the other 8. SHA-256 of the answers: `811d4444f3c92f4dd8eb5f674a56a678f018f47dab178f7e878740c41a65c0cd`.
- The scoring script now accepts every project path that an answer names as the main app, because one app can have more than one build file. This only affects the count of "right app", not the score.
