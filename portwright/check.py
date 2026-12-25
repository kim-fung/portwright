"""Read-only Windows Arm64 readiness check for a local checkout or a public GitHub repository."""

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__"}
ARM64 = re.compile(r"(?<![a-z0-9])(arm64|aarch64)(?![0-9])", re.I)
WINDOWS_ASSET = re.compile(r"\.(exe|msi|msix|msixbundle|appx|appxbundle)$", re.I)
ARCHIVE_ASSET = re.compile(r"\.(zip|7z|tar\.gz|tgz|nupkg)$", re.I)
WINDOWS_WORD = re.compile(r"(?<![a-z])(windows|win32|win64|win|msvc)(?![a-z])", re.I)
NOT_DOWNLOADS = re.compile(r"blockmap|symbols|debug|\.pdb|sbom", re.I)
BUILDER_CONFIG = re.compile(r"(^|/)electron-builder(\.[\w-]+)*\.(ya?ml|json5?|toml|[cm]?js|ts)$", re.I)
FORGE_CONFIG = re.compile(r"(^|/)forge\.config\.([cm]?js|[cm]?ts)$", re.I)
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock"}
IGNORED = re.compile(r"(^|/)(tests?|__tests__|fixtures?|examples?|docs)/|\.(test|spec)\.", re.I)
X64_PACKAGE = re.compile(
    r"(?<![\w@/.-])((?:@[\w.-]+/)?[\w.-]*(?<![a-z])(?:win32|windows|win)-x64(?:-(?:msvc|gnu))?)(?![\w.-]*/)", re.I
)
# Common Electron dependencies that compile or download a platform-specific binary.
KNOWN_NATIVE = {
    "better-sqlite3", "better-sqlite3-multiple-ciphers", "sqlite3", "node-pty", "keytar", "koffi", "serialport",
    "uiohook-napi", "ffmpeg-static", "ffprobe-static", "sharp", "canvas", "robotjs", "usb", "bcrypt", "argon2",
    "onnxruntime-node", "node-llama-cpp", "sherpa-onnx-node", "windows-focus-assist", "ref-napi", "ffi-napi",
}
# Install scripts that do not ship a Windows binary with the app.
HARMLESS_SCRIPTS = {
    "core-js", "core-js-pure", "protobufjs", "es5-ext", "fsevents", "electron", "electron-winstaller", "esbuild",
    "@sentry/cli", "highlight.js", "html-to-docx", "tesseract.js", "@google/genai",
}
# Packages that install cleanly but refuse to run in a native Windows Arm64 process.
KNOWN_PROBLEMS = {
    "ps-list": "throws on Windows Arm64 through version 9.0.0; https://github.com/sindresorhus/ps-list/issues/60",
}
UPDATER_FILE = re.compile(r"(^|/)[^/]*(updat|upgrad)[^/]*\.([cm]?js|[cm]?ts)$", re.I)
# A versioned name or a filter by extension. Fixed names are usually helpers such as powershell.exe.
INSTALLER_NAME = re.compile(
    r"""`[^`]*\$\{[^`]*\.(?:exe|msi)`|version\w*\s*\+\s*["'][^"']*\.(?:exe|msi)["']|"""
    r"""endsWith\(\s*["'`]\.(?:exe|msi)["'`]|\\\.(?:exe|msi)\$/""", re.I
)
UPDATERS = {"electron-updater", "update-electron-app"}
MAX_FILE = 30_000_000


class LocalSource:
    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("The target must be a directory.")
        self.label = str(self.root)
        self.release = None
        self.files = []
        for directory, dirs, files in os.walk(self.root, followlinks=False):
            dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS
                             and not (Path(directory) / name).is_symlink())
            for name in sorted(files):
                path = Path(directory) / name
                if not path.is_symlink():
                    self.files.append(path.relative_to(self.root).as_posix())

    def read(self, name: str) -> str:
        path = self.root / name
        if path.stat().st_size > MAX_FILE:
            raise ValueError(f"File is too large to inspect: {name}")
        return path.read_bytes().decode("utf-8-sig", errors="replace")


class GitHubSource:
    def __init__(self, repository: str):
        self.label = f"https://github.com/{repository}"
        self.repository = repository
        self.revision = self._api(f"repos/{repository}/commits/HEAD")["sha"]
        tree = self._api(f"repos/{repository}/git/trees/{self.revision}?recursive=1")
        self.truncated = bool(tree.get("truncated"))
        self.blobs = {
            item["path"]: item['sha'] for item in tree["tree"]
            if item["type"] == "blob" and not SKIP_DIRS.intersection(item["path"].split("/")[:-1])
        }
        self.files = list(self.blobs)
        self.manifests = {}
        try:
            self.release = self._api(f"repos/{repository}/releases/latest")
        except LookupError:
            self.release = None

    @staticmethod
    def _open(url: str, headers: dict) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": "portwright", **headers})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read(MAX_FILE + 1)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise LookupError(f"Not found: {url}") from error
            if error.code in {403, 429}:
                raise ValueError("GitHub's rate limit was reached; set GITHUB_TOKEN and retry.") from error
            raise ValueError(f"GitHub request failed with HTTP {error.code}: {url}") from error
        except urllib.error.URLError as error:
            raise ValueError(f"GitHub could not be reached: {error.reason}") from error
        if len(data) > MAX_FILE:
            raise ValueError(f"Response is too large to inspect: {url}")
        return data

    def _api(self, path: str) -> dict:
        headers = {"Accept": "application/vnd.github+json"}
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return json.loads(self._open(f"https://api.github.com/{path}", headers))

    def read(self, name: str) -> str:
        if name in self.manifests:
            return self.manifests[name]
        url = f"https://raw.githubusercontent.com/{self.repository}/{self.revision}/{urllib.parse.quote(name)}"
        try:
            data = self._open(url, {})
        except ValueError as error:
            if not isinstance(error.__cause__, urllib.error.HTTPError) or error.__cause__.code < 500:
                raise
            blob = self._api(f'repos/{self.repository}/git/blobs/{self.blobs[name]}')
            data = base64.b64decode(blob['content'])
        text = data.decode('utf-8-sig', errors='replace')
        if name.rsplit('/', 1)[-1] == 'package.json':
            self.manifests[name] = text
        return text


def open_source(target: str):
    path = Path(target)
    if path.exists():
        return LocalSource(path)
    match = re.fullmatch(r"(?:https://github\.com/)?([\w.-]+/[\w.-]+?)(?:\.git)?/?", target)
    if not match:
        raise ValueError("Pass an existing directory, owner/repository, or a GitHub repository URL.")
    try:
        return GitHubSource(match.group(1))
    except LookupError as error:
        raise ValueError(f"GitHub repository not found: {match.group(1)}") from error


def release_state(release: dict | None) -> dict:
    if not release:
        return {"state": "unknown", "tag": None, "arm64": [], "windows": []}
    windows = []
    for asset in release.get("assets", []):
        name = asset["name"]
        if NOT_DOWNLOADS.search(name):
            continue
        if WINDOWS_ASSET.search(name) or (ARCHIVE_ASSET.search(name) and WINDOWS_WORD.search(name)):
            windows.append(name)
    arm = [name for name in windows if ARM64.search(name)]
    state = "labelled" if arm else "not-labelled" if windows else "no-windows-download"
    return {"state": state, "tag": release.get("tag_name"), "arm64": arm, "windows": windows}


def _evidence(path: str, number: int, line: str) -> dict:
    return {"path": path, "line": number, "excerpt": line.strip()[:160]}


def windows_block(path: str, text: str) -> list[tuple[int, str]]:
    """Return the numbered lines of the electron-builder `win` section, without evaluating the file."""
    lines = text.splitlines()
    if path.lower().endswith((".yml", ".yaml")):
        for index, line in enumerate(lines):
            match = re.match(r"(\s*)win:\s*(.*)$", line)
            if not match:
                continue
            block = [(index + 1, line)]
            for number, following in enumerate(lines[index + 1:], index + 2):
                if following.strip() and len(following) - len(following.lstrip()) <= len(match.group(1)):
                    break
                block.append((number, following))
            return block
        return []
    match = re.search(r"""(?<![\w.])["']?win["']?\s*:\s*\{""", text)
    if not match:
        return []
    depth, end = 0, len(text)
    for offset in range(match.end() - 1, len(text)):
        depth += {"{": 1, "}": -1}.get(text[offset], 0)
        if depth == 0:
            end = offset + 1
            break
    first = text.count("\n", 0, match.start())
    last = text.count("\n", 0, end)
    return [(number + 1, lines[number]) for number in range(first, min(last + 1, len(lines)))]


def _comment(line: str) -> bool:
    return line.lstrip().startswith(("#", "//", "*"))


def _excluded(line: str) -> bool:
    return bool(re.match(r"""\s*(?:-\s*)?["']?!""", line))


def workflow_targets(path: str, text: str) -> list[dict]:
    """Find Windows Arm64 build legs. A list item naming Windows and Arm64 together counts as one leg."""
    found, item = [], []

    def flush():
        body = "\n".join(line for _, line in item)
        arm = [(number, line) for number, line in item if ARM64.search(line)]
        if (arm and len(item) <= 12 and WINDOWS_WORD.search(body)
                and not re.search(r"macos|darwin|ubuntu|linux", body, re.I)):
            found.append(_evidence(path, *arm[0]))

    for number, line in enumerate(text.splitlines(), 1):
        if _comment(line):
            continue
        if re.search(r"windows-\d+(-vs\d+)?-arm\b", line, re.I):
            found.append(_evidence(path, number, line))
        if re.match(r"\s*-\s", line):
            flush()
            item = []
        item.append((number, line))
    flush()
    return list({entry["line"]: entry for entry in found}.values())


def _npm_lock_packages(text: str) -> tuple[dict, dict]:
    production, scripts = {}, {}
    for location, entry in (json.loads(text).get("packages") or {}).items():
        if "node_modules/" not in location:
            continue
        name = location.rsplit("node_modules/", 1)[1]
        if not entry.get("dev") and not entry.get("devOptional"):
            production[name] = entry.get("version")
            platforms = entry.get("os", [])
            if platforms and ("!win32" in platforms or (any(not x.startswith("!") for x in platforms) and "win32" not in platforms)):
                continue
            if (entry.get("hasInstallScript") and name not in HARMLESS_SCRIPTS) or name in KNOWN_NATIVE:
                scripts[name] = entry.get("version")
    return production, scripts


def lockfile_findings(path: str, text: str) -> tuple[list[dict], list[dict]]:
    """Report locked x64 Windows packages without an Arm64 sibling, and packages that install native code."""
    name = path.rsplit("/", 1)[-1]
    scripts = {}
    if name in {"package-lock.json", "npm-shrinkwrap.json"}:
        production, scripts = _npm_lock_packages(text)
        # A declared optional sibling counts even if npm did not lock it on this platform.
        known = set(production) | set(re.findall(r'"((?:@[\w.-]+/)?[\w.-]*arm64[\w.-]*)"\s*:', text))
        x64 = {item for item in production if X64_PACKAGE.fullmatch(item)}
        scoped = True
    else:
        x64 = {match.group(1) for match in X64_PACKAGE.finditer(text)}
        known = set(re.findall(r"(?:@[\w.-]+/)?[\w.-]*arm64[\w.-]*", text))
        scoped = False
    lines = text.splitlines()
    blockers = []
    for package in sorted(x64):
        sibling = re.sub(r"-x64", "-arm64", package, flags=re.I)
        family = re.sub(r"-(msvc|gnu)$", "", sibling, flags=re.I)
        if any(item == sibling or item == family or item.startswith(family + "-") for item in known):
            continue
        number = next((i for i, line in enumerate(lines, 1) if package in line), 1)
        blockers.append({
            "package": package, "expected": sibling,
            "runtime_confirmed": scoped and not package.startswith(("@msgpackr-extract/", "@cbor-extract/")),
            "evidence": _evidence(path, number, lines[number - 1]),
        })
    compiled = []
    for package, version in sorted(scripts.items()):
        number = next((i for i, line in enumerate(lines, 1) if f'node_modules/{package}"' in line), 1)
        compiled.append({"package": package, "version": version,
                         "evidence": _evidence(path, number, lines[number - 1])})
    if not scoped:
        current = None
        for number, line in enumerate(lines, 1):
            indent = len(line) - len(line.lstrip())
            if current and line.strip() and indent <= current[0]:
                current = None
            entry = re.match(r"""\s*["']?/?((?:@[\w.-]+/)?[\w.-]+)[@/](?:npm:)?[\^~]?(\d[\w.-]*)""", line)
            if entry:
                current = (indent, *entry.groups())
                if current[1] not in KNOWN_NATIVE:
                    continue
            elif not (name == 'pnpm-lock.yaml' and current and re.fullmatch(r'\s*requiresBuild:\s*true\s*', line)):
                continue
            compiled.append({"package": current[1], "version": current[2], "evidence": _evidence(path, number, line)})
    return blockers, compiled


def _line_of(text: str, needle: str) -> int:
    offset = text.find(needle)
    return text.count("\n", 0, offset) + 1 if offset >= 0 else 1


def _electron_packages(source, files: list[str]) -> tuple[list[str], set[str], list[dict], list[dict], set[str]]:
    packages, tools, native, scripts, updates = [], set(), [], [], set()
    for path in files:
        if path.rsplit("/", 1)[-1] != "package.json":
            continue
        try:
            text = source.read(path)
            manifest = json.loads(text)
        except (json.JSONDecodeError, LookupError):
            continue
        if not isinstance(manifest, dict):
            continue
        dependencies = {**(manifest.get("dependencies") or {}), **(manifest.get("devDependencies") or {})}
        if "electron" not in dependencies and not {"electron-builder", "@electron-forge/cli"} & set(dependencies):
            continue
        packages.append(path)
        tools.update(label for package, label in (
            ("electron-builder", "electron-builder"), ("@electron-forge/cli", "Electron Forge"),
            ("@electron/packager", "Electron Packager"), ("electron-packager", "Electron Packager"),
        ) if package in dependencies)
        updates |= UPDATERS & set(dependencies)
        lines = text.splitlines()
        for package in sorted(KNOWN_NATIVE & set(dependencies)):
            number = _line_of(text, f'"{package}"')
            native.append({"package": package, "version": str(dependencies[package]),
                           "evidence": _evidence(path, number, lines[number - 1])})
        for name, command in (manifest.get("scripts") or {}).items():
            if (isinstance(command, str) and re.search(r"(^|\s)--arch[= ]arm64\b|(^|\s)--arm64\b", command)
                    and re.search(r"(^|\s)(--win(dows)?|-w)\b|--platform[= ]win32", command)):
                number = _line_of(text, f'"{name}":')
                scripts.append(_evidence(path, number, lines[number - 1]))
    return packages, tools, native, scripts, updates


def custom_updaters(source, files: list[str]) -> list[dict]:
    """Find update code that picks a Windows installer without considering the processor."""
    found = []
    for path in [item for item in files if UPDATER_FILE.search(item) and not IGNORED.search(item)
                 and not item.endswith(".d.ts") and not re.search(r"(^|/)(\.yarn|scripts?|dist|vendor|e2e)/|node-test", item)][:20]:
        text = source.read(path)
        if re.search(r"process\.arch|os\.arch\(|runningUnderARM64Translation", text) or ARM64.search(text):
            continue
        if not re.search(r"https?:|fetch\(|axios|download|release", text, re.I):
            continue
        hits = [(number, line) for number, line in enumerate(text.splitlines(), 1)
                if INSTALLER_NAME.search(line) and not _comment(line)
                and not re.search(r'\b(?:powershell|cmd|node|update)\.exe\b', line, re.I)
                and (r'\.exe$/' not in line.lower() or re.search(r'asset|candidate|download|x64', line, re.I))]
        if hits:
            # Prefer the selected release asset over cleanup or path validation.
            best = max(hits, key=lambda hit: bool(re.search(r'x64|latestVersion|asset|binaryFilename', hit[1], re.I)))
            found.append(_evidence(path, *best))
    return found


def check(target: str) -> dict:
    return check_source(open_source(target))


def check_source(source) -> dict:
    files = [path for path in source.files if not IGNORED.search(path)]
    manifests = sorted((p for p in files if p.rsplit("/", 1)[-1] == "package.json"),
                       key=lambda p: (p.count("/"), p))[:40]
    packages, tools, native, scripts, updates = _electron_packages(source, manifests)
    release = release_state(source.release)
    limits = [
        "Static check: nothing was installed, built or run.",
        "Programs that the build downloads, such as ffmpeg or Pandoc, are not detected.",
    ]
    if getattr(source, "truncated", False):
        limits.append("GitHub returned a partial file list for this large repository.")
    if not packages:
        return {
            "schema_version": 1, "target": source.label, "stack": None, "release": release,
            "configured": [], "workflow": [], "blockers": [], "needs_build_check": [],
            "bundled_binaries": [], "notes": [], "coverage": "unassessed", "revision": getattr(source, 'revision', None),
            "verdict": "labelled" if release["state"] == "labelled" else "unsupported-stack",
            "next_step": ("Verify the labelled download on a Windows on Arm device. Source stack unrecognized."
                          if release["state"] == "labelled" else
                          "Use `portwright analyze` on a local checkout; this quick check covers Electron apps."),
            "limits": limits,
        }
    configured, workflow, blockers, compiled = scripts, [], [], []
    delivery = []
    configs = [p for p in files if BUILDER_CONFIG.search(p) or FORGE_CONFIG.search(p)]
    for path in configs + packages:
        text = source.read(path)
        if FORGE_CONFIG.search(path):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if _comment(line):
                continue
            if re.search(r'''\b(?:extraResources|extraFiles)["']?\s*:''', line):
                delivery.append(f'{path}:{number} includes extra files. Check for bundled backends and helper binaries.')
                break
        if path in packages:
            for command in (json.loads(text).get('scripts') or {}).values():
                if (isinstance(command, str) and re.search(r'--win(?:dows)?\b', command)
                        and '--x64' in command and '--arm64' not in command):
                    delivery.append(f'{path}:{_line_of(text, command)} pins --x64. Check release flags before relying on config changes.')
                    break
        configured.extend(_evidence(path, number, line) for number, line in windows_block(path, text)
                          if ARM64.search(line) and not _comment(line) and not _excluded(line))
    for path in files:
        if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
            workflow.extend(workflow_targets(path, source.read(path)))
    roots = {path.rpartition("/")[0] for path in packages} | {""}
    lockfiles = [p for p in files if p.rsplit("/", 1)[-1] in LOCKFILES and p.rpartition("/")[0] in roots]
    partial = bool(getattr(source, 'truncated', False)) or len(manifests) == 40
    for path in lockfiles:
        text = source.read(path)
        if not path.endswith('.json') or not json.loads(text).get('packages'):
            partial = True
        found, installed = lockfile_findings(path, text)
        blockers.extend(found)
        compiled.extend(installed)
    listed = {item["package"] for item in compiled}
    compiled.extend(item for item in native if item["package"] not in listed)
    compiled = list({item["package"]: item for item in compiled}.values())
    bundled = [path for path in files if re.search(r"\.(exe|dll|node)$", path, re.I)
               and not ARM64.search(path) and not re.search(r"(^|/)((darwin|mac|linux)[^/]*|x86-(unicode|ansi))/", path, re.I)]
    notes = []
    for path in packages:
        text = source.read(path)
        for package, problem in KNOWN_PROBLEMS.items():
            if package in (json.loads(text).get("dependencies") or {}):
                notes.append(f"{package} ({path}:{_line_of(text, chr(34) + package + chr(34))}) {problem}")
    known_problem = bool(notes)
    notes.extend(delivery)
    if "electron-updater" in updates:
        notes.append("Found electron-updater. Test that each installed version gets the right architecture.")
    if "update-electron-app" in updates:
        notes.append("update-electron-app uses update.electronjs.org by default, which can mix up x64 and Arm64 updates; "
                     "https://github.com/electron/update.electronjs.org/issues/107")
    own_updater = custom_updaters(source, files)
    notes.extend(f"Possible custom updater ({item['path']}:{item['line']}). Check installer selection and checksums "
                 "for both x64 and Arm64." for item in own_updater)
    coverage = 'no lockfile' if not lockfiles else 'partial' if partial else 'npm package metadata'
    if not lockfiles:
        limits.append("No JavaScript lockfile was found for the app; transitive dependencies are unknown.")
    elif partial:
        limits.append("Partial dependency coverage. Check installed modules: build scripts and runtime scope may be missing.")
    if len(manifests) == 40:
        limits.append("Manifest inspection is capped at 40 files.")
    if release["state"] == "labelled":
        verdict, step = "labelled", "Check any findings above and verify the labelled package, runtime features and updates on hardware."
    elif configured or workflow:
        verdict = "configured-not-labelled"
        step = "Confirm that the build produces an Arm64 app and check the installer contents and update path."
    elif any(item["runtime_confirmed"] for item in blockers):
        verdict = "dependency-gap"
        step = "Find an Arm64 build, update or replacement for each package above before changing packaging."
    elif blockers or compiled or bundled or known_problem:
        verdict = "check-native-code"
        step = "Check which components ship, rebuild in-process addons for Arm64 and test the affected features."
    elif own_updater:
        verdict = "update-gap"
        step = ("Decide how updates will work first: make the updater choose by processor, or ship one combined installer. "
                "Then add an arm64 Windows target.")
    elif delivery:
        verdict = 'check-native-code'
        step = 'Review the release command and bundled resources before changing the Windows target.'
    elif partial or not lockfiles:
        verdict = "check-native-code"
        step = "Inspect installed modules and bundled binaries before changing packaging."
    else:
        verdict = "packaging-gap"
        step = "Review bundled tools and updates, then try an Arm64 build and test on hardware."
    if release["state"] == "not-labelled":
        limits.append("A download without Arm64 in its name can still contain Arm64 files; installers were not opened.")
    return {
        "schema_version": 1, "target": source.label, "stack": "Electron" + (f" ({', '.join(sorted(tools))})" if tools else ""),
        "revision": getattr(source, 'revision', None), "coverage": coverage,
        "release": release, "configured": configured, "workflow": workflow, "blockers": blockers,
        "needs_build_check": compiled, "bundled_binaries": bundled, "notes": notes, "verdict": verdict, "next_step": step, "limits": limits,
    }


HEADLINES = {
    "labelled": "Windows Arm64: release label found; contents unverified",
    "configured-not-labelled": "Windows Arm64: possible target found in source",
    "dependency-gap": "Windows Arm64: some native packages have no Arm64 version locked",
    "check-native-code": "Windows Arm64: review native dependencies",
    "update-gap": "Windows Arm64: review the update path",
    "packaging-gap": "Windows Arm64: possible packaging gap",
    "unsupported-stack": "Windows Arm64: not assessed; no Electron app was found",
}


def render_check(report: dict) -> str:
    release = report["release"]
    lines = [f"PORTWRIGHT CHECK {report['target']}", HEADLINES[report["verdict"]], ""]
    if report["stack"]:
        lines.append(f"App: {report['stack']} | Dependency coverage: {report['coverage']}")
    if report.get('revision'):
        lines.append(f"Source: {report['revision'][:12]}")
    if release["state"] == "labelled":
        lines.append(f"Release {release['tag']}: {', '.join(release['arm64'][:3])}")
    elif release["state"] == "not-labelled":
        lines.append(f"Release {release['tag']}: {len(release['windows'])} Windows download(s), none labelled Arm64")
    elif release["state"] == "no-windows-download":
        lines.append(f"Release {release['tag']}: no Windows download")
    else:
        lines.append("Release: not checked")

    def section(title, items, describe, limit=8):
        if not items:
            return
        lines.extend(["", title])
        lines.extend(f"- {describe(item)}" for item in items[:limit])
        if len(items) > limit:
            lines.append(f"- and {len(items) - limit} more; use --json for the full list")

    def where(item):
        return f"{item['path']}:{item['line']}"

    section("Possible targets", report["configured"] + report["workflow"], lambda x: f"{where(x)}  {x['excerpt']}", 5)
    section("No Arm64 version locked", report["blockers"],
            lambda x: f"{x['package']} ({where(x['evidence'])})")
    section("Possible native code or install scripts", report["needs_build_check"],
            lambda x: f"{x['package']} {x['version']} ({where(x['evidence'])})")
    section("Windows binaries kept in the repository; check for Arm64 versions", report["bundled_binaries"], str, 5)
    section("Note", report["notes"], str)
    lines.extend(["", f"Next: {report['next_step']}", "", "Limits:"])
    lines.extend(f"- {item}" for item in report["limits"])
    visible = [re.sub(r"[\x00-\x1f\x7f]", lambda match: f"\\x{ord(match[0]):02x}", line) for line in lines]
    return "\n".join(visible) + "\n"
