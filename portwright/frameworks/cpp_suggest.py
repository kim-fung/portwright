"""Add ARM64 to Visual Studio C++ projects by copying the x64 settings, as Configuration Manager does."""

import posixpath
import re

from .common import NOT_AN_APP, THIRD_PARTY
from .cpp import Project

TAG = re.compile(r"<(/?)([\w:.-]+)((?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")
X64 = re.compile(r"(\|\s*|==\s*['\"]\s*)x64(?=\s*['\"])", re.I)
X64_WORD = re.compile(r"(?<![a-z0-9])_?(x64|x86_64|amd64|win64)_?(?![a-z0-9])", re.I)
FOLDERS = re.compile(r"(<(OutDir|IntDir|OutputFile|ImportLibrary|ProgramDatabaseFile)(?:\s[^<>]*)?>)([^<]+)(</)")
# Values that only make sense for x64. Without them, Visual Studio uses the right default for ARM64.
X64_ONLY = re.compile(r"[ \t]*<(EnableEnhancedInstructionSet|TargetEnvironment)>[^<]*</\1>\r?\n?")


def _text(source, path):
    try:
        return source.read_bytes(path).decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path}: expected UTF-8 text.") from error


def _spans(text):
    """Outermost elements that apply only to x64, as (start, end) offsets."""
    plain = re.sub(r"<!--.*?(?:-->|\Z)|<\?.*?(?:\?>|\Z)", lambda match: " " * len(match[0]), text, flags=re.S)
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
            if name == "Target":
                # A second target with the same name would replace the x64 one.
                raise ValueError("a build step runs only for x64")
            if empty:
                spans.append((match.start(), match.end()))
            else:
                opened = (match.start(), len(stack))
        if not empty:
            stack.append(name)
    if stack:
        raise ValueError("unexpected project structure")
    return spans


def _own_folder(match):
    """Keep ARM64 files out of the x64 output folder."""
    value = match[3]
    if not value.strip() or re.search(r"\$\((Platform\w*|OutDir|IntDir|TargetPath)\)", value, re.I):
        return match[0]
    changed = X64_WORD.sub("ARM64", value)
    if changed == value:
        head, slash, tail = value.rstrip().rpartition("\\") if "\\" in value else value.rstrip().rpartition("/")
        changed = f"{head}{slash}ARM64\\{tail}" if slash else f"ARM64\\{tail}"
    return match[1] + changed + match[4]


def _arm64(block):
    head = block[:block.find(">") + 1]
    block = X64.sub(lambda match: match[1] + "ARM64", head) + block[len(head):]
    block = re.sub(r"(<(?:\w+:)?Platform>)\s*x64\s*(</)", r"\1ARM64\2", block, flags=re.I)
    block = re.sub(r"\bMachineX64\b", "MachineARM64", block)
    block = re.sub(r"(<VcpkgTriplet[^<>]*>\s*)x64-", r"\1arm64-", block)
    return X64_ONLY.sub("", FOLDERS.sub(_own_folder, block))


def add_arm64(text):
    """The project with ARM64 settings, and how many copied lines still name x64."""
    result, last, leftovers = [], 0, 0
    newline = "\r\n" if "\r\n" in text else "\n"
    for start, end in _spans(text):
        line = text.rfind("\n", 0, start) + 1
        indent = text[line:start] if not text[line:start].strip() else ""
        copy = _arm64(text[start:end])
        leftovers += sum(bool(X64_WORD.search(item)) for item in copy.splitlines())
        result += [text[last:end], newline + indent + copy]
        last = end
    return "".join(result) + text[last:], leftovers


def _solution(text, folder, ready):
    """Add ARM64 to a .sln file. Projects without an ARM64 configuration are not built for it."""
    entries = re.findall(r'^Project\("[^"]*"\)[ \t]*=[ \t]*"([^"]*)",[ \t]*"([^"]*)",[ \t]*"(\{[^"]*\})"', text, re.M)
    paths = {identifier.lower(): (name, posixpath.normpath(posixpath.join(folder, path.replace("\\", "/"))).casefold()) for name, path, identifier in entries}
    result, skipped = [], set()
    for line in text.splitlines(True):
        result.append(line)
        match = re.match(r"\s*([^=|]+)\|x64[ \t]*=[ \t]*\1\|x64\s*$", line)
        if match:
            result.append(line.replace("|x64", "|ARM64"))
            continue
        match = re.match(r"\s*(\{[0-9A-F-]+\})\.[^|]+\|x64\.(ActiveCfg|Build\.0|Deploy\.0)[ \t]*=[ \t]*[^|]+\|(\S.*?)\s*$", line, re.I)
        if not match:
            continue
        name, path = paths.get(match[1].lower(), ("", ""))
        copy = line.replace("|x64.", "|ARM64.", 1)
        if match[3].lower() != "x64":
            result.append(copy)
        elif path in ready:
            result.append(re.sub(r"(=[ \t]*[^|]+\|)x64", r"\1ARM64", copy))
        else:
            skipped.add(name or match[1])
            if match[2].lower() == "activecfg":
                result.append(copy)
    return "".join(result), skipped


def suggest(source, files, report):
    if report["targets"]:
        raise ValueError("The project already has an ARM64 configuration. Build it and check the findings.")
    chosen = report["app"]["app"]
    projects = [Project(source, path, files) for path in files if path.lower().endswith(".vcxproj")]
    main = next(item for item in projects if item.path == chosen)
    if main.defined_in != main.path:
        raise ValueError(f"{chosen}: its platforms are defined in {main.defined_in}. Add ARM64 there by hand.")
    if "x64" not in main.platforms:
        raise ValueError(f"{chosen}: has no x64 configuration to copy. Add x64 first, then ARM64.")
    ready = {item.path.casefold() for item in projects if "arm64" in item.platforms}
    edits, leftovers, toolsets, mfc = [], 0, set(), False
    for item in projects:
        if "x64" not in item.platforms or "arm64" in item.platforms or item.defined_in != item.path or item is not main and NOT_AN_APP.search(item.path):
            continue
        before = _text(source, item.path)
        try:
            after, names = add_arm64(before)
        except ValueError as error:
            if item is main or not THIRD_PARTY.search(item.path):
                raise ValueError(f"{item.path}: {error}. Use Configuration Manager in Visual Studio instead.") from error
            continue
        edits.append((item.path, before, after))
        ready.add(item.path.casefold())
        leftovers += names
        toolsets.update(item.old_toolsets)
        mfc = mfc or bool(re.search(r"<UseOfMfc>\s*(Dynamic|Static)", before))
    count, build, skipped = len(edits), chosen, set()
    for path in (path for path in files if path.lower().endswith(".sln") and not NOT_AN_APP.search(path)):
        before = _text(source, path)
        if main.path.rsplit("/", 1)[-1] not in before or "ARM64" in before:
            continue
        after, left_out = _solution(before, path.rpartition("/")[0], ready)
        if after != before:
            edits.append((path, before, after))
            skipped |= left_out
            build = path if build == chosen else build
    steps = []
    if any(item["level"] == "blocker" for item in report["findings"]):
        steps.append("Sort out the blockers listed above. The build will stop on them.")
    if toolsets:
        steps.append(f"Choose a newer toolset for ARM64. {', '.join(sorted(toolsets))} cannot build ARM64 desktop apps.")
    steps += [f"Install the ARM64 build tools{' and ARM64 MFC libraries' if mfc else ''} in the Visual Studio Installer.",
              f"Build it: msbuild \"{build}\" /p:Configuration=Release /p:Platform=ARM64"]
    if leftovers:
        steps.append(f"Read the {leftovers} copied line(s) that still mention x64. Library folders, definitions and copy steps may need an Arm64 version.")
    if skipped:
        names = sorted(skipped)
        steps.append(f"The solution leaves out {', '.join(names[:4])}{' and others' if len(names) > 4 else ''} for ARM64. Add ARM64 to any that the app needs.")
    steps.append("Run `portwright inspect` on the output folder, then test on a Windows on Arm PC.")
    solutions = len(edits) - count
    return {"path": f"{len(edits)} file(s)", "edits": edits, "steps": steps,
            "effect": f"This copies the x64 settings to ARM64 in {count} project(s)" + (f" and {solutions} solution(s)." if solutions else ".")
            + " x64 and x86 builds stay the same."}
