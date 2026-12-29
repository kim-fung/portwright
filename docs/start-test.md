# Install and start your app on an Arm64 machine

This GitHub action installs the app you built on GitHub's own Windows Arm64 machine, starts it and saves a picture. It answers the question that reading files can't: **does it start?**

**It runs your installer and your app.** The other parts of Portwright never do that. Use it only for something you built or trust, on a machine from GitHub.

## Use it

```yaml
jobs:
  start-test:
    runs-on: windows-11-arm
    permissions:
      contents: read
    steps:
      # Build your app here, or get it with actions/download-artifact.
      - uses: kim-fung/portwright/smoke@a5d5a3e9353f17503d54737709a577d5dab6e06e
        with:
          path: dist/*arm64*.exe
```

The pictures and a report are saved with the run, and the result appears on its summary page. The version in this example is a fixed commit, because the action isn't in a release yet.

## What it checks

1. The installer finishes without an error, and **the app is really there**. Some installers report success and leave it out.
2. The app is Arm64, and so are the DLLs that it needs to start.
3. The app keeps running for 30 seconds and shows a window. A slow app gets one more minute for that. It also looks for crashes and error messages.

A DLL for another processor that the app may never load is only a note here. To fail on those too, use the [main check](inspect.md#use-it-in-github-actions).

## Settings

| Setting | What it does |
| --- | --- |
| `path` | An installer (EXE or MSI), a ZIP, an app folder or one EXE. A wildcard has to match exactly one. |
| `main` | The file name of the app's EXE. Needed only when it can't be found by itself. |
| `install-arguments` | Options that make your installer run without questions. Already known for MSI, NSIS (most Electron and Tauri apps) and Inno Setup. |
| `arguments` | Options for starting the app. |
| `seconds` | How long the app has to keep running. 30 by default. |
| `window` | Set it to `'false'` for command-line and tray apps. |
| `expect` | `arm64` (default), `arm64ec`, `x64` or `x86`. |
| `script` | Your own PowerShell commands, run while the app is open, for example to click through it. The test fails when they do. They can use `$env:APP_PATH`, `$env:APP_PROCESS_ID` and `$env:RESULTS`, a folder that is saved with the pictures. |
| `artifact` | The name for the saved files. Give each job its own. Leave it empty to save nothing. |

Your next steps can use its outputs `passed`, `app` (the path of the EXE) and `results` (the folder with the pictures).

## How we tested it

We ran it on published downloads of 18 apps, made with Electron, Qt, C++ and Rust, and compared the result with what we knew. [See the runs](https://github.com/kim-fung/portwright-builds/actions/runs/52637613088).

- **15 working downloads passed.** We ran seven of them three times, with the same result each time.
- **3 installers that leave out the app failed,** and so did an x64 app and two apps with a DLL removed.
- **It found a problem we didn't know about.** One published Arm64 download shows an error instead of starting.

The action's own checks also cover an app that stops with an error, an incomplete app and a script that fails.

## Limits

- A portable EXE that unpacks itself looks like an installer and does not work here. Pass the unpacked folder or a ZIP.
- Starting is not the same as working. Try the main features too.
- The machine is new and virtual, so an app can behave differently there than on a real PC.
- It needs Python 3.11 or newer, which GitHub's machines have.
