# How often is `check` right?

In our latest test, `check` named the right kind of change for **22 of 26 apps (85%)** that we hadn't used before. Version 0.3.0 got 20 of the same 26.

Many of these apps are easy. A simple rule of thumb gets 18: if a download has "arm64" in its name, the app already ships, and otherwise it needs a build target. On the eight apps where that rule fails, Portwright got five right, and version 0.3.0 got three.

We test in rounds, always with new apps, and we publish every miss.

| Test | Apps | Right |
| --- | --- | --- |
| [25 December 2026](#second-test-25-december-2026), for version 0.4.0 | 26 | **22** |
| The same apps with version 0.3.0 | 26 | 20 |
| [24 December 2026](#first-test-24-december-2026), an earlier version | 20 | 15 |

These numbers are small. Two more right answers out of 26 can be partly luck, and the two tests used different apps, so don't compare them with each other.

## Second test, 25 December 2026

### How we tested

1. A separate AI agent picked 30 apps by a fixed rule: the most starred GitHub projects per language with the topic `windows` or `electron`, 300 to 15,000 stars, recent changes and a Windows program. Eight use C++, eight .NET, six Electron, four Rust and four Python. At most eight could already have an Arm64 download. It left out every app that we had listed as used before. While it worked, it added one more rule, to leave out apps that had a work folder on our PC.
2. It worked out each answer from the source and by opening the release files. It didn't use Portwright, and the answers stayed closed to us.
3. We finished the new checks, then ran them once on every app ([commit `fa2b304`](https://github.com/kim-fung/portwright/commit/fa2b304)). We did the same with version 0.3.0. Version 0.4.0 also has the changes listed [below](#what-we-changed-afterwards).
4. We saved [the new reports](validation-2-predictions.txt) and [the ones from 0.3.0](validation-2-predictions-v0.3.0.txt), and then opened [the answers](validation-2-answers.json).

**Four apps don't count.** We and our AI reviewer try the tool on many real projects, and four of the 30 turned up there by chance. We checked for that before the test and decided to leave them out of the score. They have a star in the table. With them, the score is 26 of 30, and 24 of 30 for version 0.3.0.

**What this doesn't prove.** The agent read files but built nothing. It marked 11 of the 30 answers as medium confidence, and for those it also accepted a second answer. If those second answers count too, both versions get 24 of 26. So the new version is better at naming the best answer, not at avoiding answers that are plainly wrong. Unlike in the first test, we didn't publish the hashes before we opened the answers, so you have to take our word for the order. We also didn't write down the names of about 200 projects from earlier surveys, so a few of these apps could have been in one of them.

### Results

| App | Portwright's answer | Checked answer | New version | Version 0.3.0 |
| --- | --- | --- | --- | --- |
| **C++** | | | | |
| [KytyPS5](https://github.com/KytyPS5/KytyPS5) | Needs Arm64 code | Needs Arm64 code | Right | Right |
| [zeal](https://github.com/zealdocs/zeal) | Already ships | Already ships | Right | Right |
| [vicinae](https://github.com/vicinaehq/vicinae) | Already ships | Already ships | Right | Right |
| [openscad](https://github.com/openscad/openscad)\* | Add a build target | Add a build target | Right | Right |
| [multipass](https://github.com/canonical/multipass) | Add a build target | Add a build target | Right | Right |
| [mumble](https://github.com/mumble-voip/mumble)\* | Needs Arm64 code | Needs Arm64 code | Right | Right |
| [caesium-image-compressor](https://github.com/Lymphatus/caesium-image-compressor) | Add a build target | Add a build target | Right | Right |
| [Clipboard](https://github.com/Slackadays/Clipboard) | Publish the build it has | Publish the build it has | Right | Right |
| **.NET** | | | | |
| [Kavita](https://github.com/Kareadita/Kavita) | Get Arm64 parts first | Get Arm64 parts first | Right | **Wrong** |
| [Captura](https://github.com/MathewSachin/Captura)\* | Turn on one setting | Turn on one setting | Right | Right |
| [Notepads](https://github.com/0x7c13/Notepads)\* | Already ships | Already ships | Right | Right |
| [Windows-Auto-Night-Mode](https://github.com/AutoDarkMode/Windows-Auto-Night-Mode) | Already ships | Already ships | Right | Right |
| [LiteMonitor](https://github.com/Diorser/LiteMonitor) | Add a build target | Get Arm64 parts first | **Wrong** | **Wrong** |
| [sharpemu](https://github.com/sharpemu/sharpemu) | Add a build target | Needs Arm64 code | **Wrong** | **Wrong** |
| [1Remote](https://github.com/1Remote/1Remote) | Get Arm64 parts first | Add a build target | **Wrong** | **Wrong** |
| [RyTuneX](https://github.com/rayenghanmi/RyTuneX) | Add a build target | Add a build target | Right | Right |
| **Electron** | | | | |
| [keeweb](https://github.com/keeweb/keeweb) | Already ships | Already ships | Right | Right |
| [rakazo](https://github.com/elie222/rakazo) | Add a build target | Add a build target | Right | Right |
| [cindy](https://github.com/makecindy/cindy) | Publish the build it has | Publish the build it has | Right | Right |
| [VidBee](https://github.com/nexmoe/VidBee) | Add a build target | Add a build target | Right | Right |
| [rubick](https://github.com/rubickCenter/rubick) | Add a build target | Add a build target | Right | Right |
| [openscreen](https://github.com/getopenscreen/openscreen) | Already ships | Already ships | Right | Right |
| **Rust and Tauri** (preview) | | | | |
| [BrowserOS](https://github.com/browseros-ai/BrowserOS) | Add a build target | Add a build target | Right | Right |
| [dashbeam](https://github.com/tonyantony300/dashbeam) | Already ships | Already ships | Right | Right |
| [qingjian](https://github.com/qingjian-team/qingjian) | Add a build target | Add a build target | Right | Right |
| [cross](https://github.com/cross-rs/cross) | Add a build target | Add a build target | Right | Right |
| **Python** (preview) | | | | |
| [NetExec](https://github.com/Pennyw0rth/NetExec) | Get Arm64 parts first | Get Arm64 parts first | Right | **Wrong** |
| [yasb](https://github.com/amnweb/yasb) | Already ships | Already ships | Right | Right |
| [novelWriter](https://github.com/saga-soft/novelWriter) | Add a build target | Get Arm64 parts first | **Wrong** | **Wrong** |
| [Tauon](https://github.com/Taiko2k/Tauon) | Add a build target | Add a build target | Right | Right |

Seven of the 22 right answers were apps with "arm64" in the name of a download, which is easy to see. Without them, Portwright got 15 of 19 right, and version 0.3.0 got 13.

Four of the 26 apps first need Arm64 files from another project. That was the weakest area in the first test. The new version found two of the four, and version 0.3.0 found none.

### The misses

- **LiteMonitor** uses LibreHardwareMonitorLib, which runs x64 machine code to identify the processor. Portwright did not know that.
- **SharpEmu** runs x64 code from games directly on the processor, and stops when it isn't an x64 process. Portwright did not read the C# code for that.
- **novelWriter** uses pyenchant, which installs on Arm64 but without the library it needs. Portwright only saw that it installs.
- **1Remote** uses an old SQLite package without Arm64 files. Portwright said to get Arm64 files first. A newer package has them, so adding a build target is the better answer. This is the only miss that made the job look harder than it is.

### What we changed afterwards

- `check` now warns about LibreHardwareMonitorLib. We tried it on an Arm64 PC: a native app crashed with CPU sensors on, and worked with them off.
- `check` now notices .NET apps that run machine code of their own and stop when they aren't an x64 process.
- `check` now lists Python packages that install on Arm64 without their Windows library, for you to review.
- `check` now names the newer SQLite package. Its main answer for 1Remote is still "get Arm64 parts first".

With these changes, `check` gives the right answer for LiteMonitor and SharpEmu too, and still gets the other 22 right. We made them after we saw the answers, so the score stays at 22.

## First test, 24 December 2026

On 24 December 2026 we tested `check` on 20 apps that Portwright had never been tuned on. **It named the right kind of change for 15 of them.** All five misses made the job look easier than it is.

### How we tested

1. A separate AI agent picked the apps by a fixed rule. It took the most starred GitHub projects per language that have the topic `windows`, 300 to 15,000 stars, recent changes and a Windows program. Five use C++, five .NET, four Electron, three Rust and three Python.
2. It worked out each answer from the source and by opening the release files, without using Portwright.
3. We ran `check` once on each app and [saved the reports](validation-predictions.txt) in a public commit. Only then did we open [the answers](validation-answers.json). The commit holds their SHA-256 hash.

The agent read files but built nothing, so the answers are careful judgements, not proof. It marked 6 of the 20 as medium confidence. 20 apps are too few for an accuracy rate you can rely on.

### Results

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

### The misses

- **ShaderGlass** keeps x64 libraries in its repository and links them. Portwright did not look at `.lib` files.
- **Bili23 Downloader** and **BleachBit** download a ready-made x64 or x86 bundle while they build. No Arm64 version of it exists yet. Portwright did not look at downloads.
- **ApkStart** runs Google's Android Emulator, which has no version for Windows on Arm. You can only know that by knowing the app.
- **Persepolis** has a download named `arm64`, but the app inside is x64. Portwright only read the name.

Portwright missed all four apps that need another project's Arm64 files first. That is its weakest area.

One right answer came with a wrong step. Chocolatey needs one setting, but the setting that Portwright named would have stopped its build, because the project turns off manifests. The report now names the one that works.

### What we changed afterwards

- `check` now reads `.lib` files. For ShaderGlass, it now gives the right answer.
- `check` now lists x64 and x86 files that build scripts download. It names the bundles of Bili23 Downloader and BleachBit as something to review. Its main answer for both is still "add a build target".
- For a download with Arm64 in its name, the report now says "Probably none" and asks you to inspect what it contains.

We made these changes after we saw the answers, so the score above stays at 15.

## Patches, checked with real builds

`suggest` has a stricter test. We generate random Visual Studio projects, apply its patch, build them with Visual Studio on a Windows on Arm PC, and look at the result.

| | .NET Framework | C++ |
| --- | --- | --- |
| Random projects | 2,150 | 530 |
| Did not build even before the patch | 643 | 22 |
| `suggest` said no and gave a reason | 1,007 | 0 |
| Patch worked, and other builds stayed the same | **500** | **261** |
| Patch worked, but `suggest` warned about a problem that wasn't there | 0 | 4 |
| Patch had a problem that `suggest` warned about | 0 | 243 |
| Patch had a problem without a warning | **0** | **0** |

We make these projects awkward on purpose, so real projects should get fewer refusals and warnings. A C++ warning usually means that a fixed setting stops the Arm64 build, or that x64 and Arm64 builds write to the same folder.

Earlier rounds did find patches that failed without a warning. We fixed the causes, and the table shows all rounds since then, each with new projects.

These projects are small and artificial, and they don't use other libraries. They show that a patch does what it says, not that a real app works afterwards. An independent AI review found cases where a working app stopped because it still loaded an x64 or x86 library. `suggest` now looks for those. It refuses when it finds one, and names files it could not read.

An earlier [trial on 20 Electron apps](trial.md) used an older version.
