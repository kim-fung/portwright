# How often is `check` right?

On 24 December 2026 we tested `check` on 20 apps that Portwright had never been tuned on. **It named the right kind of change for 15 of them.** All five misses made the job look easier than it is.

## How we tested

1. A separate AI agent picked the apps by a fixed rule. It took the most starred GitHub projects per language that have the topic `windows`, 300 to 15,000 stars, recent changes and a Windows program. Five use C++, five .NET, four Electron, three Rust and three Python.
2. It worked out each answer from the source and by opening the release files, without using Portwright.
3. We ran `check` once on each app and [saved the reports](validation-predictions.txt) in a public commit. Only then did we open [the answers](validation-answers.json). The commit holds their SHA-256 hash.

The agent read files but built nothing, so the answers are careful judgements, not proof. It marked 6 of the 20 as medium confidence. 20 apps are too few for an accuracy rate you can rely on.

## Results

| App | Portwright's answer | Checked answer | |
| --- | --- | --- | --- |
| **C++** | | | |
| [AutoHotkey](https://github.com/AutoHotkey/AutoHotkey) | Needs Arm64 code | Needs Arm64 code | Right |
| [ConEmu](https://github.com/ConEmu/ConEmu) | Needs Arm64 code | Needs Arm64 code | Right |
| [WinDirStat](https://github.com/windirstat/windirstat) | Already ships | Already ships | Right |
| [Explorer++](https://github.com/derceg/explorerplusplus) | Publish the build it has | Publish the build it has | Right |
| [ShaderGlass](https://github.com/mausimus/ShaderGlass) | Add a build target | Get Arm64 libraries first | **Wrong** |
| **.NET** | | | |
| [optimizerDuck](https://github.com/itsfatduck/optimizerDuck) | Already ships | Already ships | Right |
| [DeskBox](https://github.com/Tianyu199509/DeskBox) | Already ships | Already ships | Right |
| [EarTrumpet](https://github.com/File-New-Project/EarTrumpet) | Add a build target | Add a build target | Right |
| [Chocolatey](https://github.com/chocolatey/choco) | Turn on one setting | Turn on one setting | Right |
| [mRemoteNG](https://github.com/mRemoteNG/mRemoteNG) | Publish the build it has | Publish the build it has | Right |
| **Electron** | | | |
| [Zettlr](https://github.com/Zettlr/Zettlr) | Publish the build it has | Publish the build it has | Right |
| [ytDownloader](https://github.com/aandrew-me/ytDownloader) | Publish the build it has | Publish the build it has | Right |
| [WebTorrent Desktop](https://github.com/webtorrent/webtorrent-desktop) | Add a build target | Add a build target | Right |
| [ApkStart](https://github.com/RoutineMiku/apkstart) | Add a build target | Get Arm64 parts first | **Wrong** |
| **Rust** (preview) | | | |
| [GlazeWM](https://github.com/glzr-io/glazewm) | Already ships | Already ships | Right |
| [Spotifast](https://github.com/crmne/spotifast) | Already ships | Already ships | Right |
| [Nectarlink](https://github.com/thtbee/nectarlink) | Already ships | Already ships | Right |
| **Python** (preview) | | | |
| [Bili23 Downloader](https://github.com/ScottSloan/Bili23-Downloader) | Add a build target | Get Arm64 parts first | **Wrong** |
| [BleachBit](https://github.com/bleachbit/bleachbit) | Add a build target | Get Arm64 parts first | **Wrong** |
| [Persepolis](https://github.com/persepolisdm/persepolis) | Already ships | Add a build target | **Wrong** |

Six of the 15 right answers were apps with "arm64" in the name of a download, which is easy to see. Without them, and without Persepolis, Portwright got 9 of 13 right.

## The misses

- **ShaderGlass** keeps x64 libraries in its repository and links them. Portwright did not look at `.lib` files.
- **Bili23 Downloader** and **BleachBit** download a ready-made x64 or x86 bundle while they build. No Arm64 version of it exists yet. Portwright did not look at downloads.
- **ApkStart** runs Google's Android Emulator, which has no version for Windows on Arm. You can only know that by knowing the app.
- **Persepolis** has a download named `arm64`, but the app inside is x64. Portwright only read the name.

Portwright missed all four apps that need another project's Arm64 files first. That is its weakest area.

One right answer came with a wrong step. Chocolatey needs one setting, but the setting that Portwright named would have stopped its build, because the project turns off manifests. The report now names the one that works.

## What we changed afterwards

- `check` now reads `.lib` files. For ShaderGlass, it now gives the right answer.
- `check` now lists x64 and x86 files that build scripts download. It names the bundles of Bili23 Downloader and BleachBit as something to review. Its main answer for both is still "add a build target".
- For a download with Arm64 in its name, the report now says "Probably none" and asks you to inspect what it contains.

We made these changes after we saw the answers, so the score above stays at 15.

## Patches, checked with real builds

`suggest` has a stricter test. We generate random Visual Studio projects, apply its patch, build them with Visual Studio on a Windows on Arm PC, and look at the result.

| | .NET Framework | C++ |
| --- | --- | --- |
| Random projects | 1,300 | 390 |
| Did not build even before the patch | 386 | 18 |
| `suggest` said no and gave a reason | 610 | 0 |
| Patch worked, and other builds stayed the same | **304** | **201** |
| Patch worked, but `suggest` warned about a problem that wasn't there | 0 | 2 |
| Patch had a problem that `suggest` warned about | 0 | 169 |
| Patch had a problem without a warning | **0** | **0** |

We make these projects awkward on purpose, so real projects should get fewer refusals and warnings. A C++ warning usually means that a fixed setting stops the Arm64 build, or that x64 and Arm64 builds write to the same folder.

Earlier rounds did find patches that failed without a warning. We fixed the causes, and the table shows the last three rounds, each with new projects.

These projects are small and artificial, and they don't use other libraries. They show that a patch does what it says, not that a real app works afterwards. An independent AI review found cases where a working app stopped because it still loaded an x64 or x86 library. `suggest` now looks for those. It refuses when it finds one, and names files it could not read.

An earlier [trial on 20 Electron apps](trial.md) used an older version.
