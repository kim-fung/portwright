"""Add ARM64 to Visual Studio C++ projects by copying the x64 settings, as Configuration Manager does."""

import re

from .common import THIRD_PARTY
from .cpp import NOT_AN_APP, _read

TAG = re.compile(r"<(/?)([\w:.-]+)((?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")
X64 = re.compile(r"(\|\s*|==\s*['\"]\s*)x64(?=\s*['\"])", re.I)


def _text(source, path):
    try:
        return source.read_bytes(path).decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path}: expected UTF-8 text.") from error


def _spans(text):
    """Outermost elements that apply only to x64, as (start, end) offsets."""
    plain = re.sub(r"<!--.*?-->|<\?.*?\?>", lambda match: " " * len(match[0]), text, flags=re.S)
    spans, stack, opened = [], [], None
    for match in TAG.finditer(plain):
        closing, name, attributes, empty = match.groups()
        if closing:
            if not stack or stack.pop() != name:
                raise ValueError("unexpected project structure")
            if opened is not None and len(stack) == opened[1]:
                spans.append((opened[0], match.end()))
                opened = None
            continue
        condition = re.search(r"\bCondition\s*=\s*(\"[^\"]*\"|'[^']*')", attributes)
        named = name == "ProjectConfiguration" and re.search(r"Include\s*=\s*\"[^\"]*\|x64\"", attributes, re.I)
        applies = named or (condition and "$(Platform)" in condition[1] and X64.search(condition[1]))
        if opened is None and applies:
            if condition and re.search(r"(?i)\bor\b|!=", condition[1]):
                raise ValueError("a condition combines several platforms")
            if empty:
                spans.append((match.start(), match.end()))
            else:
                opened = (match.start(), len(stack))
        if not empty:
            stack.append(name)
    if stack:
        raise ValueError("unexpected project structure")
    return spans


def _arm64(block):
    head = block[:block.find(">") + 1]
    block = X64.sub(lambda match: match[1] + "ARM64", head) + block[len(head):]
    block = re.sub(r"(<(?:\w+:)?Platform>)\s*x64\s*(</)", r"\1ARM64\2", block, flags=re.I)
    block = re.sub(r"\bMachineX64\b", "MachineARM64", block)
    # /arch:AVX and similar options do not exist for ARM64.
    return re.sub(r"[ \t]*<EnableEnhancedInstructionSet>[^<]*</EnableEnhancedInstructionSet>\r?\n?", "", block)


def add_arm64(text):
    result, last = [], 0
    newline = "\r\n" if "\r\n" in text else "\n"
    for start, end in _spans(text):
        line = text.rfind("\n", 0, start) + 1
        indent = text[line:start] if not text[line:start].strip() else ""
        result += [text[last:end], newline + indent + _arm64(text[start:end])]
        last = end
    return "".join(result) + text[last:]


def _solution(text):
    """Copy every x64 entry of a .sln file."""
    result = []
    for line in text.splitlines(True):
        result.append(line)
        match = re.match(r"\s*([^=|]+)\|x64\s*=\s*\1\|x64\s*$", line)
        if match:
            result.append(line.replace("|x64", "|ARM64"))
            continue
        match = re.match(r"\s*\{[0-9A-F-]+\}\.[^|]+\|x64\.(ActiveCfg|Build\.0|Deploy\.0)\s*=\s*[^|]+\|(\S.*?)\s*$", line, re.I)
        if match:
            copy = line.replace("|x64.", "|ARM64.", 1)
            result.append(re.sub(r"(=\s*[^|]+\|)x64", r"\1ARM64", copy))
    return "".join(result)


def _solution_xml(text):
    return re.sub(r"([ \t]*)<Platform Name=\"x64\"\s*/>(\r?\n)", lambda match: match[0] + f'{match[1]}<Platform Name="ARM64" />{match[2]}', text, count=1)


def suggest(source, files, report):
    if report["targets"]:
        raise ValueError("The project already has an ARM64 configuration. Build it and check the findings.")
    paths = [path for path in files if path.lower().endswith(".vcxproj") and not NOT_AN_APP.search(path)]
    projects = [item for item in (_read(source, path, files) for path in paths) if item and item["defined_in"] == item["path"] and "x64" in item["platforms"] and "arm64" not in item["platforms"]]
    main = report["app"]["app"]
    if any(item["defined_in"] != main for item in (_read(source, main, files),) if item):
        raise ValueError(f"{main}: its platforms are defined in a shared file. Add ARM64 there by hand.")
    if main not in [item["path"] for item in projects]:
        raise ValueError(f"{main}: has no x64 configuration to copy. Add x64 first, then ARM64.")
    edits = []
    for item in projects:
        before = _text(source, item["path"])
        try:
            after = add_arm64(before)
        except ValueError as error:
            if item["path"] == main or not THIRD_PARTY.search(item["path"]):
                raise ValueError(f"{item['path']}: {error}. Use Configuration Manager in Visual Studio instead.") from error
            continue
        edits.append((item["path"], before, after))
    names = {path.rsplit("/", 1)[-1] for path, _, _ in edits}
    solutions = []
    for path in (path for path in files if path.lower().endswith((".sln", ".slnx")) and not NOT_AN_APP.search(path)):
        before = _text(source, path)
        if not any(name in before for name in names) or "ARM64" in before:
            continue
        after = _solution(before) if path.lower().endswith(".sln") else _solution_xml(before)
        if after != before:
            edits.append((path, before, after))
            solutions.append(path)
    blockers = [item["title"] for item in report["findings"] if item["level"] == "blocker"]
    build = solutions[0] if solutions else main
    steps = ["Sort out the blockers listed above. The build will stop on them."] if blockers else []
    mfc = any(re.search(r"<UseOfMfc>\s*(Dynamic|Static)", before) for _, before, _ in edits)
    steps += [f"Install the ARM64 build tools{' and ARM64 MFC libraries' if mfc else ''} in the Visual Studio Installer.", f"Build it: msbuild \"{build}\" /p:Configuration=Release /p:Platform=ARM64",
              "Replace any library paths that still point to x64 files.", "Run `portwright inspect` on the output folder, then test on a Windows on Arm PC."]
    return {"path": f"{len(edits)} file(s)", "edits": edits, "steps": steps,
            "effect": f"This copies the x64 settings to ARM64 in {len(projects)} project(s)" + (f" and {len(solutions)} solution(s)." if solutions else ".")
            + " x64 and x86 builds stay the same."}
