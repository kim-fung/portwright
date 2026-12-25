# File Converter: one installer, native on x64 and Arm64

[File Converter](https://github.com/Tichau/FileConverter) is an open source .NET Framework app with about 16,000 stars. It adds file conversion to the Windows right-click menu. Its latest release, 2.2, has one installer, and the app inside is x64. Windows on Arm runs it through emulation.

We ran Portwright on [revision `5dce6c0`](https://github.com/Tichau/FileConverter/tree/5dce6c0980635e3a6ae8d8acff235bcc9b1441a4), the latest on 24 December 2026.

```text
Smallest likely change: Add an Arm64 build target

Change
- Windows on Arm runs this .NET Framework app through emulation by default (Application/FileConverter/FileConverter.csproj:21)
- The solution builds this app only for x64 (FileConverter.sln:25)

Review
- The installer lists x64 files by name (Installer/Product.wxs:122)
```

## What we changed

Three files, with 11 lines added and 4 removed:

1. **The app** builds as AnyCPU with the native Arm64 setting. `portwright suggest` writes the two setting lines for the AnyCPU build. We put them in the build that the installer uses.
2. **The right-click extension** builds as AnyCPU instead of x64.
3. **The installer** also includes the Arm64 file of Magick.NET, the image library. The package already had it.

## Result

We built the installer, unpacked it without installing it, and ran the app from it on a Windows 11 Arm PC.

| | Release 2.2 | Our build |
| --- | --- | --- |
| App inside the installer | x64 | AnyCPU, set to run natively |
| Process on this PC | x64, emulated | **Arm64, native** |
| Right-click extension in an Arm64 process | Fails to load (`BadImageFormatException`) | Loads |
| PNG to JPG conversion | Works | Works, both as Arm64 and as x64 |

The extension matters. File Explorer is an Arm64 process on this PC, and an Arm64 process can't load an x64 extension.

## What we did not test

- Installing the app, using the menu inside File Explorer, or updating from an older version.
- A real x64 PC. We made Windows start the same file as x64 on the Arm PC instead.
- Video and document conversion. The bundled `ffmpeg.exe` and `gswin64c.exe` are still x64. They run as separate programs, which Windows can emulate.
- Speed or battery life.

The app needs a registry entry that its installer normally creates. We added it for the test and removed it afterwards. This was a local experiment. The project has not reviewed it.

## What this taught us

Our first version of this page said that two lines made the app native. That was true of the AnyCPU build on our PC, but not of the installer that people download. Portwright now reports when a solution never builds the version that has the setting, and when an installer lists x64 files by name.
