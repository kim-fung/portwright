"""Names of release files that have to change when an Arm64 build is added.

Four more warnings were tried on projects that nobody had looked at before, and left out because fewer than 9 of 10 were right or none turned up:
the same file name for both builds, an Arm64 file named x64, a fixed release list without Arm64, and apps that download a helper only for x64.
"""

import re

from ..sources import OTHER_SYSTEM, WINDOWS_WORD
from .common import ARM_RUNNER, BUILD_TOOL, DOWNLOAD_SCRIPT, DOWNLOADS, OTHER_SYSTEM_SCRIPT, SCRIPTS, THIRD_PARTY, count, evidence, finding, is_comment, simple

X64 = re.compile(r"(?<![a-z0-9])(x64|x86_64|x86-64|amd64|win64)(?![a-z0-9])", re.I)
# A file that people download. Lists of hashes and update feeds are left out.
NAME = re.compile(r"[^\s\"'`/\\,;|=<>()\[\]]*(?:\$\{\{.*?\}\}[^\s\"'`/\\,;|=<>()\[\]]*)*\.(?:exe|msi|msix|zip|7z)(?![\w.])", re.I)
UPLOADS = re.compile(r"action-gh-release|gh release (upload|create)|upload-release|release-action|ghr\b", re.I)
WINDOWS_ARM64 = re.compile(r"(?<![a-z])(windows|win32|win)[^\n]{0,60}?(arm[-_]?64|aarch64)|(arm[-_]?64|aarch64)[^\n]{0,60}?(?<![a-z])(windows|win32|win)(?![a-z])|IsArm64|Architecture\.Arm64", re.I)
TESTS = re.compile(r"(^|[/_.-])tests?([/_.-])|[a-z]Tests?\.\w+$", re.I)


def _names(line):
    if "://" in line or DOWNLOADS.search(line) and not UPLOADS.search(line):
        return []
    return [match[0] for match in NAME.finditer(line) if not BUILD_TOOL.search(match[0]) and not (OTHER_SYSTEM.search(match[0]) and not WINDOWS_WORD.search(match[0]))]


def release_findings(source, files, name) -> list[dict]:
    """Lines that name an x64 file of the project itself. Names without the project in them are often tools."""
    where, project = [], simple(name)
    scripts = [path for path in files if (SCRIPTS.search(path) or DOWNLOAD_SCRIPT.search(path)) and not TESTS.search(path) and not THIRD_PARTY.search(path)
               and not OTHER_SYSTEM_SCRIPT.search(path.rsplit("/", 1)[-1]) and source.sizes.get(path, 0) < 200_000][:80]
    source.prefetch(scripts)
    if len(project) < 3 or any(WINDOWS_ARM64.search(text) or ARM_RUNNER.search(text) for text in map(source.read, scripts)):
        # Some script already knows Windows on Arm.
        return []
    for path in scripts:
        for number, line in enumerate(source.read(path).splitlines(), 1):
            if not is_comment(line) and any(X64.search(item) and "*" not in item and project in simple(item) for item in _names(line)):
                where.append(evidence(path, number, line))
    if not where:
        return []
    return [finding("release-names-x64", "review", f"{count(len(where), 'line', 'lines')} in the build and release scripts {'names' if len(where) == 1 else 'name'} an x64 file of this project",
                    "Add an Arm64 name next to each of these. An Arm64 file with the x64 name would replace the x64 one, and a fixed list of files would miss it.", where, "delivery")]
