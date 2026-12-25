"""Python apps shipped as a Windows EXE."""

import re

from .common import THIRD_PARTY, at, finding, script_lines, technology

PACKAGER = re.compile(r"(?<![\w-])(pyinstaller|nuitka|cx[_-]?freeze|py2exe|briefcase|pynsist)(?![\w-])", re.I)
CHECKED = "24 December 2026"
# The newest release had Windows x64 wheels but no Windows Arm64 wheel on PyPI on the date above.
WITHOUT_ARM64 = {"pyqt5", "pyside2", "tensorflow", "pygame", "kivy", "pyaudio", "grpcio", "pyarrow", "moderngl", "dearpygui", "windows-curses"}
ELSEWHERE = {"torch", "torchvision"}
REQUIREMENTS = re.compile(r"(^|/)(requirements[^/]*\.(txt|in)|pyproject\.toml|setup\.(py|cfg)|Pipfile|environment\.ya?ml)$", re.I)


def _elsewhere(line):
    """Whether a requirement's marker excludes Windows."""
    marker = line.partition(";")[2]
    match = re.search(r"(?:sys_platform|platform_system|os_name)\s*(==|!=)\s*[\"'](\w+)", marker)
    return bool(match) and (match[1] == "==") != (match[2].lower() in ("win32", "windows", "nt"))


def assess(source, files, repository_name=""):
    code = [path for path in files if path.endswith((".py", ".pyw"))]
    if not code:
        return None
    declared = [path for path in files if REQUIREMENTS.search(path) and not THIRD_PARTY.search(path)][:20]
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
        return technology("python", "Python", "preview", declared, app=None)
    packaged.sort(key=lambda item: item["path"] != getattr(source, "chosen", None))
    tool = next((match[1] for item in packaged if (match := PACKAGER.search(item["excerpt"]))), "PyInstaller")
    targets = [item for item in script_lines(source, files, re.compile(r"windows-11(-vs\d+)?-arm\b|(?<![a-z])win(dows)?[-_]?arm64", re.I))]
    findings = []
    if not targets:
        findings.append(finding("build-on-arm", "action", "No Windows Arm64 build was found",
                                f"Run the same build with Arm64 Python on a Windows on Arm PC or a windows-11-arm GitHub runner. {tool} packages the Python it runs on.",
                                packaged[:3], "target"))
    for path in declared:
        text = source.read(path)
        for number, line in enumerate(text.splitlines(), 1):
            match = re.match(r"""\s*["']?([A-Za-z][\w.-]*)(\[[^\]]*\])?\s*(["',;#]|[=<>!~]=?|\^|$|\s*=\s*["'{])""", line)
            name = re.sub(r"[_.]+", "-", match[1]).lower() if match and not _elsewhere(line) else ""
            where = [{"path": path, "line": number, "excerpt": line.strip()[:160]}]
            if name in WITHOUT_ARM64:
                findings.append(finding("wheel-without-arm64", "blocker", f"{match[1]} has no Windows Arm64 wheel on PyPI",
                                        f"Checked {CHECKED}. Build it from source, or move to a replacement that has one.", where, "dependency"))
            elif name in ELSEWHERE:
                findings.append(finding("wheel-elsewhere", "review", f"{match[1]} has no Windows Arm64 wheel on PyPI",
                                        "Check the project's own download index for Arm64 builds.", where, "dependency"))
    findings = list({item["title"]: item for item in findings}.values())
    result = technology("python", f"Python ({tool})", "preview", [item["path"] for item in packaged[:3]], targets, findings, app=packaged[0]["path"], desktop=True, program=True)
    result["limits"].append("Only direct requirements were compared with a short list of packages. Install the rest with Arm64 Python to be sure.")
    return result
