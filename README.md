# Portwright

**Find out what your Electron app needs to ship on Windows on Arm.**

Many apps already ship for Arm Macs but still give Windows on Arm users an x64 build. Often only the packaging is missing. Sometimes one dependency quietly breaks. Portwright tells you which.

```
> portwright check hovancik/stretchly

Windows Arm64: not offered; native packages need a build check first

App: Electron (electron-builder)
Release v1.22.1: 4 Windows download(s), none labelled Arm64

Installs native code; check it builds for Arm64
- node-desktop-idle-v2 1.1.26 (package-lock.json:6415)
- windows-focus-assist 1.4.0 (package-lock.json:9614)

Note
- ps-list (package.json:169) throws on Windows Arm64 through version 9.0.0
```

*Output shortened.*

## Install

Portwright needs Python 3.11 or newer and has no other dependencies.

```powershell
git clone https://github.com/kim-fung/portwright
cd portwright
python -m pip install .
```

It is not on PyPI yet. The `portwright` package there is an unrelated project.

## Use it

**Check a project.** Works on a public GitHub repository or a local folder:

```powershell
portwright check owner/repository
portwright check C:\src\my-app
```

Add `--json` for the full report. Set `GITHUB_TOKEN` if you reach GitHub's rate limit.

**Get a suggested change.** For apps that use electron-builder with YAML, `package.json` or a simple JavaScript config:

```powershell
portwright suggest C:\src\my-app
```

This prints a diff. It never changes your files.

## What it looks for

| Check | Why it matters |
| --- | --- |
| Arm64 Windows downloads in the latest release | You may already ship one |
| Arm64 in the build settings, scripts and workflows | It may be set up but not released |
| Packages with an x64 Windows version but no Arm64 one | These can stop a native app from working |
| Packages that compile or download native code | These need a real build check |
| Packages known to refuse to run on Windows Arm64 | These build cleanly, then fail for users |
| Update code that ignores the processor | It can replace the Arm64 app with x64, or the other way round |
| x64 programs kept in the repository | They may need Arm64 versions |

## What it can't tell you

- `check` reads files. It doesn't build, install or run anything.
- An installer without Arm64 in its name may still contain an Arm64 app.
- Custom updaters are found by file name and simple patterns, so some can be missed.
- Programs downloaded during the build, such as ffmpeg or Pandoc, aren't detected.
- It covers Electron apps. For Rust, C++ and other apps, use the full workflow.

A clean report is a good start, not proof. Always test the app on a Windows on Arm device.

## Harder ports

When packaging isn't enough, Portwright also has a full workflow. It plans the work, asks for approval, hands bounded tasks to an AI agent, and verifies the finished app. See the [migration workflow guide](docs/workflow.md).

It has been used on three apps. These are local results, not upstream releases:

| App | Stack | What was needed |
| --- | --- | --- |
| [Ditto](case-studies/ditto) | C++ | Project settings and an Arm64 dependency |
| [OxiPNG](case-studies/oxipng) | Rust | Build and release settings, plus a path fix |
| [Stretchly](case-studies/stretchly) | Electron | Build settings; a later check also found a dependency that fails on Arm64 |

## Contributing

The most useful contribution is a real example: a project `check` gets wrong, or a package that fails on Windows Arm64. See [CONTRIBUTING.md](CONTRIBUTING.md).

[MIT License](LICENSE) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)
