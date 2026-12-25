# A 20-project trial of `check`

On 24 December 2026 we selected from the first 100 GitHub search results for `topic:electron stars:300..1800 archived:false fork:false pushed:>2026-06-01`, sorted by stars. We excluded the 150-project architecture sample and 59-project Electron survey. We required a root Electron dependency and a recognizable lockfile. We took the first ten pnpm/Yarn results and the first ten remaining results (all npm). Templates and developer tools were eligible. This selection favors active, moderately popular projects with simple layouts.

We saved each prediction against the source revision below before manually comparing manifests, build settings and latest release assets. The scan itself uses asset names, so agreement on names is not independent validation. For four labelled projects, one configured project and three packaging candidates we additionally opened a Windows release file with 7-Zip and inspected the PE headers of the **application inside**. We didn't run or install any app in this trial. Default branch and release revisions can differ.

## Original predictions

`native` means review native dependencies, including partial coverage. `packaging` means a possible packaging gap. `label` means only an Arm64 filename. **PE** denotes an inspected package; all other observations are source or release metadata only.

| Project at checked revision | Lock | Prediction | Observation |
| --- | --- | --- | --- |
| [PandaTv](https://github.com/7788dev/PandaTv/tree/58c908d7b9) | npm | packaging | **PE** v1.2.18 Panda.exe x64. `dist:win` pins `--x64`. |
| [OpenCove](https://github.com/DeadWaveWave/opencove/tree/efcd911ee7) | pnpm | native | `node-pty` and `better-sqlite3` in dependencies; v0.7.0 Windows x64 asset. |
| [EasyRead](https://github.com/Edwardxlai/easyread/tree/d9af52a383) | npm | packaging | **PE** v1.5.4 EasyRead.exe x64 and a separate x64 Python backend under resources. The checker missed the backend. |
| [Vieb](https://github.com/Jelmerro/Vieb/tree/10c639a051) | npm | label | **PE** 12.12.1 Arm64 Windows ZIP: Vieb.exe Arm64. |
| [TreeMap](https://github.com/Prithvi-Web/TreeMap-Disk-Visualizer/tree/e5a2ae92e8) | npm | native | `sharp`, `better-sqlite3` and a win32-x64 prebuilt check. |
| [Rocket.Chat](https://github.com/RocketChat/Rocket.Chat.Electron/tree/1b1d3e5336) | Yarn | label | **PE** 4.20.0 win-arm64 EXE: Rocket.Chat.exe Arm64. |
| [Advanced REST Client](https://github.com/advanced-rest-client/arc-electron/tree/4a40ffe7cb) | npm | packaging | **PE** v17.0.9 arc-setup.exe: AdvancedRestClient.exe x64. NSIS x64 and an updater dependency. |
| [DontBeMichael](https://github.com/agentvivekkumar/dontbemichael/tree/61499100e0) | npm | native | `node-pty`, `better-sqlite3` and a Windows x64 name in `updateState.ts`. |
| [Bdash](https://github.com/bdash-app/bdash/tree/567851831a) | Yarn | native | `sqlite3` declared and referenced in packaging. |
| [Devtron](https://github.com/electron/devtron/tree/5a948a68cb) | Yarn | native | Partial coverage; developer tool without a Windows installer in v2.1.1. No blocker established. |
| [StykAnimate](https://github.com/filippocalippo/StykAnimate-App/tree/cf31ebb27c) | npm | native | x64 DLL in `native/bin`; no latest release retrieved. |
| [Jitsi Meet](https://github.com/jitsi/jitsi-meet-electron/tree/9976b8dd2b) | npm | configured | **PE** v2026.12.1 `jitsi-meet.exe`: both x64 and Arm64 Jitsi Meet.exe payloads. |
| [Sokuji](https://github.com/kizuna-ai-lab/sokuji/tree/e8533f7430) | npm | updater | False positive: `update-install-windows.js:111` builds a PowerShell path. The native workflow also has a win-x64 lane. |
| [StashBase](https://github.com/liliu-z/stashbase/tree/1e3f1f8a47) | pnpm | native | Includes helper executables and DLLs; review transcribe-cpp packaging. |
| [bilibili-linux](https://github.com/msojocs/bilibili-linux/tree/199c27893e) | pnpm | label | **PE** v1.21.2-1 Arm64 EXE: bilibili.exe Arm64; two x64 `.node` files also present. Loading unknown. |
| [secure-electron-template](https://github.com/reZach/secure-electron-template/tree/c6ac156241) | npm | packaging | Windows build script, no Windows download in v22.0.0. Template, so expected delivery is unclear. |
| [Alphabiz](https://github.com/tanshuai/alphabiz/tree/cbfade2463) | Yarn | native | Partial coverage, custom Forge settings; native blocker unconfirmed. |
| [Liner](https://github.com/tryliner/desktop/tree/188cbe889f) | pnpm | native | Partial coverage, NSIS and an updater. Native blocker unconfirmed. |
| [ElectronMail](https://github.com/vladimiry/ElectronMail/tree/8dda609edd) | pnpm | label | **PE** v5.3.11 Arm64 NSIS: app, keytar, msgpackr and sodium addons Arm64 despite a lockfile hint about msgpackr. |
| [vnite](https://github.com/ximu3/vnite/tree/3a19f06b78) | pnpm | native | `koffi`, `sharp` and a process-monitor executable in the packaging config. |

## What changed after the trial

On the same 20 pinned source revisions, four reports changed to `check-native-code`: PandaTv (explicit x64 flag), EasyRead, Sokuji and secure-electron-template (extra files). The Sokuji helper match was removed. An extra file declaration is a prompt to inspect its contents; it may contain only ordinary data.

The first pass yielded ten native reviews, four possible packaging gaps, four labels, one target in source and one updater warning. The warning was misleading, and one packaging candidate had a backend worth reviewing. The candidate now flags extra file declarations and explicit x64 build flags, and ignores a common helper path and cleanup regex. These revisions were informed by this sample; a rerun is a regression check, not a fresh accuracy estimate. The 20 cases do not establish a success rate or prove any application's runtime compatibility.
