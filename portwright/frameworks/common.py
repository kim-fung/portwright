"""Rules and helpers shared by every framework."""

import io
import posixpath
import re

from ..pe import read_binary
from ..sources import ARM64, WINDOWS_WORD

IGNORED = re.compile(r"(^|/)(tests?|__tests__|unittests?|fixtures?|testdata|examples?|samples?|demos?|docs?|benchmarks?)/|\.(test|spec)\.", re.I)
THIRD_PARTY = re.compile(r"(^|/)(third[_-]?party|3rd[_-]?party|externals?|extern|vendor(ed)?|deps|dependencies|submodules|packages|contrib|libs?|libraries)/", re.I)
SCRIPTS = re.compile(r"(^|/)(\.github/workflows/[^/]+\.ya?ml|appveyor\.ya?ml|\.appveyor\.ya?ml|azure-pipelines[^/]*\.ya?ml|[^/]+\.(cmd|bat|ps1|cake|nuke|iss|wxs|wixproj|pubxml))$", re.I)
CPP = re.compile(r"\.(c|cc|cpp|cxx|h|hh|hpp|hxx|inl|ipp)$", re.I)
X86_CODE = re.compile(r"#\s*include\s*[<\"](imm|emm|xmm|pmm|tmm|smm|nmm|wmm|amm|avx\w*)intrin\.h[>\"]|(?<!\w)_mm(256|512)?_\w+\s*\("
                      r"|(?<!\w)__asm(?!\w)|(?<!\w)(__readgsqword|__readfsdword|__cpuid(ex)?|_xgetbv)\s*\("
                      r"|(?<!\w)(ctx|context|threadcontext)\s*(\.|->)\s*[RE](ip|sp|ax)\b", re.I)
OTHER_SYSTEM_SCRIPT = re.compile(r"linux|macos|darwin|osx|android|freebsd|flatpak|snap|debian|ubuntu", re.I)
GUARDED = re.compile(r"_M_ARM|__aarch64__|__ARM_NEON|_M_X64|_M_AMD64|_M_IX86|__x86_64__|__i386__|__SSE|__AVX|(USE|HAVE|HAS|ENABLE|WITH)_?(SSE|AVX|SIMD|X86)|sse2neon|simde", re.I)
CPU_FILE = re.compile(r"(^|[/_.-])(sse\w*|avx\w*|simd|x64|amd64|x86_64|intrin\w*)([/_.-]|$)", re.I)
BUILD_OUTPUT = re.compile(r"(^|/)(obj|target|bin/((x64|x86|arm64|any ?cpu)/)?(debug|release)|((x64|x86|win32|arm64)/)?(debug|release))/", re.I)
MAX_NATIVE_READ = 8_000_000


def evidence(path: str, number: int, line: str) -> dict:
    return {"path": path, "line": number, "excerpt": line.strip()[:160]}


def line_of(text: str, needle: str, start: int = 0) -> int:
    offset = text.find(needle, start)
    return text.count("\n", 0, offset) + 1 if offset >= 0 else 1


def at(path: str, text: str, needle: str) -> dict:
    number = line_of(text, needle)
    lines = text.splitlines() or [""]
    return evidence(path, number, lines[number - 1])


def is_comment(line: str) -> bool:
    return line.lstrip().lower().startswith(("#", "//", "*", "<!--", "rem ", "::", ";"))


def finding(code: str, level: str, title: str, fix: str = "", where=(), needs: str | None = None) -> dict:
    """level: blocker (a native build needs this first), action (the change itself) or review."""
    return {"code": code, "level": level, "title": title, "fix": fix, "needs": needs, "evidence": list(where)}


def technology(identifier, name, support, projects=(), targets=(), findings=(), **extra) -> dict:
    return {"id": identifier, "name": name, "support": support, "projects": list(projects), "targets": list(targets),
            "findings": list(findings), "limits": [], **extra}


def source_files(source) -> list[str]:
    return [path for path in source.files if not IGNORED.search(path)]


def imported(source, files, path, text):
    """Repository files that an MSBuild project imports by a plain path, a few levels deep."""
    names, found, queue = {item.casefold(): item for item in files}, [], [(path, text)]
    solutions = {item.rpartition("/")[0] for item in files if item.lower().endswith((".sln", ".slnx"))}
    while queue and len(found) < 12:
        current, content = queue.pop(0)
        for match in re.finditer(r"<Import\s[^>]*Project\s*=\s*[\"']([^\"']+)[\"']", content):
            value = match[1].replace("\\", "/")
            folders = [posixpath.dirname(current)]
            if re.match(r"\$\((MSBuildThisFileDirectory|MSBuildProjectDirectory|ProjectDir)\)", value):
                value = value.split(")", 1)[1].lstrip("/")
                folders = [posixpath.dirname(current), posixpath.dirname(path)]
            elif value.startswith("$(SolutionDir)"):
                value, folders = value.split(")", 1)[1].lstrip("/"), sorted(solutions)
            if "$(" in value:
                continue
            for folder in folders:
                name = names.get(posixpath.normpath(posixpath.join(folder, value)).casefold())
                if name and name != path and name not in found:
                    found.append(name)
                    queue.append((name, source.read(name)))
    return found


def workflow_targets(path: str, text: str) -> list[dict]:
    """Find Windows Arm64 build legs. A list item naming Windows and Arm64 together counts as one leg."""
    found, item = [], []

    def flush():
        body = "\n".join(line for _, line in item)
        arm = [(number, line) for number, line in item if ARM64.search(line)]
        if (arm and len(item) <= 12 and WINDOWS_WORD.search(body)
                and not re.search(r"macos|darwin|ubuntu|linux", body, re.I)):
            found.append(evidence(path, *arm[0]))

    for number, line in enumerate(text.splitlines(), 1):
        if is_comment(line):
            continue
        if re.search(r"windows-\d+(-vs\d+)?-arm\b", line, re.I):
            found.append(evidence(path, number, line))
        if re.match(r"\s*-\s", line):
            flush()
            item = []
        item.append((number, line))
    flush()
    return list({entry["line"]: entry for entry in found}.values())


def script_lines(source, files, pattern) -> list[dict]:
    """Lines in build scripts and workflows that match a pattern, ignoring comments."""
    found = []
    scripts = [path for path in files if SCRIPTS.search(path)]
    source.prefetch(scripts)
    for path in scripts:
        for number, line in enumerate(source.read(path).splitlines(), 1):
            if pattern.search(line) and not is_comment(line) and not OTHER_SYSTEM_SCRIPT.search(path.rsplit("/", 1)[-1]):
                found.append(evidence(path, number, line))
    return found


def bundled_binaries(source, files, limit: int = 40) -> tuple[list[dict], bool]:
    """Classify EXE and DLL files kept in the repository. AnyCPU and Arm64 files are not a problem."""
    wrong_system = re.compile(r"(^|/)((darwin|mac|osx|linux)[^/]*|x86-(unicode|ansi))/", re.I)
    names = [path for path in files if re.search(r"\.(exe|dll|node|pyd|sys)$", path, re.I)
             and not ARM64.search(path) and not wrong_system.search(path) and (source.remote or not BUILD_OUTPUT.search(path))]
    readable = [path for path in names if source.sizes.get(path, 0) <= MAX_NATIVE_READ][:12 if source.remote else 200]
    source.prefetch(readable)
    found = []
    for path in names:
        arch = None
        if path in readable:
            try:
                arch = read_binary(io.BytesIO(source.read_bytes(path))).arch
            except (ValueError, LookupError):
                arch = None
        if arch not in ("arm64", "arm64x", "anycpu"):
            found.append({"path": path, "arch": arch})
    return found[:limit], len(found) > limit


def bundled_finding(source, files) -> list[dict]:
    found, more = bundled_binaries(source, files)
    if not found:
        return []
    where = [{"path": item["path"], "line": None, "excerpt": item["arch"] or "architecture not read"} for item in found]
    count = f"{len(found)}{'+' if more else ''}"
    title = f"{count} Windows binar{'y' if count == '1' else 'ies'} in the repository {'is' if count == '1' else 'are'} not Arm64"
    return [finding("bundled-binary", "review", title,
                    "Find out which ones ship with the app. An Arm64 app cannot load an x64 or x86 DLL; a separate EXE can run emulated.",
                    where, "dependency")]


def cpu_specific_code(source, files) -> tuple[list[dict], str]:
    """Find code that only compiles for x86 or x64. When a repository is too large to download, only read files whose names suggest it."""
    names = [path for path in files if CPP.search(path)]
    chosen = names[:6000] if not names or source.load_all() else [path for path in names if CPU_FILE.search(path)][:25]
    source.prefetch(chosen)
    open_code, guarded = [], []
    for path in chosen:
        if source.sizes.get(path, 0) > 2_000_000:
            continue
        text = source.read(path)
        match = X86_CODE.search(text)
        if match:
            entry = at(path, text, match[0])
            (guarded if GUARDED.search(text) else open_code).append(entry)
    result = []
    own = [item for item in open_code if not THIRD_PARTY.search(item["path"])]
    other = [item for item in open_code if THIRD_PARTY.search(item["path"])]
    if own:
        result.append(finding("x86-code", "blocker", f"{len(own)} file(s) use x86 instructions or registers without a processor check",
                              "Keep that code for x64 builds and add an Arm64 path. For SSE code, a header such as sse2neon can be enough.",
                              own, "code"))
    if other:
        result.append(finding("x86-code-in-library", "review", f"{len(other)} bundled library file(s) use x86 instructions",
                              "Check whether the library already supports Arm64 through a build option or a newer version.", other, "code"))
    if guarded:
        result.append(finding("guarded-x86-code", "review", f"{len(guarded)} file(s) with x86 instructions also check the processor",
                              "Confirm that Arm64 has a working path. An x64-only branch can leave a function missing.", guarded))
    coverage = f"{len(chosen)} of {len(names)} C/C++ files were read"
    if len(chosen) < min(len(names), 6000):
        coverage += ", chosen by name. Check a local copy to scan them all"
    return result, coverage


def installer_findings(source, files) -> list[dict]:
    """Inno Setup scripts that refuse to install on Windows on Arm."""
    found = []
    for path in files:
        if not path.lower().endswith(".iss"):
            continue
        for number, line in enumerate(source.read(path).splitlines(), 1):
            match = re.match(r"\s*ArchitecturesAllowed\s*=\s*(.+)", line, re.I)
            if match and not re.search(r"arm64|x64compatible|x86compatible|win64|\{", match[1], re.I):
                found.append(evidence(path, number, line))
    if not found:
        return []
    return [finding("installer-refuses-arm", "action", "The installer refuses to run on Windows on Arm",
                    "Inno Setup treats x64 as Intel PCs only. Use arm64 for an Arm64 build, or x64compatible to allow the emulated app.",
                    found, "delivery")]


def driver_findings(source, files) -> list[dict]:
    """Windows on Arm cannot emulate kernel drivers."""
    found = []
    for path in files:
        if path.lower().endswith(".inf") and source.sizes.get(path, 0) < 1_000_000:
            text = source.read(path)
            match = re.search(r"NTamd64", text, re.I)
            if match and not re.search(r"NTarm64", text, re.I):
                found.append(at(path, text, match[0]))
    if not found:
        return []
    return [finding("kernel-driver", "blocker", "A driver package has no Arm64 version",
                    "Windows on Arm cannot emulate kernel drivers. Build and sign an Arm64 driver, or turn off the feature that needs it.",
                    found, "code")]
