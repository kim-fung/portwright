---
name: .NET Framework AnyCPU apps can opt in to Arm64
status: observed-once
---

# A .NET Framework AnyCPU app runs emulated until its manifest opts in

## Observation

On a Windows 11 Arm64 PC (build 26200, .NET Framework 4.8.1), test EXEs compiled as AnyCPU ran as x64 under emulation. That included EXEs targeting 4.5, 4.7.2 and 4.8.1, so retargeting alone changed nothing. The code was already architecture-neutral.

## Remediation

In Visual Studio 2022 17.11 or later, clear **Prefer 32-bit** and select **Prefer native ARM64** in the project's Build settings. In the project file, that is:

```xml
<Prefer32Bit>false</Prefer32Bit>
<PreferNativeArm64>true</PreferNativeArm64>
```

If the project already has an `app.manifest` with a `windowsSettings` element, leave `PreferNativeArm64` off and add the setting there instead:

```xml
<application xmlns="urn:schemas-microsoft-com:asm.v3">
  <windowsSettings>
    <supportedArchitectures xmlns="http://schemas.microsoft.com/SMI/2024/WindowsSettings">amd64 arm64</supportedArchitectures>
  </windowsSettings>
</application>
```

This avoids a [Visual Studio build bug](https://github.com/dotnet/msbuild/issues/15543) that we reproduced with 18.13.1. `PreferNativeArm64` moved the existing element to the wrong namespace, the build gave no warning, and the app stayed emulated. `portwright inspect` reports it.

Keep the values on one line, separated by spaces. In our tests, a tab or line break touching a value made Windows ignore that value.

The same EXEs, including one targeting 4.5 and a small Windows Forms app, then ran as native Arm64. The single AnyCPU file still serves x64 PCs.

Clearing **Prefer 32-bit** also turns a 32-bit app into a 64-bit one on x64 PCs. Test there as well, because a 64-bit process cannot load 32-bit DLLs. Leaving it on stops the build with `MSB9902`.

This needs .NET Framework 4.x. A small app built for 3.5 failed to start as Arm64 with error `0x80131700`.

## Applicability

IL-only .NET Framework executables built as AnyCPU, on Windows 11 24H2 or later. Older Windows versions keep running them emulated. An alternative is a separate build with `PlatformTarget` set to `ARM64`.

## Exclusions

Do not apply this while the app still loads x64 or x86 native DLLs, COM servers or managed libraries built for x64. An Arm64 process cannot load them. Modern .NET apps use an architecture-specific launcher and need a `win-arm64` publish instead.

## Evidence standard

Start the app on a Windows on Arm device and confirm that its process is Arm64, for example in the Architecture column of Task Manager. Then exercise every feature that calls native code.

Sources:

- https://devblogs.microsoft.com/visualstudio/how-to-run-net-apps-natively-on-arm64-devices/
- https://learn.microsoft.com/windows/win32/sbscs/application-manifests#supportedarchitectures
