# What Portwright is for

Windows on Arm PCs can run most x64 apps through emulation. A native app skips that translation and can load Arm64 libraries. Many apps are one build target or one setting away from that, but it's hard to tell which apps, and which setting.

**Portwright helps developers bring their Windows apps to Arm64 with the smallest change that works.**

## How it works

1. **`check`** reads a project and answers one question first: what is the smallest likely change? It then lists what stands in the way, with the file and line.
2. **`suggest`** writes that change as a patch when it is safe to do so. You review it and apply it.
3. **`inspect`** looks at the app you built and tells you whether its files are Arm64 and can run together.

## Principles

- **Find the route before changing code.** The answer may be a release that already exists, a build target, a setting, a dependency or some processor-specific code. These need very different amounts of work.
- **Show the evidence.** Every finding points to something you can open and check.
- **Never surprise anyone.** `check` and `suggest` don't run or change your project. The browser version doesn't upload your files, and a check of a local folder doesn't use the network.
- **Say what is unknown.** A static check can't prove that an app works. Reports list what they did not look at.
- **Stay small.** One Python package with no dependencies, no account and no AI model needed.

## What it covers

C++ with Visual Studio, .NET and Electron have checks and patches. Flutter, Rust, Go, Python and C++ apps with CMake have checks in preview. qmake, Meson and other C++ build systems are only recognized. Build jobs for GitHub Actions are in preview for every kind of app. Portwright is only for Windows on Arm. It does not port apps to macOS or Linux.

## Where it's going

- More patches, starting with CI workflows that build Arm64.
- Opening more kinds of installers. `check` already looks inside many releases.
- A `port` command that applies the change, builds it and inspects the result, asking before each step.

Translating large amounts of SIMD or assembly code is not a goal. Portwright finds that code and tells you what it is. [Other tools](comparison.md) are built to translate it.
