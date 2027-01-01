"""Work out the smallest change that would give a Windows app a native Arm64 build. Nothing is built or run."""

import posixpath
import re

from .frameworks import cpp, dotnet, electron, flutter, go, python, rust
from .frameworks.common import bundled_finding, count, download_findings, driver_findings, driver_library_findings, finding, installer_findings, source_files, unread_manifests, updates
from .frameworks.release import release_findings
from .frameworks.updater import first_match_findings, updater_findings
from .frameworks.vcpkg import vcpkg_findings
from .inspection import label
from .sources import open_source, release_state, store_listing

FRAMEWORKS = (electron.assess, flutter.assess, dotnet.assess, cpp.assess_msbuild, cpp.assess_cmake, rust.assess, python.assess, go.assess, cpp.assess_other)
LANGUAGES = {
    "electron": r"\.([cm]?[jt]sx?|vue|svelte)$", "dotnet": r"\.(cs|vb|fs|xaml)$", "msbuild": r"\.(c|cc|cpp|cxx|h|hpp|rc)$",
    "cmake": r"\.(c|cc|cpp|cxx|h|hpp|qml|ui)$", "cpp": r"\.(c|cc|cpp|cxx|h|hpp|qml|ui)$", "rust": r"\.rs$", "python": r"\.pyw?$", "go": r"\.go$", "flutter": r"\.dart$",
}
# Ordered from the least work to the most.
ROUTES = {
    "already-shipping": ("Probably none. The latest release has a download labelled Arm64", "Run `portwright inspect` on what it contains. A label can be wrong. Then try the app on a Windows on Arm PC."),
    "publish": ("Publish the Arm64 build. The source already targets it", "Build that target, inspect the result, then add it to the release."),
    "setting": ("Turn on one project setting", "Change the setting, rebuild, and check that Task Manager shows the app as Arm64."),
    "add-target": ("Add an Arm64 build target", "Add the target, build it, then run `portwright inspect` on the result."),
    "runtime": ("Move to a newer .NET version first", "Retarget the project, test it on x64, then check again."),
    "dependency": ("Get Arm64 versions of the dependencies below first", "Sort out the blockers before changing the build."),
    "code": ("Write an Arm64 path for processor-specific code", "Start with the listed files. The rest of the app may only need a rebuild."),
    "unknown": ("Not assessed", "Portwright recognizes C++, .NET, Electron, Flutter, Rust, Go and Python apps. For other projects, inspect a built app folder."),
}


def check(target: str, app: str | None = None) -> dict:
    source = open_source(target)
    source.chosen = choice(source, app)
    if source.remote:
        # Not at the top: a web page cannot read release files, and its Python has no LZMA.
        from .downloads import look_inside, read_installers
        state = release_state(source.release)
        source.inside = look_inside(source, state)
        source.installers = read_installers(source, state)
        # An x64 installer beside a file labelled Arm64 says nothing about that file.
        useful = [item for item in source.installers if item["arch"] == "arm64" or item["arch"] and (not state["arm64"] or item["file"] in state["arm64"])]
        known = min(useful, key=lambda item: ("arm64", "x64", "x86").index(item["arch"]), default=None)
        if known and (not source.inside or known["arch"] == "arm64" != source.inside["arch"]):
            source.inside = {"file": known["file"], "program": known["program"], "arch": known["arch"], "certain": True, "made_with": "electron", "main": True}
    return check_source(source)


def choice(source, app):
    """The app path as the repository spells it."""
    if not app:
        return None
    path = posixpath.normpath(app.replace("\\", "/"))
    return next((name for name in source.files if name.casefold() == path.casefold()), path)


def _primary(technologies, files, inside=None):
    """Choose the technology that builds the app: what the release contains, or else how much of the code it owns."""
    made_with = (inside or {}).get("made_with")

    def weight(item):
        share = sum(bool(re.search(LANGUAGES[item["id"]], path, re.I)) for path in files) / max(len(files), 1)
        # A desktop shell is the app even when most of the code is its backend or engine.
        shell = 1.2 * (item["id"] == "electron" or item.get("shell", False))
        # Visual Studio and CMake files often describe the same C++ code. Prefer the one with detailed rules.
        # The download shows what people get. That counts for more than any guess from the source.
        released = 4 * (item["id"] == made_with) + 2 * item.get("shipped", False)
        # Of two descriptions of the same C++ code, the one that already targets Arm64 is in use.
        released += 0.1 * (item["id"] == "cmake" and bool(item["targets"]))
        return (released + share + shell + 0.2 * item["program"] + 0.1 * item["desktop"] + {"msbuild": 0.05, "cpp": -0.3}.get(item["id"], 0)
                - 0.05 * item["app"].count("/"))

    apps = [item for item in technologies if item["app"]]
    # A project that only runs from source is the answer when nothing here builds a program.
    apps = [item for item in apps if not item.get("fallback")] or apps
    return max(apps, key=weight) if apps else None


def _ships(release):
    """Whether the latest release has an Arm64 app. What a file contains counts for more than its name."""
    inside = release["inside"]
    if inside and inside["certain"] and inside["arch"] in ("arm64", "x64") and (inside["arch"] == "arm64" or release["state"] == "labelled"):
        return inside["arch"] == "arm64"
    return release["state"] == "labelled" or bool(release["store"] and release["store"]["arm64"])


def _route(primary, shared, release):
    if _ships(release):
        # The Arm64 files are there, but the installer may not install them.
        if any(item["state"] == "leaves-out-app" for item in release["installers"] or ()):
            return "setting"
        broken = any(name.lower().endswith(".exe") and "portable" not in name.lower() for name in release["arm64"]) and primary and any(item["code"] == "installer-loses-files" and item["level"] == "action" for item in primary["findings"])
        return "setting" if broken else "already-shipping"
    if primary is None:
        return "unknown"
    if release["preview"]:
        return "publish"
    # A Go build cannot link a C library for another processor, whatever its list of targets says.
    if primary["targets"] and not any(item["code"] == "module-without-arm64" for item in primary["findings"]):
        return "publish"
    blockers = {item["needs"] for item in primary["findings"] + shared if item["level"] == "blocker"}
    for route in ("runtime", "code", "dependency"):
        if route in blockers:
            return route
    changes = {item["needs"] for item in primary["findings"] if item["level"] == "action"}
    if "setting" in changes and "target" not in changes:
        return "setting"
    return "add-target"


def _released_installers(primary, release):
    """What the released installers show. That counts for more than what the version of electron-builder suggests."""
    known = release["installers"] or []
    broken = [item for item in known if item["state"] == "leaves-out-app"]
    suspected = next((item for item in primary["findings"] if item["code"] == "installer-loses-files"), None) if primary else None
    if not broken:
        # An installer without Arm64 in its name counts only when no other has it.
        for_arm = [item for item in known if item["file"] in release["arm64"]] or [item for item in known if item["state"] != "other"]
        if suspected and for_arm and all(item["state"] in ("arm64", "app") for item in for_arm):
            suspected.update(level="review", title=f"{suspected['title']}. The latest release does not have this problem")
        return []
    if suspected:
        primary["findings"].remove(suspected)
    names = ", ".join(item["file"] for item in broken)
    return [finding("installer-leaves-out-app", "action", f"The released installer leaves out {broken[0]['program']} on Arm PCs, and reports no error: {names}",
                    "Build it again with electron-builder 26.15.6 or later, and publish a new release. Older versions pack Arm64 files in a way that the installer cannot unpack. "
                    "https://github.com/electron-userland/electron-builder/issues/9983", suspected["evidence"] if suspected else (), "delivery")]


def check_source(source) -> dict:
    files = source_files(source)
    name = source.label.rstrip("/").replace("\\", "/").rsplit("/", 1)[-1]
    release = {**release_state(source.release), "inside": getattr(source, "inside", None), "installers": getattr(source, "installers", None), "store": None, "preview": getattr(source, "preview", None)}
    if source.remote and not _ships(release):
        release["store"] = store_listing(source)
    ships = _ships(release)
    chosen = getattr(source, "chosen", None)
    technologies = [item for item in (assess(source, files, name) for assess in FRAMEWORKS) if item]
    if not any(item["app"] for item in technologies) and len(files) < len(source.files):
        # Nothing outside folders such as demo or examples. The app may be in one of them.
        files = source.files
        technologies = [item for item in (assess(source, files, name) for assess in FRAMEWORKS) if item]
    source.checked = files
    primary = next((item for item in technologies if item["app"] == chosen), None) if chosen else _primary(technologies, files, release["inside"])
    inside = release["inside"]
    if inside and not inside["certain"] and primary and primary.get("shipped"):
        # The main program in the download is the one that this project builds.
        release["inside"] = {**inside, "certain": True}
        ships = _ships(release)
    if chosen and not primary:
        raise ValueError(f"{chosen} is not an app that Portwright recognizes. Use a project path from the report.")
    shared = []
    if primary:
        # An app that already ships Arm64 has solved its installer somehow.
        shared = [item for item in installer_findings(source, files) if not (ships and item["code"] == "installer-x64-rules")]
        shared += driver_findings(source, files) + driver_library_findings(source, files) + bundled_finding(source, files) + updater_findings(source, files, name, primary["id"])
        if not ships:
            shared += first_match_findings(source, name, {item["path"] for each in shared if each["code"] == "updater-without-arm64" for item in each["evidence"]})
        if primary["id"] in ("msbuild", "cmake", "cpp"):
            shared += vcpkg_findings(source, files)
        if not ships and not primary["targets"]:
            shared += download_findings(source, files, name, primary["id"])
            shared += release_findings(source, files, name)
    if release["state"] == "labelled" and not ships:
        shared.append(finding("wrong-label", "action", f"The download labelled Arm64 contains an x64 app: {release['inside']['file']}",
                              "Find out which build the release uses, and rename or replace this file. People with an Arm64 PC get an emulated app.", needs="delivery"))
    shared += _released_installers(primary, release)
    route = _route(primary, shared, release)
    if (ships or release["preview"]) and primary:
        # The release answers the question of whether a build exists, even if its target is set somewhere else.
        primary["findings"] = [item for item in primary["findings"] if not (item["level"] == "action" and item["needs"] in ("target", "setting"))]
        for item in [*primary["findings"], *shared]:
            if item["needs"] == "dependency" and item["level"] != "review":
                # The build found a way around this, or a feature fails without anyone noticing.
                item.update(level="review", fix=f"The {'release' if ships else 'pre-release'} has an Arm64 app, so this may be solved already. Test the feature that uses it. {item['fix']}")
    limits = ["Static check. Nothing was installed, built or run."]
    limits += getattr(source, "notes", [])
    if source.truncated:
        limits.append("GitHub returned a partial file list for this large repository.")
    if getattr(source, "skipped", 0):
        limits.append(f"{count(source.skipped, 'file')} could not be opened.")
    if source.submodules:
        limits.append(f"{count(len(source.submodules), 'Git submodule was', 'Git submodules were')} not checked: {', '.join(source.submodules[:3])}{' and more' if len(source.submodules) > 3 else ''}.")
    if source.outside:
        limits.append("A Directory.Build file in a parent folder also changes this build. Check the whole repository instead of one folder.")
    if release["state"] == "not-labelled" and not release["inside"] and not release["installers"]:
        limits.append("A download without Arm64 in its name can still contain Arm64 files; installers were not opened.")
    if release["installers"] is None and any(name.lower().endswith(".exe") for name in release["arm64"]):
        limits.append("The released installers were not opened. The command-line version of Portwright can do that.")
    if any(item["state"] == "arm64" for item in release["installers"] or ()):
        limits.append("The DLLs inside the released installer were not checked. Install the app and inspect its folder for that.")
    if primary:
        limits += primary["limits"]
    else:
        limits += [f"{path} is not plain JSON, so it was not read." for path in unread_manifests(source, files)[:3]]
    title, step = ROUTES[route]
    if release["state"] == "labelled" and route in ("unknown", "add-target"):
        route, step = "add-target", ROUTES["add-target"][1]
        title = "Build a real Arm64 version. The download labelled Arm64 contains an x64 app"
    if route == "already-shipping" and release["store"]:
        title = "Probably none. The Microsoft Store already has an Arm64 package"
        step = "Add the same Arm64 build to the GitHub release, so that people who download the app there get it too."
    elif route == "already-shipping" and release["inside"]:
        title = "Probably none. The latest release contains an Arm64 app"
        step = "Run `portwright inspect` on the unpacked download to check its other files. Then try the app on a Windows on Arm PC."
    if route == "publish" and release["state"] == "unknown":
        title, step = "None in the project. The source already targets Arm64", "Build that target, inspect the result, and check that the release includes it."
    if route == "publish" and any(item["code"] == "native-setting-unclear" for item in primary["findings"]):
        title, step = "Find out if the release uses the Arm64 setting it already has", "Build the release, then run `portwright inspect` on it. If the app is not Arm64, look at the items above."
    if route == "publish" and any(item["level"] != "review" for item in primary["findings"] + shared):
        title = "Finish the Arm64 build that the source already defines"
        step = "Fix the items above, build that target, inspect the result, then add it to the release."
    if route == "publish" and release["preview"]:
        title = f"Publish the Arm64 build. Pre-release {release['preview']['tag']} already has one"
        step = "Run `portwright inspect` on that download, try the app on a Windows on Arm PC, then include the same build in the next full release."
    if route == "setting" and any(item["code"] == "run-on-arm" for item in primary["findings"]):
        title, step = "Run it with Arm64 Python", "Install Arm64 Python on a Windows on Arm PC, install the packages in a new virtual environment, and start the app."
    if route == "setting" and ships:
        sure = any(item["code"] == "installer-leaves-out-app" for item in shared)
        title = f"Fix the Arm64 installer. It {'leaves' if sure else 'can leave'} out the app itself"
        step = "Make the change above, build the installer again, and check that the installed app starts."
    changes = updates((primary["findings"] if primary else []) + shared)
    if route in ("add-target", "setting") and changes:
        title += f", and change {count(len(changes), 'package')}"
    review = sum(item["level"] == "review" for item in (primary["findings"] if primary else []) + shared)
    if route in ("add-target", "setting") and review:
        step = "Look through the items to review, then: " + step[0].lower() + step[1:]
    return {
        "schema_version": 2, "target": source.label, "revision": source.revision, "release": release,
        "route": route, "smallest_change": title, "next_step": step,
        "app": {key: primary[key] for key in ("id", "name", "support", "app")} if primary else None,
        "other_apps": [path for path in primary["projects"] if path != primary["app"]] if primary else [],
        "technologies": technologies, "findings": sorted((primary["findings"] if primary else []) + shared,
                                                         key=lambda item: ("blocker", "action", "review").index(item["level"])),
        "targets": primary["targets"] if primary else [], "limits": limits,
    }


def visible(line: str) -> str:
    """Project text must not be able to control the terminal."""
    return re.sub(r"[\x00-\x08\x0a-\x1f\x7f-\x9f]", lambda match: f"\\x{ord(match[0]):02x}", line)


def _place(item):
    return item["path"] + (f":{item['line']}" if item.get("line") else "")


def render_check(report: dict) -> str:
    release = report["release"]
    lines = [f"PORTWRIGHT CHECK {report['target']}", "", f"Smallest likely change: {report['smallest_change']}", ""]
    if report["app"]:
        support = {"preview": " (preview support)", "recognized": " (recognized only)"}.get(report["app"]["support"], "")
        lines.append(f"App       {report['app']['name']}{support}: {report['app']['app']}")
        if report["other_apps"]:
            more = report["other_apps"]
            lines.append(f"Other     {', '.join(more[:3])}{f' and {len(more) - 3} more' if len(more) > 3 else ''} (choose with --app)")
        others = [item["name"] + (" that targets Arm64" if item["targets"] else "") for item in report["technologies"] if item["id"] != report["app"]["id"]]
        if others:
            lines.append(f"Also uses {', '.join(others)}")
    elif report["technologies"]:
        lines.append(f"Found     {', '.join(item['name'] for item in report['technologies'])}, but no Windows app project")
    if report["revision"]:
        lines.append(f"Source    {report['revision'][:12]}")
    names = {"labelled": f"{release['tag']}: {', '.join(release['arm64'][:3])}",
             "not-labelled": f"{release['tag']}: {count(len(release['windows']), 'Windows download')}, none labelled Arm64",
             "no-windows-download": f"{release['tag']}: no Windows download", "no-release": "none on GitHub", "unknown": "not checked"}
    lines.append(f"Release   {names[release['state']]}")
    if release["inside"]:
        inside = release["inside"]
        program = inside["program"].rsplit("/", 1)[-1]
        lines.append(f"Contains  {label(inside['arch'])} app{f' {program}' if program and program != inside['file'] else ''} in {inside['file']}")
    words = {"leaves-out-app": "leaves out the app on Arm PCs", "arm64": "contains the Arm64 app", "other": "has no Arm64 app", "app": "contains the app, but its processor could not be read", "unknown": "contents unknown"}
    for item in release["installers"] or ():
        lines.append(f"Installer {item['file']}: {words[item['state']]}")
    if release["preview"]:
        lines.append(f"Preview   {release['preview']['tag']}: {', '.join(release['preview']['arm64'][:3])}")
    if release["store"]:
        lines.append(f"Store     {release['store']['title']}: {'has an' if release['store']['arm64'] else 'no'} Arm64 package")

    def section(title, items):
        if items:
            lines.extend(["", title])
        for item in items[:8]:
            where = item["evidence"]
            lines.append(f"- {item['title']}" + (f" ({_place(where[0])}" + (f" and {len(where) - 1} more" if len(where) > 1 else "") + ")" if where else ""))
            if item["fix"]:
                lines.append(f"  {item['fix']}")
        if len(items) > 8:
            lines.append(f"- and {len(items) - 8} more; use --json for the full list")

    if report["targets"]:
        lines.extend(["", "Arm64 targets in the source"])
        lines.extend(f"- {_place(item)}  {item['excerpt']}" for item in report["targets"][:4])
        if len(report["targets"]) > 4:
            lines.append(f"- and {len(report['targets']) - 4} more")
    for title, level in (("Fix first", "blocker"), ("Change", "action"), ("Review", "review")):
        section(title, [item for item in report["findings"] if item["level"] == level])
    lines.extend(["", f"Next: {report['next_step']}", "", "Limits:"])
    lines.extend(f"- {item}" for item in report["limits"])
    return "\n".join(map(visible, lines)) + "\n"
