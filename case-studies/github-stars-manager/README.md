# GithubStarsManager: a two-line packaging experiment

At [v0.9.4](https://github.com/AmintaCCCP/GithubStarsManager/tree/v0.9.4) the suggested change added `- arm64` alongside `- x64` under `win.target[0].arch` and `buildUniversalInstaller: false` under `nsis`. The local build used `@tanstack/react-virtual` 3.15.2 and virtual-core 3.22.0 because the locked versions were unavailable.

The output included separate x64 (124 MiB) and Arm64 (119 MiB) installers. In the unpacked Arm64 app, the main executable and inspected DLLs were Arm64; `elevate.exe` was a separate x86 helper. With the project's own demo state, Repositories, Releases and Settings loaded, and the device filter showed Windows arm64.

The test suite was not clean. Ten Node failures reproduced on both architectures, and a UI test remained unresolved on Arm64. Installer execution, real sign-in, sync and hosted CI were not tested. [Feature request #855](https://github.com/AmintaCCCP/GithubStarsManager/issues/855) describes the experiment. No upstream release is claimed.
