"""Electron apps: build targets, native packages and updaters."""

import json
import re

from ..sources import ARM64
from .common import SCRIPTS, choose, count, evidence as _evidence, finding, is_comment as _comment, line_of as _line_of, manifest as _manifest, technology, workflow_targets

BUILDER_CONFIG = re.compile(r"(^|/)electron-builder(\.[\w-]+)*\.(ya?ml|json5?|toml|[cm]?js|ts)$", re.I)
FORGE_CONFIG = re.compile(r"(^|/)forge\.config\.([cm]?js|[cm]?ts)$", re.I)
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock"}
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
# Packages whose newest version only loads x64 or x86 files on Windows. Read from the packages themselves on the date below.
CHECKED = "1 January 2027"
KNOWN_X64 = {"steamworks.js", "greenworks", "ibm_db", "gl", "headless-gl", "naudiodon", "beamcoder", "@tensorflow/tfjs-node", "@nut-tree-fork/nut-js", "@nut-tree-fork/libnut-win32"}
# The first test version that has Arm64 files.
TEST_VERSIONS = {"gl": "10.0.0-rc.1"}
# Fixed in 26.15.6: https://github.com/electron-userland/electron-builder/pull/9988
LOSES_FILES = re.compile(r"""(?:^[ \t]*["']?/?electron-builder@|\["electron-builder@|node_modules/electron-builder"\s*:\s*\{\s*"version"\s*:\s*")(26\.15\.[0-5])(?!\d)"""
                         r"""|^["']?electron-builder@[^\n]*:\r?\n\s+version:?\s+["']?(26\.15\.[0-5])(?!\d)""", re.M)
UPDATER_FILE = re.compile(r"(^|/)[^/]*(updat|upgrad)[^/]*\.([cm]?js|[cm]?ts)$", re.I)
# A versioned name or a filter by extension. Fixed names are usually helpers such as powershell.exe.
INSTALLER_NAME = re.compile(
    r"""`[^`]*\$\{[^`]*\.(?:exe|msi)`|version\w*\s*\+\s*["'][^"']*\.(?:exe|msi)["']|"""
    r"""endsWith\(\s*["'`]\.(?:exe|msi)["'`]|\\\.(?:exe|msi)\$/""", re.I
)
UPDATERS = {"electron-updater", "update-electron-app"}
STARTS = re.compile(r"(?:(?<![\w@/\\.-])|node_modules[\\/]+\.bin[\\/]+)electron(-builder|-forge|-packager|-vite|mon)?(\.cmd|\.ps1)?(?![\w/\\.-])|node_modules[\\/]+electron[\\/]", re.I)
ACTION = re.compile(r"(^|/)\.github/actions/.+/action\.ya?ml$", re.I)
BUILD_SCRIPT = re.compile(r"(^|/)(makefile|justfile)$|(^|/)scripts?/[^/]+\.([cm]?[jt]s|sh|py)$|^(?!.*\.config\.)[^/]+\.([cm]?[jt]s|sh|py)$", re.I)
TAURI_CONFIG = re.compile(r"(^|/)tauri(\.\w+)?\.conf\.json5?$|(^|/)Tauri\.toml$")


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


def _excluded(line: str) -> bool:
    return bool(re.match(r"""\s*(?:-\s*)?["']?!""", line))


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


def _electron_packages(source, files: list[str]) -> tuple[list[str], set[str], list[dict], list[dict], set[str]]:
    packages, tools, native, scripts, updates = [], set(), [], [], set()
    for path in files:
        if path.rsplit("/", 1)[-1] != "package.json":
            continue
        try:
            text, manifest = source.read(path), _manifest(source, path)
        except LookupError:
            continue
        dependencies = {**(manifest.get("dependencies") or {}), **(manifest.get("devDependencies") or {})}
        if "electron" not in dependencies and not {"electron-builder", "@electron-forge/cli"} & set(dependencies):
            continue
        if "electron" not in dependencies and re.search(r"(^|/)(scripts?|ci|packaging)/", path):
            # A build script that uses a tool from Electron, without an app.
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


def _build_lines(source, files) -> list[str]:
    """The lines of every workflow, action and build script, without comments."""
    paths = [path for path in files if SCRIPTS.search(path) or ACTION.search(path) or BUILD_SCRIPT.search(path) and source.sizes.get(path, 0) < 500_000]
    source.prefetch(paths)
    return [line for path in paths for line in source.read(path).splitlines() if not _comment(line)]


def _left_over(source, files, packages, tools) -> bool:
    """Whether a Tauri app only has the Electron package left from an earlier version: nothing starts or packs it."""
    if tools or not any(TAURI_CONFIG.search(path) for path in files) or any(BUILDER_CONFIG.search(path) or FORGE_CONFIG.search(path) for path in files):
        return False
    lines = _build_lines(source, files) + [line for path in packages for line in _manifest(source, path).get("scripts", {}).values() if isinstance(line, str)]
    return not any(STARTS.search(line) for line in lines)


def _unused(source, files, packages, scripts) -> list[dict]:
    """The Arm64 scripts of package.json, when workflows build the app for Windows with other scripts."""
    workflows = [source.read(path) for path in files if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path)]
    commands = {name: line for path in packages for name, line in _manifest(source, path).get("scripts", {}).items() if isinstance(line, str)}
    text = "\n".join([*_build_lines(source, files), *commands.values()])

    def runs(name):
        return re.search(rf"(?<![\w:-]){re.escape(name)}(?![\w:-])", text)

    packs = any(re.search(r"electron-(builder|forge)|@electron/packager", line) and runs(name) for name, line in commands.items())
    # A name that is put together can be any of them.
    if not packs or not re.search(r"\bwindows-(latest|20\d\d)", "\n".join(workflows)) or re.search(r"\b(npm|pnpm|yarn|bun)( -\S+)*( run)?( -\S+)* [\"']?[\w:-]*\$", text):
        return []
    names = [re.match(r'"([^"]+)"', item["excerpt"]) for item in scripts]
    return [] if not all(names) or any(runs(name[1]) for name in names) else scripts


def custom_updaters(source, files: list[str]) -> list[dict]:
    """Find update code that picks a Windows installer without considering the processor."""
    found = []
    for path in [item for item in files if UPDATER_FILE.search(item)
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


def assess(source, files, repository_name=""):
    packaged = {p.rpartition("/")[0] for p in files if BUILDER_CONFIG.search(p) or FORGE_CONFIG.search(p)}
    manifests = sorted((p for p in files if p.rsplit("/", 1)[-1] == "package.json"),
                       key=lambda p: (p.rpartition("/")[0] not in packaged, p.count("/"), p))[:40]
    source.prefetch(manifests)
    packages, tools, native, scripts, updates = _electron_packages(source, manifests)
    if not packages or _left_over(source, files, packages, tools):
        return None
    limits = ["Programs that the build downloads, such as ffmpeg or Pandoc, are not detected."]
    configured, workflow, blockers, compiled = [*scripts], [], [], []
    delivery = []
    # electron-builder reads the file without an extra word in its name, unless a command names another one.
    configs = sorted((p for p in files if BUILDER_CONFIG.search(p) or FORGE_CONFIG.search(p)), key=lambda p: not re.search(r"(^|/)electron-builder\.\w+$", p))
    for path in configs + packages:
        text = source.read(path)
        if FORGE_CONFIG.search(path):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if _comment(line):
                continue
            if re.search(r'''\b(?:extraResources|extraFiles)["']?\s*:''', line):
                delivery.append(("extra-files", "The build adds extra files", "Check for bundled backends and helper binaries.",
                                 _evidence(path, number, line)))
                break
        if path in packages:
            for command in _manifest(source, path).get('scripts', {}).values():
                if (isinstance(command, str) and re.search(r'--win(?:dows)?\b', command)
                        and '--x64' in command and '--arm64' not in command):
                    number = _line_of(text, command)
                    delivery.append(("pinned-x64-flag", "A release command pins --x64", "electron-builder uses it for each target without an architecture of its own in the settings, or named in the command.",
                                     _evidence(path, number, text.splitlines()[number - 1])))
                    break
        configured.extend(_evidence(path, number, line) for number, line in windows_block(path, text)
                          if ARM64.search(line) and not _comment(line) and not _excluded(line))
    actions = [path for path in files if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path)]
    source.prefetch(actions)
    for path in actions:
        workflow.extend(workflow_targets(path, source.read(path)))
    roots = {path.rpartition("/")[0] for path in packages} | {""}
    lockfiles = [p for p in files if p.rsplit("/", 1)[-1] in LOCKFILES and p.rpartition("/")[0] in roots]
    partial = source.truncated or len(manifests) == 40
    for path in lockfiles:
        text = source.read(path)
        if not path.endswith('.json') or not _manifest(source, path).get('packages'):
            partial = True
        try:
            found, installed = lockfile_findings(path, text)
        except (ValueError, AttributeError):
            limits.append(f"{path} could not be read, so the packages in it were not checked.")
            continue
        blockers.extend(found)
        compiled.extend(installed)
    listed = {item["package"] for item in compiled}
    compiled.extend(item for item in native if item["package"] not in listed)
    compiled = list({item["package"]: item for item in compiled}.values())
    coverage = 'no lockfile' if not lockfiles else 'partial' if partial else 'npm package metadata'
    if not lockfiles:
        limits.append("No JavaScript lockfile was found for the app; transitive dependencies are unknown.")
    elif partial:
        limits.append("Partial dependency coverage. Check installed modules: build scripts and runtime scope may be missing.")
    if len(manifests) == 40:
        limits.append("Manifest inspection is capped at 40 files.")

    targets = configured + workflow
    findings = []
    if not targets:
        config = next(((path, block[0]) for path in configs + packages if (block := windows_block(path, source.read(path)))), None)
        where = [_evidence(config[0], *config[1])] if config else [{"path": packages[0], "line": None, "excerpt": ""}]
        forge = tools == {"Electron Forge"}
        findings.append(finding("add-electron-target", "action", "No Windows Arm64 build was found" if forge else "No Windows Arm64 target was found",
                                "Electron Forge builds for the processor it runs on. Run the build job on a Windows Arm64 machine too. `portwright suggest` can often write that change." if forge
                                else "Add arm64 to the Windows targets. `portwright suggest` can write the change for many electron-builder projects.", where, "target"))
    elif not workflow and len(configured) == len(scripts) and (unused := _unused(source, files, packages, scripts)):
        findings.append(finding("unused-arm64-script", "action", "We found no workflow that runs the Arm64 scripts in package.json",
                                "The workflows build the x64 version with other scripts. Run the Arm64 ones there too, and check that they still work.", unused, "target"))
    for item in blockers:
        confirmed = item["runtime_confirmed"]
        findings.append(finding("x64-only-package", "blocker" if confirmed else "review", f"{item['package']} has no Arm64 version locked",
                                f"Look for {item['expected']}, a newer version or a replacement." + ("" if confirmed else " It may be optional."),
                                [item["evidence"]], "dependency"))
    for path in packages:
        text = source.read(path)
        for package, problem in KNOWN_PROBLEMS.items():
            if package in _manifest(source, path).get("dependencies", {}):
                number = _line_of(text, f'"{package}"')
                findings.append(finding("refuses-arm64", "blocker", f"{package} {problem.split(';')[0]}",
                                        f"Test features that need it, or replace it. {problem.split('; ')[1]}",
                                        [_evidence(path, number, text.splitlines()[number - 1])], "dependency"))
        for package in sorted(KNOWN_X64 & set(_manifest(source, path).get("dependencies", {}))):
            first = TEST_VERSIONS.get(package)
            if first and re.match(rf"[\^~]?{first.partition('-')[0]}-", str(_manifest(source, path)["dependencies"][package])):
                continue
            number = _line_of(text, f'"{package}"')
            findings.append(finding("x64-only-package", "blocker", f"{package} has no Windows Arm64 version",
                                    f"Its newest version was checked on {CHECKED}. {f'Its test versions have Arm64 files, from {first} on. Try one, replace' if first else 'Replace'} it, or leave out the feature that uses it.",
                                    [_evidence(path, number, text.splitlines()[number - 1])], "dependency"))
    settings = "\n".join(source.read(path) for path in [*configs, *packages, *actions])
    if "ELECTRON_BUILDER_7Z_FILTER" not in settings and ("nsis" in settings.lower() or not any("target" in line for path in configs + packages for _, line in windows_block(path, source.read(path)))):
        broken = next(((path, match) for path in lockfiles if (match := LOSES_FILES.search(source.read(path)))), None)
        if not broken and not lockfiles:
            broken = next(((path, match) for path in packages if (match := re.search(r'"electron-builder"\s*:\s*"(26\.15\.[0-5])()"', source.read(path)))), None)
        if broken:
            path, match = broken
            findings.append(finding("installer-loses-files", "action", f"electron-builder {match[1] or match[2]} can make an installer that leaves out the app's EXE and DLL files",
                                    "Update it to 26.15.6 or later, or set ELECTRON_BUILDER_7Z_FILTER=BCJ. The installer reports no error, so check what it installs. https://github.com/electron-userland/electron-builder/issues/9983",
                                    [_evidence(path, _line_of(source.read(path), match[0].strip()), match[0].strip().splitlines()[0])], "delivery"))
    if "electron-updater" in updates:
        findings.append(finding("updater", "review", "The app uses electron-updater", "Test that each installed version gets the right architecture.", (), "delivery"))
    if "update-electron-app" in updates:
        findings.append(finding("updater", "review", "The app uses update-electron-app",
                                "Its default service can mix up x64 and Arm64 updates; https://github.com/electron/update.electronjs.org/issues/107", (), "delivery"))
    if compiled:
        names = [f"{item['package']} {item['version'] or ''}".strip() for item in compiled]
        more = f" and {len(names) - 4} more" if len(names) > 4 else ""
        findings.append(finding("native-package", "review", f"{count(len(names), 'package includes', 'packages include')} native code or an install script",
                                f"Rebuild for Arm64 and test the features that use {', '.join(names[:4])}{more}.", [item["evidence"] for item in compiled], "dependency"))
    findings += [finding(code, "review", title, fix, [where], "delivery") for code, title, fix, where in delivery]
    for item in custom_updaters(source, files):
        findings.append(finding("custom-updater", "action", "The app's own updater may give people the wrong installer",
                                "Choose the installer and its checksum by processor before publishing two builds.", [item], "delivery"))
    configured_in = {path.rpartition("/")[0] for path in configs} | {path.rpartition("/")[0] for path in packages if windows_block(path, source.read(path))}
    result = technology("electron", "Electron" + (f" ({', '.join(sorted(tools))})" if tools else ""), "supported", packages, targets, findings,
                        app=choose(source, packages, lambda path: path, lambda path: (path.rpartition("/")[0] in configured_in, -packages.index(path))),
                        desktop=True, program=True, coverage=coverage, native=[item["package"] for item in compiled])
    result["limits"] += limits
    return result
