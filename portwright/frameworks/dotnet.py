"""C#, Visual Basic and F# projects: .NET Framework and modern .NET."""

import posixpath
import re

from ..pe import manifest_opts_in
from .common import (HELPER, NOT_AN_APP, SCRIPTS, THIRD_PARTY, at, choose, finding, imported, likeness, node_at, read_xml, script_lines,
                     simple, technology)

PROJECT = re.compile(r"\.(cs|vb|fs)proj$", re.I)
NATIVE_ARM = "https://devblogs.microsoft.com/visualstudio/how-to-run-net-apps-natively-on-arm64-devices/"
MSBUILD_BUG = "https://github.com/dotnet/msbuild/issues/15543"
WINDOWS_ARM = re.compile(r"(?<![a-z0-9])win[\d.]*-arm64(?![a-z0-9])", re.I)
CHECKED = "24 December 2026"
# First version whose package contains Windows Arm64 files. None: the newest version had none.
# Read from the packages themselves on the date above.
NATIVE_PACKAGES = {
    "stub.system.data.sqlite.core.netframework": None, "stub.system.data.sqlite.core.netstandard": None,
    "system.data.sqlite.core": None, "system.data.sqlite": "2.0.1", "sqlitepclraw.lib.e_sqlite3": "2.0.0", "skiasharp.nativeassets.win32": "2.88.0",
    "cefsharp.common.netcore": "93.1.111", "cefsharp.wpf.netcore": "93.1.111", "cefsharp.winforms.netcore": "93.1.111",
    "cefsharp.common": "152.0.60", "cefsharp.wpf": "152.0.60", "cefsharp.winforms": "152.0.60",
    "videolan.libvlc.windows": "3.0.23.1", "opencvsharp4.runtime.win": None, "opencvsharp4.windows": None,
    "emgu.cv.runtime.windows": "4.6.0.5131", "tesseract": None, "libgit2sharp.nativebinaries": "2.0.315",
    "microsoft.ml.onnxruntime": "1.7.0", "microsoft.ml.onnxruntime.directml": "1.8.0", "microsoft.ml.onnxruntime.gpu": None,
    "microsoft.ml.onnxruntime.gpu.windows": None, "whisper.net.runtime": "1.4.0", "sharpsvn": "1.14001.54",
    "scintilla5.net": "6.0.1", "microsoft.data.sqlclient.sni": "5.1.0", "microsoft.data.sqlclient.sni.runtime": "2.0.0",
}
NOTES = {"system.data.sqlite": " Version 2 also needs a native SQLite package, such as SourceGear.sqlite3."}


def _runtime(name):
    """Split a target such as net48, v4.7.2 or net9.0-windows into its family and version."""
    name = name.lower()
    match = re.match(r"v(\d+(?:\.\d+)*)$", name)
    if match:
        version = tuple(map(int, match[1].split(".")))
        return ("framework" if version < (5,) else "modern"), version
    match = re.match(r"net(\d{2,3})(?![\d.])", name)
    if match:
        return "framework", tuple(map(int, match[1]))
    match = re.match(r"net(?:coreapp)?(\d+\.\d+)", name)
    if match:
        version = tuple(map(int, match[1].split(".")))
        return ("modern" if version >= (5,) else "core"), version
    return ("uwp" if name.startswith("uap") else "other"), ()


class Project:
    """Literal properties of one project and the files it imports. MSBuild is not evaluated."""

    def __init__(self, source, path, shared, files=()):
        self.path = path
        self.values = {}
        self.packages = []
        self.sdk = ""
        folder = path.rpartition("/")[0]
        parents = [folder]
        while folder:
            folder = folder.rpartition("/")[0]
            parents.append(folder)
        inherited = [f"{parent}/{name}".lstrip("/") for parent in parents for name in ("Directory.Build.props", "Directory.Build.targets")]
        for name in dict.fromkeys([path, *(item for item in inherited if item in shared), *imported(source, files, path)]):
            root = read_xml(source, name)
            if root:
                self._load(source, name, root)

    def _load(self, source, name, root):
        if name == self.path:
            self.sdk = root.get("Sdk") or next((item.get("Name") if item.name == "Sdk" else item.get("Sdk") for item in root.children
                                                if item.name == "Sdk" or item.name == "Import" and item.get("Sdk")), "")
        for group in root.children:
            for item in group.children:
                if group.name == "PropertyGroup" and item.text.strip():
                    condition = f"{group.get('Condition')} {item.get('Condition')}".strip()
                    self.values.setdefault(item.name.lower(), []).append((item.text.strip(), condition, node_at(source, name, item)))
                elif group.name == "ItemGroup" and item.name == "PackageReference" and (item.get("Include") or item.get("Update")):
                    version = item.get("Version") or item.get("VersionOverride") or item.value("Version")
                    self.packages.append((item.get("Include") or item.get("Update"), version, item.get("Condition") or group.get("Condition"),
                                          node_at(source, name, item)))

    def all(self, name):
        return self.values.get(name.lower(), [])

    def text(self, name):
        """The first literal value, following one simple $(Property) reference."""
        for value, _, _ in self.all(name):
            match = re.fullmatch(r"\$\((\w+)\)", value)
            return next((item for item, _, _ in self.all(match[1])), value) if match else value
        return ""

    def on(self, name):
        return self.text(name).lower() == "true"

    @property
    def frameworks(self):
        found = []
        for name in ("TargetFrameworks", "TargetFramework", "TargetFrameworkVersion"):
            for value, _, _ in self.all(name):
                for part in value.split(";"):
                    match = re.fullmatch(r"\$\((\w+)\)", part.strip())
                    found += self.text(match[1]).split(";") if match else [part.strip()]
        return [item for item in dict.fromkeys(found) if item]

    @property
    def family(self):
        """modern, uwp, framework (4.x), or outdated: a runtime that Windows has no Arm64 version of."""
        runtimes = [_runtime(name) for name in self.frameworks]
        names = {name for name, _ in runtimes}
        if self.text("TargetPlatformIdentifier").upper() == "UAP" or names == {"uwp"}:
            return "uwp"
        if "modern" in names:
            return "modern"
        if any(name == "framework" and version >= (4,) for name, version in runtimes):
            return "framework"
        if names & {"framework", "core"}:
            return "outdated"
        return "modern" if self.sdk else "framework"

    @property
    def for_windows(self):
        return any("-windows" in name.lower() for name in self.frameworks) or self.family in ("uwp", "framework") or any(
            map(self.on, ("UseWPF", "UseWindowsForms", "UseWinUI")))

    @property
    def app(self):
        kinds = {value.lower() for value, _, _ in self.all("OutputType")}
        return bool(kinds & {"exe", "winexe", "appcontainerexe"}) or "Sdk.Web" in self.sdk

    @property
    def desktop(self):
        kinds = {value.lower() for value, _, _ in self.all("OutputType")}
        return bool(kinds & {"winexe", "appcontainerexe"}) or any(map(self.on, ("UseWPF", "UseWindowsForms", "UseWinUI", "UseMaui")))

    def first(self, *names):
        return [where for name in names for _, _, where in self.all(name)][:1]


def _version(value):
    match = re.match(r"\s*\[?\(?(\d+(?:\.\d+)*)", value or "")
    return tuple(int(part) for part in match[1].split(".")) if match else None


def _packages(source, files, projects):
    found = {}
    for project in projects:
        for package, version, condition, where in project.packages:
            old = found.get(package.lower())
            if old is None or (not old[1] and version):
                found[package.lower()] = (package, version, condition, where)
    for path in files:
        name = path.rsplit("/", 1)[-1].lower()
        root = read_xml(source, path) if name in ("packages.config", "directory.packages.props") else None
        for node in root.iter() if root else ():
            package = node.get("id") if node.name == "package" else node.get("Include") if node.name == "PackageVersion" else ""
            # A central version list may name packages that nothing uses.
            if package and (node.name == "package" and not NOT_AN_APP.search(path) or package.lower() in found and not found[package.lower()][1]):
                found[package.lower()] = (package, node.get("version") or node.get("Version"), None, node_at(source, path, node))
    return found


def _package_findings(packages):
    result = []
    for key, (package, version, condition, where) in sorted(packages.items()):
        named = re.search(r"(?<![a-z0-9])(x64|x86_64|x86|win64)(?![a-z0-9])", key)
        if key in NATIVE_PACKAGES:
            first, current = NATIVE_PACKAGES[key], _version(version)
            if first is None:
                result.append(finding("package-without-arm64", "blocker", f"{package} has no Windows Arm64 files",
                                      f"The newest version had none when checked on {CHECKED}. Find a replacement, build it yourself, or ask its maintainers.",
                                      [where], "dependency"))
            elif current and current < _version(first):
                result.append(finding("package-too-old", "blocker", f"{package} {version} has no Windows Arm64 files",
                                      f"Update it to {first} or later.{NOTES.get(key, '')}", [where], "dependency"))
        elif named and "arm64" not in key and re.sub(r"x64|x86_64|x86|win64", "arm64", key) not in packages:
            result.append(finding("x64-only-package", "review" if condition else "blocker", f"{package} is named for {named[1]} only",
                                  "Look for an Arm64 or AnyCPU version of the same package.", [where], "dependency"))
    return result


def applies_to_anycpu(condition):
    """Whether a property group is used by the AnyCPU build."""
    return "$(Platform)" not in condition or bool(re.search(r"any ?cpu", condition, re.I))


def pinned(project):
    """The one processor that every build of a project targets, with its evidence."""
    found = project.all("PlatformTarget")
    values = {value.lower() for value, _, _ in found}
    if not values or values & {"anycpu", "arm64"} or any("$(" in value for value in values):
        return "", []
    platforms = project.text("Platforms")
    has_anycpu = re.search(r"any ?cpu", platforms, re.I) if platforms else project.sdk or any(
        re.search(r"any ?cpu", condition, re.I) for items in project.values.values() for _, condition, _ in items)
    if has_anycpu and not any(applies_to_anycpu(condition) for _, condition, _ in found):
        # Only the extra x64 or x86 configurations name a processor.
        return "", []
    return found[0][0], [where for _, _, where in found]


def manifest_path(project, files):
    """The app's own manifest. Windows ignores case in file names, so project files often differ from the real name."""
    name = project.text("ApplicationManifest").replace("\\", "/")
    name = re.sub(r"^\$\((MSBuildThisFileDirectory|MSBuildProjectDirectory|ProjectDir)\)/?", "", name)
    path = posixpath.normpath(posixpath.join(posixpath.dirname(project.path), name)).casefold()
    return next((item for item in files if item.casefold() == path), "") if name else ""


def breaks_native_setting(manifest):
    """Some Visual Studio versions move this form of windowsSettings to a namespace that Windows ignores."""
    return bool(re.search(r"<windowsSettings\s*>", re.sub(r"<!--.*?(-->|\Z)", "", manifest, flags=re.S)))


def _solution_without_anycpu(source, files, main):
    """Solutions decide which build is released. The native setting only works in an AnyCPU build."""
    found, processors = [], set()
    for path in (path for path in files if path.lower().endswith(".sln") and not NOT_AN_APP.search(path)):
        text, folder = source.read(path), posixpath.dirname(path)
        entries = re.findall(r'^Project\("[^"\n]*"\)[ \t]*=[ \t]*"[^"\n]*",[ \t]*"([^"\n]*)",[ \t]*"(\{[^"\n]*\})"', text, re.M)
        identifier = next((name for item, name in entries
                           if posixpath.normpath(posixpath.join(folder, item.replace("\\", "/"))).casefold() == main.path.casefold()), None)
        builds = [] if not identifier else [
            (match[1].strip(), match[0]) for match in re.finditer(re.escape(identifier) + r"\.[^=\n]+\.Build\.0[ \t]*=[ \t]*[^|\n]+\|([^\n]+)", text, re.I)]
        if any(re.fullmatch(r"any ?cpu", platform, re.I) for platform, _ in builds):
            return []
        if builds:
            found.append(at(path, text, builds[-1][1]))
            processors |= {platform for platform, _ in builds}
    if not found:
        return []
    return [finding("solution-without-anycpu", "action", f"The solution builds this app only for {' and '.join(sorted(processors))}",
                    "The native setting needs an AnyCPU build. Build the app and its own .NET libraries as AnyCPU for the release, "
                    "or add an ARM64 platform with PlatformTarget set to ARM64.", found, "target")]


def _framework(source, files, main):
    """Whether Windows starts this .NET Framework 4 app as Arm64, and what to change if not."""
    targets = [where for value, _, where in main.all("PlatformTarget") if value.lower() == "arm64"]
    if targets:
        return targets, []
    path = manifest_path(main, set(files))
    manifest = source.read(path) if path else ""
    if manifest_opts_in(manifest):
        targets.append(at(path, manifest, "supportedArchitectures"))
    setting = [where for value, _, where in main.all("PreferNativeArm64") if value.lower() == "true"]
    if not targets and "supportedArchitectures" in re.sub(r"<!--.*?(-->|\Z)", "", manifest, flags=re.S):
        return [], [finding("native-setting-ignored", "action", "This app's manifest names architectures in a way that does not turn on Arm64",
                            f"Put supportedArchitectures, with the value amd64 arm64, directly inside windowsSettings. {NATIVE_ARM}",
                            [at(path, manifest, "supportedArchitectures")], "setting")]
    if setting and not targets and breaks_native_setting(manifest):
        return [], [finding("native-setting-ignored", "action", "This app's manifest can cancel its native Arm64 setting",
                            "Some Visual Studio versions write PreferNativeArm64 where Windows ignores it, and the app stays emulated. "
                            f"Put supportedArchitectures in the manifest instead. `portwright suggest` can write this. {MSBUILD_BUG}",
                            [*setting, at(path, manifest, "<windowsSettings")], "setting")]
    choices = [(value.lower(), where) for value, condition, where in main.all("Prefer32Bit") if applies_to_anycpu(condition)]
    forced = [where for value, where in choices if value == "true"]
    if setting and not targets and forced:
        return [], [finding("native-setting-conflict", "action", "PreferNativeArm64 and Prefer32Bit cannot both be on",
                            "Set Prefer32Bit to false. The build stops with MSB9902 until then.", [*forced, *setting], "setting")]
    targets += setting
    processor, pins = pinned(main)
    if targets and pins:
        return [], [finding("native-setting-conflict", "action", f"The app is built only for {processor}, so its native Arm64 setting has no effect",
                            "Set PlatformTarget to AnyCPU.", [*pins, *targets], "setting")]
    if targets:
        # The setting is on. It still has to be in the build that people get.
        missing = _solution_without_anycpu(source, files, main)
        return ([] if missing else targets), missing
    # Classic projects build a 32-bit app unless told otherwise. SDK-style projects do not.
    changes = [f"PlatformTarget from {processor} to AnyCPU"] if pins else []
    if pins or forced or not choices and not main.sdk:
        changes.append("Prefer32Bit to false")
    if manifest:
        fix = (f"Set {' and '.join(changes)}, then add" if changes else "Add") + " supportedArchitectures to the app's manifest."
    else:
        fix = f"Set {', '.join([*changes, 'PreferNativeArm64 to true'])}."
    where = pins or [where for _, where in choices][:1] or [
        where for _, condition, where in main.all("PlatformTarget") if applies_to_anycpu(condition)][:1] or main.first(
        "TargetFrameworkVersion", "TargetFramework", "TargetFrameworks") or main.first("OutputType")
    return [], [finding("prefer-native-arm64", "action", "Windows on Arm runs this .NET Framework app through emulation by default",
                        f"{fix}{'' if pins else ' `portwright suggest` can write this.'} It takes effect on Windows 11 24H2 or later. "
                        + ("The app also becomes 64-bit on x64 PCs, so test it there too. " if changes and processor.lower() != "x64" else "x64 PCs run the app as before. ")
                        + NATIVE_ARM, where, "setting"), *_solution_without_anycpu(source, files, main)]


def _modern(source, files, main):
    targets = []
    for name in ("RuntimeIdentifiers", "RuntimeIdentifier"):
        for value, _, where in main.all(name):
            if WINDOWS_ARM.search(value) or main.for_windows and re.search(r"\$\([\w.]+\)-arm64", value, re.I):
                targets.append(where)
    if main.for_windows:
        targets += [where for name in ("Platforms", "PlatformTarget") for value, _, where in main.all(name) if re.search(r"(?<![a-z0-9])arm64(?![a-z0-9])", value, re.I)]
    scripted = script_lines(source, files, re.compile(WINDOWS_ARM.pattern + r"|/?p(latform|roperty:Platform)=\"?ARM64", re.I))
    targets += [item for item in scripted if not NOT_AN_APP.search(item["path"].rsplit("/", 1)[-1])]
    if targets:
        return targets, []
    if main.family == "uwp":
        return [], [finding("add-arm64-platform", "action", f"{main.path.rsplit('/', 1)[-1]} has no ARM64 platform",
                            "In Visual Studio, open Configuration Manager, add the ARM64 platform and copy settings from x64.",
                            main.first("PlatformTarget", "OutputType"), "target")]
    _, pins = pinned(main)
    identifiers = [where for name in ("RuntimeIdentifiers", "RuntimeIdentifier") for _, _, where in main.all(name)]
    published = script_lines(source, files, re.compile(r"(?<![\w-])win(7|10|11)?-x(64|86)\b", re.I))
    where = (identifiers + published + pins)[:4] or main.first("TargetFramework", "TargetFrameworks") or main.first("OutputType")
    fix = "Publish the app for win-arm64 as well, for example: dotnet publish -r win-arm64."
    if pins:
        fix = "Remove the PlatformTarget pin, or add ARM64 to the platforms. " + fix
    return [], [finding("add-win-arm64", "action", "No win-arm64 build was found", fix, where, "target")]


def _published(source, files):
    """Build script lines that publish something, to see which project ships."""
    lines = []
    for path in files:
        if SCRIPTS.search(path):
            lines += [line.lower() for line in source.read(path).splitlines() if re.search(r"publish|msbuild|dotnet build", line, re.I)]
    return "\n".join(lines[:2000])


def assess(source, files, repository_name=""):
    paths = [path for path in files if PROJECT.search(path)][:200]
    if not paths:
        return None
    shared = {path for path in files if path.rsplit("/", 1)[-1] in ("Directory.Build.props", "Directory.Build.targets")}
    packages_files = [path for path in files if path.rsplit("/", 1)[-1].lower() in ("packages.config", "directory.packages.props")]
    source.prefetch([*paths, *shared, *packages_files, *(path for path in files if SCRIPTS.search(path))])
    projects = [Project(source, path, shared, files) for path in paths]
    own = [item for item in projects if not NOT_AN_APP.search(item.path) and not THIRD_PARTY.search(item.path)]
    apps = [item for item in own if item.app] + [item for item in projects if item.app and item.path == getattr(source, "chosen", None)]
    if not apps:
        return technology("dotnet", ".NET", "supported", paths, app=None)
    apps = [item for item in apps if not item.frameworks or not all(re.search(r"-(android|ios|maccatalyst|macos|tvos|browser)", name, re.I)
                                                                    for name in item.frameworks)] or apps
    published, wanted = _published(source, files), simple(repository_name)

    def score(item):
        name = item.path.rsplit("/", 1)[-1].lower()
        stem = name.rsplit(".", 1)[0]
        like = likeness(wanted, {simple(stem), simple(item.text("AssemblyName"))})
        return item.desktop, name in published, like == 1, not HELPER.search(stem), like, -item.path.count("/")

    main = choose(source, apps, lambda item: item.path, score)
    label = "UWP" if main.family == "uwp" else next((text for name, text in (("UseWPF", "WPF"), ("UseWindowsForms", "Windows Forms"), ("UseWinUI", "WinUI")) if main.on(name)), "")
    title = ".NET Framework" if main.family == "framework" or main.family == "outdated" and "core" not in {_runtime(name)[0] for name in main.frameworks} else ".NET"
    details = ", ".join(filter(None, (label, *main.frameworks[:3])))
    if main.family == "outdated":
        kind, version = next(item for item in map(_runtime, main.frameworks) if item[0] in ("framework", "core"))
        old = f".NET {'Framework' if kind == 'framework' else 'Core'} {'.'.join(map(str, version))}"
        targets, findings = [], [finding("outdated-runtime", "blocker", f"{old} has no Windows Arm64 version",
                                         "Move the app to .NET Framework 4.x or a supported .NET version first.",
                                         main.first("TargetFramework", "TargetFrameworks", "TargetFrameworkVersion"), "runtime")]
    elif main.family == "framework":
        targets, findings = _framework(source, files, main)
    else:
        targets, findings = _modern(source, files, main)
    for item in own:
        processor, pins = pinned(item)
        if pins and item is not main:
            findings.append(finding("pinned-library", "review", f"{item.path.rsplit('/', 1)[-1]} is built only for {processor}",
                                    "An Arm64 .NET app cannot load it if it is a library. Build it as AnyCPU unless it needs one processor.",
                                    pins[:2], "target"))
    findings += _package_findings(_packages(source, files, own))
    return technology("dotnet", f"{title} ({details})" if details else title, "supported", [main.path, *(item.path for item in apps if item is not main)],
                      targets, findings, app=main.path, desktop=main.desktop, program=True)
