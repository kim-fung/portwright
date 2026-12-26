<h1 align="center"><img src="site/brand/banner.png" width="100%" alt="Portwright - Bring your Windows apps to Arm64"></h1>

<p align="center">
  <a href="https://kim-fung.github.io/portwright/"><b>Try it in your browser</b></a> ·
  <a href="#install">Install</a> ·
  <a href="docs/quickstart.md">Guide</a> ·
  <a href="docs/vision.md">Vision</a> ·
  <a href="docs/comparison.md">Compare</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

**Portwright finds the smallest change your Windows app needs to run natively on Windows on Arm, and shows you where to make it.**

Windows on Arm PCs run x64 apps through emulation. Many apps are only a build target or a setting away from running natively. Portwright tells you which change yours needs, whether it's written in C++, .NET, Electron, Flutter, Rust, Go or Python.

## See it work

[File Converter](https://github.com/Tichau/FileConverter) is a popular .NET app. Its release is x64 only, so Windows on Arm runs it through emulation.

```text
> portwright check Tichau/FileConverter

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

## Install

**No install:** [check a public repository or inspect a built app in your browser](https://kim-fung.github.io/portwright/). Your files are never uploaded.

**Command line:** on Windows with Python 3.11 or newer, paste this into PowerShell:

```powershell
py -m venv .pw
$wheel = 'https://github.com/kim-fung/portwright/releases/download/v0.6.0/portwright-0.6.0-py3-none-any.whl'
.\.pw\Scripts\python -m pip install --no-deps $wheel
$pw = (Resolve-Path .\.pw\Scripts\portwright.exe).Path
& $pw check C:\src\my-app
```

It has no other dependencies and doesn't need an account or an AI model. The package named `portwright` on PyPI is unrelated.

## Three commands

| Command | What it does |
| --- | --- |
| `check` | Reads a folder or a public GitHub repository. Tells you the smallest likely change and what stands in the way, with the file and line. |
| `suggest` | Prints that change as a patch. You review it and apply it. |
| `inspect` | Looks at an app you built and tells you if its files are Arm64 and can run together. |

`check` and `suggest` never run your code or change your files. For a public repository, `check` also looks inside the latest release and the app's Microsoft Store page, because some apps already have an Arm64 version that few people know about.

## Check every build

A build can finish without an error and still give you an x64 app. Add this step after your Windows build in GitHub Actions, and the job stops when the app isn't Arm64 or comes with DLLs that it can't load:

```yaml
- uses: kim-fung/portwright@v0.6.0
  with:
    path: dist/win-arm64
```

The result also appears on the run's summary page. Nothing leaves the machine that builds your app. [See all settings](docs/inspect.md#use-it-in-github-actions).

## What it supports

| Your app | `check` | `suggest` |
| --- | --- | --- |
| C++ with Visual Studio | Yes | Adds ARM64 to projects and solutions |
| .NET and .NET Framework | Yes | Adds the native setting or `win-arm64` |
| Electron | Yes | Adds Arm64 to electron-builder |
| Flutter, Rust, Tauri, Go, Python, C++ with CMake, Meson or qmake | Preview | Copies your Windows build job in GitHub Actions for Arm64 |

`inspect` works on any Windows app, whatever it's written in. [See what each check covers](docs/quickstart.md#coverage).

## Does it get it right?

We tested `check` on 99 apps that we hadn't used before, with the right answers locked before it ran. **It was right for 85 of 99** (84 after later fixes). A simple rule of thumb gets 78, because many apps only need a build target, and that gap is small enough to be luck. An earlier test with other apps gave 38 of 50, against 35. So treat the main answer as a good first guess. The report lists the files and lines behind it, so you can check for yourself. [See every miss](docs/validation-4.md), and [the earlier tests](docs/validation.md).

`suggest` is stricter. If your project files don't show that a change will work, it warns you or stops, and says why. In our last test with real builds, no patch failed without a warning.

It has also helped a real release. We proposed two settings to GitHub Stars Manager, an Electron app. The project [adopted them](https://github.com/AmintaCCCP/GithubStarsManager/pull/857) and now ships separate x64 and Arm64 installers. [Read the case study](case-studies/github-stars-manager).

Portwright reads source, settings and file headers. It can't tell you that every feature works, so test your app on a Windows on Arm PC before you publish it.

**Got a wrong result?** [Tell us](https://github.com/kim-fung/portwright/issues/new?template=check-report.md). It's the best way to help.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Brand assets](site/brand)
