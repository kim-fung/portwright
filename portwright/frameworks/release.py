"""What a finished build doesn't show: release files with x64 in their names, and helper downloads that don't know Windows on Arm.

Everything here is something to look at, never the answer itself. Checks for equal file names in build matrices and for fixed release lists
were tried on 1,037 projects and left out, because they were wrong too often or found nothing.
"""

import re

from ..sources import ARM64, OTHER_SYSTEM, WINDOWS_WORD
from .common import BUILD_TOOL, CPP, DOWNLOAD_SCRIPT, DOWNLOADS, IGNORED, OTHER_SYSTEM_SCRIPT, SCRIPTS, THIRD_PARTY, count, evidence, finding, is_comment, simple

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
TESTS = re.compile(r"(^|[/_.-])tests?([/_.-])|[a-z]Tests?\.\w+$", re.I)
# Programs that only the project's developers run.
DEVELOPER = re.compile(r"(^|/)(x?tasks?|scripts?|ci|tools?|build|hack|dev|\.github)/(?!.*/src/)", re.I)
# A build step in Rust, a copy of another project, or the project's website.
ELSEWHERE = re.compile(r"(^|/)build\.rs$|(^|/)(repos|upstream|website|www|site|web|console|docs?)/", re.I)
# Someone thought about it already.
DECIDED = re.compile(r"(?<![a-z])windows[^\n]{0,80}(?<![a-z])arm(?![a-z])|(?<![a-z])arm(?![a-z])[^\n]{0,80}(?<![a-z])windows|emulat", re.I)
BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
NEAR = 25
# Where the unit tests in a Rust file start.
RUST_TESTS = re.compile(r"^\s*#\[cfg\(test\)\]", re.M)
GETS = re.compile(r"/releases\b|/download/|(?<![a-z])downloads?(?![a-z])", re.I)
MAX_CODE, MAX_CODE_ONLINE, MAX_ALL = 4000, 40, 60_000_000


def _names(line):
    """Fixed names of Windows downloads in a line."""
    if "://" in line or DOWNLOADS.search(line) and not UPLOADS.search(line):
        return []
    return [match[0] for match in NAME.finditer(line) if not BUILD_TOOL.search(match[0]) and not (OTHER_SYSTEM.search(match[0]) and not WINDOWS_WORD.search(match[0]))]


def _x64_names(source, files, project) -> list[dict]:
    """Before there is an Arm64 build: the names of the project's own release files that say x64. Names without the project in them are often tools."""
    where, project = [], simple(project)
    scripts = [path for path in files if (SCRIPTS.search(path) or DOWNLOAD_SCRIPT.search(path)) and not TESTS.search(path) and not THIRD_PARTY.search(path)
               and not OTHER_SYSTEM_SCRIPT.search(path.rsplit("/", 1)[-1]) and source.sizes.get(path, 0) < 200_000][:80]
    source.prefetch(scripts)
    if len(project) < 3 or any(WINDOWS_ARM64.search(text) or RUNS_ON_ARM.search(text) for text in map(source.read, scripts)):
        # Some script already knows Windows on Arm.
        return []
    for path in scripts:
        for number, line in enumerate(source.read(path).splitlines(), 1):
            if not is_comment(line) and any(re.search(X64, name, re.I) and "*" not in name and project in simple(name) for name in _names(line)):
                where.append(evidence(path, number, line))
    return [finding("release-names-x64", "review", f"{count(len(where), 'line', 'lines')} in the build and release scripts {'names' if len(where) == 1 else 'name'} an x64 file of this project",
                    "Add an Arm64 name next to each of these. An Arm64 file with the x64 name would replace the x64 one, and a fixed list of files would miss it.", where, "delivery")] if where else []


def _word(name):
    """The first word of a file name that says more than the system."""
    stem = re.sub(r"\$?\{[^}]*\}", "", name.rsplit("/", 1)[-1]).lower()
    stem = re.sub(r"windows|win32|win64|win|darwin|macos|linux|apple|unknown|setup|installer|portable|pc|msvc|gnu|musl|x86|amd64|arm64|aarch64|exe|zip|tar|gz|tgz", " ", stem)
    return next(iter(re.findall(r"[a-z]{2,}", stem)), "")


def _own_file(name, project):
    """Whether a download is the project's own: its name starts with a part of the project's name, or says nothing but the system."""
    word = _word(name)
    return not word or word in simple(project) or simple(project) in simple(name.rsplit("/", 1)[-1])


def _for_others(lines, number, name):
    """Whether the same program has an Arm64 version for another system, close to this line."""
    near = [line for line in lines[max(0, number - 1 - NEAR):number + NEAR] if OTHER_ARM64.search(line) and not is_comment(line)]
    named = {_word(match[0]) for line in near for match in PROGRAM.finditer(line) if OTHER_ARM64.search(match[0])}
    return _word(name) in named if named else bool(near)


def _helpers(source, files, name) -> list[dict]:
    """Downloads by the app itself that have Arm64 for other systems, and only x64 for Windows."""
    code = [path for path in files if CODE.search(path) and not THIRD_PARTY.search(path) and not IGNORED.search(path) and not TESTS.search(path) and not DEVELOPER.search(path) and not ELSEWHERE.search(path) and not DOWNLOAD_SCRIPT.search(path) and source.sizes.get(path, 0) < 200_000]
    if source.remote and not (getattr(source, "archives", True) and sum(source.sizes.values()) < MAX_ALL and source.load_all()):
        code = [path for path in code if LIKELY_CODE.search(path.rsplit("/", 1)[-1])][:MAX_CODE_ONLINE]
    source.prefetch(code[:MAX_CODE])
    where, own = [], f"github.com/{source.repository.lower()}" if source.remote else ""
    for path in code[:MAX_CODE]:
        text = RUST_TESTS.split(source.read(path))[0]
        text = BLOCK_COMMENT.sub(lambda match: "\n" * match[0].count("\n"), text)
        if DECIDED.search(source.read(path)) or not WINDOWS_X64.search(text) or WINDOWS_ARM64.search(text) or not OTHER_ARM64.search(text) or not GETS.search(text) or own and own in text.lower():
            continue
        lines = text.splitlines()
        for number, line in enumerate(lines, 1):
            match = next((match for match in PROGRAM.finditer(line) if WINDOWS_X64.search(match[0])), None)
            # The app's own updates have names of their own.
            if match and not is_comment(line) and "\\" not in match[0] and not _own_file(match[0], name) and _for_others(lines, number, match[0]):
                where.append(evidence(path, number, line))
                break
    return [finding("helper-without-arm64", "review", f"The app gets {'a program' if len(where) == 1 else 'programs'} from the internet, and its code names Arm64 versions for other systems but not for Windows",
                    "Check what it picks on an Arm PC. Use the Windows Arm64 version if there is one. If not, the x64 program usually runs through emulation, but the code may refuse to get it.", where, "delivery")] if where else []


def release_findings(source, files, name, targets) -> list[dict]:
    """`targets` says whether the project already builds for Windows Arm64."""
    return ([] if targets else _x64_names(source, files, name)) + _helpers(source, files, name)
