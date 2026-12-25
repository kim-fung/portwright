# File Converter: one installer, native on x64 and Arm64

[File Converter](https://github.com/Tichau/FileConverter) is an open source .NET Framework app with about 16,000 stars. It adds file conversion to the Windows right-click menu. Its latest release, 2.2, has one installer, and the app inside is x64. Windows on Arm runs it through emulation.

We made it native, tested it on a Windows 11 Arm PC, and sent the change to the project as [pull request #873](https://github.com/Tichau/FileConverter/pull/873). The project has not reviewed it yet.

## What Portwright said

We checked [revision `5dce6c0`](https://github.com/Tichau/FileConverter/tree/5dce6c0980635e3a6ae8d8acff235bcc9b1441a4), the latest on 24 December 2026.

```text
Smallest likely change: Add an Arm64 build target

Change
- Windows on Arm runs this .NET Framework app through emulation by default (Application/FileConverter/FileConverter.csproj:21)
- The solution builds this app only for x64 (FileConverter.sln:25)

Review
- The installer lists x64 files by name (Installer/Product.wxs:122)
```

## What we changed

Four files, with 34 lines added and 4 removed:

1. **The app** builds as AnyCPU with the native Arm64 setting. `portwright suggest` writes the two setting lines for the AnyCPU build. We put them in the build that the installer uses.
2. **The right-click extension** builds as AnyCPU instead of x64.
3. **The installer** also includes the Arm64 file of Magick.NET, the image library. The package already had it.
4. **The extension's code** has a new check, so the menu doesn't appear twice. Portwright did not find this one. See below.

## Result

| | Release 2.2 | Our build |
| --- | --- | --- |
| Process on this PC | x64, emulated | **Arm64, native** |
| Right-click menu | Works, in an emulated helper process | Works, natively |
| 24-megapixel PNG to JPG | about 2.8 s | **about 1.8 s** |
| 24-megapixel PNG to WebP | about 5.2 s | **about 3.2 s** |

The times are the average of three runs, measured until the file was written. We timed our build started as Arm64 and as x64, not release 2.2 itself.

## What we tested

- Installed 2.2, updated it to our build, and uninstalled it. Only the settings folder stayed behind.
- Asked Windows for the full right-click menu of a PNG, from an Arm64 and from an x64 program. File Converter appeared once in both, and its "To Jpg" entry converted the file.
- PNG to JPG and WebP, and WAV to MP3. The bundled `ffmpeg.exe` is still x64 and runs emulated.

We simplified the new check after the install test. We tested that last version with the files from the built installer, but didn't install it again.

## What we did not test

- A real x64 PC. We made the Arm PC start the same files as x64 instead.
- Video and document conversion.
- Battery life.

## What this taught us

**A build that works isn't a release that works.** The first version of this page said that two lines made the app native. That was true of the AnyCPU build on our PC, but not of the installer that people download. Portwright now reports when a solution never builds the version that has the setting, and when an installer lists x64 files by name.

**Test inside Windows, not only beside it.** A later version of this page suggested that the x64 extension could not show its menu on Arm, because it fails to load in an Arm64 process. That was wrong. Windows on Arm loads x64 menu extensions in a separate emulated process, so the menu in 2.2 works. It also means that a native extension is loaded twice, and our first installer showed the menu twice. We only saw this after installing it.
