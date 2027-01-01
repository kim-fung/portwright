"""C#, Visual Basic and F# projects: .NET Framework and modern .NET."""

import io
import posixpath
import re

from ..pe import manifest_opts_in, read_binary
from ..sources import ARM64
from .common import (BUILD_OUTPUT, MAX_NATIVE_READ, REPOSITORY, HELPER, INSTALLER, NOT_AN_APP, SCRIPTS, THIRD_PARTY, arm_runner_jobs, at, build_lines, choose, count, finding, imported, imported_file, likeness, node_at,
                     plain_name, read_xml, script_lines, shipped, simple, technology)
from .msbuild import Build

PROJECT = re.compile(r"\.(cs|vb|fs)proj$", re.I)
NATIVE_ARM = "https://devblogs.microsoft.com/visualstudio/how-to-run-net-apps-natively-on-arm64-devices/"
MSBUILD_BUG = "https://github.com/dotnet/msbuild/issues/15543"
WINDOWS_ARM = re.compile(r"(?<![a-z0-9])win[\d.]*-arm64(?![a-z0-9])", re.I)
ARM_WORD = re.compile(r"(?<![a-z0-9])arm64(?![a-z0-9])", re.I)
OTHER_SYSTEM = re.compile(r"-(android|ios|maccatalyst|macos|tvos|browser)", re.I)
CHECKED = "1 January 2027"
# First version whose package contains Windows Arm64 files. None: the newest version had none.
# Read from the packages themselves: those with None on the date above, the others on 25 December 2026.
NATIVE_PACKAGES = {
    "stub.system.data.sqlite.core.netframework": None, "stub.system.data.sqlite.core.netstandard": None,
    "system.data.sqlite.core": None, "system.data.sqlite": "2.0.1", "sqlitepclraw.lib.e_sqlite3": "2.0.0", "skiasharp.nativeassets.win32": "2.88.0",
    "cefsharp.common.netcore": "93.1.111", "cefsharp.wpf.netcore": "93.1.111", "cefsharp.winforms.netcore": "93.1.111",
    "cefsharp.common": "152.0.60", "cefsharp.wpf": "152.0.60", "cefsharp.winforms": "152.0.60",
    "videolan.libvlc.windows": "3.0.23.1",
    "emgu.cv.runtime.windows": "4.6.0.5131", "tesseract": None, "libgit2sharp.nativebinaries": "2.0.315",
    "microsoft.ml.onnxruntime": "1.7.0", "microsoft.ml.onnxruntime.directml": "1.8.0", "microsoft.ml.onnxruntime.gpu": None,
    "microsoft.ml.onnxruntime.gpu.windows": None, "whisper.net.runtime": "1.4.0", "sharpsvn": "1.14001.54",
    "scintilla5.net": "6.0.1", "microsoft.data.sqlclient.sni": "5.1.0", "microsoft.data.sqlclient.sni.runtime": "2.0.0",
    "llamasharp.backend.cpu": "0.27.0", "duckdb.net.bindings.full": "1.1.1", "avalonia.angle.windows.natives": "2.1.0.2020091703",
    "microsoft.web.webview2": "0.9.430", "zstdnet": "1.5.7", "openal.soft": "1.23.1", "microsoft.ml": "3.0.0",
    "microsoft.cognitiveservices.speech": "1.15.0", "keralua": "1.3.0", "magick.net-q8-anycpu": "9.0.0", "magick.net-q16-anycpu": "9.0.0",
    "magick.net-q16-hdri-anycpu": "9.0.0", "lightningdb": "0.19.0", "realm": "10.11.0", "gee.external.capstone": "2.2.0",
    "silk.net.openal.soft.native": "1.23.1", "ultz.native.glfw": "3.3.9.1", "ultz.native.sdl": "2.24.3.1", "ultz.native.assimp": "5.3.1.1",
    "libsodium": "1.0.19.1", "mediainfo.native": "26.10.0", "tesseractocr": "5.5.4", "sharpsevenzip": "2.0.137",
    **dict.fromkeys("""
        7z.libs assimpnet bass brotli.net confluent.kafka dlibdotnet docnet.core easyhook emgucv facerecognitiondotnet ffmpeg.native freeimage-dotnet-core
        freeimage.standard gdal.native geckofx60.64 grpc.core haukcode.wkhtmltopdfdotnet leveldb.standard librdkafka.redist lz4.net
        maxrev.gdal.windowsruntime.minimal microsoft.azure.kinect.sensor microsoft.mixedreality.webrtc microsoft.ml.fasttree microsoft.sqlserver.compact
        naudio.lame nhunspell opencvsharp3-anycpu opentk.redist.glfw opentk.windowing.desktop opentk.windowing.graphicslibraryframework pdfium.windows
        pdfiumviewer.native.x86_64.v8-xfa ppy.sdl2-cs reloaded.assembler rocksdb scintilla.net scisharp.tensorflow.redist
        sdcb.paddleinference.runtime.win64.mkl sevenzipsharp.interop sipsorcerymedia.encoders steamworks.net steamworks.net.anycpu
        tesseract.net.sdk ultralightnet.binaries veldrid.spirv viveport vosk webrtcvadsharp windivertsharp winpty.net
    """.split()),
}
# Packages with Arm64 files only in their test versions: the first one that has them.
TEST_VERSIONS = {"ppy.sdl2-cs": "1.0.256-alpha"}
# The Arm64 files are in a package of their own.
SEPARATE = {"opencvsharp4.runtime.win": "OpenCvSharp4.runtime.win-arm64", "opencvsharp4.windows": "OpenCvSharp4.runtime.win-arm64"}
# Common packages with only .NET code.
MANAGED = re.compile(r"microsoft\.|system\.|newtonsoft\.|nlog|serilog|log4net|xunit|nunit|moq|communitytoolkit\.|avalonia(\.|$)|autofac|humanizer|polly|csvhelper|commandlineparser|yamldotnet|fody|costura|markdig|dapper|mvvmlight|prism\.|reactiveui|nuget\.|stylecop|roslynator|gitversion|minver", re.I)
CAN_WRITE = " `portwright suggest` can write this."
NOTES = {"system.data.sqlite.core": " System.Data.SQLite 2 with SourceGear.sqlite3 has them.", "system.data.sqlite": " Version 2 also needs a native SQLite package, such as SourceGear.sqlite3.",
         "ppy.sdl2-cs": f" Its test versions have them, from {TEST_VERSIONS['ppy.sdl2-cs']} on."}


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
    match = re.match(r"net([1-4](?:\.\d+)+)", name)
    if match:
        return "framework", tuple(map(int, match[1].split(".")))
    match = re.match(r"net(?:coreapp)?(\d+\.\d+)", name)
    if match:
        version = tuple(map(int, match[1].split(".")))
        return ("modern" if version >= (5,) else "core"), version
    return ("uwp" if name.startswith("uap") else "other"), ()


class Project:
    """Every property value in one project and the files it imports. `build` tells which of them one configuration uses."""

    def __init__(self, source, path, shared, files=()):
        self.path, self.source, self.files = path, source, files
        self.values = {}
        self.packages = []
        self.references = set()
        # Projects that are not here, DLLs that are, and files that nobody can check from here.
        self.missing, self.libraries, self.copied, self.unread = [], [], [], []
        self.builds = {}
        self.sdk = ""
        folder = path.rpartition("/")[0]
        parents = [folder]
        while folder:
            folder = folder.rpartition("/")[0]
            parents.append(folder)
        inherited = {f"{parent}/{name}".lstrip("/").casefold() for parent in parents for name in ("Directory.Build.props", "Directory.Build.targets")}
        for name in dict.fromkeys([path, *(item for item in shared if item.casefold() in inherited), *imported(source, files, path)]):
            root = read_xml(source, name)
            if root:
                self._load(source, name, root)

    def _load(self, source, name, root):
        if name == self.path:
            self.sdk = root.get("Sdk") or next((item.get("Name") if item.name == "Sdk" else item.get("Sdk") for item in root.children
                                                if item.name == "Sdk" or item.name == "Import" and item.get("Sdk")), "")
        self._groups(source, name, root)

    def _groups(self, source, name, root):
        for group in root.children:
            if group.name in ("Choose", "When", "Otherwise"):
                self._groups(source, name, group)
            for item in group.children:
                if group.name == "PropertyGroup" and item.text.strip():
                    condition = f"{group.get('Condition')} {item.get('Condition')}".strip()
                    self.values.setdefault(item.name.lower(), []).append((item.text.strip(), condition, node_at(source, name, item)))
                elif group.name == "ItemGroup" and item.name == "PackageReference" and (item.get("Include") or item.get("Update")):
                    version = item.get("Version") or item.get("VersionOverride") or item.value("Version")
                    self.packages.append((item.get("Include") or item.get("Update"), version, item.get("Condition") or group.get("Condition"),
                                          node_at(source, name, item)))
                elif group.name == "ItemGroup" and item.name == "ProjectReference":
                    for part in filter(None, map(str.strip, item.get("Include").split(";"))):
                        found = imported_file(source, self.files, part, name, self.path)
                        if found:
                            self.references.add(found)
                        else:
                            optional = "exists(" in f"{group.get('Condition')} {item.get('Condition')}".lower()
                            (self.unread if optional else self.missing).append(posixpath.normpath(posixpath.join(posixpath.dirname(self.path), part.replace("\\", "/"))))
                elif group.name == "ItemGroup" and item.name == "Reference":
                    file = (item.value("HintPath") or item.get("HintPath") or item.get("Include")).strip().replace("\\", "/")
                    # Interop types are copied into the app, so it never loads the file.
                    if file.lower().endswith((".dll", ".exe")) and (item.value("EmbedInteropTypes") or item.get("EmbedInteropTypes")).lower() != "true":
                        found = imported_file(source, self.files, file, name, self.path)
                        if found:
                            self.libraries.append(found)
                        elif not re.search(r"packages/|nuget|program files|reference assemblies", file, re.I):
                            self.unread.append(file)
                elif group.name == "ItemGroup" and (item.get("CopyToOutputDirectory") or item.value("CopyToOutputDirectory") or "never").lower() != "never":
                    for part in filter(lambda part: part.lower().endswith((".dll", "*")), map(str.strip, (item.get("Include") or item.get("Update")).split(";"))):
                        self.copied += self._matching(source, name, part)

    def _matching(self, source, name, part):
        """Repository files that an item names, with or without wildcards."""
        if "*" not in part:
            return list(filter(None, [imported_file(source, self.files, part, name, self.path)]))
        part, here = re.subn(r"^\$\(MSBuildThisFileDirectory\)/?", "", part.replace("\\", "/"), flags=re.I)
        whole = posixpath.normpath(posixpath.join(posixpath.dirname(name if here else self.path), part))
        pattern = re.escape(re.sub(r"\*{2,}(/\*+)*/?", "\0", whole)).replace("\\*", "[^/]*").replace("\0", ".*")
        return [path for path in self.files if path.lower().endswith(".dll") and re.fullmatch(pattern, path, re.I)] if pattern.count("*") <= 3 else []

    def build(self, configuration=None, platform="AnyCPU", texts=None):
        """The settings of one configuration, the release unless told otherwise."""
        key = configuration or self.release, platform
        if texts:
            return Build(self.source, self.files, self.path, *key, texts)
        if key not in self.builds:
            self.builds[key] = Build(self.source, self.files, self.path, *key)
        return self.builds[key]

    def _named(self, prop, pattern):
        listed = [part.strip() for value, _, _ in self.all(prop) for part in value.split(";")]
        listed += [name for items in self.values.values() for _, condition, _ in items for name in re.findall(pattern, condition)]
        return list(dict.fromkeys(name for name in listed if re.fullmatch(r"[\w. -]+", name)))[:12]

    @property
    def configurations(self):
        names = self._named("Configurations", r"==\s*'([\w. -]+)\|")
        known = {name.lower() for name in names}
        # Visual Studio offers both of these even when the project says nothing about one of them.
        return names if known - {"debug", "release"} or self.all("Configurations") else [*names, *(name for name in ("Debug", "Release") if name.lower() not in known)]

    @property
    def platforms(self):
        return self._named("Platforms", r"(?:\|\s*|\$\(Platform\)'\s*==\s*')(\w[\w ]*)'")

    @property
    def release(self):
        names = [name for name in self.configurations if name.lower() != "debug"]
        return next((name for name in names if name.lower() == "release"), names[-1] if names else "Release")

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


def _packages(source, files, projects, folders=None):
    """Packages of these projects. `folders` limits packages.config files to the projects beside them."""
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
            if package and (node.name == "package" and not NOT_AN_APP.search(path) and (folders is None or posixpath.dirname(path) in folders) or package.lower() in found and not found[package.lower()][1]):
                found[package.lower()] = (package, node.get("version") or node.get("Version"), None, node_at(source, path, node))
    return found


def _used_by(app, projects):
    """The app and every project it references, directly or not."""
    known, found, queue = {item.path: item for item in projects}, {app.path}, [app]
    while queue:
        for path in queue.pop().references - found:
            found.add(path)
            if path in known:
                queue.append(known[path])
    return [item for item in projects if item.path in found]


def _package_findings(packages, used):
    """`used` holds the packages of the app itself. Others belong to another program in the same repository."""
    result = []
    for key, (package, version, condition, where) in sorted(packages.items()):
        named = re.search(r"(?<![a-z0-9])(x64|x86_64|x86|win64)(?![a-z0-9])", key)
        level, note = "blocker", ""
        if condition and ARM_WORD.search(condition):
            level, note = "review", " Its condition names Arm64, so the Arm64 build may already leave it out."
        elif key not in used:
            level, note = "review", " The app does not reference the project that uses it, so check whether it ships."
        if key in SEPARATE:
            if SEPARATE[key].lower() not in packages:
                result.append(finding("separate-arm64-package", "review" if level == "review" else "action", f"{package} has no Windows Arm64 files",
                                      f"Add {SEPARATE[key]} for the Arm64 build.{note}", [where], "dependency"))
        elif key in NATIVE_PACKAGES:
            first, current = NATIVE_PACKAGES[key], _version(version)
            if key in TEST_VERSIONS and "-" in (version or "") and current and current >= _version(TEST_VERSIONS[key]):
                continue
            if first is None:
                result.append(finding("package-without-arm64", level, f"{package} has no Windows Arm64 files",
                                      f"The newest version had none when checked on {CHECKED}. Find a replacement, build it yourself, or ask its maintainers.{NOTES.get(key, '')}{note}",
                                      [where], "dependency"))
            elif current and current < _version(first):
                result.append(finding("package-too-old", "action" if level == "blocker" else level, f"{package} {version} has no Windows Arm64 files",
                                      f"Update it to {first} or later.{NOTES.get(key, '')}{note}", [where], "dependency"))
        elif named and not re.search(r"arm64|linux|osx|macos", key) and re.sub(r"x64|x86_64|x86|win64", "arm64", key) not in packages:
            result.append(finding("x64-only-package", "review" if condition else level, f"{package} is named for {named[1]} only",
                                  f"Look for an Arm64 or AnyCPU version of the same package.{note}", [where], "dependency"))
    return result


LOADS = re.compile(r"\b(DllImport|LibraryImport|LoadLibrary(Ex)?[AW]?|NativeLibrary)\b")
LOADER_FILE = re.compile(r"native|interop|invoke|import|api|wrapper|bindings?|sdk|win32|\.g\.", re.I)


def _code(source, files, used, chosen):
    """The C# and VB files of the app and its own libraries. When they are not all downloaded, up to 60 of those that `chosen` accepts."""
    folders = tuple(f"{folder}/" if folder else "" for folder in {posixpath.dirname(item.path) for item in used})
    code = [path for path in files if path.lower().endswith((".cs", ".vb")) and path.startswith(folders) and source.sizes.get(path, 0) < 2_000_000]
    if source.remote and not all(path in getattr(source, "cache", ()) for path in code):
        code = [path for path in code if chosen(path.rsplit("/", 1)[-1])][:60]
        source.prefetch(code)
    return code


X64_ONLY = re.compile(r"ProcessArchitecture\s*(?:!=|is\s+not)\s*Architecture\.X64\s*\)\s*\{?\s*throw\b")
MACHINE_CODE = re.compile(r"VirtualAlloc|PAGE_EXECUTE|mprotect|PROT_EXEC|FlushInstructionCache")
CPU_SENSORS = re.compile(r"\bIsCpuEnabled\s*=\s*true\b")


def _without_comments(text):
    return re.sub(r"^[ \t]*//.*", "", text, flags=re.M)


def _processor_findings(source, files, used):
    """Parts of a .NET app that stop with an error unless the process is x64."""
    result = []
    for path in _code(source, files, used, re.compile(r"native|cpu|jit|emit|recompil|execut", re.I).search):
        text = _without_comments(source.read(path))
        match = X64_ONLY.search(text)
        if match and not re.search(r"Architecture\.Arm64|IsLinux", text[max(0, match.start() - 200):match.start()]):
            where = [at(path, text, match[0].split("\n")[0].strip())]
            if MACHINE_CODE.search(text):
                return [finding("x64-process-only", "blocker", "The app stops with an error when it is not an x64 process",
                                "It runs machine code that it writes itself. Add an Arm64 version of that part first.", where, "code")]
            result = result or [finding("x64-process-only", "review", "A part of the app works only in an x64 process",
                                        "Find out whether the app needs this part. It may load an x64 DLL.", where, "dependency")]
    return result


def _sensor_findings(source, files, used, packages):
    """LibreHardwareMonitorLib 0.9.6 was tried on an Arm64 PC. It crashes with CPU sensors on, and works with them off."""
    if "librehardwaremonitorlib" not in packages:
        return []
    source.load_all()
    sensors = [at(path, text, match[0]) for path in _code(source, files, used, re.compile(r"hardware|sensor|monitor|computer|cpu|temperature", re.I).search)
               if (match := CPU_SENSORS.search(text := _without_comments(source.read(path))))]
    return [finding("sensor-library", "blocker" if sensors else "review", "LibreHardwareMonitorLib crashes a native Arm64 app when CPU sensors are on",
                    f"It runs x64 machine code to identify the processor. Version 0.9.6 was tried on 25 December 2026. Turn CPU sensors off in the Arm64 build, or wait for a version with Arm64 support.",
                    [packages["librehardwaremonitorlib"][3], *sensors[:3]], "dependency")]


def _native_library_findings(source, files, used):
    """DLLs in the repository that the app's own code loads, or references, and that exist only for x64 or x86."""
    folders = tuple(f"{folder}/" if folder else "" for folder in {posixpath.dirname(item.path) for item in used})
    ready = {plain_name(path) for path in source.files if ARM64.search(path)} | {re.sub(r"(arm64|aarch64)(?=\.dll$)", "", plain_name(path)) for path in source.files if re.search(r"(arm64|aarch64)\.dll$", path, re.I)}
    libraries = {}
    for path in files:
        if path.lower().endswith(".dll") and path.startswith(folders) and not {plain_name(path), re.sub(r"(32|64)(?=\.dll$)", "", plain_name(path))} & ready and not re.search(r"(arm64|aarch64)\.dll$", path, re.I) and not BUILD_OUTPUT.search(path):
            libraries.setdefault(path.rsplit("/", 1)[-1][:-4].lower(), []).append(path)
    wanted = {path: item.path for item in used for path in item.libraries if plain_name(path) not in ready}
    if libraries:
        source.load_all()
        for path in _code(source, files, used, lambda name: LOADER_FILE.search(name) or any(library in simple(name) for library in map(simple, libraries))):
            text = _without_comments(source.read(path))
            if not LOADS.search(text):
                continue
            for match in re.finditer(r'"(?:[^"\n]*[\\/])?([\w.+-]+?)(?:\.dll)?"', text, re.I):
                for library in libraries.get(match[1].lower(), ()):
                    if library not in wanted:
                        wanted[library] = f"{path}:{text.count(chr(10), 0, match.start()) + 1}"
    where = []
    for path in sorted(wanted)[:40]:
        try:
            if source.sizes.get(path, 0) <= MAX_NATIVE_READ and (arch := read_binary(io.BytesIO(source.read_bytes(path))).arch) in ("x64", "x86"):
                where.append({"path": path, "line": None, "excerpt": f"{arch}, used in {wanted[path]}"})
        except (ValueError, LookupError):
            continue
    if not where:
        return []
    listed = list(dict.fromkeys(item["path"].rsplit("/", 1)[-1] for item in where))
    return [finding("native-library", "blocker", f"The app loads {count(len(listed), 'DLL that has', 'DLLs that have')} no Arm64 version in the repository: {', '.join(listed[:3])}{f' and {len(listed) - 3} more' if len(listed) > 3 else ''}",
                    "An Arm64 app cannot load an x64 or x86 DLL. Get or build an Arm64 version, or leave out the feature that uses it.", where, "dependency")]


def applies_to_anycpu(condition):
    """Whether a property group is used by the AnyCPU build."""
    return "$(Platform)" not in condition or bool(re.search(r"any ?cpu", condition, re.I))


def pinned(project):
    """The one processor that the release of a project targets, with its evidence."""
    found = project.all("PlatformTarget")
    if not found or any(value.lower() == "arm64" for value, _, _ in found):
        return "", []
    platforms = [name.lower().replace(" ", "") for name in project.platforms]
    anycpu = "anycpu" in platforms or project.sdk and not project.all("Platforms")
    # Without an AnyCPU build, the processor that every other build names is the answer.
    values = {(project.build(None, name).value("PlatformTarget") or "").lower() for name in (["AnyCPU"] if anycpu or not platforms else platforms)}
    processor = next(iter(values)) if len(values) == 1 else ""
    if processor not in ("x86", "x64", "arm") and not (values <= {"x86", "x64"} and not anycpu):
        return "", []
    processor = processor or "x86 and x64"
    where = [where for value, condition, where in found if value.lower() in processor and (not anycpu or applies_to_anycpu(condition))]
    return processor, where or [found[0][2]]


def manifest_path(project, files, name=None):
    """The app's own manifest. Windows ignores case in file names, so project files often differ from the real name."""
    name = (project.build().value("ApplicationManifest") or project.text("ApplicationManifest") if name is None else name).replace("\\", "/")
    name = re.sub(r"^\$\((MSBuildThisFileDirectory|MSBuildProjectDirectory|ProjectDir)\)/?", "", name)
    folder = "" if name.startswith(REPOSITORY) else posixpath.dirname(project.path)
    path = posixpath.normpath(posixpath.join(folder, name.removeprefix(REPOSITORY))).casefold()
    return next((item for item in files if item.casefold() == path), "") if name else ""


def breaks_native_setting(manifest):
    """Some Visual Studio versions move this form of windowsSettings to a namespace that Windows ignores."""
    return bool(re.search(r"<windowsSettings\s*>", re.sub(r"<!--.*?(-->|\Z)", "", manifest, flags=re.S)))


def _solution_rows(source, path):
    """What a .sln file builds, as {project: matches with configuration, platform and platform of the project}."""
    cache = source.__dict__.setdefault("solution_rows", {})
    if path not in cache:
        text, folder, rows = source.read(path), posixpath.dirname(path), {}
        for match in re.finditer(r"^[ \t]*(\{[^{}\n]*\})\.([^|=\n]+)\|([^=\n]+)\.Build\.0[ \t]*=[ \t]*[^|\n]+\|([^\n]+)", text, re.M | re.I):
            rows.setdefault(match[1].lower(), []).append(match)
        entries = re.findall(r'^Project\("[^"\n]*"\)[ \t]*=[ \t]*"[^"\n]*",[ \t]*"([^"\n]*)",[ \t]*"(\{[^"\n]*\})"', text, re.M)
        cache[path] = {posixpath.normpath(posixpath.join(folder, name.replace("\\", "/"))).casefold(): rows.get(identifier.lower(), []) for name, identifier in reversed(entries)}
    return cache[path]


def _solution_builds(source, files, main):
    """What each solution builds for a release of this project, as (evidence, {platform of the solution: platform of the project})."""
    found = []
    for path in (path for path in files if path.lower().endswith((".sln", ".slnx")) and not NOT_AN_APP.search(path)):
        folder = posixpath.dirname(path)

        def same_project(name):
            return posixpath.normpath(posixpath.join(folder, name.replace("\\", "/"))).casefold() == main.path.casefold()

        if path.lower().endswith(".slnx"):
            root = read_xml(source, path)
            nodes = list(root.iter()) if root else []
            node = next((item for item in nodes if item.name == "Project" and item.get("Path") and same_project(item.get("Path"))), None)
            if node is None:
                continue
            platforms = [item.get("Name") for group in nodes if group.name == "Configurations" for item in group.children if item.name == "Platform"] or ["Any CPU"]
            builds = []
            for platform in platforms:
                # .NET projects use Any CPU unless the solution says otherwise.
                chosen, built, line = "Any CPU", True, node
                for rule in node.children:
                    names = [part.strip().lower() for part in (rule.get("Solution") or "*|*").split("|")]
                    if names[0] in ("*", main.release.lower()) and names[-1] in ("*", platform.lower()):
                        if rule.name == "Platform":
                            chosen, line = rule.get("Project"), rule
                        elif rule.name == "Build":
                            built = rule.get("Project").lower() != "false"
                if built:
                    builds.append((platform, chosen, node_at(source, path, line)))
        else:
            lines = _solution_rows(source, path).get(main.path.casefold(), [])
            # Only the release matters. A Debug build for Any CPU does not help the people who download the app.
            lines = [match for match in lines if match[2].strip().lower() == main.release.lower()] or lines
            builds = [(match[3].strip(), match[4].strip(), at(path, match.string, match[0])) for match in lines]
        if builds:
            found.append((builds[-1][2], {platform: chosen for platform, chosen, _ in builds}))
    return found


def _solution_without_anycpu(builds):
    """Solutions decide which build is released. The native setting only works in an AnyCPU build."""
    processors = sorted({chosen for _, platforms in builds for chosen in platforms.values()})
    if not builds or any(re.fullmatch(r"any ?cpu", chosen, re.I) for chosen in processors):
        return []
    return [finding("solution-without-anycpu", "action", f"The solution builds this app only for {' and '.join(processors)}",
                    "The native setting needs an AnyCPU build. Build the app and its own .NET libraries as AnyCPU for the release, "
                    "or add an ARM64 platform with PlatformTarget set to ARM64.", [where for where, _ in builds], "target")]


def _arm_builds(source, files, main, pattern):
    """Script lines that build for Arm64, unless they name another project."""
    projects = [path.lower() for path in files if PROJECT.search(path) and path != main.path]
    own, folder = main.path.lower().rsplit("/", 1)[-1], posixpath.dirname(main.path).lower()
    result = []
    for item in build_lines(source, files, re.compile(pattern, re.I)):
        # The word build in "dotnet build" is not a folder.
        line = re.sub(r"\b(dotnet|msbuild)\s+(build|publish|pack|test)\b", r"\1", item["excerpt"].lower().replace("\\", "/"))
        named = {name.rsplit("/", 1)[-1] for name in re.findall(r"[\w./-]+\.(?:cs|vb|fs)proj\b", line)}
        others = {posixpath.dirname(path) for path in projects} - {"", folder}
        elsewhere = any(re.search(rf"(?<![\w./-])(\./)?{re.escape(other)}/?(?![\w./-])", line) for other in others) and not (folder and folder in line)
        if (not named or own in named) and (named or not elsewhere) and not NOT_AN_APP.search(item["path"].rsplit("/", 1)[-1]):
            result.append(item)
    return result


def framework_state(project, files, build, read):
    """How Windows on Arm would start one build of a .NET Framework 4 app: native, emulated, or None when that cannot be known."""
    processor, setting, narrow = build.value("PlatformTarget"), build.on("PreferNativeArm64"), build.on("Prefer32Bit")
    if build.value("Prefer32Bit") == "" and not project.sdk and not setting:
        # Classic projects for .NET Framework 4.5 or later build a 32-bit app unless told otherwise. SDK-style projects do not.
        narrow = build.value("TargetFrameworkVersion") not in ("v4.0", "v4")
    path = manifest_path(project, files, build.value("ApplicationManifest") or "")
    manifest = read(path) if path else ""
    opted = manifest_opts_in(manifest) if build.value("ApplicationManifest") is not None else None
    if not opted and setting and breaks_native_setting(manifest):
        setting = False
    state = {"processor": processor, "narrow": narrow, "wanted": bool(opted or setting), "opted": opted, "setting": build.on("PreferNativeArm64")}
    if processor and processor.lower() not in ("anycpu", "arm64"):
        return {**state, "native": False}
    if processor and processor.lower() == "arm64":
        return {**state, "native": True}
    # An unknown manifest can carry the setting, or cancel the project's own.
    known = None not in (processor, narrow, opted) and (opted or setting is not None)
    return {**state, "native": bool(opted or setting) and not narrow if known else None}


def _unclear(where):
    return finding("native-setting-unclear", "review", "Portwright cannot tell whether the release uses its Arm64 setting",
                   "The project decides with a condition or a file that could not be read. Run `portwright inspect` on the built app.", where)


def _framework(source, files, main):
    """Whether Windows starts this .NET Framework 4 app as Arm64, and what to change if not."""
    named = [where for value, _, where in main.all("PlatformTarget") if value.lower() == "arm64"]
    values = [main.build(None, name).value("PlatformTarget") for name in dict.fromkeys(["AnyCPU", "ARM64", *main.platforms])] if named else []
    targets = named if any((value or "").lower() == "arm64" for value in values) else []
    if named and not targets and None in values:
        return named, [_unclear(named)]
    if not targets and (main.build(None, "ARM64").value("PlatformTarget") or "").lower() == "arm64":
        # The .NET SDK sets PlatformTarget from the platform. Older projects have to do it themselves.
        targets = [where for value, _, where in main.all("Platforms") if ARM_WORD.search(value)] or [
            where for items in main.values.values() for _, condition, where in items if re.search(r"\|\s*arm64\s*'", condition, re.I)][:1]
        if main.sdk:
            targets += _arm_builds(source, files, main, r"/?p(latform|roperty:Platform)=\"?ARM64")
    if not targets and main.sdk and main.build().value("PlatformTarget") == "":
        targets = [where for name in ("RuntimeIdentifiers", "RuntimeIdentifier") for value, _, where in main.all(name) if WINDOWS_ARM.search(value)]
        targets += _arm_builds(source, files, main, WINDOWS_ARM.pattern)
    if targets:
        return targets, []
    path = manifest_path(main, set(files))
    manifest = source.read(path) if path else ""
    builds = _solution_builds(source, files, main)
    if _solution_without_anycpu(builds):
        # A platform can keep a name such as x64 and still build an AnyCPU app with the native setting.
        for platform in sorted({chosen for _, platforms in builds for chosen in platforms.values()}):
            state = framework_state(main, set(files), main.build(None, platform), source.read)
            if state["native"]:
                return [at(path, manifest, "supportedArchitectures")] if state["opted"] else [where for value, _, where in main.all("PreferNativeArm64") if value.lower() == "true"], []
    state = framework_state(main, set(files), main.build(), source.read)
    if state["opted"]:
        targets.append(at(path, manifest, "supportedArchitectures"))
    setting = [where for value, _, where in main.all("PreferNativeArm64") if value.lower() == "true"] if state["setting"] else []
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
    forced = [where for value, where in choices if value == "true"] if state["narrow"] else []
    processor, pins = pinned(main)
    if state["wanted"] and pins:
        return [], [finding("native-setting-conflict", "action", f"The app is built only for {processor}, so its native Arm64 setting has no effect",
                            "Set PlatformTarget to AnyCPU.", [*pins, *targets, *setting], "setting")]
    if state["wanted"] and state["narrow"]:
        stops = " The build stops with MSB9902 until then." if setting else "" if forced else " This kind of project turns it on when it is missing."
        return [], [finding("native-setting-conflict", "action", "PreferNativeArm64 and Prefer32Bit cannot both be on" if setting
                            else "The app is built as 32-bit, so the Arm64 setting in its manifest has no effect",
                            f"Set Prefer32Bit to false.{stops}", [*forced, *targets, *setting], "setting")]
    bare = [where for value, _, where in main.all("NoWin32Manifest") if value.lower() == "true"]
    if setting and bare and main.build().on("NoWin32Manifest"):
        return [], [finding("native-setting-conflict", "action", "PreferNativeArm64 and NoWin32Manifest cannot both be on",
                            "Give the app a manifest with supportedArchitectures instead. The build stops with MSB9903 until then.", [*bare, *setting], "setting")]
    if state["wanted"]:
        # The setting is on. It still has to be in the build that people get.
        missing = _solution_without_anycpu(builds)
        unclear = [] if state["native"] else [_unclear([*targets, *setting])]
        return ([] if missing else [*targets, *setting]), missing + unclear
    if state["processor"] is None:
        return [], [finding("processor-unclear", "action", "Portwright cannot tell which processor this .NET Framework release is built for",
                            "The project decides PlatformTarget with a condition or a file that could not be read. Run `portwright inspect` on a built app to find out. "
                            f"Only an AnyCPU app can use the native setting. {NATIVE_ARM}", [where for _, _, where in main.all("PlatformTarget")][:4] or main.first("OutputType"), "target"),
                    *_solution_without_anycpu(builds)]
    changes = [f"PlatformTarget from {processor} to AnyCPU"] if pins else []
    if state["narrow"]:
        changes.append("Prefer32Bit to false")
    if manifest:
        fix = (f"Set {' and '.join(changes)}, then add" if changes else "Add") + " supportedArchitectures to the app's manifest."
    elif bare and main.build().on("NoWin32Manifest") is not False:
        fix = (f"Set {' and '.join(changes)}, then give" if changes else "Give") + (" the app a manifest that sets supportedArchitectures to amd64 arm64, and name it in ApplicationManifest. "
               "PreferNativeArm64 stops this build with MSB9903, because NoWin32Manifest is on.")
    else:
        fix = f"Set {', '.join([*changes, 'PreferNativeArm64 to true'])}."
    where = pins or forced[:1] or [where for _, where in choices][:1] or [
        where for _, condition, where in main.all("PlatformTarget") if applies_to_anycpu(condition)][:1] or main.first(
        "TargetFrameworkVersion", "TargetFramework", "TargetFrameworks") or main.first("OutputType")
    becomes_64 = processor.startswith("x86") or not pins and state["narrow"]
    return [], [finding("prefer-native-arm64", "action", "Windows on Arm runs this .NET Framework app through emulation by default",
                        f"{fix}{CAN_WRITE} It takes effect on Windows 11 24H2 or later. "
                        + ("The app also becomes 64-bit on x64 PCs, so test it there too. " if becomes_64 else "" if state["narrow"] is None else "x64 PCs run the app as before. ")
                        + NATIVE_ARM, where, "setting"), *_solution_without_anycpu(builds)]


def publish_command(project, options=""):
    """Projects for several frameworks need one named. The Windows one is preferred."""
    names = [name for name in project.frameworks if _runtime(name)[0] in ("modern", "core") and not OTHER_SYSTEM.search(name)]
    if not project.all("TargetFrameworks"):
        chosen = ""
    else:
        chosen = " -f " + next((name for name in names if "-windows" in name.lower()), names[0] if names else "<framework>")
    # A project can choose x64 itself when no platform is given.
    default = next((value for value, _, _ in project.all("Platform")), "")
    if default and (project.build(None, default).value("PlatformTarget") or "").lower() in ("x86", "x64"):
        options += " -p:Platform=AnyCPU"
    return f"dotnet publish{options}{chosen} -r win-arm64"


def _modern(source, files, main):
    listed, platforms = [], []
    for name in ("RuntimeIdentifiers", "RuntimeIdentifier"):
        for value, _, where in main.all(name):
            if WINDOWS_ARM.search(value) or main.for_windows and re.search(r"\$\([\w.]+\)-arm64", value, re.I):
                listed.append(where)
    if main.for_windows:
        platforms = [where for value, _, where in main.all("Platforms") if ARM_WORD.search(value)]
    values = [main.build(None, name).value("PlatformTarget") for name in dict.fromkeys(["AnyCPU", "ARM64", *main.platforms])]
    targets = [where for value, _, where in main.all("PlatformTarget") if main.for_windows and ARM_WORD.search(value)]
    if not any(value is None or value.lower() == "arm64" for value in values):
        # Only another configuration, such as Debug, uses it.
        targets = []
    listed += _arm_builds(source, files, main, WINDOWS_ARM.pattern)
    platforms += _arm_builds(source, files, main, r"/?p(latform|roperty:Platform)=\"?ARM64")
    if not listed and not platforms and not targets:
        listed = arm_runner_jobs(source, files, re.compile(r"\b(dotnet (publish|build)|msbuild)\b", re.I))
    _, pins = pinned(main)
    # A fixed processor wins over the list, so the Arm64 build fails or comes out as x64.
    fixed = {}
    for name, there in (("AnyCPU", listed), ("ARM64", platforms)):
        build = main.build(None, name)
        value, identifier = (build.value("PlatformTarget") or "").lower(), build.value("RuntimeIdentifier") or ""
        if there and value in ("x86", "x64"):
            fixed[name] = f"PlatformTarget is fixed to {value}", "Remove PlatformTarget, or set it to ARM64 for the Arm64 build."
        elif there and name == "ARM64" and re.fullmatch(r"win[\d.]*-x(64|86)", identifier, re.I):
            fixed[name] = f"RuntimeIdentifier is fixed to {identifier}", "Set RuntimeIdentifier to win-arm64 for the ARM64 platform."
    works = [*([] if "AnyCPU" in fixed else listed), *([] if "ARM64" in fixed else platforms), *targets]
    if works:
        return works, []
    if fixed:
        reason, fix = next(iter(fixed.values()))
        return [], [finding("native-setting-conflict", "action", f"The project lists Arm64, but {reason}", fix, [*pins, *listed, *platforms][:4], "target")]
    if main.family == "uwp":
        return [], [finding("add-arm64-platform", "action", f"{main.path.rsplit('/', 1)[-1]} has no ARM64 platform",
                            "In Visual Studio, open Configuration Manager, add the ARM64 platform and copy settings from x64.",
                            main.first("PlatformTarget", "OutputType"), "target")]
    identifiers = [where for name in ("RuntimeIdentifiers", "RuntimeIdentifier") for _, _, where in main.all(name)]
    published = script_lines(source, files, re.compile(r"(?<![\w-])win(7|10|11)?-x(64|86)\b", re.I))
    where = (identifiers + published + pins)[:4] or main.first("TargetFramework", "TargetFrameworks") or main.first("OutputType")
    fix = f"Publish the app for win-arm64 as well, for example: {publish_command(main)}."
    if pins:
        fix = "Remove the PlatformTarget pin, or add ARM64 to the platforms. " + fix
    return [], [finding("add-win-arm64", "action", "No win-arm64 build was found", fix, where, "target")]


def _can_write(source, files, main, findings):
    from .dotnet_suggest import framework_change
    try:
        framework_change(source, set(files), main, {"findings": findings})
    except ValueError:
        return False
    return True


def _published(source, files):
    """Build script lines that publish something, to see which project ships."""
    lines = []
    for path in files:
        if SCRIPTS.search(path):
            lines += [line.lower() for line in source.read(path).splitlines() if re.search(r"publish|msbuild|dotnet build", line, re.I)]
    return "\n".join(lines[:2000])


def shared_settings(files):
    return [path for path in files if path.rsplit("/", 1)[-1].lower() in ("directory.build.props", "directory.build.targets")]


def assess(source, files, repository_name=""):
    paths = [path for path in files if PROJECT.search(path)][:200]
    if not paths:
        return None
    shared = shared_settings(files)
    packages_files = [path for path in files if path.rsplit("/", 1)[-1].lower() in ("packages.config", "directory.packages.props")]
    source.prefetch([*paths, *shared, *packages_files, *(path for path in files if SCRIPTS.search(path))])
    projects = [Project(source, path, shared, files) for path in paths]
    own = [item for item in projects if not NOT_AN_APP.search(item.path) and not THIRD_PARTY.search(item.path)]
    apps = [item for item in own if item.app] + [item for item in projects if item.app and item.path == getattr(source, "chosen", None)]
    if not apps:
        return technology("dotnet", ".NET", "supported", paths, app=None)
    apps = [item for item in apps if not item.frameworks or not all(OTHER_SYSTEM.search(name) for name in item.frameworks)] or apps
    published, wanted = _published(source, files), simple(repository_name)
    released = _published(source, [path for path in files if re.search(r"(^|/)(\.github/workflows/|\.?appveyor|azure-pipelines)", path, re.I)])

    def score(item):
        name = item.path.rsplit("/", 1)[-1].lower()
        stem = name.rsplit(".", 1)[0]
        names = {simple(stem), simple(item.text("AssemblyName"))}
        like = likeness(wanted, names)
        # Company.Product.App often becomes App.exe.
        ships = 2 * shipped(source, names | {simple(stem.rsplit(".", 1)[-1])})
        if name in released and not HELPER.search(stem) and not re.search(r"(viewer|server|tray|monitor)$", stem) and (ships or any(shipped(source, {simple(stem)[:end]}) for end in range(4, len(simple(stem))))):
            # The build job publishes this project, and can rename what comes out.
            ships = 3
        return ships, not INSTALLER.search(item.path[:-7]), item.desktop, name in published, like == 1, not HELPER.search(stem), like, -item.path.count("/")

    main = choose(source, apps, lambda item: item.path, score)
    label = "UWP" if main.family == "uwp" else next((text for name, text in (("UseWPF", "WPF"), ("UseWindowsForms", "Windows Forms"), ("UseWinUI", "WinUI")) if main.on(name)), "")
    title = ".NET Framework" if main.family == "framework" or main.family == "outdated" and "core" not in {_runtime(name)[0] for name in main.frameworks} else ".NET"
    details = ", ".join(filter(None, (label, *main.frameworks[:3])))
    kind, version = next((item for item in map(_runtime, main.frameworks) if item[0] in ("framework", "core")), ("", ()))
    old = f".NET {'Framework' if kind == 'framework' else 'Core'} {'.'.join(map(str, version))}"
    if main.family == "outdated" and (kind == "framework" or main.desktop):
        targets, findings = [], [finding("outdated-runtime", "blocker", f"{old} has no Windows Arm64 version",
                                         "Move the app to .NET Framework 4.x or a supported .NET version first.",
                                         main.first("TargetFramework", "TargetFrameworks", "TargetFrameworkVersion"), "runtime")]
    elif main.family == "framework":
        targets, findings = _framework(source, files, main)
    else:
        targets, findings = _modern(source, files, main)
        if main.family == "outdated":
            findings.append(finding("old-runtime", "review", f"{old} is out of support, and its downloads have no Windows Arm64 version",
                                    "Publish the app self-contained, which adds the Arm64 runtime from NuGet, or move to a supported .NET version.",
                                    main.first("TargetFramework", "TargetFrameworks"), "runtime"))
    used = _used_by(main, projects)
    for item in own:
        processor, pins = pinned(item)
        if pins and item is not main:
            needed = item in used
            findings.append(finding("pinned-library", "action" if needed else "review", f"{item.path.rsplit('/', 1)[-1]}{', which the app uses,' if needed else ''} is built only for {processor}",
                                    f"An Arm64 .NET app cannot load it{'' if needed else ' if it is a library'}. Build it as AnyCPU unless it needs one processor.",
                                    pins[:2], "target"))
    if main.family == "framework" and main.sdk and main.build().value("PlatformTarget") == "" and any(item.packages for item in used):
        findings.append(finding("package-can-force-x86", "review", "A NuGet package with native DLLs can turn this app into an x86 build",
                                "The .NET SDK can do that when PlatformTarget is not set. Run `portwright inspect` on the built app. If it says x86, set PlatformTarget to AnyCPU and ship the DLLs the app needs.",
                                [next(where for item in used for _, _, _, where in item.packages)], "dependency"))
    packages = _packages(source, files, used, {posixpath.dirname(item.path) for item in used})
    findings += _package_findings(_packages(source, files, own), packages)
    if not targets and main.family != "outdated":
        findings += _native_library_findings(source, files, used) + _processor_findings(source, files, used)
    findings += _sensor_findings(source, files, used, packages)
    for item in findings:
        if CAN_WRITE in item["fix"] and not _can_write(source, files, main, findings):
            item["fix"] = item["fix"].replace(CAN_WRITE, "")
    result = technology("dotnet", f"{title} ({details})" if details else title, "supported", [main.path, *(item.path for item in apps if item is not main)],
                      targets, findings, app=main.path, desktop=main.desktop, program=True, shipped=bool(score(main)[0]))
    unknown = sorted(package for key, (package, *_) in packages.items() if key not in NATIVE_PACKAGES and key not in SEPARATE and not MANAGED.match(key))
    if unknown:
        result["limits"].append(f"{count(len(unknown), 'NuGet package is', 'NuGet packages are')} not on Portwright's list, so x64 files inside would go unnoticed: "
                                f"{', '.join(unknown[:3])}{' and more' if len(unknown) > 3 else ''}.")
    return result
