# Inspect an unpacked Windows app

**Preview: 0.3.0rc1.** The v0.2.0 release predates this command. From the preview checkout, use `python -m portwright` in place of `portwright`. No package dependencies are required.

Point the command at the **inner app folder**, for example `dist/win-arm64-unpacked`. A setup program can be a different architecture from the app it installs. Portwright doesn't unpack installers or open ASAR archives.

```powershell
portwright inspect .\dist\win-arm64-unpacked
portwright inspect .\dist\win-unpacked --main 'My App.exe' --expect x64 --json
portwright inspect .\dist\win-arm64-unpacked --main 'My App.exe' --require 'resources\addon.node' --strict
```

## Offline example

From a checkout on Windows with Python 3.11+, use a temporary copy of your Python interpreter as an example executable. This reads the copy's header without launching it. An x64 Python installation on an Arm device correctly reports x64.

```powershell
$sample = New-Item -ItemType Directory (Join-Path $env:TEMP ([guid]::NewGuid()))
try {
    Copy-Item (python -c 'import sys; print(sys.executable)') (Join-Path $sample 'Sample.exe')
    python -m portwright inspect $sample.FullName --expect arm64
} finally {
    Remove-Item (Join-Path $sample 'Sample.exe')
    Remove-Item $sample.FullName
}
```

## Reading a report

Example from a local Arm64 build (DLL rows omitted):

```text
Windows package: expected arm64

0 required mismatches, 1 for review, 0 skipped

match  arm64  main  GitHub Stars Manager.exe
review-architecture  x86  helper  resources/elevate.exe
```

The default target is `arm64`; `x64` and `x86` are also supported. Automatic selection requires one top-level EXE and refuses common installer names. Specify `--main` to remove ambiguity. Check that the chosen EXE really is the application. All file arguments are relative to the scanned directory. Only mark modules `--require` if they must load in that specific native process. Repeat the flag for more files.

| Finding code | Meaning |
| --- | --- |
| `match` | Machine field equals the expected architecture. |
| `required-mismatch` | The main executable or a named required module has a different known machine field. |
| `review-architecture` | A potential module, child executable or prebuild has another architecture. Review how it runs. |
| `invalid-pe` / `unknown-machine` | The optional file lacks a readable PE signature/COFF header or has an unrecognized machine value. |

`--json` returns schema version 1, `expected`, `main`, `files` (relative path, role, machine, code), counts `required_mismatches` and `review`, `skipped` paths with reasons, and `limits`. Unknown machine values are retained in hexadecimal for optional files. `--markdown` prints a table suitable for [a GitHub job summary](../examples/inspect-step.yml). These output switches are mutually exclusive.

Exit codes: **0** for a completed report, **1** for input or inspection errors (including missing, invalid or unknown required files), **2** for invalid CLI syntax, **3** only with `--strict` and one or more confirmed required machine mismatches. Strict mode still produces a report. An advisory finding or skipped optional file alone does not fail the job.

This is a header inventory. It cannot establish a valid, signed, loadable executable, determine which prebuild loads, or infer compatibility for managed, Arm64EC or other hybrid binaries. Links and reparse points inside the folder are skipped. Test actual user tasks, external processes and upgrades on the intended hardware.

## Validation

We separately downloaded and checked the published hashes for [GitHub Stars Manager v0.9.5](https://github.com/AmintaCCCP/GithubStarsManager/releases/tag/v0.9.5), unpacked both Windows installers with 7-Zip, then inspected each inner app directory. The Arm64 and x64 main files each returned 0 with the matching `--expect` and 3 with the deliberately opposite expectation under `--strict`. Each correct-target report had one advisory finding. Local v0.9.4 builds also showed why: `resources/elevate.exe` was a separate x86 helper in both builds. Neither upstream installer was executed.
