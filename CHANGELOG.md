# Changelog

## Unreleased

- Added `check`, a read-only Windows Arm64 readiness report for Electron apps.
- Added `suggest`, which prints an electron-builder change for Windows Arm64.
- `check` now warns when an app's own updater picks an installer without checking the processor.
- `suggest` supports simple JavaScript configs and keeps existing combined installers combined.
- Moved the full migration guide to `docs/workflow.md` and shortened the README.
- Added a lesson about dependencies that refuse to run on Windows Arm64.

## 0.1.0

Initial release.

- Added the route-first Windows on Arm migration workflow.
- Added analyze, plan, approve, migrate, stage, verify, and status commands.
- Added deterministic approval, identity, staging, and Examiner boundaries.
- Added Windows path and native toolchain safeguards.
- Added case-study evidence and patches for three application stacks.
- Added reviewed migration patterns and neutral schema examples.
- Added Windows and Windows Arm test workflows.
