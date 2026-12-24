# Portwright

[![Windows x64 and Arm64 tests](https://github.com/kim-fung/portwright/actions/workflows/tests.yml/badge.svg)](https://github.com/kim-fung/portwright/actions/workflows/tests.yml) · [MIT](LICENSE) · [Release notes](docs/releases/v0.2.0.md)

**Find what could break when you ship an Electron app on Windows on Arm.**

Portwright checks a public GitHub repo or local folder for missing packaging targets, native dependencies and update paths that could send users the wrong installer. It points to the relevant files and can suggest an electron-builder patch.

`check` and `suggest` read files without installing dependencies, running the target app or editing its source. No AI account required.

**Shipped example:** GitHub Stars Manager [adopted the two settings proposed in #855](https://github.com/AmintaCCCP/GithubStarsManager/pull/857) and [released separate x64 and Arm64 installers](https://github.com/AmintaCCCP/GithubStarsManager/releases/tag/v0.9.5). [See the diff and what we verified](case-studies/github-stars-manager).

## Try it

On Windows with Python 3.11+ and Git, install from GitHub in a virtual environment:

```powershell
py -m venv .pw
.\.pw\Scripts\python -m pip install git+https://github.com/kim-fung/portwright.git
.\.pw\Scripts\portwright check hovancik/stretchly
```

Or run the [offline demo](examples/desktop) directly from a checkout. No installation needed:

```powershell
git clone https://github.com/kim-fung/portwright
cd portwright
python -m portwright suggest examples/desktop
```

![Terminal demo: ps-list raises a runtime warning before the proposed Windows NSIS diff](docs/demo.gif)

The `portwright` project on PyPI is unrelated. Use this repository or its [GitHub releases](https://github.com/kim-fung/portwright/releases).

## Use it on your app

With the installed `portwright` command on your PATH:

```powershell
portwright check owner/repository --json
portwright check C:\src\my-app
portwright suggest C:\src\my-app
```

The first command reads GitHub's default branch at a specific commit and checks the latest release separately. `GITHUB_TOKEN` is optional for API rate limits. Local checks are offline.

For a patch you can review with Git, run this inside your app's checkout in PowerShell 7.4+ or `cmd.exe`:

```powershell
portwright suggest . --format patch > arm64.diff
git apply --check arm64.diff
```

Warnings go to stderr. Inspect the patch and the actual release command before applying it. CI flags such as `--x64` can override a config change. Older Windows PowerShell versions may re-encode redirected output.

## What the results mean

| Input | Coverage | Still to verify |
| --- | --- | --- |
| GitHub releases | Windows filenames and architecture labels | Unlabelled installers can contain both architectures. A label alone does not prove the payload works. |
| Electron manifests, build files, scripts, GitHub Actions | Possible Windows targets, common updaters, selected custom updater patterns | Confirm the workflow actually publishes the target. Test upgrades from an existing install. |
| npm lockfiles with `packages` | Install scripts, known native packages and possible missing Arm64 siblings | Optional dependencies and helpers may be unused. Build downloads are invisible. |
| pnpm, Yarn, Bun and legacy npm locks | Partial. Known names, platform hints and some pnpm build flags | Check transitive dependencies and which ones ship. |
| `suggest` | NSIS in round-trippable `package.json`, simple YAML lists and literal JS/TS exports | Dynamic JS, existing installer policies and ambiguous configs may need manual edits. No Forge patch generation. |

`check` returns 0 when it generates a report, including reports with findings. Errors and refused suggestions return 1. Use `--json` for `verdict`, `coverage`, `revision`, findings and limits. These are leads for investigation. Verify the packaged executable, loaded DLLs and addons, external helpers, real user tasks and updates on hardware.

## What testing uncovered

- [Stretchly](case-studies/stretchly): the native app launched and completed a break. App Exclusions still failed because `ps-list` rejected Windows Arm64.
- [GitHub Stars Manager](case-studies/github-stars-manager): the released installers contain the expected app architectures. Real account sync and installer execution remain untested here.
- [20-project trial](docs/trial.md): predictions, evidence and misses from a separate set of Electron repositories.

For deeper Windows ports, the [experimental migration workflow](docs/workflow.md) records approvals, task handoffs and verification evidence. See [Ditto (C++)](case-studies/ditto) and [OxiPNG (Rust)](case-studies/oxipng). The CLI does not run an AI agent for you.

**Found a misleading result?** [Tell us the repo, revision, output and what you observed](https://github.com/kim-fung/portwright/issues/new?template=check-report.md). Remove private paths and credentials first.

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)
