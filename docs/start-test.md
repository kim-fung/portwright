# Install and start your app on an Arm64 machine

This GitHub action installs the app you built on GitHub's own Windows Arm64 machine, starts it and saves a picture. It answers the question that reading files can't: **does it start?**

**It runs your installer and your app.** The other parts of Portwright never do that. Use it only for something you built or trust, on a machine from GitHub.

**Is your app already released?** [Test it from its download link](#test-a-released-version).

## Use it

Does your workflow already build and upload an Arm64 app? Copy this job into it and change the two marked lines:

```yaml
  start-test:
    needs: build                  # yours: the name of your build job
    runs-on: windows-11-arm
    permissions:
      contents: read
    steps:
      - uses: actions/download-artifact@v8
        with:
          name: MyApp-win-arm64   # yours: the name in your upload step
          path: app
      - uses: kim-fung/portwright/smoke@v0.12.0
        with:
          path: app
```

[See it in a complete workflow](../examples/start-test.yml). The upload can be an app folder, an installer, a ZIP or a 7z file. For a command-line app, add `window: 'false'` and `arguments: --version`.

If your job already builds on `windows-11-arm`, you only need the last step, with `path` set to your build folder.

The pictures and a report are saved with the run, and the result appears on its summary page.

## Test a released version

1. Copy [test-a-download.yml](../examples/test-a-download.yml) into the `.github/workflows` folder of your app's repository.
2. Open **Actions** there, choose **Test your app on Arm64** and click **Run workflow**.
3. Paste the download link of your app, for example from your latest release, and click the green button.

- **Use it only for an app that you develop, in that app's own repository.** GitHub's [terms for Actions](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features#actions) say its machines are for the project in that repository, not for trying out other people's apps.
- **In a public repository, the result is public too.** Don't use private links.
- An x64 app always fails here, because this tests for a native Arm64 app. The summary still says whether it started.

## What it checks

1. The installer finishes without an error, and **the app is really there**. Some installers report success and leave it out.
2. The app is Arm64, and so are the DLLs that it needs to start.
3. The app keeps running for 30 seconds and shows a window. A slow app gets one more minute for that. It also looks for crashes and error messages, and shows what the message says.
4. The program behind the window really runs as Arm64. An Arm64 launcher can open an x64 app.

A DLL for another processor that the app may never load is only a note here. To fail on those too, use the [main check](inspect.md#use-it-in-github-actions).

## Settings

| Setting | What it does |
| --- | --- |
| `path` | An installer (EXE or MSI), a portable app, a ZIP or 7z file, an app folder or one EXE. A folder may also hold one of these. A wildcard has to match exactly one. |
| `main` | The file name of the app's EXE. Needed only when the test asks for it. |
| `install-arguments` | Options that make your installer run without questions. Already known for MSI, NSIS (most Electron and Tauri apps) and Inno Setup. |
| `arguments` | Options for starting the app. |
| `seconds` | How long the app has to keep running. 30 by default. |
| `window` | Set it to `'false'` for command-line and tray apps. |
| `expect` | `arm64` (default), `arm64ec`, `x64` or `x86`. |
| `script` | Your own PowerShell commands, run while the app is open, for example to click through it. The test fails when they do. They can use `$env:APP_PATH`, `$env:APP_PROCESS_ID` and `$env:RESULTS`, a folder that is saved with the pictures. |
| `artifact` | The name for the saved files. Give each job its own. Leave it empty to save nothing. |

Your next steps can use its outputs `passed`, `app` (the path of the EXE) and `results` (the folder with the pictures).

## How we tested it

**On published downloads.** All 47 runs, with 25 apps, matched what we know about each file. [See the runs](https://github.com/kim-fung/portwright-builds/actions/runs/52739968315).

- Working installers, archives and portable apps passed. We ran seven of them three times, with the same result each time.
- Installers that leave out the app failed, and so did x64 apps and apps with a DLL removed.
- It found a problem we didn't know about: one portable app shows an error when it starts.

**On builds that other projects uploaded.** We used the job above on 38 projects and changed only the name of the upload. Five command-line apps also got `window` and `arguments`. [See the runs](https://github.com/kim-fung/portwright-builds/actions/runs/52739968211).

- **33 passed.** We improved the test along the way. On the 18 projects that we added last, 12 passed at the first try.
- **5 did not.** Two apps and one installer stopped with an error code, one is a command-line app that needs `window: 'false'`, and one closed by itself without an error. We didn't look for the causes.

The action's own checks also cover an error message, an incomplete app, an Arm64 launcher that opens an x64 app and a script that fails.

## Limits

- It recognizes portable apps made with electron-builder. For other kinds that unpack themselves, pass the unpacked folder.
- When a folder holds an installer and a ZIP, only the installer is tested.
- Starting is not the same as working. Try the main features too.
- The machine is new and virtual, so an app can behave differently there than on a real PC. It has no graphics card, so a game or 3D app can fail there and still work on a real PC.
- It needs Python 3.11 or newer, which GitHub's machines have.
