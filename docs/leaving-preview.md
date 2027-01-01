# When something leaves preview

Portwright has three parts with labels of their own: `check`, the changes that `suggest` makes to project files, and the build jobs that it writes for GitHub Actions. Each part is tested for each kind of app. So `check` can leave preview for Tauri apps while the build job for them stays in preview.

## The rule

1. **Pick 20 apps first.** We write down how we pick, then publish the list of apps with their exact commits. Only then does anyone run Portwright on them. The list has ordinary apps and apps with known traps. None of them was ever used to develop Portwright.
2. **18 of the 20 must pass.** With that result, the real rate is very likely above 70%, and 20 apps are still few enough to build and open each one.
3. **Two mistakes stop it at once,** even if the other 19 pass: an app that isn't Arm64 although nothing warned about it, and an x64 release that is broken, replaced or held up.
4. **We publish everything:** the list, the version of Portwright, what it wrote, every build and every miss.
5. **After a failed test, we start again with 20 new apps.** The old ones become normal tests, because Portwright has now been fixed with their help.

## What counts as a pass

For `check`, all four:

- It looks at the right app in the repository.
- It names the right next step. The right answers are written down before it runs.
- The reason is right too: the files and lines that it lists really show it.
- It misses nothing that stops the Arm64 version.

For `suggest`, all five:

- It changes the build of the right app.
- We use the change exactly as it was written. If anything has to be fixed by hand, it isn't a pass, even if `suggest` said so in its steps.
- The result is a native Arm64 app, and `portwright inspect` finds no file that it can't load.
- The app opens on a Windows Arm64 machine and does one simple thing. For a command-line app, one real command works.
- The x64 release stays as it was: the same files with the same names, also when the Arm64 build fails.

Our test builds can't publish or sign. We leave those steps out and list them. We repeat a build only when GitHub's machine or network failed. If the x64 version of an app doesn't build either, we list it and take the next app.

## When `suggest` says no

Sometimes stopping is the right answer, for example when a library has no Arm64 version. We count these apps separately, as correct refusals. They are neither a pass nor a miss, and the next app on the list takes their place. A refusal without a good reason is a miss.

If there are more correct refusals than passes, the part stays in preview. It would be safe, but help too few people.

## The order

1. Tauri and other Rust apps
2. Go without C code
3. C++ with CMake
4. Python
5. Flutter

Later: Go with C code, Wails, qmake, Meson and Make.

## Where we are today

Nothing has passed this test yet. These are the results that we have:

| Kind of app | `check` was right |
| --- | --- |
| Tauri and other Rust | 15 of 15 |
| Go and Wails | 9 of 9 |
| Electron | 21 of 24 |
| Python | 15 of 18 |
| C and C++ | 33 of 41 |
| .NET | 30 of 42 |
| Flutter | not tested |

The numbers come from our [third and fourth tests](validation.md). They only count the first line of the report, not its reasons. Many of these apps were easy: a simple rule of thumb was right for all the Rust and Go apps too.

**Build jobs:** we ran jobs for 20 apps of different kinds, and 3 finished on the first try. After fixes in Portwright, 7 finished and 5 of those apps opened. [See the builds](https://github.com/kim-fung/portwright-builds).

**What we call supported** got that label before this rule. For Visual Studio and .NET Framework projects, [no generated test project failed without a warning](validation.md#patches-checked-with-real-builds). For Electron, we tried to build seven changed apps and [saw one work](releases/v0.11.0.md#how-we-tested-it). They still have to pass the test above.
