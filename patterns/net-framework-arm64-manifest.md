---
name: .NET Framework AnyCPU apps can opt in to Arm64
status: observed-once
---

# A .NET Framework AnyCPU app runs emulated until its manifest opts in

## Observation

On a Windows 11 Arm64 PC (build 26200, .NET Framework 4.8.1), test EXEs compiled as AnyCPU ran as x64 under emulation. That included EXEs targeting 4.5, 4.7.2 and 4.8.1, so retargeting alone changed nothing. The code was already architecture-neutral.

## Remediation

Add the documented `supportedArchitectures` setting to the application manifest embedded in the EXE:

```xml
<application xmlns="urn:schemas-microsoft-com:asm.v3">
  <windowsSettings>
    <supportedArchitectures xmlns="http://schemas.microsoft.com/SMI/2024/WindowsSettings">amd64 arm64</supportedArchitectures>
  </windowsSettings>
</application>
```

The same EXEs, including one targeting 4.5 and a small Windows Forms app, then ran as native Arm64. The single AnyCPU file still serves x64 PCs.

## Applicability

IL-only .NET Framework executables built as AnyCPU, on Windows 11 24H2 or later. Turn off **Prefer 32-bit** first. An alternative is a separate build with `PlatformTarget` set to `ARM64`.

## Exclusions

Do not apply this while the app still loads x64 or x86 native DLLs, COM servers or managed libraries built for x64. An Arm64 process cannot load them. Modern .NET apps use an architecture-specific launcher and need a `win-arm64` publish instead.

## Evidence standard

Start the app on a Windows on Arm device and confirm that its process is Arm64, for example in the Architecture column of Task Manager. Then exercise every feature that calls native code.

Source: https://learn.microsoft.com/windows/win32/sbscs/application-manifests#supportedarchitectures
