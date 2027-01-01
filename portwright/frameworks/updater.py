"""The app's own updater and install scripts, when they choose the file to download without looking at the processor."""

import re

from .common import IGNORED, THIRD_PARTY, evidence, finding, is_comment, simple
from ..sources import ARM64

UPDATER = re.compile(r"(^|[/_.-]|(?<=[a-z]))(?-i:[Uu]pdat|[Uu]pgrad)(er/.*|[^/]*)\.(pyw?|rs|cs|vb|cpp|cc|cxx|go|dart|[cm]?[jt]s|tsx)$", re.I)
INSTALL = re.compile(r"(^|/)install[\w.-]*\.ps1$", re.I)
# Code that makes or tests a release, or a page on the internet, is not part of the app.
ELSEWHERE = re.compile(r"(^|/)(scripts?|tools?|ci|build|site|website|web|docs?[\w-]*|landing|packaging|e2e|[\w.-]*tests?)/|^\.github/|(^|[/_.-])tests?([_.-]|$)|[_.-]spec\.|\.d\.ts$|manifest|feed|changelog", re.I)
RELEASE = re.compile(r"github\.com/[^\s\"'`]*/releases|/releases/(latest|download)|browser_?download_?url|latest[\w-]*\.json", re.I)
PROCESSOR = re.compile(r"consts::ARCH|target_arch|platform\.machine|GOARCH|(process|os)Architecture|cpuArchitecture|PROCESSOR_ARCHITE|IsWow64Process|process\.arch|os\.arch|Abi\.current|GetNativeSystemInfo", re.I)
# A name that holds the version or says what kind of file it is. Others are usually programs such as powershell.exe.
FIXED = re.compile(r"[\"'`](?=[^\"'`\n]*(?<![a-z])(setup|install(er)?|portable|win(dows)?(32|64)?|x64|amd64|x86_64)(?![a-z]))[^\"'`\n\\()]*\.(exe|msi|zip)[\"'`]|[\"'`]win(dows)?[-_](\w+[-_])?(x64|amd64|x86_64)[\"'`]", re.I)
PART = re.compile(r"\b(?:ends_?with|has_?suffix|contains|includes)\s*\([^\"'`\n]{0,20}[\"'`][^\"'`\n]*\.(?:exe|msi)[\"'`]|-i?like\s+[\"'][^\"'\n]*\*[^\"'\n]*\.(?:exe|msi)[\"']|-i?match\s+[\"'][^\"'\n]*\\\.(?:exe|msi)", re.I)


# The names of the systems in latest.json, which Tauri's updater reads.
X64_ENTRY = re.compile(r"[\"']windows-x86_64[\w{}-]*[\"']\]?\s*(:|,|=(?!=))")
FEED = re.compile(r"^\.github/.+\.(ya?ml|[cm]?[jt]s|py|sh|ps1)$|(^|/)(scripts?|ci|tools?|build)/.+\.([cm]?[jt]s|py|sh|ps1)$", re.I)


def _feed(source, files) -> list[dict]:
    """A script of a Tauri app that writes its list of updates and names x64 Windows, but not Arm64."""
    if not any(re.search(r"(^|/)(tauri(\.\w+)?\.conf\.json5?|Tauri\.toml)$", path) for path in files):
        return []
    paths = [path for path in files if FEED.search(path) and not re.search(r"(^|[/_.-])tests?([/_.-]|$)", path, re.I) and not THIRD_PARTY.search(path) and source.sizes.get(path, 0) < 400_000]
    if source.remote and len(paths) > 60:
        # The entry can be in any of them, and reading all takes too many requests.
        return []
    source.prefetch(paths)
    texts = {path: source.read(path) for path in paths}
    if any(re.search(r"windows-(aarch64|arm64)|windows-\$", text) for text in texts.values()):
        return []
    where = []
    for path, text in texts.items():
        line = next(((number, line) for number, line in enumerate(text.splitlines(), 1) if X64_ENTRY.search(line) and not is_comment(line)), None)
        if line and "signature" in text:
            where.append(evidence(path, *line))
    return [finding("update-list-without-arm64", "review", "The list of updates gets no entry for Arm64",
                    "Add `windows-aarch64` with the Arm64 installer and its signature. Without it, the Arm64 app finds no updates. Let the script go on when the Arm64 files are missing, or a failed Arm64 build stops the release.", where, "delivery")] if where else []


# The project's website, and code whose name says that it looks for a release.
PAGE = re.compile(r"(^|/)(site|web(site|-?app)?|www|docs?([_-]site)?|landing[\w-]*|homepage|pages)/.+\.(html?|[cm]?[jt]sx?|astro|vue|svelte|njk|php)$|^(index\.html|\.eleventy\.js)$", re.I)
GETS = re.compile(r"(^|/)[^/]*(updat|upgrad|release|download|latest|install|electron)[^/]*\.(pyw?|rs|cs|vb|cpp|cc|cxx|go|dart|[cm]?[jt]sx?|ps1)$", re.I)
NOT_SHIPPED = re.compile(r"(^|/)(scripts?|tools?|ci|build|dist|packaging|e2e|i18n|locales?|lang(uages?)?|translations?|[\w.-]*tests?|node_modules)/|^\.github/|(^|[/_.-])tests?([_.-]|$)|[_.-]spec\.|\.d\.ts$|\.min\.", re.I)
ANY_FIRST = re.compile(r"(?<![\w$])assets[\"']?[\])]*\s*(\??\.?\[\s*0\s*\]|\??\.(first|FirstOrDefault|get|at)\s*\(\s*0?\s*\))", re.I)
FIRST_FIT = re.compile(r"(\.find\s*\(|\bFirst(OrDefault)?\s*\(|\bfirstWhere(OrNull)?\s*\(|\bnext\s*\().*?(ends_?with|includes|contains|\.test|\.match|\bin\b).*", re.I)
FIRST_LIKE = re.compile(r"-i?(like|match)\s+[\"'].*(\bselect(-object)?\s+-first\s+1\b|\)\s*\[\s*0\s*\])|\bfilter\s*\(.*\)\s*\[\s*0\s*\]", re.I)
# The name to look for is in a variable, such as `asset.name.includes(system)`.
FIRST_NAMED = re.compile(r"\.find\s*\(.*\bname\.(includes|endsWith)\(\s*[A-Za-z_$][\w$.]*\s*\)")
SKIPS_ARM = re.compile(r"(!|\bnot\b|-not)[^\n]*(\barm|arm64|aarch64)", re.I)
WINDOWS_FILE = re.compile(r"[\"'`/]([^\"'`/\n]*(\.exe|\.msi|setup|(?<!dar)win(dows)?(?![a-z]))[^\"'`/\n]*)[\"'`/]", re.I)
X64 = re.compile(r"x64|amd64|x86|win64|64-?bit", re.I)


def _takes_first(lines, number) -> bool:
    """Whether this line takes the first file of a release that fits, and an Arm64 file can fit too."""
    line = lines[number]
    if is_comment(line) or len(line) > 400:
        return False
    for following in lines[number + 1:number + 4]:
        if not re.search(r"(\.find|\bFirst(OrDefault)?|\bfirstWhere(OrNull)?|\bnext)\s*\([^)]*\)?\s*(=>|\|)?\s*\{?\s*$", line, re.I):
            break
        line += " " + following.strip()
    if SKIPS_ARM.search("\n".join([*lines[max(0, number - 3):number], line])):
        return False
    if X64.search(line) or ARM64.search(line) or re.search(r"uninst", line, re.I):
        return False
    if ANY_FIRST.search(line):
        if any(ARM64.search(other) for other in lines):
            return False
        near = "\n".join(lines[max(0, number - 4):number + 8])
        return bool(re.search(r"download", near, re.I)) and not re.search(r"\b(length|count|len)\b", line, re.I)
    if FIRST_NAMED.search(line) and re.search(r"\bassets?\b", " ".join([*lines[max(0, number - 1):number], line])):
        named = [other for other in lines if re.search(r"[\"'`]windows[\"'`]|\.exe\b|\.msi\b", other, re.I) and not is_comment(other)]
        return bool(named) and not any(X64.search(other) for other in named)
    wanted = WINDOWS_FILE.search(line) if FIRST_FIT.search(line) or FIRST_LIKE.search(line) else None
    # A pattern that spells out everything around the version has no room for another word.
    return bool(wanted) and not (re.search(r"\\d|\[0-9", wanted[1]) and not re.search(r"\.[*+]|\\[SwW]|\[\^", wanted[1]))


def first_match_findings(source, name="", known=()) -> list[dict]:
    """Code and web pages that offer the first file of a release that fits. GitHub lists files by name, so that can become the Arm64 file."""
    paths = [path for path in source.files if (PAGE.search(path) or GETS.search(path)) and not NOT_SHIPPED.search(path) and not THIRD_PARTY.search(re.sub(r"(^|/)(src|app|docs)/lib/", "/", path)) and path not in known and source.sizes.get(path, 0) < 400_000]
    paths = sorted(paths, key=lambda path: not re.search(r"(updat|release|download|index|install)[^/]*$", path, re.I))[:60 if source.remote else 100]
    source.prefetch(paths)
    own, where = simple(getattr(source, "repository", "").split("/")[-1] or name), []
    for path in paths:
        text = source.read(path).split("#[cfg(test)]")[0]
        if not RELEASE.search(text) and not re.search(r"api\.github\.com/repos", text):
            continue
        lines = text.splitlines()
        if PROCESSOR.search(text) or any(ARM64.search(line) and re.search(r"(?<!dar)win|\.exe|\.msi|setup", line, re.I) for line in lines) or re.search(r"(?<![\w$])\$?assets\s*=[^=\n]*(filter|where)", text, re.I):
            continue
        projects = {simple(match) for match in re.findall(r"github\.com/(?:repos/)?[\w.-]+/([\w.-]+?)(?:\.git)?(?=[/\"'`\s]|$)", text)}
        if projects and own and not any(project and project in own for project in projects):
            continue
        number = next((number for number in range(len(lines)) if _takes_first(lines, number)), None)
        if number is not None:
            where.append(evidence(path, number + 1, lines[number]))
    return [finding("takes-first-file", "review", "Code takes the first release file that fits",
                    "GitHub lists files by name, and `arm64` comes before `setup` and `x64`. If the name of the Arm64 file fits too, people with an x64 PC can get that file. "
                    "Skip names with `arm64` there, or choose a name that doesn't fit. For apps that people already have, only the name helps.", where, "delivery")] if where else []


def updater_findings(source, files, name="", kind="") -> list[dict]:
    """Code that downloads a new version of the app and has no choice for Arm64. The updaters of Electron apps have a check of their own."""
    found = {}
    paths = [path for path in files if (INSTALL.search(path) or kind != "electron" and UPDATER.search(path) and not ELSEWHERE.search(path)) and not THIRD_PARTY.search(path) and not IGNORED.search(path) and source.sizes.get(path, 0) < 400_000][:20]
    source.prefetch(paths)
    own = simple(getattr(source, "repository", "").split("/")[-1] or name)
    for path in paths:
        # Rust keeps its tests in the same file.
        text = source.read(path).split("#[cfg(test)]")[0]
        if not RELEASE.search(text) or PROCESSOR.search(text) or ARM64.search(text):
            continue
        projects = {simple(match) for match in re.findall(r"github\.com/(?:repos/)?[\w.-]+/([\w.-]+?)(?:\.git)?(?=[/\"'`\s]|$)", text)}
        if projects and own and not any(project and project in own for project in projects):
            # It gets a tool from another project.
            continue
        lines = [(number, line) for number, line in enumerate(text.splitlines(), 1) if not is_comment(line)]
        # Without a match, a cleanup or a check of a path often does something too.
        part = next((item for item in lines if PART.search(item[1]) and not re.search(r"![\w.]+\(|\bnot\b", item[1])), None)
        where = part or next((item for item in lines if FIXED.search(item[1])), None)
        if where:
            found.setdefault((bool(INSTALL.search(path)), bool(part)), []).append(evidence(path, *where))
    result = _feed(source, files)
    for (script, part), where in sorted(found.items()):
        what = "install script" if script else "app's own updater"
        fix = ("It takes a file by a part of its name. In a list that is sorted by name, `arm64` comes before `x64`, so find out which one it takes before you publish both." + ("" if script else " Versions that people already have keep working as they do now.")
               if part else "Let it look at the processor, or people with an Arm64 PC get the x64 app." if script else "Let it look at the processor, or an Arm64 app replaces itself with the x64 version. Keep the name of the x64 file, because versions that people already have ask for it.")
        result.append(finding("updater-without-arm64", "review", f"The {what} has no choice for Arm64", fix, where, "delivery"))
    return result
