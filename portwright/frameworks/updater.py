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
