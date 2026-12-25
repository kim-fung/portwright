"""C#, Visual Basic and F# projects: .NET Framework and modern .NET."""

import re
import xml.etree.ElementTree as ET

from .common import THIRD_PARTY, at, evidence, finding, imported, script_lines, technology

PROJECT = re.compile(r"\.(cs|vb|fs)proj$", re.I)
NOT_AN_APP = re.compile(r"(^|[/._-])(unit)?(tests?|testing|benchmarks?|samples?|demo|examples?|playground|installer|setup|build|updater)([/._-]|proj|$)", re.I)
NATIVE_ARM = "https://devblogs.microsoft.com/visualstudio/how-to-run-net-apps-natively-on-arm64-devices/"
CHECKED = "24 December 2026"
# First version whose package contains Windows Arm64 files. None: the newest version had none.
# Read from the packages themselves on the date above.
NATIVE_PACKAGES = {
    "stub.system.data.sqlite.core.netframework": None, "stub.system.data.sqlite.core.netstandard": None,
    "system.data.sqlite.core": None, "sqlitepclraw.lib.e_sqlite3": "2.0.0", "skiasharp.nativeassets.win32": "2.88.0",
    "cefsharp.common.netcore": "93.1.111", "cefsharp.wpf.netcore": "93.1.111", "cefsharp.winforms.netcore": "93.1.111",
    "videolan.libvlc.windows": "3.0.23.1", "opencvsharp4.runtime.win": None, "opencvsharp4.windows": None,
    "emgu.cv.runtime.windows": "4.6.0.5131", "tesseract": None, "libgit2sharp.nativebinaries": "2.0.315",
    "microsoft.ml.onnxruntime": "1.7.0", "microsoft.ml.onnxruntime.directml": "1.8.0", "microsoft.ml.onnxruntime.gpu": None,
    "microsoft.ml.onnxruntime.gpu.windows": None, "whisper.net.runtime": "1.4.0", "sharpsvn": "1.14001.54",
    "scintilla5.net": "6.0.1", "microsoft.data.sqlclient.sni": "5.1.0", "microsoft.data.sqlclient.sni.runtime": "2.0.0",
}


def _name(element):
    return element.tag.rsplit("}", 1)[-1]


class Project:
    """Literal properties of one project and the Directory.Build files above it. MSBuild is not evaluated."""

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
        for name in dict.fromkeys([path, *(item for item in inherited if item in shared), *imported(source, files, path, source.read(path))]):
            self._load(source, name, name == path)

    def _load(self, source, name, own):
        text = source.read(name)
        if "<!DOCTYPE" in text or "<!ENTITY" in text:
            return
        try:
            root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text))
        except ET.ParseError:
            return
        if own:
            self.sdk = root.get("Sdk") or next((item.get("Name") or item.get("Sdk") or "" for item in root.iter() if _name(item) in ("Sdk", "Import") and (item.get("Sdk") or _name(item) == "Sdk")), "")
        for group in root:
            if _name(group) == "PropertyGroup":
                for item in group:
                    value = (item.text or "").strip()
                    if value:
                        offset = text.find(f"<{_name(item)}")
                        while offset >= 0 and value not in text[offset:offset + len(value) + 400].split("</", 1)[0]:
                            offset = text.find(f"<{_name(item)}", offset + 1)
                        number = text.count("\n", 0, max(offset, 0)) + 1
                        where = evidence(name, number, text.splitlines()[number - 1])
                        condition = f"{group.get('Condition') or ''} {item.get('Condition') or ''}".strip()
                        self.values.setdefault(_name(item).lower(), []).append((value, condition, where))
            elif _name(group) == "ItemGroup":
                for item in group:
                    if _name(item) in ("PackageReference", "PackageVersion") and (item.get("Include") or item.get("Update")):
                        package = item.get("Include") or item.get("Update")
                        version = item.get("Version") or item.get("VersionOverride") or next((child.text for child in item if _name(child) == "Version"), None)
                        self.packages.append((package, version, item.get("Condition") or group.get("Condition"), at(name, text, package)))

    def all(self, name):
        return self.values.get(name.lower(), [])

    def text(self, name):
        """The first literal value, following one simple $(Property) reference."""
        for value, _, _ in self.all(name):
            match = re.fullmatch(r"\$\((\w+)\)", value)
            if match:
                value = next((item for item, _, _ in self.all(match[1])), value)
            return value
        return ""

    @property
    def frameworks(self):
        values = [value for name in ("TargetFrameworks", "TargetFramework", "TargetFrameworkVersion") for value, _, _ in self.all(name)]
        found = []
        for value in values:
            for part in value.split(";"):
                match = re.fullmatch(r"\$\((\w+)\)", part.strip())
                found += self.text(match[1]).split(";") if match else [part.strip()]
        return [item for item in dict.fromkeys(found) if item]

    @property
    def modern(self):
        return any(re.match(r"net(coreapp|standard|[5-9]|\d\d)[\d.]*", item) and not re.match(r"net4", item) for item in self.frameworks)

    @property
    def framework(self):
        return any(re.match(r"net4|v[234]", item) for item in self.frameworks)

    @property
    def app(self):
        kinds = {value.lower() for value, _, _ in self.all("OutputType")}
        return bool(kinds & {"exe", "winexe", "appcontainerexe"}) or "Sdk.Web" in self.sdk

    @property
    def desktop(self):
        return "winexe" in {value.lower() for value, _, _ in self.all("OutputType")} or any(
            self.text(name).lower() == "true" for name in ("UseWPF", "UseWindowsForms", "UseWinUI", "UseMaui"))


def _version(value):
    match = re.match(r"\s*\[?\(?(\d+(?:\.\d+)*)", value or "")
    return tuple(int(part) for part in match[1].split(".")) if match else None


def _packages(source, files, projects):
    found = {}
    for project in projects:
        for package, version, condition, where in project.packages:
            old = found.get(package.lower())
            if old is None or (old[1] is None and version):
                found[package.lower()] = (package, version, condition, where)
    for path in files:
        name = path.rsplit("/", 1)[-1].lower()
        if name not in ("packages.config", "directory.packages.props"):
            continue
        text = source.read(path)
        pattern = r"<package\s[^>]*id=\"([^\"]+)\"[^>]*version=\"([^\"]+)\"" if name == "packages.config" else r"<PackageVersion\s[^>]*Include=\"([^\"]+)\"[^>]*Version=\"([^\"]+)\""
        for match in re.finditer(pattern, text, re.I):
            key = match[1].lower()
            # A central version list may name packages that nothing uses.
            if name == "packages.config" and not NOT_AN_APP.search(path) or key in found and found[key][1] is None:
                number = text.count("\n", 0, match.start()) + 1
                found[key] = (match[1], match[2], None, evidence(path, number, text.splitlines()[number - 1]))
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
                                      f"Update it to {first} or later.", [where], "dependency"))
        elif named and "arm64" not in key and not re.sub(r"x64|x86_64|x86|win64", "arm64", key) in packages:
            result.append(finding("x64-only-package", "review" if condition else "blocker", f"{package} is named for {named[1]} only",
                                  "Look for an Arm64 or AnyCPU version of the same package.", [where], "dependency"))
    return result


def applies_to_anycpu(condition):
    """Whether a property group is used by the AnyCPU build."""
    return "$(Platform)" not in condition or bool(re.search(r"any ?cpu", condition, re.I))


def pinned(project):
    """Processor pins that apply to every build of a project."""
    pins = [(value, condition, where) for value, condition, where in project.all("PlatformTarget")]
    values = {value.lower() for value, _, _ in pins}
    if not values or "anycpu" in values or "arm64" in values or any("$(" in value for value in values):
        return []
    return [where for _, _, where in pins]


def _opted_in(source, files, project):
    for value, _, where in project.all("PreferNativeArm64"):
        if value.lower() == "true":
            return [where]
    manifest = project.text("ApplicationManifest")
    if manifest:
        path = "/".join(part for part in (project.path.rpartition("/")[0], manifest.replace("\\", "/")) if part)
        if path in files:
            text = source.read(path)
            match = re.search(r"supportedArchitectures[^<]*<?[^<]*arm64", text)
            if match:
                return [at(path, text, "supportedArchitectures")]
    return []


def assess(source, files, repository_name=""):
    paths = [path for path in files if PROJECT.search(path)][:150]
    if not paths:
        return None
    shared = {path for path in files if path.rsplit("/", 1)[-1] in ("Directory.Build.props", "Directory.Build.targets")}
    packages_files = [path for path in files if path.rsplit("/", 1)[-1].lower() in ("packages.config", "directory.packages.props")]
    source.prefetch([*paths, *shared, *packages_files])
    projects = [Project(source, path, shared, files) for path in paths]
    apps = [item for item in projects if item.app and not NOT_AN_APP.search(item.path) and not THIRD_PARTY.search(item.path)]
    if not apps:
        return technology("dotnet", ".NET", "supported", paths, app=None)

    def score(item):
        name = re.sub(r"[^a-z0-9]", "", item.path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower())
        wanted = re.sub(r"[^a-z0-9]", "", repository_name.lower())
        return (bool(wanted) and name == wanted, item.desktop, bool(wanted) and wanted in name, -item.path.count("/"))

    main = max(apps, key=score)
    own = [item for item in projects if not NOT_AN_APP.search(item.path)]
    classic = main.framework and not main.modern
    label = ("Windows Forms" if main.text("UseWindowsForms").lower() == "true" else "WPF" if main.text("UseWPF").lower() == "true"
             else "WinUI" if main.text("UseWinUI").lower() == "true" else "")
    versions = ", ".join(main.frameworks[:3])
    name = f"{'.NET Framework' if classic else '.NET'} ({', '.join(filter(None, (label, versions)))})"
    targets, findings = [], []
    for property_name in ("RuntimeIdentifiers", "RuntimeIdentifier", "Platforms", "PlatformTarget"):
        for value, _, where in main.all(property_name):
            if re.search(r"(?<![a-z0-9])arm64(?![a-z0-9])", value, re.I):
                targets.append(where)
    scripted = script_lines(source, files, re.compile(r"win(10|11)?-arm64|/?[pP](latform|roperty:Platform)=\"?ARM64", re.I))
    targets += [item for item in scripted if not NOT_AN_APP.search(item["path"].rsplit("/", 1)[-1].replace("build", ""))]
    for item in own:
        pins = pinned(item)
        if pins and item is not main:
            findings.append(finding("pinned-library", "review", f"{item.path.rsplit('/', 1)[-1]} is pinned to {pins[0]['excerpt'].split('>')[1].split('<')[0]}",
                                    "An Arm64 .NET app cannot load a library built only for x64 or x86. Build it as AnyCPU unless it needs one processor.",
                                    pins[:2], "target"))
    pins = pinned(main)
    if classic:
        opted = _opted_in(source, set(files), main)
        targets += opted
        if not targets:
            choices = [(value.lower(), entry) for value, condition, entry in main.all("Prefer32Bit") if applies_to_anycpu(condition)]
            prefer, unset = any(value == "true" for value, _ in choices), not choices
            where = pins or [entry for _, entry in choices][:1] or [entry for _, condition, entry in main.all("PlatformTarget") if applies_to_anycpu(condition)][:1] or \
                [entry for name_ in ("TargetFrameworkVersion", "TargetFramework", "TargetFrameworks") for _, _, entry in main.all(name_)][:1]
            changes = (["PlatformTarget to AnyCPU"] if pins else []) + (["Prefer32Bit to false"] if pins or prefer or unset and not main.sdk else [])
            if main.text("ApplicationManifest"):
                fix = (f"Set {' and '.join(changes)}, then add" if changes else "Add") + " supportedArchitectures to the app's manifest."
            else:
                fix = f"Set {', '.join([*changes, 'PreferNativeArm64 to true'])}."
            findings.insert(0, finding(
                "prefer-native-arm64", "action", "Windows on Arm runs this .NET Framework app through emulation by default",
                f"{fix}{'' if pins else ' `portwright suggest` can write this.'} It takes effect on Windows 11 24H2 or later; other PCs run the app as before. {NATIVE_ARM}",
                where, "setting"))
    elif not targets:
        old = [item for item in main.frameworks if re.match(r"netcoreapp", item)]
        if old:
            findings.append(finding("old-net", "blocker", f"{old[0]} has no Windows Arm64 desktop runtime", "Move to a supported .NET version first.",
                                    [entry for name_ in ("TargetFramework", "TargetFrameworks") for _, _, entry in main.all(name_)][:1], "dependency"))
        identifiers = [entry for name_ in ("RuntimeIdentifiers", "RuntimeIdentifier") for _, _, entry in main.all(name_)]
        published = script_lines(source, files, re.compile(r"(?<![\w-])win(7|10|11)?-x(64|86)\b", re.I))
        where = (identifiers + published + pins)[:4] or [entry for name_ in ("TargetFramework", "TargetFrameworks") for _, _, entry in main.all(name_)][:1]
        fix = "Publish the app for win-arm64 as well, for example: dotnet publish -r win-arm64."
        if pins:
            fix = "Remove the PlatformTarget pin, or add ARM64 to the platforms. " + fix
        findings.insert(0, finding("add-win-arm64", "action", "No win-arm64 build was found", fix, where, "target"))
    findings += _package_findings(_packages(source, files, [item for item in own]))
    return technology("dotnet", name, "supported", [main.path, *(item.path for item in apps if item is not main)], targets, findings,
                      app=main.path, desktop=main.desktop, classic=classic)

