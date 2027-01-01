<h1 align="center"><img src="site/brand/banner.png" width="100%" alt="Portwright - Bring your Windows apps to Arm64"></h1>

<p align="center">
  <a href="https://kim-fung.github.io/portwright/"><b>Try it in your browser</b></a> ·
  <a href="#install">Install</a> ·
  <a href="docs/quickstart.md">Guide</a> ·
  <a href="docs/vision.md">Vision</a> ·
  <a href="docs/comparison.md">Compare</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

**Is your Windows app really Arm64? Portwright checks the app you built. If it isn't there yet, it finds the smallest change that gets it there.**

Windows on Arm PCs run x64 apps through emulation. Many apps are only a build target or a setting away from running natively, whether they're written in C++, .NET, Electron, Flutter, Rust, Go or Python.

## Real projects said yes

| Project | What happened |
| --- | --- |
| [Subtitle Translator](https://github.com/rockbenben/subtitle-translator/pull/110), a Tauri app that translates subtitles | Merged Arm64 builds, and released Arm64 installers and a portable EXE the same day, in [version 3.4.0](https://github.com/rockbenben/subtitle-translator/releases/tag/v3.4.0). |
| [Tai](https://github.com/woijfwefw/Tai/pull/462), a Tauri screen time app | Merged Arm64 builds, and released an Arm64 installer and portable ZIP the same day, in [version 2.13.0](https://github.com/woijfwefw/Tai/releases/tag/v2.13.0). |
| [DISMTools](https://github.com/CodingWonders/DISMTools/pull/425), a .NET tool for Windows images | Merged one line that lets the same app run natively on Arm64 with Windows 11 24H2 or later. It isn't in a release yet. |
| [WindowTabs](https://github.com/leafOfTree/WindowTabs/pull/279), a .NET app that adds tabs to windows | Merged one line that lets the same app run natively on Arm64 with Windows 11 24H2 or later. It isn't in a release yet. |
| [OmniGet](https://github.com/tonhowtf/omniget/pull/588), a Tauri media downloader | Merged Arm64 builds of its Windows downloads. They come with its next release. |
| [grepWin](https://github.com/stefankueng/grepWin/pull/634), a C++ search tool | Merged a native Arm64 build that needed no changes to the app's code. It isn't in a release yet. |
| [DeepChat](https://github.com/ThinkInAIXYZ/deepchat/issues/2824), an Electron app | Its Arm64 installer finished without installing the app. Portwright found out why, and the project [fixed it](https://github.com/ThinkInAIXYZ/deepchat/pull/2827) in version 1.2.1. |
| [GitHub Stars Manager](case-studies/github-stars-manager), an Electron app | [Adopted two settings](https://github.com/AmintaCCCP/GithubStarsManager/pull/857) and now releases separate x64 and Arm64 installers. |

**Looking for apps, not porting one?** [See which popular apps have an Arm64 version](https://kim-fung.github.io/portwright/apps/). Or [test any download on a real Arm64 machine](https://github.com/kim-fung/test-any-app-on-arm64), without owning one.

## Check the app you built

A build can finish without an error and still give you an x64 app. This one was meant to be Arm64:

```text
> py portwright.pyz inspect dist\win-arm64

MyApp.exe is x64, so Windows on Arm runs it with emulation

  x64  main      emulated     MyApp.exe
```

`inspect` also finds DLLs that an Arm64 app can't load. It reads app folders, ZIPs and single files of any Windows app, and never runs them. It can look inside Electron installers made with electron-builder. Install or unpack other installers first.

### Check every build in GitHub Actions

Add this step after your Windows build. The job stops when the app isn't Arm64, or comes with DLLs that it can't load:

```yaml
- uses: kim-fung/portwright@v0.12.0
  with:
    path: dist/win-arm64
```

The result also appears on the run's summary page. Nothing leaves the machine that builds your app. [See all settings](docs/inspect.md#use-it-in-github-actions).

### See it start on a real Arm64 machine

The check above only reads files. A second, optional action installs your app on GitHub's Arm64 machine, starts it and saves a picture. It runs your app, so use it only for your own builds. [See how to use it](docs/start-test.md).

## Install

**Nothing to install:** [inspect an app or check a public repository in your browser](https://kim-fung.github.io/portwright/). Your files are never uploaded.

**On your PC:** Portwright is one file. You need Python 3.11 or newer. Paste this into PowerShell:

```powershell
curl.exe -fLO https://github.com/kim-fung/portwright/releases/latest/download/portwright.pyz
py portwright.pyz inspect C:\path\to\my-app
```

When Portwright or its guide says `portwright`, type `py portwright.pyz`. It has no other dependencies and doesn't need an account or an AI model. To update it, download the file again. The package named `portwright` on PyPI is unrelated.

## Find the smallest change

No Arm64 build yet? `check` reads your project, or a public GitHub repository, and tells you what it needs. [File Converter](https://github.com/Tichau/FileConverter) is a popular .NET app with an x64 release:

```text
> py portwright.pyz check Tichau/FileConverter

Smallest likely change: Add an Arm64 build target

Change
- Windows on Arm runs this .NET Framework app through emulation by default (FileConverter.csproj:21)
- The solution builds this app only for x64 (FileConverter.sln:25)

Review
- The installer lists x64 files by name (Product.wxs:122)
```

We made those changes, plus one fix in the app's code, and [sent them to the project](https://github.com/Tichau/FileConverter/pull/873). With them, the same installer gives Arm PCs a native app. On our test PC, converting a large PNG to JPG took 1.8 seconds natively and 2.8 seconds through emulation. [See what we changed and tested](case-studies/file-converter).

Some apps need less. This example takes two lines, which `suggest` writes for you:

![Portwright checks an example app, writes a two-line change and confirms that the rebuilt app is Arm64.](site/brand/walkthrough.gif)

[Run this example yourself](examples/dotnet)

## Three commands

| Command | What it does |
| --- | --- |
| `inspect` | Looks at an app you built and tells you if its files are Arm64 and can run together. |
| `check` | Reads a folder or a public GitHub repository. Tells you the smallest likely change and what stands in the way, with the file and line. |
| `suggest` | Prints that change as a patch, or writes the GitHub Actions job that builds for Arm64. You review it and apply it. |

None of them runs your code or changes your files. For a public repository, `check` also looks inside the latest release and the app's Microsoft Store page. Some apps already have an Arm64 version that few people know about, and some Electron installers leave out the app on Arm PCs without an error.

## What it supports

| Your app | `check` | `suggest` |
| --- | --- | --- |
| C++ with Visual Studio | Yes | Adds ARM64 to projects and solutions |
| .NET and .NET Framework | Yes | Adds the native setting or `win-arm64` |
| Electron | Yes | Adds Arm64 to electron-builder, or an Electron Forge build job |
| Flutter, Rust, Tauri, Go, Python, C++ with CMake, Meson or qmake | Preview | Copies your Windows build job in GitHub Actions for Arm64 |

`inspect` works on built apps in any language, once they're installed or unpacked. [See what each check covers](docs/quickstart.md#coverage).

## Does it get it right?

We tested `check` on 99 apps that we hadn't used before, with the right answers locked before it ran. **It was right for 85 of 99** (84 after later fixes). A simple rule of thumb gets 78, because many apps only need a build target, and that gap is small enough to be luck. An earlier test with other apps gave 38 of 50, against 35. So treat the main answer as a good first guess. The report lists the files and lines behind it, so you can check for yourself. [See every miss](docs/validation-4.md), and [the earlier tests](docs/validation.md).

`suggest` is careful with patches. If your project files don't show that a change will work, it warns you or stops, and says why. In a test with generated Visual Studio projects, no patch failed without a warning. The GitHub Actions jobs that it writes are only a starting point: we ran them for 17 real apps, and 10 jobs never finished. [See those builds](https://github.com/kim-fung/portwright-builds).

Portwright reads source, settings and file headers. It can't tell you that every feature works, so test your app on a Windows on Arm PC before you publish it.

**Got a wrong result?** [Tell us](https://github.com/kim-fung/portwright/issues/new?template=check-report.md). It's the best way to help.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Brand assets](site/brand)
