# When something leaves preview

Portwright has three parts: `check`, the changes that `suggest` makes to project files, and the build jobs that it writes for GitHub Actions. We test each part for each kind of app. So `check` can leave preview for Tauri apps while their build jobs stay in preview.

A part that passes this test is no longer in preview. We then show its result, such as "19 of 20 apps".

## The test

1. **18 of 20 apps must pass.** They are real apps that were never used to develop Portwright. With one try, the real rate is then very likely above 70%, for apps like the ones on our list.
2. **Either of these mistakes fails the whole test, even if it happens only once:** an app isn't Arm64 and nothing warned about it, or an x64 release is broken, replaced or held up.
3. **We publish the plan before Portwright runs:**
   - the 20 apps, how we picked them, and a numbered reserve list
   - the exact commit of every app
   - the apps where we expect Portwright to say no
   - a fingerprint of the right answers, so that nobody can change them later
4. **The x64 version must build.** We check this first. If it doesn't, the next app on the reserve list takes its place.
5. **Two reviewers write the right answers.** They work separately and don't see Portwright's result. The reviewers can be AI models, and we say so each time. Where we build the app, the build decides. Otherwise the answer is only "no blocker found by reading". If they disagree, building the app decides. If it can't be built, a third reviewer does.
6. **Portwright can't change during a test.** The test stops at the third miss.
7. **We publish every attempt,** and how many it took. We try again only after a change that should fix the misses, and with 20 new apps.

`check` and the build job start with the same 20 apps.

## What counts as a pass

For `check`, all four:

- It looks at the right app.
- It names the right next step.
- Its reasons are right: the files and lines that it lists really show it.
- It misses nothing that stops the Arm64 version.

Some apps are too easy. The simple rule of thumb says that an app needs a build target, unless a download already has "arm64" in its name. That rule must be wrong for at least 5 of the 20 apps. If we can't find 5, `check` stays in preview.

For `suggest`, all five:

- It changes the build of the right app.
- We use the change exactly as it was written. Steps that publish or sign are left out, and we list them.
- The result is a native Arm64 app, and `portwright inspect` finds no file that it can't load.
- The app opens on a Windows Arm64 machine and does one simple thing.
- The x64 release stays as it was, also when the Arm64 build fails.

If an app worked after a small fix, we say so. That is extra information, not a pass. We repeat a build only when GitHub's machine or network failed.

## When `suggest` says no

Sometimes that's right, for example when a library has no Arm64 version. A correct no is neither a pass nor a miss, and the next app on the reserve list takes its place. A no without a good reason is a miss.

We always publish passes, misses and correct refusals together. With more correct refusals than passes, the part stays in preview.

## The order

Each kind is tested separately:

1. Tauri
2. Other Rust apps
3. Go without C code
4. Every other kind, one at a time

## Where we are today

Nothing has passed this test yet.

- **`check`:** it was right for 123 of 149 apps in two older tests. [See each kind of app](validation.md#by-kind-of-app). Those tests only looked at the first line of the report, not at its reasons.
- **Build jobs:** we ran them for 20 real apps, and 3 finished on the first try. After fixes in Portwright, 7 finished and 13 never did. [See every app](validation.md#build-jobs-on-real-apps).
- **Changes to C++ projects in Visual Studio, and .NET Framework projects,** are called supported, because [no change failed without a warning](validation.md#patches-checked-with-real-builds) in many generated projects. That doesn't mean that nothing needs fixing: for 243 of the 508 generated C++ changes, `suggest` warned about a problem. They must pass this test too. If they fail, they go back to preview.
