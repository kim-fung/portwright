---
name: portwright
description: Find out if a Windows app is really Arm64, and what the smallest change is that gives it a native Arm64 build. Use for porting Windows apps to Windows on Arm.
---

# Portwright

Portwright needs Python 3.11 or newer. Download `portwright.pyz` from the [latest release](https://github.com/kim-fung/portwright/releases/latest) and run it with `py portwright.pyz`.

1. **Have a build?** `inspect <folder, ZIP or EXE> --strict` exits with 3 when the app isn't Arm64, or comes with a DLL that it can't load.
2. **Have the source?** `check <folder or owner/repository>` names the smallest likely change, with files and lines. It is in preview for every kind of app, so open the lines that it names. Add `--json` to read it from a script. It never runs or changes the project.
3. **Want the change?** `suggest <folder>` prints a patch. Add `--ci` for the GitHub Actions job that builds for Arm64. Only changes to C++ projects in Visual Studio, and .NET Framework projects, are supported. All other changes, also to `.slnx` files, and every build job are in preview, so expect to fix something. Show the patch to the user before you apply it, and follow the steps after it.
4. **Build, then inspect again.** A build can succeed and still give an x64 app.

## Rules

- Start with the smallest change. An app may only need a build target, one setting or a newer dependency.
- An Arm64 app can't load x64 or Arm64EC DLLs. A separate x64 helper program can run through emulation.
- Don't hide x64 files, turn off features or skip checks to get a clean result.
- A clean report isn't proof that the app works. Ask the user to try its main tasks on a Windows on Arm PC.

## Lessons from real apps

- [A .NET Framework AnyCPU app runs emulated until its manifest opts in](../../../patterns/net-framework-arm64-manifest.md)
- [ARM64 can lack the per-file settings that x64 has](../../../patterns/arm64-per-file-msbuild-metadata.md)
- [Native files need to match the target](../../../patterns/target-matched-native-delivery.md)
- [Native builds need a local path and the right compiler environment](../../../patterns/windows-native-build-environment.md)
- [A package can build for Arm64 and still refuse to run](../../../patterns/runtime-architecture-refusal.md)

See also [notes about the platform](references/windows-arm-notes.md).
