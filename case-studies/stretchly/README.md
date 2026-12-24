# Stretchly: a successful launch missed a feature failure

**Historical run:** [evidence](evidence.json) and [patch](source.patch) describe an earlier ZIP-only experiment at `d150ac4`. Its nine targeted tests and Mini break passed. That result is superseded for release planning. It did not exercise App Exclusions.

**Follow-up:** On Windows on Arm with native Node, eight tests failed because `ps-list` 9.0.0 throws on this architecture. A local workaround runs its bundled x86 `fastlist` as a child process. Electron and the two addons loaded in-process were Arm64. With the workaround the packaged app detected `explorer.exe` and paused breaks. A separate test with x64 Node produced x64 and Arm64 NSIS and 7z files before the workaround was added.

The packaged tests used 1.22.1. After rebasing onto 1.23.0, 412 tests passed with the earlier dependency set. A display-manager suite failed to load once and passed on reruns. Exact 1.23.0 dependencies, signed installation, updates and hosted packaging still require confirmation.

[Proposed changes #1931](https://github.com/hovancik/stretchly/pull/1931) · [Dependency discussion](https://github.com/sindresorhus/ps-list/issues/60). No upstream release is claimed.
