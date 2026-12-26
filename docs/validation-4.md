# The fourth test: 100 new apps

26 December 2026. The [rules](validation-4-rules.md), the list of apps and a fingerprint of the answers were published before Portwright ran on any of these apps.

| | Right, of 99 |
| --- | --- |
| New version (commit `fa70c51`) | **85** |
| Version 0.5.1 | 83 |
| Rule of thumb | 78 |

**There is no proven difference between the three.** The new version got three more apps right than 0.5.1 and one more wrong. A gap like that is easily luck (p = 0.31). The gap to the rule of thumb isn't proven either (p = 0.11).

The rule of thumb says "already there" when a Windows file in the release has `arm64` in its name, and "add a target" for everything else.

**Don't compare 85 of 99 with the 38 of 50 from the third test.** Different apps were used, and the rule of thumb also did better this time: 79% instead of 70%. These apps were easier.

## Where it helps

The rule of thumb can only give two answers. Here is how each did for every right answer:

| Right answer | Apps | New version | 0.5.1 | Rule of thumb |
| --- | --- | --- | --- | --- |
| Add an Arm64 target | 65 | 56 | 54 | 64 |
| An Arm64 version is already there | 19 | 16 | 16 | 14 |
| Change one setting | 5 | 5 | 5 | 0 |
| Get a dependency first | 4 | 3 | 3 | 0 |
| Publish the build that exists | 4 | 3 | 3 | 0 |
| Port the app's own code first | 2 | 2 | 2 | 0 |

In the last four groups, `check` got 13 of 15 right and the rule of thumb none. It loses that lead again with apps that only need a target, where it sometimes sees a problem that isn't one.

## Did it look at the right app?

This was the main goal of the new version, and **the count did not improve**: 83 of 97, and 85 for version 0.5.1. Many of the misses are only two names for the same app, such as a build job and the script it runs. But in OpenHSP the new version picked an encoder and in SuperCollider a command-line part, where 0.5.1 picked the app.

So the three extra right answers don't come from a better choice of app. Two are OpenHSP and SuperCollider, where it no longer reports problems that aren't real, although it looked at the wrong part. The third is video-compare, where 0.5.1 stopped with an error.

## Every miss of the new version

| App | Right answer | Its answer | Why |
| --- | --- | --- | --- |
| [tstack/lnav](https://github.com/tstack/lnav) | dependency first | add a target | It noticed that the "Arm64" download holds an x64 program, but not that the app needs a runtime without an Arm64 version. |
| [previouslevelgames/recharged](https://github.com/previouslevelgames/recharged) | add a target | own code first | The x86 code is only for crash reports. |
| [Eglantine-Community/Eglantine](https://github.com/Eglantine-Community/Eglantine) | add a target | own code first | The files it named are not needed for an Arm64 build. |
| [henrypp/chrlauncher](https://github.com/henrypp/chrlauncher) | already there | publish it | The release does have an Arm64 program, but no file name says so. |
| [Ruben2776/PicView](https://github.com/Ruben2776/PicView) | add a target | already there | The Arm64 app asks for an x64 file. Nothing in its name shows that. |
| [OpenRakis/Spice86](https://github.com/OpenRakis/Spice86) | publish it | already there | The only Arm64 build is in a pre-release. |
| [Jagailo/YetAnotherKeyDisplayer](https://github.com/Jagailo/YetAnotherKeyDisplayer) | add a target | one setting | The app's own C++ library is built only for x86. |
| [StreamWhatYouHear/SWYH](https://github.com/StreamWhatYouHear/SWYH) | add a target | dependency first | A ready-made Arm64 library exists outside NuGet. |
| [LogExperts/LogExpert](https://github.com/LogExperts/LogExpert) | add a target | publish it | The address of a .NET download was taken for an Arm64 build. **Version 0.5.1 had this one right.** |
| [SuRGeoNix/Flyleaf](https://github.com/SuRGeoNix/Flyleaf) | add a target | dependency first | Another project offers the same library for Arm64. |
| [OpenCoworkAI/open-codesign](https://github.com/OpenCoworkAI/open-codesign) | already there | one setting | It warned about an installer problem that this app does not have. |
| [AerialWindows/Aerial](https://github.com/AerialWindows/Aerial) | already there | publish it | The installer holds an Arm64 app, but no file name says so. |
| [AmberSahdev/Open-Interface](https://github.com/AmberSahdev/Open-Interface) | add a target | dependency first | The package without Arm64 files is listed but never used. |
| [jark006/FtpServer](https://github.com/jark006/FtpServer) | add a target | dependency first | The package without Arm64 files is listed but never used. |

Version 0.5.1 also stopped with an error on pixop/video-compare, because of one very large file. That counts as wrong.

## The released version gets 84

Version 0.5.2 has fixes that we made after we saw the answers, so its result on these apps isn't a fair test. The score above stays at 85.

- **LogExpert** is right again.
- **OpenHSP** and **RALibretro** are now wrong. `check` looks at the main app now instead of a helper program, and sees libraries there without Arm64 files. It says to get those first, but the checked answer is to add a target. Before, it was right for the wrong reason.
- In **SuperCollider**, it now looks at the main app too. The answer is the same.

## How the answers were made

Two AI models, Claude Opus 5.6 and GPT-6.3 Astra, worked them out separately, from the source, the release files and the packages. They were not told about Portwright. They agreed on 91 of 99 apps, and a third one, GPT-6.2 Sol, checked the other 8. No person checked all the answers, and no Arm64 version was built, so some can be wrong. One app was left out, because one model declined to answer for a program that turns off Windows Defender.

With every answer that one of the models called defendable, the new version gets 91, version 0.5.1 gets 89 and the rule of thumb gets 80.

## The files

- [Rules and log](validation-4-rules.md), [apps](validation-4-apps.txt), [answers with their evidence](validation-4-answers.json)
- [Reports of the new version](validation-4-predictions.txt) and of [version 0.5.1](validation-4-predictions-v0.5.1.txt)
- [Score of every app](validation-4-score.txt) and the [script](validation-4-score.py)
