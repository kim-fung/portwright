# Reading a Portwright report

[Install on Windows](../README.md#quickstart) or run the [offline example](../examples/desktop) from a Portwright clone. The wheel does not include `examples/desktop`. The commands below use `portwright` on PATH. With the README virtual environment, use `& $pw` in its place.

## 1. Start with the evidence

```powershell
portwright check owner/repo
portwright check C:\src\my-app --json
```

GitHub checks inspect one commit on the default branch and the latest release separately. They may correspond to different revisions. `GITHUB_TOKEN` is optional for API rate limits. Local checks read a folder and skip the release lookup.

The offline example shows `ps-list` in `package.json:10`. That dependency rejects native Windows Arm64 through 9.0.0. Exercise any feature that lists processes. Also check installed packages: the example has no lockfile, so Portwright cannot inspect transitive dependencies.

## 2. Review a proposed diff

```powershell
portwright suggest C:\src\my-app
```

The demo adds an Arm64 NSIS target and requests separate installers. The `ps-list` warning remains. `suggest` never applies a change.

To save only the diff, run these commands **inside your app checkout**, in PowerShell 7.4+ or `cmd.exe`. Older Windows PowerShell can re-encode redirected text. Choose a new filename so redirection doesn't overwrite a file you need.

```powershell
portwright suggest . --format patch > arm64.diff
git apply --check arm64.diff
```

Warnings go to stderr. Check that the command succeeded before using the patch. Look for overrides such as `--x64`, naming collisions and update paths used by previous releases.

## 3. Test what ships

Verify the executable **inside** the package. Check loaded DLLs and `.node` addons, test external helpers and exercise an upgrade from a previous release. A separate child process may work under emulation. Finding its file does not prove the app loads it in-process.

## Coverage

| Input | What Portwright can see | Limits |
| --- | --- | --- |
| Release assets | Windows filenames and architecture labels | No archive inspection or runtime tests |
| Source | Electron manifests, build targets, scripts, GitHub Actions and selected updater patterns | Custom updaters, build downloads and computed flags can be missed |
| npm locks with `packages` | Install scripts, known native names, platform siblings | Some dependencies are optional or unused |
| pnpm, Yarn, Bun, legacy npm | Partial coverage, including some pnpm build flags | Verify transitive dependencies and runtime scope |
| NSIS suggestions | Round-trippable `package.json`, simple YAML lists, literal JS/TS exports | No Forge edits. Dynamic scripts, existing installer policies and ambiguous settings require manual review. |

In JSON reports, look at `verdict`, `coverage`, `revision`, findings and `limits` together. `check` returns 0 when it produces a report, even with findings. Errors and refused suggestions return 1. These exit codes do not certify a build.
