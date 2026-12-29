"""Release mistakes that a build doesn't show: files with the wrong processor in their names, release lists without Arm64, and helper downloads that don't know Windows on Arm.

Everything here is something to look at, never the answer itself.
"""

import re

from ..sources import ARM64, OTHER_SYSTEM, WINDOWS_WORD
from .common import BUILD_TOOL, CPP, DOWNLOAD_SCRIPT, DOWNLOADS, IGNORED, OTHER_SYSTEM_SCRIPT, SCRIPTS, THIRD_PARTY, count, evidence, finding, is_comment, simple
from .workflow_suggest import _blocks, _code, _combinations, _depends, _matrix, _own, _steps, _title, _value, _values

X64 = r"(?<![a-z0-9])(x64|x86_64|x86-64|amd64|win64)(?![a-z0-9])"
# A file that people download. Lists of hashes and update feeds are left out.
NAME = re.compile(r"[^\s\"'`/\\,;|=<>()\[\]]*(?:\$\{\{.*?\}\}[^\s\"'`/\\,;|=<>()\[\]]*)*\.(?:exe|msi|msix|zip|7z)(?![\w.])", re.I)
UPLOADS = re.compile(r"action-gh-release|gh release (upload|create)|upload-release|release-action|ghr\b", re.I)
RUNS_ON_ARM = re.compile(r"windows-\d+(-vs\d+)?-arm\b", re.I)
# The parts of a download address or a file name that stand for a system and a processor.
WINDOWS_X64 = re.compile(r"(?<![a-z])(windows|win32|win)[-_./]?(x64|x86_64|amd64|64)(?![a-z0-9])|x86_64-pc-windows|(?<![a-z0-9])(x64|x86_64|amd64)[-_.](windows|win32|win)(?![a-z])|(?<![a-z0-9])win64(?![a-z0-9])", re.I)
WINDOWS_ARM64 = re.compile(r"(?<![a-z])(windows|win32|win)[^\n]{0,60}?(arm[-_]?64|aarch64)|(arm[-_]?64|aarch64)[^\n]{0,60}?(?<![a-z])(windows|win32|win)(?![a-z])|IsArm64|Architecture\.Arm64", re.I)
OTHER_ARM64 = re.compile(r"(?<![a-z])(darwin|mac(os)?|osx|linux)[-_./\"', ]{0,4}(arm64|aarch64)|(arm64|aarch64)[-_./\"', ]{0,4}(apple-darwin|unknown-linux|darwin|mac(os)?|linux)", re.I)
PROGRAM = re.compile(r"[^\s\"'`]*[\w$}]\.(?:exe|zip|7z|tar\.gz|tgz)(?![\w.])", re.I)
CODE = re.compile(r"\.(rs|[cm]?[jt]sx?|py|go|cs|vb|dart|java|kt)$", re.I)
LIKELY_CODE = re.compile(r"download|fetch|install|binar|platform|arch|helper|tunnel|runtime|sidecar|tool|depend|asset|ffmpeg|yt-?dlp|setup|engine|provision", re.I)
TESTS = re.compile(r"_tests?\.\w+$|(^|/)test_[^/]+$|(^|/)tests?\.\w+$", re.I)
MAX_CODE, MAX_CODE_ONLINE, MAX_ALL = 4000, 40, 60_000_000


def _windows_jobs(source, files):
    """Each job that builds on Windows, as (path, first line, lines, processors it builds for, matrix values that differ)."""
    for path in files:
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
            continue
        lines = source.read(path).splitlines()
        try:
            blocks = _blocks(lines)
        except ValueError:
            continue
        for name, first, last in blocks:
            block = lines[first + 1:last]
            runner, matrix = _value(block, "runs-on"), _matrix(block)
            if matrix is None:
                if "windows" not in runner.lower():
                    continue
                arm = bool(RUNS_ON_ARM.search(runner) or ARM64.search(name or ""))
                yield path, first + 1, block, {"arm64"} if arm else {"x64"}, set()
                continue
            values = {key: _values(block, *place) for key, place in matrix[2].items()}
            if any(value is None for value in values.values()):
                continue
            include, exclude = values.pop("include", []), values.pop("exclude", [])
            if not all(isinstance(item, dict) for item in [*include, *exclude]):
                continue
            kinds, seen = {}, {}
            for item in _combinations(values, include, exclude) if values else include:
                flat = {}
                for key, value in item.items():
                    flat |= {f"{key}.{inner}": text for inner, text in value.items()} if isinstance(value, dict) else {key: str(value)}
                machine = re.sub(r"\$\{\{\s*matrix\.([\w.-]+)\s*\}\}", lambda match: flat.get(match[1], ""), runner)
                text = " ".join([machine, *flat.values()])
                if "windows" in machine.lower():
                    kind = "arm64" if RUNS_ON_ARM.search(machine) or ARM64.search(text) else "x86" if re.search(r"(?<![a-z0-9])(x86|win32|i686|ia32)(?![a-z0-9]|[_-]64)", text, re.I) else "x64"
                    kinds[kind] = True
                    for key, value in flat.items():
                        seen.setdefault(key, set()).add(value)
            if kinds:
                yield path, first + 1, block, set(kinds), {key for key, found in seen.items() if len(found) > 1}


def _names(line):
    """Fixed names of Windows downloads in a line."""
    if "://" in line or DOWNLOADS.search(line) and not UPLOADS.search(line):
        return []
    return [match[0] for match in NAME.finditer(line) if not BUILD_TOOL.search(match[0]) and not (OTHER_SYSTEM.search(match[0]) and not WINDOWS_WORD.search(match[0]))]


def _fixed_names(source, files) -> list[dict]:
    """Names that stay the same while the job builds for more than one processor, or that say x64 in an Arm64 job."""
    wrong, same = [], []
    for path, start, block, kinds, keys in _windows_jobs(source, files):
        if "arm64" not in kinds:
            continue
        own = _own(block, keys) | {"matrix"} if keys else _own(block)
        for first, last in _steps(block):
            step = block[first:last]
            text = "\n".join(_code(step))
            condition = _value([line.replace("- if:", "if:", 1) for line in step], "if")
            # A step for one of the processors, or one that picks the name itself.
            if _depends(condition, own) or re.search(r"matrix|arch|x64|linux|macos|ubuntu", condition, re.I) or ARM64.search(text) or re.search(r"PROCESSOR_ARCHITECTURE|\barch\b", text, re.I):
                continue
            for number, line in enumerate(step, start + first + 1):
                if is_comment(line) or re.match(r"\s*(-\s+)?(name|uses|if):", line) or _depends(line, own):
                    continue
                for name in _names(line):
                    if re.search(X64, name, re.I) and "*" not in name:
                        wrong.append(evidence(path, number, line))
                    elif UPLOADS.search(text) and len(kinds - {"x86"}) > 1 and not re.search(r"[*$%]", name):
                        same.append(evidence(path, number, line))
    result = []
    if wrong:
        result.append(finding("arm64-file-named-x64", "review", f"The Arm64 build also uses {count(len(wrong), 'file name')} with x64 in it",
                              "Take the processor from the build matrix. Otherwise the Arm64 file looks like the x64 one, or replaces it.", wrong, "delivery"))
    if same:
        result.append(finding("same-file-name", "review", "The x64 and Arm64 builds upload a file with the same name",
                              "Add the processor to the name. Otherwise one build replaces the other in the release.", same, "delivery"))
    return result


def _release_lists(source, files, builds_arm) -> list[dict]:
    """Written lists of release files that name the Windows x64 files, but no Arm64 ones, although a job builds them."""
    where = []
    for path in files:
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path) or path not in builds_arm:
            continue
        lines = source.read(path).splitlines()
        try:
            blocks = _blocks(lines)
        except ValueError:
            continue
        named, open_list = [], False
        for _, first, last in blocks:
            block = lines[first + 1:last]
            for a, b in _steps(block):
                step = block[a:b]
                text = "\n".join(_code(step))
                if not UPLOADS.search(text):
                    continue
                found = [(number, line, name) for number, line in enumerate(step, first + a + 2) if not is_comment(line) for name in _names(line)]
                # A wildcard, a variable or a name that already covers Arm64.
                open_list |= bool(ARM64.search(text) or re.search(r"\*|matrix\.|steps\.|env\.|\$\(|@", re.sub(r"uses:.*", "", text)) or not found)
                named += [evidence(path, number, line) for number, line, name in found if re.search(X64, name, re.I)]
        if named and not open_list:
            where += named
    return [finding("release-list-without-arm64", "review", "The release has a fixed list of files, and no Windows Arm64 file is on it",
                    "Add the Arm64 files to the list. The build makes them, but the release may leave them out.", where, "delivery")] if where else []


def _x64_names(source, files, project) -> list[dict]:
    """Before there is an Arm64 build: the names of the project's own release files that say x64. Names without the project in them are often tools."""
    where, project = [], simple(project)
    scripts = [path for path in files if (SCRIPTS.search(path) or DOWNLOAD_SCRIPT.search(path)) and not THIRD_PARTY.search(path)
               and not OTHER_SYSTEM_SCRIPT.search(path.rsplit("/", 1)[-1]) and source.sizes.get(path, 0) < 200_000][:80]
    source.prefetch(scripts)
    if len(project) < 3 or any(WINDOWS_ARM64.search(source.read(path)) for path in scripts):
        # Some script already knows Windows on Arm.
        return []
    for path in scripts:
        for number, line in enumerate(source.read(path).splitlines(), 1):
            if not is_comment(line) and any(re.search(X64, name, re.I) and "*" not in name and project in simple(name) for name in _names(line)):
                where.append(evidence(path, number, line))
    return [finding("release-names-x64", "review", f"{count(len(where), 'line', 'lines')} in the build scripts {'uses' if len(where) == 1 else 'use'} a file name with x64 in it",
                    "Give the Arm64 build names of its own. With the same names, its files would replace the x64 ones.", where, "delivery")] if where else []


def _helpers(source, files, name) -> list[dict]:
    """Downloads by the app itself that have Arm64 for other systems, and only x64 for Windows."""
    code = [path for path in files if CODE.search(path) and not THIRD_PARTY.search(path) and not IGNORED.search(path) and not TESTS.search(path) and not DOWNLOAD_SCRIPT.search(path) and source.sizes.get(path, 0) < 200_000]
    if source.remote and not (getattr(source, "archives", True) and sum(source.sizes.values()) < MAX_ALL and source.load_all()):
        code = [path for path in code if LIKELY_CODE.search(path.rsplit("/", 1)[-1])][:MAX_CODE_ONLINE]
    source.prefetch(code[:MAX_CODE])
    where = []
    for path in code[:MAX_CODE]:
        text = source.read(path)
        if not WINDOWS_X64.search(text) or WINDOWS_ARM64.search(text) or not OTHER_ARM64.search(text) or not (DOWNLOADS.search(text) or "://" in text):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            match = next((match for match in PROGRAM.finditer(line) if WINDOWS_X64.search(match[0])), None)
            # The app's own updates have names of their own.
            if match and not is_comment(line) and not (simple(name) and simple(name) in simple(match[0])):
                where.append(evidence(path, number, line))
                break
    return [finding("helper-without-arm64", "review", f"The app downloads {'a program' if len(where) == 1 else 'programs'} with Arm64 versions for other systems, but not for Windows",
                    "Add a case for Windows on Arm. If there is no Arm64 version, the x64 program usually runs through emulation, but the code has to ask for it.", where, "delivery")] if where else []


def release_findings(source, files, name, targets) -> list[dict]:
    """`targets` says whether the project already builds for Windows Arm64."""
    source.prefetch([path for path in files if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path)])
    builds_arm = {path for path, _, _, kinds, _ in _windows_jobs(source, files) if "arm64" in kinds}
    result = _fixed_names(source, files) + _release_lists(source, files, builds_arm)
    if not targets and not builds_arm:
        result += _x64_names(source, files, name)
    return result + _helpers(source, files, name)