"""Python apps shipped as a Windows EXE."""

import re
import tomllib

from ..sources import release_state
from .common import NOT_AN_APP, THIRD_PARTY, at, build_lines, count, finding, script_lines, simple, technology

PACKAGER = re.compile(r"(?<![\w-])(pyinstaller|nuitka|cx[_-]?freeze|py2exe|briefcase|pynsist)(?![\w-])", re.I)
CHECKED = "1 January 2027"
# The newest release had Windows x64 wheels but no Windows Arm64 wheel on PyPI on the date above, and is hard or impossible to build from source.
WITHOUT_ARM64 = {
    "pyqt5", "pyqtwebengine", "qscintilla", "pyside2", "tensorflow", "pygame", "kivy", "pyaudio", "grpcio", "pyarrow", "moderngl", "dearpygui",
    "windows-curses", "onnxruntime-gpu", "onnxruntime-directml", "cefpython3", "paddlepaddle", "vosk", "libtorrent", "panda3d", "pyzbar",
    "pylibdmtx", "python-magic-bin", "pysdl2-dll", "psycopg-binary", "psycopg2-binary", "py-mini-racer", "fiona", "tesserocr",
}
# These have a source package, but it stops with an error when Visual Studio compiles it for Arm64. Tried on 25 December 2026, and there was no newer version on the date above.
NOT_BUILDABLE = {"webrtcvad", "webrtcvad-wheels"}
ELSEWHERE = {"torch", "torchvision", "torchaudio"}
# Speed-ups for NVIDIA cards. The app usually works without them.
NVIDIA = re.compile(r"^(nvidia|cuda|cupy|pynvml)|-cu\d+$")
REQUIREMENTS = re.compile(r"(^|/)(requirements[^/]*\.(txt|in)|pyproject\.toml|setup\.(py|cfg)|Pipfile|environment\.ya?ml)$", re.I)


LOCKS = re.compile(r"(^|/)(uv|poetry|pdm)\.lock$")
# Requirements of the project's own checks and documents, or of another system.
NOT_SHIPPED = re.compile(r"(?<![a-z])(dev\w*|tests?|testing|docs?|documentation|(py)?lint\w*|flake8|mypy|sphinx|vulture|tox|check\w*|typing|types|ci|bench\w*|linux|mac(os)?|osx|darwin|unix|android|colab|docker|server)(?![a-z])", re.I)
OTHER_FOLDER = re.compile(r"(^|/)(linux|mac(os)?|docker)/", re.I)
# The name of a list in setup.py, or a section of a Pipfile or setup.cfg.
HEADING = re.compile(r"^\s*\[+([\w. -]+)\]|([\w-]+)[\"']?\s*[=:]\s*(\[\s*)?(#.*)?$")
EXTRAS = re.compile(r"\b(?:pip|uv|pipx)\b.{0,150}?(?:\.|\w)[\"']?\[([\w, -]+)\]|(?:--(?:extras?|group)|-E)[= ](?:[\"']([\w, -]+)[\"']|([\w,-]+))|--all-extras")
MAX_LOOKUPS = 150
CODE = re.compile(r"\.(pyw?|java|kt|[cm]?[jt]sx?|vue|svelte|c|cc|cpp|cxx|h|hpp|cs|vb|fs|go|rs|ahk|au3|lua|php|rb|swift|dart|pas|dpr|bas|ps1)$", re.I)
NOT_INSTALLED = "Only packages named in requirement or lock files were compared. Install them with Arm64 Python to be sure."
# Other requirement files, such as requirements-pyqt5.txt, are often alternatives.
MAIN_REQUIREMENTS = re.compile(r"(^|/)(requirements([-_.](win\w*|app|main|base|build|gui|prod\w*|release|runtime))?\.(txt|in)|pyproject\.toml)$", re.I)


def _outside(marker, processor=("arm64", "aarch64")):
    """Whether an environment marker excludes Windows, or excludes this processor."""
    def excluded(term):
        for name, operator, value in re.findall(r"(sys_platform|platform_system|os_name|platform_machine)\s*(==|!=)\s*[\"']+(\w+)", term):
            here = value.lower() in processor if name == "platform_machine" else value.lower() in ("win32", "windows", "nt")
            if (operator == "==") != here:
                return True
        for operator, major, minor, rest in re.findall(r"python(?:_full)?_version\s*(<=?|==|~=)\s*[\"']+(\d+)(?:\.(\d+|\*))?([^\"'\s]*)", term):
            # "~= 3.8" and "== 3.*" also mean every later Python 3.
            last = int(major), 99 if minor == "*" or operator == "~=" and not rest else int(minor or 0)
            # python.org has had a Windows Arm64 installer since version 3.11. A limit such as "< 3.11.3" still leaves 3.11.0.
            if last < (3, 11) or operator == "<" and last == (3, 11) and not rest.strip(".0"):
                return True
        return False

    return bool(marker) and all(excluded(term) for term in re.split(r"\bor\b", marker))


def _way_out(name):
    if name in NOT_BUILDABLE:
        return "Its source does not compile for Windows Arm64 yet. Ask its maintainers to add that, or build a corrected copy."
    return "Build it from source, or move to a replacement that has one."


def _elsewhere(line):
    return _outside(line.partition(";")[2])


def _plain(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _toml(source, path):
    try:
        return tomllib.loads(source.read(path))
    except (tomllib.TOMLDecodeError, LookupError, RecursionError):
        return {}


def _wheels(files):
    """What a set of release files means for Windows Arm64: ready, library (installs without its DLL), source (only x64 wheels, but it can be built) or none."""
    wheels = [name.lower() for name in files if name.lower().endswith(".whl")]
    # A Windows wheel for every Python version holds a ready-made DLL or program, and the general wheel does not.
    if any(re.search(r"-none-(win_amd64|win32)\.whl$", name) for name in wheels) and any(name.endswith("-any.whl") for name in wheels) and not any("win_arm64" in name for name in wheels):
        return "library"
    if not any(re.search(r"win_amd64|win32", name) for name in wheels) or any("win_arm64" in name or name.endswith("-any.whl") for name in wheels):
        return "ready"
    return "source" if any(name.lower().endswith((".tar.gz", ".zip", ".tar.bz2")) for name in files) else "none"


def _direct(source, declared, extras_used=()):
    """Packages that the app asks for, as {name: (spelling, pinned version, evidence)}."""
    main = source.__dict__.setdefault("main_packages", set())
    found, optional, left_out = {}, source.__dict__.setdefault("optional_packages", set()), source.__dict__.setdefault("left_out", {})

    def add(text, path, line=None):
        match = re.match(r"\s*([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*(?:==\s*([\w.]+))?", text)
        if match:
            marker = text.partition(";")[2]
            where = {"path": path, "line": line, "excerpt": text.strip()[:160]} if line else at(path, source.read(path), next((part for part in (text, f"{match[1]} =", match[1]) if part in source.read(path)), ""))
            name = _plain(match[1])
            if not _outside(marker):
                # One file can say what the app needs, and another which version is installed.
                if name not in found or match[2] and not found[name][1]:
                    found[name] = match[1], match[2], where
                if MAIN_REQUIREMENTS.search(path):
                    main.add(name)
            elif not _outside(marker, ("amd64", "x86_64")):
                left_out.setdefault(name, (match[1], where))

    for path in declared:
        name = path.rsplit("/", 1)[-1]
        if NOT_SHIPPED.search(name) or OTHER_FOLDER.search(path):
            continue
        if name.lower().endswith((".txt", ".in")):
            for number, line in enumerate(source.read(path).splitlines(), 1):
                if re.match(r"\s*[A-Za-z0-9][\w.-]*\s*(\[|[=<>!~;#,]|$)", line):
                    add(re.sub(r"\s#.*", "", line), path, number)
        elif name == "pyproject.toml":
            data = _toml(source, path)
            project, poetry = data.get("project") or {}, (data.get("tool") or {}).get("poetry") or {}
            extras = {**(project.get("optional-dependencies") or {}), **(data.get("dependency-groups") or {})}
            optional.update(_plain(re.match(r"[\w.-]*", item)[0]) for group, items in extras.items() if group not in extras_used and "*" not in extras_used for item in items if isinstance(item, str))
            optional.update(_plain(item) for item, options in (poetry.get("dependencies") or {}).items() if isinstance(options, dict) and options.get("optional"))
            installed = [item for group, items in extras.items() if group in extras_used for item in items if isinstance(item, str)]
            optional.difference_update(_plain(re.match(r"[\w.-]*", item)[0]) for item in [*(project.get("dependencies") or []), *installed])
            groups = {"": project.get("dependencies") or [], **(project.get("optional-dependencies") or {}), **(data.get("dependency-groups") or {})}
            for group, items in groups.items():
                for item in items if isinstance(items, list) and not NOT_SHIPPED.search(group) else ():
                    if isinstance(item, str):
                        add(item, path)
            for item, version in (poetry.get("dependencies") or {}).items():
                options = version if isinstance(version, dict) else {"version": version}
                if item.lower() != "python":
                    add(f"{item} ; {options.get('markers') or (options.get('platform') and 'sys_platform == ' + repr(options['platform'])) or ''}", path)
    return found


def _installed_extras(source, files):
    """Optional groups that a build script installs, such as gui in `pip install .[gui]`. A star means all of them."""
    found = set()
    for item in script_lines(source, files, EXTRAS):
        for match in EXTRAS.finditer(item["excerpt"]):
            found |= {"*"} if "--all-extras" in match[0] else set(re.split(r"[\s,]+", (match[1] or match[2] or match[3]).strip()))
    return found


def _locked(source, files, extras_used=()):
    """Packages that a lock file installs on Windows, as {name: (version, release files, evidence)}."""
    path = min((path for path in files if LOCKS.search(path)), key=lambda path: path.count("/"), default=None)
    packages = [item for item in _toml(source, path).get("package") or [] if isinstance(item, dict) and isinstance(item.get("name"), str)] if path else []
    if not packages:
        return {}
    by_name = {}
    for item in packages:
        by_name.setdefault(_plain(item["name"]), []).append(item)
    if path.endswith("uv.lock"):
        queue = [_plain(item["name"]) for item in packages if {"editable", "virtual"} & set(item.get("source") or {})]
        own, wanted = set(queue), set()
        while queue:
            name = queue.pop()
            if name in wanted:
                continue
            wanted.add(name)
            for item in by_name.get(name, ()):
                extras = [entry for group, entries in (item.get("optional-dependencies") or {}).items() if name in own and (group in extras_used or "*" in extras_used) for entry in entries]
                queue += [_plain(entry["name"]) for entry in [*(item.get("dependencies") or []), *extras] if not _outside(entry.get("marker", ""))]
        wanted -= own
    else:
        wanted = {name for name, items in by_name.items() for item in items if not item.get("optional") and not _outside(str(item.get("markers") or item.get("marker") or ""))
                  and {"main", "default"} & set(item.get("groups") or [item.get("category", "main")])}
    found, text = {}, source.read(path)
    for name in wanted:
        for item in by_name.get(name, ())[-1:]:
            listed = [entry.get("url") or entry.get("file") or entry.get("filename") or entry.get("path") or "" for entry in [*(item.get("wheels") or []), *(item.get("files") or []), item.get("sdist") or {}] if isinstance(entry, dict)]
            found[name] = str(item.get("version", "")), [url.rsplit("/", 1)[-1] for url in listed], at(path, text, f'name = "{item["name"]}"')
    return found


def _or_nothing(read, *arguments):
    """The packages in a file, or none when the file has a form that nobody expected."""
    try:
        return read(*arguments)
    except (AttributeError, KeyError, TypeError):
        return {}


def package_findings(source, files, declared) -> list[dict]:
    """Packages without a Windows Arm64 wheel, from the lock file and, for a public repository, from PyPI."""
    extras = _installed_extras(source, files)
    direct, locked = _or_nothing(_direct, source, declared, extras), _or_nothing(_locked, source, files, extras)
    state = {name: _wheels(names) for name, (_, names, _) in locked.items()}
    left_out = {name: item for name, item in source.__dict__.get("left_out", {}).items() if name not in direct}
    names = sorted({name for name in direct if name not in locked} | {name for name, value in state.items() if value != "ready"} | set(direct) & (WITHOUT_ARM64 | ELSEWHERE))
    urls = {f"https://pypi.org/pypi/{name}/json": name for name in [*names[:MAX_LOOKUPS], *sorted(left_out)[:10]]}
    published = {urls[url]: data for url, data in source.look_up(list(urls)).items() if isinstance(data, dict)}
    findings, build = [], []
    certain = any(MAIN_REQUIREMENTS.search(path) for path in declared)
    for name in sorted({*direct, *locked}):
        spelling, pin, where = direct.get(name) or (name, None, None)
        version, _, lock = locked.get(name) or (pin, None, None)
        where = where or lock
        latest = _wheels([item["filename"] for item in published[name].get("urls") or []]) if name in published else None
        if name in ELSEWHERE:
            findings.append(finding("wheel-elsewhere", "review", f"{spelling} has no Windows Arm64 wheel on PyPI",
                                    "Check the project's own download index for Arm64 builds.", [where], "dependency"))
            continue
        older = published.get(name, {}).get("releases", {}).get(version or "")
        used = state.get(name) or (_wheels([item["filename"] for item in older]) if older else latest)
        if used == "ready" and (latest or name in locked):
            continue
        if latest == "ready":
            if NVIDIA.search(name):
                continue
            findings.append(finding("wheel-too-old", "action", f"{spelling} {version} has no Windows Arm64 wheel, but a newer version does",
                                    f"Version {published[name]['info']['version']} has one.", [where], "dependency"))
        elif name in WITHOUT_ARM64 | NOT_BUILDABLE and latest != "ready" or (latest or used) == "none":
            checked = "PyPI was checked just now." if name in published else f"Checked {CHECKED}." if name in WITHOUT_ARM64 | NOT_BUILDABLE else "The lock file lists none, and no source package."
            fix = f"{checked} {_way_out(name)}"
            level = "blocker" if name in locked or not certain or name in source.main_packages else "review"
            if name in source.optional_packages and name not in locked:
                level = "review"
            if NVIDIA.search(name):
                level, fix = "review", f"{checked} Find out whether the app works without it, and leave it out of the Arm64 build."
            elif PACKAGER.fullmatch(name):
                fix = f"{checked} It cannot package an Arm64 app. Use a tool that can, such as PyInstaller."
            findings.append(finding("wheel-without-arm64", level, f"{spelling} has no Windows Arm64 wheel on PyPI", fix, [where], "dependency"))
        elif (latest or used) == "library":
            findings.append(finding("wheel-without-library", "review", f"{spelling} installs on Arm64 without the Windows library it needs",
                                    "Only its x64 and x86 wheels contain that library. Get an Arm64 build of it, or check that the app works without it.", [where], "dependency"))
        elif (latest or used) == "source":
            build.append((spelling, where))
    if build:
        listed = ", ".join(name for name, _ in build[:4]) + (f" and {len(build) - 4} more" if len(build) > 4 else "")
        findings.append(finding("wheel-from-source", "review", f"{count(len(build), 'package has', 'packages have')} no Windows Arm64 wheel, but can be built from source",
                                f"Installing {listed} with Arm64 Python needs the Visual Studio C++ tools.", [where for _, where in build], "dependency"))
    now = {name: published[name]["info"]["version"] for name in left_out if name in published and any("win_arm64" in item["filename"] for item in published[name].get("urls") or [])}
    for name, version in sorted(now.items()):
        findings.append(finding("wheel-now-available", "review", f"{left_out[name][0]} has a Windows Arm64 wheel now, but the project leaves it out on Arm64",
                                f"Version {version} has one. Remove the condition, then test the feature that uses it.", [left_out[name][1]], "dependency"))
    rest = [item for name, item in sorted(left_out.items()) if name not in now]
    if rest:
        findings.append(finding("left-out-on-arm", "review", f"The project leaves out {count(len(rest), 'package')} on Arm64: {', '.join(name for name, _ in rest[:3])}{f' and {len(rest) - 3} more' if len(rest) > 3 else ''}",
                                "Find out which features need them, and what the app does without them.", [where for _, where in rest], "dependency"))
    return findings


def _script(source, files, code, wanted):
    """The script that starts an app which runs from source, when most of the code is Python."""
    written = [path for path in files if CODE.search(path)]
    if len(code) < len(written) / 2:
        return None
    own = [path for path in code if path.count("/") <= 2 and not NOT_AN_APP.search(path) and not THIRD_PARTY.search(path)]
    def like(path):
        name = simple(path.rsplit("/", 1)[-1].rpartition(".")[0])
        return name in {"main", "app", "run", "gui", "launcher", "start"} or len(name) > 3 and wanted.startswith(name)

    own.sort(key=lambda path: (path.count("/"), not like(path), path))
    own = [path for path in own if like(path) or not path.count("/") and path != "setup.py"][:20]
    source.prefetch(own)
    named = [path for path in own if like(path) and not path.count("/") or re.search(r"^if __name__\s*==", source.read(path), re.M)]
    if named:
        return named[0]
    package = [path for path in code if path.endswith("/__main__.py") and path.count("/") <= 2 and not NOT_AN_APP.search(path)]
    return min(package, key=lambda path: (path.count("/"), path)) if package else None


def assess(source, files, repository_name=""):
    code = [path for path in files if path.endswith((".py", ".pyw"))]
    if not code:
        return None
    declared = [path for path in files if REQUIREMENTS.search(path) and not THIRD_PARTY.search(path)]
    declared = sorted(declared, key=lambda path: (not MAIN_REQUIREMENTS.search(path), path.count("/")))[:20]
    specs = [path for path in files if path.endswith(".spec")][:5]
    builders = [path for path in code if re.search(r"(^|/)(build|make|release|package|compile|freeze|setup)[^/]*\.pyw?$", path, re.I)][:10]
    source.prefetch([*declared, *specs, *builders])
    packaged = [item for item in script_lines(source, files, PACKAGER) if not item["path"].endswith(".iss")]
    for path in [*specs, *declared, *builders]:
        text = source.read(path)
        match = re.search(r"\bAnalysis\s*\(", text) if path.endswith(".spec") else PACKAGER.search(text)
        if match:
            packaged.append(at(path, text, match[0]))
    if not packaged:
        script = _script(source, files, code, simple(repository_name))
        if not script:
            return technology("python", "Python", "preview", declared, app=None)
        built = any(name.lower().endswith((".exe", ".msi", ".msix", ".msixbundle")) for name in release_state(source.release)["windows"])
        change = finding("build-on-arm", "action", "No Windows Arm64 build was found", "Make the release download again with Arm64 Python.", [], "target") if built else finding(
            "run-on-arm", "action", "The app runs from source, so there is nothing to build", "Install Arm64 Python on the Windows on Arm PC. Python for x64 also runs there, but emulated.", [], "setting")
        result = technology("python", "Python", "preview", [script], (), [change, *package_findings(source, files, declared)], app=script, desktop=False, program=False, fallback=True)
        result["limits"].append(NOT_INSTALLED if declared else "The project has no list of the packages it needs, so they were not checked.")
        return result
    packaged.sort(key=lambda item: item["path"] != getattr(source, "chosen", None))
    tool = next((match[1] for item in packaged if (match := PACKAGER.search(item["excerpt"]))), "PyInstaller")
    targets = build_lines(source, files, re.compile(r"windows-11(-vs\d+)?-arm\b|(?<![a-z])win(dows)?[-_]?arm64", re.I))
    findings = []
    if not targets:
        findings.append(finding("build-on-arm", "action", "No Windows Arm64 build was found",
                                f"Run the same build with Arm64 Python on a Windows on Arm PC or a windows-11-arm GitHub runner. {tool} packages the Python it runs on.",
                                packaged[:3], "target"))
    findings += package_findings(source, files, declared)
    for path in declared:
        # Files that cannot be read as a list of packages.
        text, heading = "" if path.lower().endswith((".txt", ".in", "pyproject.toml")) or OTHER_FOLDER.search(path) else source.read(path), ""
        for number, line in enumerate(text.splitlines(), 1):
            if named := HEADING.search(line):
                heading = named[1] or named[2]
            if NOT_SHIPPED.search(heading):
                continue
            match = re.match(r"""\s*(?:-\s*)?["']?([A-Za-z][\w.-]*)(\[[^\]]*\])?\s*(["',;#]|[=<>!~]=?|\^|$|\s*=\s*["'{])""", line)
            name = re.sub(r"[_.]+", "-", match[1]).lower() if match and not _elsewhere(line) else ""
            where = [{"path": path, "line": number, "excerpt": line.strip()[:160]}]
            if name in WITHOUT_ARM64 | NOT_BUILDABLE:
                findings.append(finding("wheel-without-arm64", "blocker", f"{match[1]} has no Windows Arm64 wheel on PyPI", f"Checked {CHECKED}. {_way_out(name)}", where, "dependency"))
            elif name in ELSEWHERE:
                findings.append(finding("wheel-elsewhere", "review", f"{match[1]} has no Windows Arm64 wheel on PyPI",
                                        "Check the project's own download index for Arm64 builds.", where, "dependency"))
    findings = list({item["title"]: item for item in findings}.values())
    result = technology("python", f"Python ({tool})", "preview", [item["path"] for item in packaged[:3]], targets, findings, app=packaged[0]["path"], desktop=True, program=True)
    result["limits"].append(NOT_INSTALLED)
    return result
