# Changelog

## Unreleased — 0.3.0rc1

- Added `inspect` for unpacked Windows app folders, including JSON and Markdown reports.
- Added optional `--strict` checks for the main executable and explicitly required modules. Helpers and alternative prebuilds remain advisory.
- Read only the DOS prefix and PE machine header when identifying a binary's target architecture.

## 0.2.0 (release candidate)

- Added `--version`, `suggest --format patch` and `init` for installed workflow resources.
- Pinned GitHub source reads to a commit; reported lockfile coverage and separated release labels from runtime evidence.
- Decline ambiguous JS edits and existing installer policies. Review `check` findings alongside each suggestion.
- Documented follow-up testing and the limits of imported Examiner results. Removed the unrelated exit-code fixture.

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
