# Portwright and other porting tools

There are several good ways to bring a Windows app to Arm64. This page should help you pick one, even if it isn't Portwright. We read each project's public documentation and source on **24 December 2026**. We did not run a benchmark, and these tools change quickly, so check their pages before you decide. [Tell us](https://github.com/kim-fung/portwright/issues) if something here is wrong.

| You want to | Try |
| --- | --- |
| Find out in seconds what an app needs, with evidence | **Portwright** |
| Translate SSE, AVX or assembly code and optimize it | [WoS Porter](https://github.com/qualcomm/extension-wos-porter) or [EasyWoS](https://github.com/qualcomm/EasyWoS) from Qualcomm |
| Upgrade a .NET solution and its packages with an AI agent | [GitHub Copilot upgrade agent](https://devblogs.microsoft.com/dotnet/modernize-dotnet-apps-for-windows-arm64/) from Microsoft |
| Give a coding agent a full porting routine to follow | [Windows on Arm Porting Skills](https://github.com/harshparakh/WindowsOnArm-Porting-Skills) |

## At a glance

| | Portwright | WoS Porter | Copilot upgrade agent |
| --- | --- | --- | --- |
| Main job | Find the smallest change, write small patches, check the build | Port, build, test and optimize a whole project | Assess and upgrade a .NET solution |
| Works on | C++ with Visual Studio or CMake, .NET, Electron, Tauri, Rust, Go, Python and Flutter. Mostly in [preview](../README.md#what-it-supports) | Many build systems, including MSBuild, CMake and .NET | .NET |
| Needs | A browser, or Python 3.11 | A Copilot, Claude Code or Codex account and a build environment | A GitHub Copilot plan |
| Changes your code | No. It prints a patch | Yes | Yes |
| Same answer every time | Yes, for the same source and release | Not guaranteed, it uses an AI model | Not guaranteed, it uses an AI model |

These tools work well together. Portwright can tell you whether you need a full port at all, and it can check what another tool built.

## What Portwright adds

- **It starts with the size of the job.** Some apps already ship for Arm64. Others need one setting. You learn that before you set up an agent or a build machine.
- **It knows details that decide whether an app is really native.** For example, Windows runs .NET Framework AnyCPU apps through emulation unless the app opts in, and some Visual Studio versions [write that setting where Windows ignores it](https://github.com/dotnet/msbuild/issues/15543). We tested these rules on a Windows on Arm PC.
- **It checks its own advice.** Before it offers a .NET Framework patch, it works out the settings of the changed project. If the app would still be emulated, it doesn't offer the patch.
- **It looks at what people can already download.** It opens the latest release and the app's Microsoft Store page. That finds Arm64 versions that no file name mentions, and "arm64" downloads that contain an x64 app.
- **It covers delivery, not only code.** It looks at Electron installers, updaters that could pick the wrong download, packages that refuse to run on Arm64, and Inno Setup scripts that refuse to install.
- **It runs in a browser tab.** You can check a public repository or a built app without installing anything.

## What isn't special

Other tools also scan repositories, read EXE headers, recommend small changes or work without an AI model. Visual Studio's Configuration Manager can add an ARM64 platform, and `dumpbin /headers` shows the processor of a single file. If you already know what your app needs, those may be enough.
