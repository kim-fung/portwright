<h1 align="center"><img src="site/brand/banner.png" width="100%" alt="Portwright — Electron release checks for Windows on Arm"></h1>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="https://kim-fung.github.io/portwright/">Website</a> ·
  <a href="docs/field-report.md">Field report</a> ·
  <a href="https://github.com/kim-fung/portwright/releases/latest">Download</a> ·
  <a href="case-studies/github-stars-manager">Case study</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

**Can your Electron app run natively on Windows on Arm?** A native build runs directly on the Arm processor instead of relying on x64 emulation. Portwright checks release downloads, build settings, dependencies and updater code for potential problems. It shows you where to look and can suggest a packaging change.

`check` and `suggest` read your project without running its code or changing its files. Local checks work offline.

## Quickstart

On Windows with **Python 3.11+**, paste these commands into PowerShell. They install Portwright in a virtual environment and check a public repository:

```powershell
py -m venv .pw
.\.pw\Scripts\python -m pip install --no-deps https://github.com/kim-fung/portwright/releases/download/v0.2.0/portwright-0.2.0-py3-none-any.whl
$pw = (Resolve-Path .\.pw\Scripts\portwright.exe).Path
& $pw check hovancik/stretchly
```

Here's an excerpt from the Stretchly check. Line numbers and findings can change as the project evolves.

```text
Windows Arm64: review native dependencies
- ps-list (package.json:169) throws on Windows Arm64 through version 9.0.0
```

Replace `hovancik/stretchly` with any public `owner/repo` or a local folder. Use the [GitHub release](https://github.com/kim-fung/portwright/releases/latest) for downloads. The package called `portwright` on PyPI is unrelated.

## Check your app

In the same PowerShell window, replace `C:\src\my-app` with your project folder:

```powershell
& $pw check C:\src\my-app
& $pw suggest C:\src\my-app
```

**`check`** reports what it found, the file and line, and what to verify next. **`suggest`** previews changes for projects using electron-builder with NSIS, a Windows installer builder. Review the warnings first: a packaging change alone can't fix a runtime dependency.

![Offline walkthrough: Portwright flags ps-list in package.json, previews an Arm64 NSIS change and recommends testing the affected feature.](site/brand/walkthrough.gif)

[Run this example offline](examples/desktop) · [Read the walkthrough](docs/quickstart.md) · [See supported configurations](docs/quickstart.md#coverage)

## From two YAML lines to a release

We proposed these two settings to GitHub Stars Manager in [issue #855](https://github.com/AmintaCCCP/GithubStarsManager/issues/855). The maintainers adopted them, added a CI check for both installers and [shipped them in v0.9.5](https://github.com/AmintaCCCP/GithubStarsManager/releases/tag/v0.9.5). We verified the app architecture inside each package without running the released installers.

```diff
 win:
   target:
     - target: nsis
       arch:
         - x64
+        - arm64
 nsis:
+  buildUniversalInstaller: false
```

[See the full case study](case-studies/github-stars-manager). Before using these settings in another project, check how its updater chooses an installer.

## What still needs testing?

A release label is a clue. One installer can include both architectures, and a native app can still have broken features. Verify the packaged executable, loaded addons, everyday tasks and upgrades on a Windows on Arm device.

**Preview in 0.3.0rc1:** [Inspect a built Windows app](docs/inspect.md) with `portwright inspect`, including .NET, Arm64EC and Arm64X files. This command is available from the preview source; the v0.2.0 wheel above provides `check` and `suggest`.

- [Stretchly](case-studies/stretchly) launched and completed a break, but App Exclusions failed.
- [Our 20-project trial](docs/trial.md) records the original predictions, the missed backend and a false alarm.
- For more involved Windows ports, see the [experimental migration workflow](docs/workflow.md), [Ditto (C++)](case-studies/ditto) and [OxiPNG (Rust)](case-studies/oxipng).

**Got a misleading result?** [Share a minimal example](https://github.com/kim-fung/portwright/issues/new?template=check-report.md) with the revision and sanitized output.

[MIT license](LICENSE) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Brand assets](site/brand) · [Windows CI](https://github.com/kim-fung/portwright/actions/workflows/tests.yml)
