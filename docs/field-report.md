# Two lines for one Windows Arm64 release, eight failing tests for another

[Try Portwright](https://kim-fung.github.io/portwright/) · [Download v0.2.0](https://github.com/kim-fung/portwright/releases/tag/v0.2.0) · [Reproduce the offline demo](../examples/desktop)

GitHub Stars Manager now [ships a native Windows Arm64 installer](https://github.com/AmintaCCCP/GithubStarsManager/releases/tag/v0.9.5). I proposed the two settings Portwright suggested and shared what I tested on my PC. The project [implemented them and added a CI check for both installers](https://github.com/AmintaCCCP/GithubStarsManager/pull/857). I downloaded both installers, matched their published checksums and verified that the app inside each installer had the expected architecture.

```diff
 win:
   target:
     - target: nsis
       arch:
         - x64
+        - arm64
 nsis:
+  buildUniversalInstaller: false
```

That was the straightforward case. Here's why I wouldn't stop at a successful build.

I tested a native Windows on Arm build of Stretchly. The welcome screen opened. Both native addons loaded. A Mini break started and finished. I could have stopped there and called the port a success.

Then eight tests failed.

App Exclusions needs a list of running processes so it can pause breaks while a chosen program is open. On Windows, `ps-list` 9.0.0 checked `process.arch` and threw an error for Arm64. The x64 app running under emulation never hit that branch.

The workaround used the x86 helper already included with the dependency. A separate program can run under emulation while Electron stays native. A DLL or `.node` addon loaded in that process needs a compatible architecture. That distinction matters when you look through a package full of binaries.

On this PC the packaged app detected `explorer.exe` and paused breaks. With the workaround and two added tests, all 412 tests passed locally using the older dependency set. [The PR](https://github.com/hovancik/stretchly/pull/1931) explains what remains, including testing the current locked dependencies and the installer. I haven't measured a speed or battery improvement.

## What a release filename misses

I looked at 59 Electron projects whose latest downloads at the time lacked an obvious Windows Arm64 label. I compared release names, build declarations, dependencies, issue threads and, where possible, installer contents. This was a deliberately selected group. It can't tell us the share of all Electron apps that support Windows on Arm.

Two projects, next-ai-draw-io and pear-desktop, already included Arm64 in their installers. Others had build settings for Arm64 but no separate download. An installer name alone couldn't answer the question.

For [GithubStarsManager](https://github.com/AmintaCCCP/GithubStarsManager/issues/855), two additions to electron-builder's YAML produced separate x64 and Arm64 installers: add `arm64` to the NSIS architecture list and set `nsis.buildUniversalInstaller: false`. The unpacked Arm64 app loaded the project's demo repositories and its Releases view identified the device as Windows arm64. I used a slightly older UI library. Some tests failed, and I haven't verified installation, real sign-in or syncing.

For Mockoon, source inspection turned up a different question. The updater expected a single Windows installer filename and checksum. Adding a second installer would require checking how clients choose one and verify the download. A combined installer could preserve the existing update path, at the cost of a larger download. I haven't built that change.

## What I built

[Portwright](https://kim-fung.github.io/portwright/) reads a public GitHub repo or local folder and points to packaging settings, dependencies and updater code worth reviewing. With Python 3.11+ and Git:

```powershell
python -m pip install git+https://github.com/kim-fung/portwright.git@v0.2.0
portwright check hovancik/stretchly
```

Inside an app checkout, `portwright suggest .` can print a proposed NSIS patch. Neither command installs the app or runs its scripts. They can't tell you that it works.

I tried the checker on [20 more projects](https://github.com/kim-fung/portwright/blob/v0.2.0/docs/trial.md). I saved the predictions first and inspected eight release files. One warning pointed to a PowerShell path. One apparent packaging candidate included a separate x64 Python backend. Both changed what Portwright flags today. The trial also found a Jitsi installer containing x64 and Arm64 apps under one filename.

If you maintain an Electron app, try `portwright check .`. [What did it miss?](https://github.com/kim-fung/portwright/issues/new?template=check-report.md) A minimal public example, the exact revision and what happened on a device would be especially useful.

I used AI assistants to help write code, review findings and draft this article. The linked reports distinguish source observations, local tests and upstream work.
