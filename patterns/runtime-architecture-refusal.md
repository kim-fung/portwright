# A package can build for Windows Arm64 and still refuse to run

Status: observed-once.

## Observed failure

An Electron app compiled for Windows Arm64, launched, loaded its native addons and completed its main task. One feature still failed, because `ps-list` 9.0.0 throws `Windows ARM64 is not supported yet.` when `process.arch` is `arm64`. An emulated x64 build does not reach that check.

## Successful remediation

Run the x86 helper that `ps-list` already ships. It runs as a separate process, so its architecture does not need to match the app.

## Applicability

JavaScript dependencies that choose a binary from `process.arch`, especially ones that start a helper program.

## Exclusions

This does not apply to DLLs or `.node` addons. Those load inside the app and must match its architecture.

## Evidence standard

Run the project's complete test suite with native Arm64 Node.js, not only the tests for changed files. Here, 8 of 410 tests failed before the change and all 410 passed after it.
