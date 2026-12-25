# Offline demo

This is an inspection fixture. No npm install, build, account or network access is needed.
From the Portwright checkout, run:

```powershell
python -m portwright check examples/desktop
python -m portwright suggest examples/desktop
```

Expect a `ps-list` warning, a missing lockfile notice and a proposed NSIS diff. The diff adds a build target. The runtime warning still needs an app-specific fix. Compare the [Stretchly investigation](../../case-studies/stretchly).
