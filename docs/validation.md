# How often is `check` right?

In our latest test, `check` named the right kind of change for **85 of 99 apps** that we hadn't used before. Version 0.5.1 got 83, so the new version isn't proven to be better. After fixes that we made later, the released version 0.5.2 gets 84 on the same apps.

Many of these apps are easy. A simple rule of thumb gets 78, and that gap could be luck too: if a download has "arm64" in its name, the app already ships, and otherwise it needs a build target. So treat the main answer as a good first guess. The files and lines in the report show why, and you can check them.

We test in rounds, always with new apps, and we publish every miss. The next tests also decide [what leaves preview](leaving-preview.md).

| Test | Apps | New version | Version before | Rule of thumb |
| --- | --- | --- | --- | --- |
| [Fourth test](validation-4.md), for a test version of 0.5.2 | 99 | **85** | 83 | 78 |
| [Third test](#third-test-25-december-2026), for version 0.5.0 | 50 | 38 | 38 | 35 |
| [Second test](#second-test-25-december-2026), for version 0.4.0 | 26 | 22 | 20 | 18 |
| [First test](#first-test-24-december-2026), an early version | 20 | 15 | not tested | not counted |

The tests used different apps, so don't compare the rows with each other.

### By kind of app

The third and fourth tests together, with 149 apps. Flutter isn't tested yet.

| Kind of app | Apps | `check` was right | Rule of thumb |
| --- | --- | --- | --- |
| C and C++ | 41 | 33 | 30 |
| .NET and .NET Framework | 42 | 30 | 24 |
| Electron | 24 | 21 | 22 |
| Tauri and Rust | 15 | 15 | 15 |
| Go | 9 | 9 | 9 |
| Python | 18 | 15 | 13 |
| **All** | **149** | **123** | **113** |

## Third test, 25 December 2026

### How we tested

1. A separate AI agent picked 50 apps by [rules that it wrote down first](validation-3-rules.md): the most starred GitHub projects for a list of topics and languages, 200 to 20,000 stars, changed in the last year and with a Windows program. At most eight could already have an Arm64 download, and at least 25 had to use native parts, such as DLLs. It left out every app that we had listed as used before.
2. It worked out each answer from the source and by opening the release files. It didn't use Portwright.
3. We published [fingerprints](validation-3.md) of the apps, the rules and the answers before we ran anything. Then we ran version 0.4.0 and the new version ([commit `e9638ac`](https://github.com/kim-fung/portwright/commit/e9638ac)) once on every app, and published [both](validation-3-predictions.txt) [reports](validation-3-predictions-v0.4.0.txt). Only then did we open [the answers](validation-3-answers.json).

### Results

**The new version was right for 38 of 50, and so was version 0.4.0.** A simple rule of thumb gets 35: if a download has "arm64" in its name, the app already ships, and otherwise it needs a build target. On the 15 apps where that rule fails, the new version got six right and version 0.4.0 got five. On the other 35, the new version got three wrong and version 0.4.0 got two.

We had worked on finding parts that exist only for x64, and got better at it on 45 practice apps. That didn't carry over to new apps. The new version gained one answer and lost one. The one it gained, BallonsTranslator, was right for the wrong reason.

| App | Portwright's answer | Checked answer | New version | Version 0.4.0 |
| --- | --- | --- | --- | --- |
| **C++** | | | | |
| [audacity](https://github.com/audacity/audacity) | Already ships | Already ships | Right | Right |
| [vnote](https://github.com/vnotex/vnote) | Already ships | Already ships | Right | Right |
| [sakura](https://github.com/sakura-editor/sakura) | Add a build target | Add a build target | Right | Right |
| [systeminformer](https://github.com/winsiderss/systeminformer) | Already ships | Already ships | Right | Right |
| [Heimer](https://github.com/juzzlin/Heimer) | Add a build target | Add a build target | Right | Right |
| [apkstudio](https://github.com/vaibhavpandeyvpz/apkstudio) | Add a build target | Add a build target | Right | Right |
| [musikcube](https://github.com/clangen/musikcube) | Add a build target | Get Arm64 parts first | **Wrong** | **Wrong** |
| [Astraeus](https://github.com/Icetist/Astraeus) | No answer | Needs Arm64 code | **Wrong** | **Wrong** |
| [EternalTerminal](https://github.com/MisterTea/EternalTerminal) | Add a build target | Add a build target | Right | Right |
| [RisohEditor](https://github.com/katahiromz/RisohEditor) | Add a build target | Add a build target | Right | Right |
| [MacDock](https://github.com/wanghcongcong-lulu/MacDock) | Add a build target | Add a build target | Right | Right |
| [zrythm](https://github.com/zrythm/zrythm) | Add a build target | Publish the build it has | **Wrong** | **Wrong** |
| [ColorCop](https://github.com/ColorCop/ColorCop) | Add a build target | Add a build target | Right | Right |
| [hw-smi](https://github.com/ProjectPhysX/hw-smi) | Get Arm64 parts first | Needs Arm64 code | **Wrong** | **Wrong** |
| **.NET** | | | | |
| [WindowTabs](https://github.com/leafOfTree/WindowTabs) | Turn on one setting | Turn on one setting | Right | Right |
| [EverythingToolbar](https://github.com/srwi/EverythingToolbar) | Already ships | Already ships | Right | Right |
| [BizHawk](https://github.com/TASEmulators/BizHawk) | Add a build target | Needs Arm64 code | **Wrong** | **Wrong** |
| [roslynpad](https://github.com/roslynpad/roslynpad) | Already ships | Already ships | Right | Right |
| [KillerPDF](https://github.com/SteveTheKiller/KillerPDF) | Get Arm64 parts first | Get Arm64 parts first | Right | Right |
| [cs2-server-picker](https://github.com/FN-FAL113/cs2-server-picker) | Turn on one setting | Turn on one setting | Right | Right |
| [AF-Media-Bar](https://github.com/af-desktop/AF-Media-Bar) | Add a build target | Add a build target | Right | Right |
| [ffmpeg_batch](https://github.com/eibols/ffmpeg_batch) | Get Arm64 parts first | Turn on one setting | **Wrong** | **Wrong** |
| [UndertaleModTool](https://github.com/UnderminersTeam/UndertaleModTool) | Add a build target | Add a build target | Right | Right |
| [STranslate](https://github.com/STranslate/STranslate) | Add a build target | Add a build target | Right | Right |
| [Pavise-Game](https://github.com/dulaiduwang003/Pavise-Game) | No answer | Add a build target | **Wrong** | **Wrong** |
| [NeeView](https://github.com/neelabo/NeeView) | Get Arm64 parts first | Add a build target | **Wrong** | **Wrong** |
| [mpv-AnimeJaNai](https://github.com/the-database/mpv-AnimeJaNai) | Add a build target | Get Arm64 parts first | **Wrong** | **Wrong** |
| [MSBuildStructuredLog](https://github.com/KirillOsenkov/MSBuildStructuredLog) | Add a build target | Already ships | **Wrong** | **Wrong** |
| **Electron** | | | | |
| [notesnook](https://github.com/streetwriters/notesnook) | Fix the Arm64 installer | Already ships | **Wrong** | Right |
| [muffon](https://github.com/staniel359/muffon) | Add a build target | Add a build target | Right | Right |
| [Lepton](https://github.com/hackjutsu/Lepton) | Add a build target | Add a build target | Right | Right |
| [mediago](https://github.com/mediago-dev/mediago) | Add a build target | Add a build target | Right | Right |
| [caprine](https://github.com/sindresorhus/caprine) | Add a build target | Add a build target | Right | Right |
| [nodeterm](https://github.com/eneskirca/nodeterm) | Add a build target | Add a build target | Right | Right |
| [astra](https://github.com/Boof2015/astra) | Add a build target | Add a build target | Right | Right |
| [noise-canvas](https://github.com/robclouth/noise-canvas) | Add a build target | Add a build target | Right | Right |
| **Python** (preview) | | | | |
| [picacg-qt](https://github.com/tonquer/picacg-qt) | Add a build target | Add a build target | Right | Right |
| [BallonsTranslator](https://github.com/dmMaze/BallonsTranslator) | Get Arm64 parts first | Get Arm64 parts first | Right | **Wrong** |
| [CleanMyWechat](https://github.com/blackboxo/CleanMyWechat) | Get Arm64 parts first | Get Arm64 parts first | Right | Right |
| [JMComic-qt](https://github.com/tonquer/JMComic-qt) | Add a build target | Add a build target | Right | Right |
| [ffsubsync](https://github.com/smacke/ffsubsync) | Add a build target | Get Arm64 parts first | **Wrong** | **Wrong** |
| [sunnify-spotify-downloader](https://github.com/sunnypatell/sunnify-spotify-downloader) | Add a build target | Add a build target | Right | Right |
| **Rust and Tauri** (preview) | | | | |
| [nuclear](https://github.com/nukeop/nuclear) | Add a build target | Add a build target | Right | Right |
| [Seelen-UI](https://github.com/eythaann/Seelen-UI) | Already ships | Already ships | Right | Right |
| [arnis](https://github.com/louis-e/arnis) | Add a build target | Add a build target | Right | Right |
| [navi](https://github.com/denisidoro/navi) | Add a build target | Add a build target | Right | Right |
| [ntsc-rs](https://github.com/ntsc-rs/ntsc-rs) | Add a build target | Add a build target | Right | Right |
| **Go** (preview) | | | | |
| [EcoPaste](https://github.com/ayangweb/EcoPaste) | Already ships | Already ships | Right | Right |
| [downvid](https://github.com/Downvid/downvid) | Add a build target | Add a build target | Right | Right |
| [RWKV-Runner](https://github.com/josStorer/RWKV-Runner) | Add a build target | Add a build target | Right | Right |

By technology: C++ 10 of 14, .NET 8 of 14, Electron 7 of 8, Python 5 of 6, Rust and Tauri 5 of 5, and Go 3 of 3.

Seven of the 50 apps had "arm64" in the name of a download, which is easy to see. Without them, the new version got 32 of 43 right, and version 0.4.0 got 31.

Six apps first need Arm64 files from another project, and the new version found three, one of them for the wrong reason. Three need changes in their own code, and it named none of them.

### The misses

**The job looked easier than it is**

- **musikcube** links ready-made libraries that it keeps in a Git submodule. Portwright doesn't open submodules. It said so, and only asked to review the folders that these libraries come from.
- **BizHawk** runs its game cores with x64 machine code of its own. Portwright looked at a bundled C library instead of the app. It listed x64 files in the repository, but didn't see that the code has to change.
- **mpv-AnimeJaNai** needs two libraries that the same author releases only for x64. Portwright looked at a helper program and didn't see them.
- **ffsubsync** uses webrtcvad-wheels. Portwright said it can be built from source. We tried it: its source stops with an error on Arm64.
- **hw-smi** has processor code of its own that needs an Arm64 version. Portwright named two x64 libraries instead, and listed the code only for review.

**The job looked harder than it is, or different**

- **ffmpeg_batch** loads an x64 copy of a .NET library. The same version exists for every processor, so it only has to be swapped.
- **NeeView** uses an old SQLite package and DLLs without Arm64 files. One DLL is its own code and only has to be built for Arm64. For the others, Arm64 files already exist.
- **zrythm** has an Arm64 build in its pre-releases. Portwright only looked at the latest full release.
- **MSBuildStructuredLog** already runs natively, because its .NET Framework app has the right manifest. Portwright looked at another app in the same project.
- **notesnook** has Arm64 downloads. Portwright said that their installer can leave out the app itself. The checked answer found the same defect, but counts the app as shipping.

**No answer**

- **Astraeus** and **Pavise-Game** are built by their own scripts. Portwright didn't recognize them.

### What this doesn't prove

- The agent read files and built none of the apps. It marked 11 of the 50 answers as medium confidence. For 13 answers it also accepted a second one. With those, both versions get 39 of 50, and so does the rule of thumb.
- The score counts only the main answer, not the reasons for it. For ntsc-rs, Portwright looked at a build helper instead of the app, and that still counts as right.
- The answers come from one AI agent. We checked the reasons for the misses, not all 50 answers.
- The agent reported that it saw Portwright's name, version and folder in the Python installation of the PC that it worked on.
- It replaced two apps because it couldn't work out an answer. It rejected one more because its ZIP looked like malware. The antivirus program removed two other downloads. It couldn't download files from PyPI, so it used their names and the projects' source.
- One of its helpers read two npm packages through a website that we had asked it not to use. It then checked them again the right way.

### What we changed afterwards

- `check` now tells you when a newer pre-release already has an Arm64 download.
- `check` no longer counts Python packages that a project only needs for versions older than 3.11, because those have no installer for Windows on Arm. That was the wrong reason for BallonsTranslator.
- `check` now says that webrtcvad and webrtcvad-wheels don't compile for Arm64 yet.
- A switch such as `INTEL_GPU` no longer counts as a test for the processor.

With these changes, `check` gives the right answer for zrythm, ffsubsync and hw-smi, and a wrong one for BallonsTranslator. We made them after we saw the answers, so the score stays at 38.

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

`suggest` has a stricter test. We generate random C++ projects in Visual Studio, and .NET Framework projects. We apply its patch, build them with Visual Studio on a Windows on Arm PC, and look at the result.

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

These tests are older than two parts of `suggest`: changes to `.slnx` files, and output folders such as `Release64`. Both are in preview. The next step is to add them to the generated projects.

An earlier [trial on 20 Electron apps](trial.md) used an older version.

## Build jobs on real apps

On 26 December 2026 we ran the jobs that `suggest --ci` wrote for 20 real apps, on GitHub's Arm64 machines. We didn't fix the jobs by hand. We only left out steps that publish or need secrets.

**7 finished and 13 never did.** 3 of the 7 finished on the first try. The other 4 finished after we fixed Portwright. For doomretro, Portwright also changed the project file.

| App | Did the job finish? | Did the app open? |
| --- | --- | --- |
| [tinta](https://github.com/oipoistar/tinta) | On the first try, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351552) | Yes |
| [omniget](https://github.com/tonhowtf/omniget) | On the first try, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351591) | Yes |
| [HGhub](https://github.com/Minireel/HGhub) | On the first try, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351489) | Yes |
| [pyinstxtractor-ng](https://github.com/pyinstxtractor/pyinstxtractor-ng) | After fixes in Portwright, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51932156099) | No app that we could start |
| [doomretro](https://github.com/bradharding/doomretro) | After fixes in Portwright, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51932647708) | Yes |
| [MultiFunPlayer](https://github.com/Yoooi0/MultiFunPlayer) | After fixes in Portwright, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51932156102) | Yes |
| [meikipop](https://github.com/rtr46/meikipop) | After fixes in Portwright, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51932156089) | No app that we could start |
| [OpenHSP](https://github.com/onitama/OpenHSP) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351600) | |
| [recharged](https://github.com/previouslevelgames/recharged) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351523) | |
| [LogExpert](https://github.com/LogExperts/LogExpert) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351498) | |
| [WpfHexEditorIDE](https://github.com/abbaye/WpfHexEditorIDE) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351548) | |
| [pyglossary](https://github.com/ilius/pyglossary) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351517) | |
| [net-merge](https://github.com/net-merge/net-merge) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51929351466) | |
| [video-compare](https://github.com/pixop/video-compare) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51932156125) | |
| [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51931663833) | |
| [Av1an](https://github.com/rust-av/Av1an) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51931663882) | |
| [camilladsp](https://github.com/HEnquist/camilladsp) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51931663972) | |
| [ProjectKestrel](https://github.com/SanjaySoniLV/ProjectKestrel) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51941848476) | |
| [project-tauntaun](https://github.com/UOAF/project-tauntaun) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51940555693) | |
| [EyesGuard](https://github.com/avestura/EyesGuard) | Never, [run](https://github.com/kim-fung/portwright-builds/actions/runs/51940555688) | |

Each link opens the first run that finished, or the last one that we tried. meikipop failed again in a later run, while it installed its packages. Later builds of some of these apps in the same place used jobs that we wrote or fixed by hand, so they don't count here. Neither do its three Electron apps.
