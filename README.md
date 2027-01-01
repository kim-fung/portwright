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

## Real apps on Arm64, with help from Portwright

What the people behind these apps said about the Arm64 work:

> "The write-up on updates, signing and native modules made it quick to review, and testing on a real Arm64 runner was a great help."<br>
> [Fabio286](https://github.com/antares-sql/antares/pull/1121#issuecomment-8279503767), Antares SQL

<!-- -->

> "Hi Kim, thank you for actually building it, and for the clear notes on what you did and didn't test."<br>
> [tonhowtf](https://github.com/tonhowtf/omniget/issues/78#issuecomment-8110461935), OmniGet

<!-- -->

> "Thanks for enabling WindowTabs to run natively on Arm64."<br>
> [leafOfTree](https://github.com/leafOfTree/WindowTabs/pull/279#issuecomment-8254724274), WindowTabs

| App | What it is | Arm64 version |
| --- | --- | --- |
| [OmniGet](https://github.com/tonhowtf/omniget/pull/588) | Video downloader, Tauri | [Download version 1.0.6](https://github.com/tonhowtf/omniget/releases/tag/v1.0.6) |
| [Tai](https://github.com/woijfwefw/Tai/pull/462) | Screen time tracker, Tauri | [Download version 2.13.0](https://github.com/woijfwefw/Tai/releases/tag/v2.13.0) |
| [Subtitle Translator](https://github.com/rockbenben/subtitle-translator/pull/110) | Translation for subtitles, Tauri | [Download version 3.4.0](https://github.com/rockbenben/subtitle-translator/releases/tag/v3.4.0) |
| [DeepChat](https://github.com/ThinkInAIXYZ/deepchat/issues/2824) | AI chat app, Electron | [Installer fixed in 1.2.1](https://github.com/ThinkInAIXYZ/deepchat/releases/tag/v1.2.1) |
| [GitHub Stars Manager](https://github.com/kim-fung/portwright/tree/main/case-studies/github-stars-manager) | Organizes your stars, Electron | [Download the latest version](https://github.com/AmintaCCCP/GithubStarsManager/releases/latest) |
| [Money Manager Ex](https://github.com/moneymanagerex/moneymanagerex/pull/8727) | Personal finance app, C++ | [Download the test build](https://github.com/moneymanagerex/moneymanagerex/releases/tag/nightly) |
| [Antares SQL](https://github.com/antares-sql/antares/pull/1121) | Database client, Electron | Added, not released yet |
| [grepWin](https://github.com/stefankueng/grepWin/pull/634) | File search tool, C++ | Added, not released yet |
| [DISMTools](https://github.com/CodingWonders/DISMTools/pull/425) | Windows image tool, .NET | Added, not released yet |
| [DrawPen](https://github.com/DmytroVasin/DrawPen/pull/117) | Screen drawing tool, Electron | Added, not released yet |
| [WindowTabs](https://github.com/leafOfTree/WindowTabs/pull/279) | Tabs for your windows, .NET | Added, not released yet |
| [Markra](https://github.com/markrahq/markra/pull/843) | Markdown editor, Tauri | Added, not released yet |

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

`suggest` can change two things: your project's own files, or the GitHub Actions job that builds your app.

**In short:** changes to C++ projects in Visual Studio, and .NET Framework projects, are supported. Treat everything else here as a preview.

| Your app | `check`, and how often it was right | `suggest`: project files | `suggest`: build job |
| --- | --- | --- | --- |
| C++ with Visual Studio | Preview, 33 of 41 for all C and C++ apps | **Supported**, `.slnx` files in preview | Preview |
| C++ with CMake | Preview, 33 of 41 for all C and C++ apps | No | Preview |
| C++ with qmake, Meson or Make | Recognized only | No | Preview |
| .NET Framework | Preview, 30 of 42 for all .NET apps | **Supported** | Preview |
| Modern .NET | Preview, 30 of 42 for all .NET apps | Preview | Preview |
| Electron | Preview, 21 of 24 | Preview | Preview, only for Electron Forge |
| Tauri and Rust | Preview, 15 of 15 | Preview, one setting | Preview |
| Go | Preview, 9 of 9 | Preview, one setting | Preview |
| Python | Preview, 15 of 18 | No | Preview |
| Flutter | Preview, not tested yet | No | Preview |

- **Supported:** tested with many generated projects, and no change failed without a warning. That doesn't mean that nothing needs fixing: for 243 of the 508 generated C++ changes, `suggest` warned about a problem. Your app may still need other changes. `.slnx` files, and output folders such as `Release64`, are newer than these tests, so changes to them are in preview. The supported parts must [pass our new test](docs/leaving-preview.md) too.
- **Preview:** worth a try, but not tested enough. Expect to fix something yourself.
- **Recognized only:** Portwright sees which tool builds the app, but doesn't read its build files. It still checks the code and the scripts.

A high number can also mean that the apps were easy. On the same apps, a simple rule of thumb was right for 30 C and C++ apps, 24 .NET, 22 Electron, 15 Tauri and Rust, 9 Go and 13 Python. The rule: if a download has "arm64" in its name, the app already has an Arm64 version. If not, it needs a build target. [See all the numbers](docs/validation.md#by-kind-of-app).

`inspect` works on built apps in any language, once they're installed or unpacked. [See what each check covers](docs/quickstart.md#coverage).

## Does it get it right?

We tested `check` on 99 apps that we hadn't used before, with the right answers locked before it ran. **It was right for 85 of 99** (84 after later fixes). The rule of thumb above gets 78, and that gap is small enough to be luck. An earlier test with other apps gave 38 of 50, against 35. So treat the main answer as a good first guess. The report lists the files and lines behind it, so you can check for yourself. [See every miss](docs/validation-4.md), and [the earlier tests](docs/validation.md).

`suggest` is careful with patches. If your project files don't show that a change will work, it warns you or stops, and says why. In [tests with generated projects](docs/validation.md#patches-checked-with-real-builds), for C++ projects in Visual Studio, and .NET Framework projects, no patch failed without a warning. We ran its GitHub Actions jobs for 20 real apps. After fixes in Portwright, 7 finished and 13 never did. [See every app](docs/validation.md#build-jobs-on-real-apps).

Portwright reads source, settings and file headers. It can't tell you that every feature works, so test your app on a Windows on Arm PC before you publish it.

**Got a wrong result?** [Tell us](https://github.com/kim-fung/portwright/issues/new?template=check-report.md). It's the best way to help.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Brand assets](site/brand)
