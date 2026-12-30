# How we tested the release checks

29 December 2026. This page has the lists behind two numbers in the docs.

## Installers that leave out the app

We ran `portwright check owner/name` on 38 public projects that use electron-builder. It named 8 with a broken installer. We already knew about these 8, so this test shows that `check` finds known problems, not how many exist. For the other 30 it raised no alarm.

| Project | Release | Installers |
| --- | --- | --- |
| [streetwriters/notesnook](https://github.com/streetwriters/notesnook) | v3.4.15 | `notesnook_win_arm64.exe`: **leaves out the app**; `notesnook_win.exe`: **leaves out the app** |
| [OpenCoworkAI/open-codesign](https://github.com/OpenCoworkAI/open-codesign) | v0.5.1 | `open-codesign-0.5.1-arm64-setup.exe`: **leaves out the app**; `open-codesign-0.5.1-setup.exe`: **leaves out the app** |
| [dbgate/dbgate](https://github.com/dbgate/dbgate) | v7.4.0 | `dbgate-7.4.0-win_arm64.exe`: **leaves out the app**; `dbgate-windows-latest-arm64.exe`: **leaves out the app**; `dbgate-7.4.0-win.exe`: **leaves out the app**; `dbgate-latest.exe`: not read; `dbgate-premium-latest.exe`: not read |
| [ThinkInAIXYZ/deepchat](https://github.com/ThinkInAIXYZ/deepchat) | v1.2.0 | `DeepChat-1.2.0-windows-arm64.exe`: **leaves out the app** |
| [msojocs/bilibili-linux](https://github.com/msojocs/bilibili-linux) | v1.21.2-2 | `bilibili-1.21.2-arm64.exe`: **leaves out the app**; `bilibili-1.21.2.exe`: **leaves out the app** |
| [RoderickQiu/wnr](https://github.com/RoderickQiu/wnr) | v1.35.0-patch | `wnr-1.35.0-patch-Setup-arm64.exe`: **leaves out the app** |
| [scott20201225/marknote-pro](https://github.com/scott20201225/marknote-pro) | v1.4.7 | `marknotepro-win-arm64-1.4.7-setup.exe`: **leaves out the app** |
| [shaunabanana/intrigue](https://github.com/shaunabanana/intrigue) | v1.6.0 | `Intrigue-Windows-arm64-1.6.0.exe`: **leaves out the app** |
| [toeverything/AFFiNE](https://github.com/toeverything/AFFiNE) | v0.27.5 | `affine-0.27.5-stable-windows-arm64.exe`: not read; `affine-0.27.5-stable-windows-arm64.nsis.exe`: has the Arm64 app |
| [ZhuLinsen/daily_stock_analysis](https://github.com/ZhuLinsen/daily_stock_analysis) | v3.37.0 | `daily-stock-analysis-windows-installer-v3.37.0.exe`: no Arm64 app |
| [marktext/marktext](https://github.com/marktext/marktext) | v0.24.0 | `marktext-win-arm64-0.24.0-setup.exe`: has the Arm64 app |
| [agalwood/Motrix](https://github.com/agalwood/Motrix) | v2.7.2 | `Motrix-Setup-2.7.2-arm64.exe`: has the Arm64 app; `Motrix-Setup-2.7.2.exe`: no Arm64 app |
| [laurent22/joplin](https://github.com/laurent22/joplin) | v3.7.27 | none to read |
| [lyswhut/lx-music-desktop](https://github.com/lyswhut/lx-music-desktop) | v2.12.7 | `lx-music-desktop-v2.12.7-arm64-Setup.exe`: has the Arm64 app |
| [upscayl/upscayl](https://github.com/upscayl/upscayl) | v2.15.0 | `upscayl-2.15.0-win.exe`: no Arm64 app |
| [DayuanJiang/next-ai-draw-io](https://github.com/DayuanJiang/next-ai-draw-io) | v0.5.3 | `Next.AI.Draw.io.0.5.3.exe`: has the app, processor not read; `Next.AI.Draw.io.Setup.0.5.3.exe`: has the Arm64 app |
| [pear-devs/pear-desktop](https://github.com/pear-devs/pear-desktop) | v3.12.1 | `YouTube-Music-3.12.1.exe`: has the app, processor not read; `YouTube-Music-Web-Setup-3.12.1.exe`: not read |
| [milind-soni/OpenMausBot](https://github.com/milind-soni/OpenMausBot) | v0.1.227 | `OpenMausBot-0.1.227-setup.exe`: no Arm64 app; `OpenMausBot-setup.exe`: no Arm64 app |
| [mihomo-party-org/clash-party](https://github.com/mihomo-party-org/clash-party) | v2.0.6 | `clash-party-windows-2.0.6-arm64-setup.exe`: has the Arm64 app; `mihomo-party-windows-2.0.6-arm64-setup.exe`: has the Arm64 app |
| [Molunerfinn/PicGo](https://github.com/Molunerfinn/PicGo) | v3.1.0 | `PicGo-3.1.0-arm64.exe`: has the Arm64 app |
| [docmirror/dev-sidecar](https://github.com/docmirror/dev-sidecar) | v2.3.5 | `DevSidecar-2.3.5-windows-arm64.exe`: has the Arm64 app |
| [beekeeper-studio/beekeeper-studio](https://github.com/beekeeper-studio/beekeeper-studio) | v6.3.7 | `Beekeeper-Studio-Setup-6.3.7-arm64.exe`: has the Arm64 app; `Beekeeper-Studio-Setup-6.3.7.exe`: no Arm64 app |
| [pavlobu/deskreen](https://github.com/pavlobu/deskreen) | v3.2.16 | `deskreen-ce-3.2.16-arm64.exe`: has the app, processor not read |
| [MODSetter/SurfSense](https://github.com/MODSetter/SurfSense) | v2.4.0 | `SurfSense-Setup.exe`: no Arm64 app |
| [electerm/electerm](https://github.com/electerm/electerm) | v7.0.6 | `electerm-7.0.6-win-arm64-installer.exe`: has the Arm64 app |
| [NanmiCoder/cc-haha](https://github.com/NanmiCoder/cc-haha) | v0.9.6 | `Claude-Code-Haha-0.9.6-Windows-arm64-Setup.exe`: has the Arm64 app |
| [RoutineMiku/apkstart](https://github.com/RoutineMiku/apkstart) | v0.6.7 | `ApkStart-0.6.7-Setup.exe`: no Arm64 app |
| [Heroic-Games-Launcher/HeroicGamesLauncher](https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher) | v2.22.4 | `Heroic-2.22.4-Setup-arm64.exe`: has the Arm64 app |
| [elie222/rakazo](https://github.com/elie222/rakazo) | v0.48.0 | `Rakazo-Setup-0.48.0.exe`: no Arm64 app |
| [nexmoe/VidBee](https://github.com/nexmoe/VidBee) | v2.6.1 | `vidbee-2.6.1-setup.exe`: no Arm64 app |
| [hackjutsu/Lepton](https://github.com/hackjutsu/Lepton) | v2.0.0 | `Lepton-2.0.0-win.exe`: no Arm64 app |
| [rubickCenter/rubick](https://github.com/rubickCenter/rubick) | v4.3.8 | `rubick-Setup-4.3.8.exe`: no Arm64 app |
| [getopenscreen/openscreen](https://github.com/getopenscreen/openscreen) | v2.5.0 | `Openscreen.Setup.2.5.0-arm64.exe`: has the Arm64 app |
| [Hiram-Wong/zyfun](https://github.com/Hiram-Wong/zyfun) | v3.4.7 | `zyfun-win-3.4.7-arm64-setup.exe`: has the app, processor not read |
| [InukaAsith/TwinDesk](https://github.com/InukaAsith/TwinDesk) | v3.6.5 | `TwinDesk-FullKVM-Setup-3.6.5-arm64.exe`: has the Arm64 app; `TwinDesk-Setup-3.6.5-arm64.exe`: has the Arm64 app; `TwinDesk-FullKVM-Setup-3.6.5.exe`: no Arm64 app; `TwinDesk-Setup-3.6.5.exe`: not read |
| [xushengfeng/eSearch](https://github.com/xushengfeng/eSearch) | 15.8.0 | `eSearch-15.8.0-win32-arm64.exe`: has the app, processor not read |
| [MoeKoeMusic/MoeKoeMusic](https://github.com/MoeKoeMusic/MoeKoeMusic) | v1.7.4 | `MoeKoe_Music_Setup_v1.7.4.exe`: no Arm64 app |
| [rullerzhou-afk/clawd-on-desk](https://github.com/rullerzhou-afk/clawd-on-desk) | v1.8.1 | `Clawd-on-Desk-Setup-1.8.1-arm64.exe`: has the Arm64 app |

Only the first three installers of a release are read. The others show up as not read, and so does one that Portwright can't read.

## Lines that name an x64 file

We ran five warnings about releases on public projects that we hadn't looked at. We decided beforehand to keep a warning only if at least 9 of 10 were right.

| Warning | Right | Result |
| --- | --- | --- |
| Lines in build and release scripts that name an x64 file of the project | 37 of 40 | kept |
| A helper program that the app downloads only for x64 | 11 of 15, after 39 of 50 for an earlier version | left out |
| The same file name for both builds | at most 2 of 5, together with the next one | left out |
| An Arm64 file with x64 in its name | see above | left out |
| A fixed release list without Arm64 | never found in 1,037 projects | left out |

The judge of the first two was an AI model, Claude Opus. It read the source of each project, with the rules for "right" fixed in advance. It isn't an independent person, and 40 is a small number: the real share can be a few points lower. These are its answers for the warning that we kept:

| Project | First line | Answer |
| --- | --- | --- |
| [postrv/forgemax](https://github.com/postrv/forgemax) | `.github/workflows/release.yml:234` | right |
| [Ordo-Engine/Ordo](https://github.com/Ordo-Engine/Ordo) | `.github/workflows/release-cli.yml:44` | right |
| [uxiaohan/vh-claw](https://github.com/uxiaohan/vh-claw) | `.github/workflows/release.yml:82` | right |
| [getsotto/sotto](https://github.com/getsotto/sotto) | `scripts/release_assets.py:28` | right |
| [Flaminis/Dalaran](https://github.com/Flaminis/Dalaran) | `scripts/ci/sync_release_assets.py:157` | right |
| [andunieee/cathode](https://github.com/andunieee/cathode) | `.github/workflows/release.yml:451` | right |
| [sderosiaux/chrome-agent](https://github.com/sderosiaux/chrome-agent) | `.github/workflows/release.yml:30` | right |
| [tensorkithq/candy](https://github.com/tensorkithq/candy) | `.github/workflows/release.yml:40` | right |
| [bearcove/dodeca](https://github.com/bearcove/dodeca) | `install.ps1:32` | wrong |
| [wenlan-app/wenlan](https://github.com/wenlan-app/wenlan) | `.github/workflows/first-run-gauntlet.yml:218` | right |
| [tool-bunker/code-buster](https://github.com/tool-bunker/code-buster) | `.github/workflows/release.yml:136` | right |
| [sqzw-x/amane](https://github.com/sqzw-x/amane) | `.github/workflows/windows-app.yml:68` | right |
| [jordond/dfdu](https://github.com/jordond/dfdu) | `.github/workflows/gui-release.yml:72` | right |
| [GaoSSR/Kiri](https://github.com/GaoSSR/Kiri) | `scripts/generate-release-notes.js:21` | right |
| [quangdang46/openproxy](https://github.com/quangdang46/openproxy) | `.github/workflows/release.yml:118` | right |
| [project-gauntlet/gauntlet](https://github.com/project-gauntlet/gauntlet) | `.github/workflows/setup-windows.yaml:48` | right |
| [AwesomeDog/soma](https://github.com/AwesomeDog/soma) | `.github/workflows/build-and-release.yml:79` | right |
| [porech/openrelife](https://github.com/porech/openrelife) | `ci/release.py:48` | right |
| [snolab/CapsLockX](https://github.com/snolab/CapsLockX) | `.github/workflows/release-rust.yml:119` | right |
| [ruvnet/QuDAG](https://github.com/ruvnet/QuDAG) | `.github/workflows/ci.yml:188` | right |
| [hockyy/miteiru](https://github.com/hockyy/miteiru) | `.github/workflows/release.yml:613` | right |
| [raymond-van/animama](https://github.com/raymond-van/animama) | `.agents/skills/animama-desktop-release/scripts/smoke-windows-account.ps1:78` | right |
| [alvarorichard/GoAnime](https://github.com/alvarorichard/GoAnime) | `.github/workflows/release.yml:357` | right |
| [ChesterRa/cccc](https://github.com/ChesterRa/cccc) | `scripts/install.ps1:583` | right |
| [silexlabs/Silex](https://github.com/silexlabs/Silex) | `.github/workflows/desktop.yml:422` | right |
| [Moore-developers/grok-cli](https://github.com/Moore-developers/grok-cli) | `.github/workflows/windows-release.yml:37` | right |
| [vibevm/vibevm](https://github.com/vibevm/vibevm) | `distribution/install/test-install.ps1:29` | wrong |
| [francisreboucas/constructcraft](https://github.com/francisreboucas/constructcraft) | `.github/workflows/release.yml:99` | right |
| [OpenAisec/Miko](https://github.com/OpenAisec/Miko) | `desktop/scripts/build-windows-x64.ps1:176` | right |
| [OctopusDeploy/OctopusTentacle](https://github.com/OctopusDeploy/OctopusTentacle) | `docker/windows/Scripts/common.ps1:12` | wrong |
| [zszz3/AgentHerd](https://github.com/zszz3/AgentHerd) | `.github/workflows/ci.yml:147` | right |
| [Dafenxz0/blooddesk](https://github.com/Dafenxz0/blooddesk) | `.github/workflows/release.yml:112` | right |
| [xiaods/k8e](https://github.com/xiaods/k8e) | `.github/workflows/release.yml:141` | right |
| [itrous/bsl-analyzer](https://github.com/itrous/bsl-analyzer) | `.github/workflows/release.yml:308` | right |
| [1l3oth/rex-desk](https://github.com/1l3oth/rex-desk) | `.github/workflows/desktop.yml:299` | right |
| [ThalesGroup/gokube](https://github.com/ThalesGroup/gokube) | `.github/workflows/github-release.yaml:25` | right |
| [fmmix/sprite_h3](https://github.com/fmmix/sprite_h3) | `.github/workflows/ci.yml:89` | right |
| [omidiran-gaming/OMID-3x-ui](https://github.com/omidiran-gaming/OMID-3x-ui) | `.github/workflows/build-windows-release.yml:144` | right |
| [Abdenasser/neohtop-cli](https://github.com/Abdenasser/neohtop-cli) | `.github/workflows/release.yml:113` | right |
| [HalxDocs/reqit](https://github.com/HalxDocs/reqit) | `.github/workflows/release.yml:58` | right |

Afterwards we made it skip test files, which removes one of the three wrong ones.
