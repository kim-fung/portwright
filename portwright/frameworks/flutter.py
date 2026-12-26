"""Flutter apps for Windows."""

import gzip
import io
import itertools
import posixpath
import re
import tarfile
import zlib

from ..pe import library_arch, read_binary
from ..sources import ARM64
from .common import DOWNLOADS, NOT_AN_APP, THIRD_PARTY, X64_FILE, _excluded, arm_runner_jobs, at, choose, count, evidence, finding, is_comment, likeness, script_lines, simple, technology

# The first stable version with an Arm64 SDK and engine for Windows. Older ones build an x64 app without an error.
FIRST = (3, 44)
BUILDS = re.compile(r"\b(flutter|fvm|fastforge|flutter_distributor|dart)(\.bat)?\b", re.I)
VERSION = re.compile(r"(?:flutter[-_]version|\"flutter\"|\"flutterSdkVersion\")[\"']?\s*[:=]\s*[\"']?v?(\d+)\.(\d+)[.\w]*", re.I)
# A name such as ${ARCH} in the path would mean that the build picks a folder for each processor.
X64_FOLDER = re.compile(r"[\\/](x64|x86_64|amd64|win64)(?:[\\/](?:[^\s\"'()]*?([\w.-]+\.(?:lib|dll)))?|(?=[\"'\s)]|$))", re.I)
REFUSES = re.compile(r"message\s*\(\s*FATAL_ERROR[^)]{0,300}(x64|x86_64|64-bit|arm64)", re.I)
# pub.dev under its old name, and the copies of it that people in China use. A company's own server can hold other packages with the same names.
PACKAGE_SITE = re.compile(r"https?://(pub\.dev|pub\.dartlang\.org|pub\.flutter-io\.cn|mirrors\.tuna\.tsinghua\.edu\.cn/dart-pub)/?$", re.I)
CHECKED = "25 December 2026"
MAX_PLUGINS, MAX_ARCHIVE, MAX_UNPACKED, MAX_ENTRIES = 40, 25_000_000, 150_000_000, 20_000
# Plugins with files for x64 only on Windows, and the first version with Arm64 files, or None. Read from the packages themselves on the date above.
X64_PLUGINS = {
    **dict.fromkeys(("agora_rtc_engine", "audio_tags_lofty", "firebase_core", "flutter_avif_windows", "flutter_js", "isar_community_flutter_libs", "isar_flutter_libs", "media_kit_libs_windows_audio",
                     "media_kit_libs_windows_video", "native_animated_image_windows", "onnxruntime", "syncfusion_pdfviewer_windows", "zego_express_engine", "zego_zim")),
    "desktop_webview_window": "0.4.0", "flutter_webrtc": "1.5.0", "fvp": "0.20.0", "metadata_god": "0.4.0", "record_windows": "1.0.0", "sherpa_onnx_windows": "2.0.0", "smtc_windows": "0.1.3",
}

# What is known about the most used ones. The first needs one file replaced, so it does not have to wait for anyone.
SWAP = {"media_kit_libs_windows_audio": "media-kit publishes an Arm64 libmpv separately. After the build, replace libmpv-2.dll with the one from an mpv-dev-aarch64 archive: https://github.com/media-kit/libmpv-win32-video-cmake/releases"}
WAITS = {"media_kit_libs_windows_video": "An open pull request adds Arm64, and explains how to use it before it is merged: https://github.com/media-kit/media-kit/pull/1481. A small test app built that way starts natively.",
         "firebase_core": "Google has no Arm64 version of its C++ libraries for Windows yet: https://github.com/firebase/firebase-cpp-sdk/issues/1470. Leave Firebase out of the Arm64 build, or use its web API there."}


def _version(text):
    return tuple(int(part) for part in re.findall(r"\d+", text.partition("-")[0])[:3])


def _locked(text) -> dict:
    """The packages in pubspec.lock as {name: {source, version, url, path, ref}}."""
    found = {}
    for block in re.split(r"^  (?=\S)", f"\n{text}".partition("\npackages:")[2], flags=re.M)[1:]:
        name = block.partition(":")[0].strip("\"'")
        found[name] = {key: value.strip("\"' ") for key, value in re.findall(r"^\s+(source|version|url|path|resolved-ref):[ ]*(\S.*?)\s*$", block, re.M)}
    return found


def plugin_problem(files) -> str:
    """Why a plugin does not work in an Arm64 app, judged by the files of its windows folder: {path: bytes}. Empty when nothing speaks against it."""
    build = "\n".join(re.sub(r"(^|\s)#.*", "", data.decode("utf-8", "replace")) for path, data in files.items() if re.search(r"CMakeLists\.txt$|\.cmake$", path))
    arches = {}
    for path, data in files.items():
        if re.search(r"\.(dll|lib)$", path, re.I) and not path.lower().endswith("webview2loader.dll"):
            try:
                arches[path] = library_arch(data) if path.lower().endswith(".lib") else read_binary(io.BytesIO(data)).arch
            except (ValueError, LookupError):
                continue
    refuses = REFUSES.search(build)
    # Its own test for the processor settles it, whatever it does with the answer.
    if ARM64.search(REFUSES.sub("", build)) or any("arm64" in arch for arch in arches.values()):
        return ""
    x64 = sorted(path.rsplit("/", 1)[-1] for path, arch in arches.items() if arch == "x64")
    if x64:
        return f"It brings {x64[0]}{f' and {len(x64) - 1} more' if len(x64) > 1 else ''} for x64 only."
    download = next((match for line in build.splitlines() if (match := X64_FILE.search(line))), None) if DOWNLOADS.search(build) else None
    if download:
        return f"It downloads {re.split(r'[/=]', download[0])[-1]}."
    folder = max((match for line in build.splitlines() if (match := X64_FOLDER.search(line))), key=lambda match: bool(match[2]), default=None)
    if folder:
        return f"Its build uses libraries for x64 only{f', such as {folder[2]}' if folder[2] else ''}."
    return "Its build stops on any other processor than x64." if refuses else ""


def _archive(data) -> dict:
    """The windows folder of a package from pub.dev. A small file can unpack to an enormous one, so there is a limit."""
    found = {}
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as packed:
            unpacked = packed.read(MAX_UNPACKED + 1)
        if len(unpacked) > MAX_UNPACKED:
            return {}
        with tarfile.open(fileobj=io.BytesIO(unpacked), mode="r:") as archive:
            for item in itertools.islice(archive, MAX_ENTRIES):
                if item.isfile() and not item.issparse() and item.name.startswith("windows/") and item.size <= MAX_ARCHIVE and len(found) < 400:
                    found[item.name] = archive.extractfile(item).read()
    except (tarfile.TarError, OSError, EOFError, ValueError, zlib.error):
        return {}
    return found


def _published(source, wanted) -> dict:
    """Problems of packages on pub.dev, as {(name, version): problem}. One that could not be read is left out."""
    if not getattr(source, "archives", False):
        return {}
    urls = {f"https://pub.dev/api/archives/{name}-{version}.tar.gz": (name, version) for name, version in wanted}
    found, waiting = {}, list(urls)
    while waiting:
        # A few at a time, because each one can be large.
        few, waiting = waiting[:8], waiting[8:]
        found |= {urls[url]: plugin_problem(files) for url, data in source.look_up(few, raw=True).items() if (files := _archive(data))}
    return found


def _plugins(source, files, folder) -> tuple[list[dict], list[str]]:
    """What the Windows plugins of the app need, and the plugins that could not be checked."""
    listed = f"{folder}windows/flutter/generated_plugins.cmake"
    if listed not in source.files:
        return [], []
    text = source.read(listed)
    names = [name for block in re.findall(r"list\(APPEND FLUTTER_(?:FFI_)?PLUGIN_LIST\s+([^)]*)\)", text) for name in block.split()][:MAX_PLUGINS]
    lock = next((path for path in (f"{posixpath.join(parent, 'pubspec.lock')}" for parent in _parents(folder)) if path in source.files), None)
    locked = _locked(source.read(lock)) if lock else {}
    hosted = {name: locked[name]["version"] for name in names if locked.get(name, {}).get("source") == "hosted" and PACKAGE_SITE.match(locked[name].get("url", "https://pub.dev"))
              and re.fullmatch(r"\w+", name) and re.fullmatch(r"\d[\w.+-]*", locked[name].get("version", ""))}
    now = _published(source, hosted.items())
    result = []

    def add(name, problem, version=None, first=None, checked="", instead=None):
        where = [at(lock, source.read(lock), f"  {name}:") if lock and name in locked else at(listed, text, name)]
        if first:
            result.append(finding("package-too-old", "action", f"The Flutter plugin {name} {version} has no Windows Arm64 files", f"{problem} Update it to {first} or later.", where, "dependency"))
        elif instead:
            result.append(finding("plugin-without-arm64", "action", f"The Flutter plugin {name} {version} has no Windows Arm64 files",
                                  f"{problem} {instead}", where, "dependency"))
        elif name in SWAP:
            result.append(finding("plugin-without-arm64", "action", f"The Flutter plugin {name} has no Windows Arm64 files", f"{problem} {SWAP[name]}", where, "dependency"))
        else:
            result.append(finding("plugin-without-arm64", "blocker", f"The Flutter plugin {name} has no Windows Arm64 files",
                                  f"{problem} {checked} ".replace("  ", " ") + WAITS.get(name, "Ask its maintainers for an Arm64 version, use a fork that has one, or leave out the feature that uses it."), where, "dependency"))

    bad = {name: problem for (name, _), problem in now.items() if problem}
    answers = {url.rsplit("/", 1)[1]: data for url, data in source.look_up([f"https://pub.dev/api/packages/{name}" for name in bad]).items() if isinstance(data, dict)}
    latest = {name: str(data["latest"].get("version")) for name, data in answers.items() if isinstance(data.get("latest"), dict)}
    instead = {}
    for name in latest:
        other, now_has = str(answers[name].get("replacedBy") or ""), answers[name]["latest"].get("pubspec")
        if re.fullmatch(r"\w+", other):
            instead[name] = f"pub.dev says that {other} has replaced it. Check that {other} supports Windows Arm64, and move to it."
        elif isinstance(now_has, dict) and "windows" not in str(now_has.get("flutter")):
            # Dart can build C code itself now, so some packages no longer need a plugin for it.
            instead[name] = f"Version {latest[name]} no longer brings Windows files of its own. Read in its changelog what takes their place, and move to that."
    newer = _published(source, [(name, version) for name, version in latest.items() if version != hosted[name]])
    for name, problem in sorted(bad.items()):
        fixed = newer.get((name, latest.get(name))) == ""
        add(name, problem, hosted[name], latest[name] if fixed else None, "The newest version on pub.dev was checked just now." if latest.get(name) == hosted[name] or (name, latest.get(name)) in newer else "", instead.get(name))
    for name, version in sorted(hosted.items()):
        first = X64_PLUGINS.get(name, "")
        if (name, version) not in now and first != "" and (first is None or _version(version) < _version(first)):
            add(name, f"Checked {CHECKED}.", version, first)
    for name in names:
        # Plugins that are part of the repository.
        path = locked.get(name, {}).get("path", "") if locked.get(name, {}).get("source") == "path" else ""
        inside = posixpath.normpath(posixpath.join(posixpath.dirname(lock or folder), path, "windows")) + "/" if path else ""
        own = [item for item in source.files if inside and item.startswith(inside) and re.search(r"(CMakeLists\.txt|\.cmake|\.dll|\.lib)$", item, re.I) and source.sizes.get(item, 0) <= 8_000_000][:40]
        source.prefetch(own)
        problem = plugin_problem({item: source.read_bytes(item) for item in own})
        if problem:
            result.append(finding("plugin-without-arm64", "action", f"The project's own plugin {name} supports only x64", f"{problem} Add the Arm64 version there.", [{"path": own[0], "line": None, "excerpt": ""}], "dependency"))
    return result, [name for name in names if name not in hosted and locked.get(name, {}).get("source") in ("git", "hosted")]


def _parents(folder):
    folder = folder.rstrip("/")
    while folder:
        yield folder
        folder = posixpath.dirname(folder)
    yield ""


def _too_old(source, files, folder) -> list[dict]:
    """The Flutter version that the project or its workflows pin, when it can only build x64 apps for Windows."""
    pinned = [path for path in (f"{folder}.fvmrc", ".fvmrc", f"{folder}.fvm/fvm_config.json", ".fvm/fvm_config.json") if path in source.files]
    pinned += [path for path in files if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path)]
    found = []
    for path in pinned:
        text = source.read(path)
        # Old versions in comments and in the jobs for other systems say nothing about the Windows app.
        other = _excluded(text) if path.startswith(".github/") else ()
        found += [((int(match[1]), int(match[2])), evidence(path, number, line)) for number, line in enumerate(text.splitlines(), 1)
                  if number not in other and not is_comment(line) for match in VERSION.finditer(line)]
    if not found or max(version for version, _ in found) >= FIRST:
        return []
    version, where = max(found, key=lambda item: item[0])
    return [finding("flutter-too-old", "action", f"Flutter {version[0]}.{version[1]} builds only x64 apps for Windows",
                    f"Update Flutter to {FIRST[0]}.{FIRST[1]} or later first. An older version gives an x64 app on Windows on Arm, without an error.", [where], "target")]


def assess(source, files, repository_name=""):
    folders = {path.partition("windows/runner/")[0] for path in files if "windows/runner/" in path}
    apps = [path for path in files if path.rsplit("/", 1)[-1] == "pubspec.yaml" and path[:-len("pubspec.yaml")] in folders and not THIRD_PARTY.search(path) and not NOT_AN_APP.search(path)]
    if not apps:
        return None
    source.prefetch(apps)
    wanted = simple(repository_name)

    def score(path):
        name = re.search(r"^name:\s*[\"']?(\w+)", source.read(path), re.M)
        return likeness(wanted, {simple(name[1])} if name else ()), -path.count("/")

    main = choose(source, apps, lambda path: path, score)
    folder = main[:-len("pubspec.yaml")]
    targets = arm_runner_jobs(source, files, BUILDS)
    findings = []
    if not targets:
        builds = script_lines(source, files, re.compile(r"\bflutter(\.bat)? build windows\b", re.I))
        findings.append(finding("add-flutter-target", "action", "No Windows Arm64 build was found",
                                f"Run `flutter build windows` with Flutter {FIRST[0]}.{FIRST[1]} or later on a Windows on Arm PC or a windows-11-arm GitHub runner. An x64 PC cannot build it. "
                                "Flutter has no ready-made download for Windows Arm64, so clone it from GitHub.", builds[:3] or [at(main, source.read(main), "name:")], "target"))
    plugins, unknown = _plugins(source, files, folder)
    result = technology("flutter", "Flutter", "preview", [main, *(path for path in apps if path != main)], targets, findings + _too_old(source, files, folder) + plugins, app=main, desktop=True, program=True,
                        # Deep inside a repository, it is usually one part of a larger program.
                        shell=main.count("/") <= 2)
    if unknown:
        result["limits"].append(f"{count(len(unknown), 'Windows plugin comes', 'Windows plugins come')} from Git or another server and {'was' if len(unknown) == 1 else 'were'} not checked: {', '.join(unknown[:3])}{f' and {len(unknown) - 3} more' if len(unknown) > 3 else ''}.")
    return result
