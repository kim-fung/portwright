# File Converter: two lines to a native app

[File Converter](https://github.com/Tichau/FileConverter) is an open source .NET Framework app with about 16,000 stars. It adds file conversion to the Windows right-click menu. On a Windows on Arm PC, its AnyCPU build runs as an emulated x86 app.

We ran Portwright on [revision `5dce6c0`](https://github.com/Tichau/FileConverter/tree/5dce6c0980635e3a6ae8d8acff235bcc9b1441a4), the latest on 24 December 2026.

```text
> portwright check FileConverter
Smallest likely change: Turn on one project setting
```

`portwright suggest` wrote this change:

```diff
     <OutputType>WinExe</OutputType>
+    <Prefer32Bit>false</Prefer32Bit>
+    <PreferNativeArm64>true</PreferNativeArm64>
```

## Result

We built the AnyCPU configuration with Visual Studio 18.13, before and after the change, and ran both on the same Windows 11 Arm PC.

| | Before | After |
| --- | --- | --- |
| Process | x86, emulated (`0x14C`) | **Arm64, native** (`0xAA64`) |
| Settings window opens | Yes | Yes |
| PNG to JPG conversion | Works | Works |

The image library it uses, Magick.NET, already includes Arm64 files.

## What we did not test

- Video and document conversion. The bundled `ffmpeg.exe` and `gswin64c.exe` are x64. They run as separate programs, which Windows can emulate.
- The AnyCPU build on an x64 PC. It ran there as a 32-bit app and now runs as a 64-bit one.
- The right-click menu, the installer and updates. The app's release also has x64 and x86 builds, which this change does not affect.
- Speed or battery life.

The app needs a registry entry that its installer normally creates. We added it for the test and removed it afterwards. This was a local experiment. We have not proposed the change to the project, and the project has not reviewed it.
