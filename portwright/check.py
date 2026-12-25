"""Work out the smallest change that would give a Windows app a native Arm64 build. Nothing is built or run."""

import posixpath
import re

from .frameworks import cpp, dotnet, electron, python, rust
from .frameworks.common import bundled_finding, count, download_findings, driver_findings, installer_findings, source_files
from .sources import open_source, release_state

FRAMEWORKS = (electron.assess, dotnet.assess, cpp.assess_msbuild, cpp.assess_cmake, rust.assess, python.assess)
LANGUAGES = {
    "electron": r"\.([cm]?[jt]sx?|vue|svelte)$", "dotnet": r"\.(cs|vb|fs|xaml)$", "msbuild": r"\.(c|cc|cpp|cxx|h|hpp|rc)$",
    "cmake": r"\.(c|cc|cpp|cxx|h|hpp|qml|ui)$", "rust": r"\.rs$", "python": r"\.pyw?$",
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
    "unknown": ("Not assessed", "Portwright recognizes C++, .NET, Electron, Rust and packaged Python apps. For other projects, inspect a built app folder."),
}


def check(target: str, app: str | None = None) -> dict:
    source = open_source(target)
    source.chosen = choice(source, app)
    return check_source(source)


def choice(source, app):
    """The app path as the repository spells it."""
    if not app:
        return None
    path = posixpath.normpath(app.replace("\\", "/"))
    return next((name for name in source.files if name.casefold() == path.casefold()), path)


def _primary(technologies, files):
    """Choose the technology that builds the app, judged by how much of the code it owns."""
    def weight(item):
        share = sum(bool(re.search(LANGUAGES[item["id"]], path, re.I)) for path in files) / max(len(files), 1)
        # A desktop shell is the app even when most of the code is its backend or engine.
        shell = 1.2 * (item["id"] == "electron" or item["name"].startswith("Tauri"))
        # Visual Studio and CMake files often describe the same C++ code. Prefer the one with detailed rules.
        return (share + shell + 0.2 * item["program"] + 0.1 * item["desktop"] + (0.05 if item["id"] == "msbuild" else 0)
                - 0.05 * item["app"].count("/"))

    apps = [item for item in technologies if item["app"]]
    return max(apps, key=weight) if apps else None


def _route(primary, shared, release):
    if release["state"] == "labelled":
        return "already-shipping"
    if primary is None:
        return "unknown"
    if primary["targets"]:
        return "publish"
    blockers = {item["needs"] for item in primary["findings"] + shared if item["level"] == "blocker"}
    for route in ("runtime", "code", "dependency"):
        if route in blockers:
            return route
    changes = {item["needs"] for item in primary["findings"] if item["level"] == "action"}
    if "setting" in changes and "target" not in changes:
        return "setting"
    return "add-target"


def check_source(source) -> dict:
    files = source_files(source)
    name = source.label.rstrip("/").replace("\\", "/").rsplit("/", 1)[-1]
    release = release_state(source.release)
    chosen = getattr(source, "chosen", None)
    technologies = [item for item in (assess(source, files, name) for assess in FRAMEWORKS) if item]
    if not any(item["app"] for item in technologies) and len(files) < len(source.files):
        # Nothing outside folders such as demo or examples. The app may be in one of them.
        files = source.files
        technologies = [item for item in (assess(source, files, name) for assess in FRAMEWORKS) if item]
    source.checked = files
    primary = next((item for item in technologies if item["app"] == chosen), None) if chosen else _primary(technologies, files)
    if chosen and not primary:
        raise ValueError(f"{chosen} is not an app that Portwright recognizes. Use a project path from the report.")
    shared = []
    if primary:
        shared = installer_findings(source, files) + driver_findings(source, files) + bundled_finding(source, files)
        if release["state"] != "labelled" and not primary["targets"]:
            shared += download_findings(source, files, name)
    route = _route(primary, shared, release)
    if route == "already-shipping" and primary:
        # The release answers the question of whether a build exists, even if its target is set somewhere else.
        primary["findings"] = [item for item in primary["findings"] if not (item["level"] == "action" and item["needs"] in ("target", "setting"))]
    limits = ["Static check. Nothing was installed, built or run."]
    if source.truncated:
        limits.append("GitHub returned a partial file list for this large repository.")
    if getattr(source, "skipped", 0):
        limits.append(f"{count(source.skipped, 'file')} could not be opened.")
    if source.submodules:
        limits.append(f"{count(len(source.submodules), 'Git submodule was', 'Git submodules were')} not checked: {', '.join(source.submodules[:3])}{' and more' if len(source.submodules) > 3 else ''}.")
    if source.outside:
        limits.append("A Directory.Build file in a parent folder also changes this build. Check the whole repository instead of one folder.")
    if release["state"] == "not-labelled":
        limits.append("A download without Arm64 in its name can still contain Arm64 files; installers were not opened.")
    if primary:
        limits += primary["limits"]
    title, step = ROUTES[route]
    if route == "publish" and release["state"] == "unknown":
        title, step = "None in the project. The source already targets Arm64", "Build that target, inspect the result, and check that the release includes it."
    if route == "publish" and any(item["code"] == "native-setting-unclear" for item in primary["findings"]):
        title, step = "Find out if the release uses the Arm64 setting it already has", "Build the release, then run `portwright inspect` on it. If the app is not Arm64, look at the items above."
    if route == "publish" and any(item["level"] != "review" for item in primary["findings"] + shared):
        title = "Finish the Arm64 build that the source already defines"
        step = "Fix the items above, build that target, inspect the result, then add it to the release."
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
        preview = " (preview support)" if report["app"]["support"] == "preview" else ""
        lines.append(f"App       {report['app']['name']}{preview}: {report['app']['app']}")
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
             "no-windows-download": f"{release['tag']}: no Windows download", "unknown": "not checked"}
    lines.append(f"Release   {names[release['state']]}")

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
