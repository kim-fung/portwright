"""Add ARM64 to Visual Studio C++ projects by copying the x64 settings, as Configuration Manager does."""

import posixpath
import re

from .common import NOT_AN_APP, REPOSITORY, THIRD_PARTY, count, first_steps, imported, read_xml
from .cpp import Project, X64_NAME
from .msbuild import Build

TAG = re.compile(r"<(/?)([\w:.-]+)((?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")
X64 = re.compile(r"(\|\s*|==\s*['\"]\s*)x64(?=\s*['\"])", re.I)
X64_WORD = re.compile(r"(?<![a-z0-9])_?(x64|x86_64|amd64|win64)_?(?![a-z0-9])", re.I)
# Folders such as Release64 or $(Configuration)64.
FOLDER_64 = re.compile(r"(\$\(Configuration(?:Name)?\)|(?<![a-z])(?:release|debug|bin|obj|out|output|build|lib)[_-]?)64(?=[\\/]|\s*$)", re.I)
FOLDERS = re.compile(r"(<(OutDir|IntDir|OutputFile|ImportLibrary|ProgramDatabaseFile|ObjectFileName|ProgramDataBaseFileName|PrecompiledHeaderOutputFile"
                     r"|AssemblerListingLocation|BrowseInformationFile)(?:\s[^<>]*)?>)([^<]+)(</)")
# These already differ between x64 and ARM64, or follow the output folder.
OWN_FOLDER = re.compile(r"\$\((Platform(ShortName|Target|Architecture)?|OutDir|IntDir|TargetPath|TargetDir)\)", re.I)
OUTPUTS = ("OutDir", "IntDir", "Link.OutputFile", "Lib.OutputFile", "Link.ImportLibrary", "Link.ProgramDatabaseFile", "ClCompile.ObjectFileName",
           "ClCompile.ProgramDataBaseFileName", "ClCompile.PrecompiledHeaderOutputFile")
MAX_READ = 1_000_000
# Values that only make sense for x64. Without them, Visual Studio uses the right default for ARM64.
X64_ONLY = re.compile(r"(?<![ \t])[ \t]*<(EnableEnhancedInstructionSet|TargetEnvironment)>[^<]*</\1>\r?\n?")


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
    if not value.strip() or OWN_FOLDER.search(value):
        return match[0]
    changed = FOLDER_64.sub(r"\1ARM64", X64_WORD.sub("ARM64", value))
    if changed == value:
        value = value.strip()
        cut = max(value.rfind("\\"), value.rfind("/")) + 1
        root = re.match(r"\$\((?!Configuration|ProjectName|TargetName|RootNamespace)(\w+)\)", value, re.I)
        if not cut and root:
            # $(SolutionDir) and $(ProjectDir) end with a backslash. Other names may not.
            cut = root.end()
            if not root[1].lower().endswith(("solutiondir", "projectdir", "thisfiledirectory")):
                value = value[:cut] + "\\" + value[cut:]
                cut += 1
        changed = f"{value[:cut]}ARM64\\{value[cut:]}"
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


def _names(items):
    items = list(items)
    return ", ".join(items[:4]) + (" and others" if len(items) > 4 else "")


def _solution(text, folder, ready):
    """Add ARM64 to a .sln file. Projects without an ARM64 configuration are not built for it."""
    entries = re.findall(r'^Project\("[^"]*"\)[ \t]*=[ \t]*"([^"]*)",[ \t]*"([^"]*)",[ \t]*"(\{[^"]*\})"', text, re.M)
    paths = {identifier.lower(): (name, posixpath.normpath(posixpath.join(folder, path.replace("\\", "/"))).casefold()) for name, path, identifier in entries}
    result, skipped = [], set()
    for line in text.splitlines(True):
        result.append(line)
        match = re.match(r"\s*([^=|\s][^=|]*)\|x64[ \t]*=[ \t]*\1\|x64\s*$", line)
        if match:
            result.append(line.replace("|x64", "|ARM64"))
            continue
        match = re.match(r"\s*(\{[0-9A-F-]+\})\.[^|]+\|x64\.(ActiveCfg|Build\.0|Deploy\.0)[ \t]*=[^|]+\|(.+)", line, re.I)
        if not match:
            continue
        name, path = paths.get(match[1].lower(), ("", ""))
        copy = line.replace("|x64.", "|ARM64.", 1)
        if match[3].strip().lower() != "x64":
            result.append(copy)
        elif path in ready:
            result.append(re.sub(r"(=[^|]+\|)x64", r"\1ARM64", copy, count=1))
        else:
            skipped.add(name or match[1])
            if match[2].lower() == "activecfg":
                result.append(copy)
    return "".join(result), skipped


def _modern_solution(text, folder, ready):
    """Add ARM64 to a .slnx file. Its projects use the platform with the same name, unless a line says otherwise."""
    platform = re.search(r'^[ \t]*<Platform Name="x64"[ \t]*/>[ \t]*\r?\n', text, re.M)
    if not platform or "<!--" in text:
        return text, set()
    newline, skipped = "\r\n" if "\r\n" in text else "\n", set()

    def project(match):
        indent, attributes, body = match.groups()
        path = re.search(r'\bPath="([^"]+)"', attributes)
        if not path or not path[1].lower().endswith("proj"):
            return match[0]
        name, inner = path[1].replace("\\", "/"), indent + "  "
        native = posixpath.normpath(posixpath.join(folder, name)).casefold() in ready
        lines, left_out = [], not native and name.lower().endswith(".vcxproj")
        for line in (body or "").splitlines():
            lines.append(line)
            rule = re.match(r'\s*<(BuildType|Platform|Build|Deploy)\s[^<>]*Solution="[^"|]*\|x64"', line)
            if not rule:
                continue
            copy = line.replace('|x64"', '|ARM64"', 1)
            if rule[1] == "Platform" and 'Project="x64"' in line:
                left_out = left_out or not native
                copy = copy.replace('Project="x64"', 'Project="ARM64"') if native else copy
            elif rule[1] == "Platform":
                left_out = False
            lines.append(copy)
        if left_out:
            skipped.add(name.rsplit("/", 1)[-1].rsplit(".", 1)[0])
            lines = [line for line in lines if not re.match(r'\s*<(Build|Deploy)\s[^<>]*\|ARM64"', line)]
            lines[1:1] = [f'{inner}<Build Solution="*|ARM64" Project="false" />']
        lines = [line for line in lines if line.strip()]
        if not lines or lines == [line for line in (body or "").splitlines() if line.strip()]:
            return match[0]
        return newline.join([f"{indent}<Project{attributes.rstrip()}>", *lines, f"{indent}</Project>"])

    after = text[:platform.end()] + platform[0].replace("x64", "ARM64") + text[platform.end():]
    return re.sub(r'^([ \t]*)<Project\b([^<>]*?)(?:/>|>(.*?)</Project>)', project, after, flags=re.S | re.M), skipped


def _shared_output(source, files, item, texts):
    """A place where the new ARM64 build and the x64 build would write the same files."""
    configurations = {name.rpartition("|")[0].strip() for name in item.pairs if name.lower().endswith("|x64")}
    for configuration in sorted(configurations, key=lambda name: name.lower() != "release")[:12]:
        builds = [Build(source, files, item.path, configuration, platform, texts) for platform in ("x64", "ARM64")]
        for name in OUTPUTS:
            first, second = (build.text(name) for build in builds)
            if second and first == second and not OWN_FOLDER.search(second):
                if name == "OutDir" and builds[0].text("TargetName") != builds[1].text("TargetName"):
                    continue
                return second.removeprefix(REPOSITORY)
    return ""


def _fixed_machine(source, files, item, texts):
    """Whether the ARM64 build would still tell the linker to make an x64 file, because that setting has no condition."""
    configurations = {name.rpartition("|")[0].strip() for name in item.pairs if name.lower().endswith("|x64")}
    return any((Build(source, files, item.path, configuration, "ARM64", texts).text(name) or "").lower() == "machinex64"
               for configuration in sorted(configurations)[:12] for name in ("Link.TargetMachine", "Lib.TargetMachine"))


def _not_copied(source, files, item, after):
    """x64 settings that the change leaves alone: in imported files, or behind something other than $(Platform)."""
    found = []
    for name in [item.path, *imported(source, files, item.path)]:
        root = read_xml(source, name)
        conditions = [node.get("Condition") for node in root.iter() if X64_NAME.search(node.get("Condition")) or "$(Platform." in node.get("Condition")] if root else []
        if name == item.path:
            conditions = [text for text in conditions if not ("$(Platform)" in text and X64.search(text))]
        elif re.search(r"Condition\s*=[^<>]*arm64", source.read(name)[:MAX_READ], re.I):
            continue
        if conditions:
            found.append(name)
    return found


def _copies_files(item):
    """Whether a build event copies files, or writes files that depend on the platform. ARM64 runs the same event."""
    for node in item.root.iter():
        if node.name == "CustomBuild":
            outputs = [part.text for part in node.children if part.name == "Outputs"]
            if outputs and not all(OWN_FOLDER.search(text) for text in outputs) and re.search(r"\$\(Platform|" + X64_WORD.pattern, " ".join(part.text for part in node.children if part.name == "Command"), re.I):
                return True
        if node.name in ("PostBuildEvent", "PreBuildEvent", "PreLinkEvent", "CustomBuildStep") and re.search(r"copy|move", node.value("Command"), re.I) or node.name == "Copy":
            return True
    return False


def suggest(source, files, report):
    if report["targets"]:
        raise ValueError("The project already has an ARM64 configuration. Build it and check the findings.")
    chosen = report["app"]["app"]
    projects = [Project(source, path, files) for path in files if path.lower().endswith(".vcxproj")]
    main = next((item for item in projects if item.path == chosen), None)
    if main is None:
        raise ValueError(f"{chosen}: could not be read again. Run `portwright check` first.")
    if main.defined_in != main.path:
        raise ValueError(f"{chosen}: its platforms are defined in {main.defined_in}. Add ARM64 there by hand.")
    if "x64" not in main.platforms:
        raise ValueError(f"{chosen}: has no x64 configuration to copy. Add x64 first, then ARM64.")
    ready = {item.path.casefold() for item in projects if "arm64" in item.platforms}
    edits, changed, leftovers, toolsets, mfc, tested = [], [], 0, set(), False, True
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
        changed.append(item)
        ready.add(item.path.casefold())
        leftovers += names
        tested = tested and not any(FOLDER_64.search(match[3]) for start, end in _spans(before) for match in FOLDERS.finditer(before[start:end]))
        toolsets.update(item.old_toolsets)
        mfc = mfc or bool(re.search(r"<UseOfMfc>\s*(Dynamic|Static)", before))
    build, skipped = chosen, set()
    for path in (path for path in files if path.lower().endswith((".sln", ".slnx")) and not NOT_AN_APP.search(path)):
        before = _text(source, path)
        if main.path.rsplit("/", 1)[-1] not in before or "arm64" in before.lower():
            continue
        after, left_out = (_modern_solution if path.lower().endswith("x") else _solution)(before, path.rpartition("/")[0], ready)
        if after != before:
            edits.append((path, before, after))
            tested = tested and not path.lower().endswith(".slnx")
            skipped |= left_out
            build = path if build == chosen else build
    texts = {path: after for path, _, after in edits}
    shared = {item.path: place for item in changed if (place := _shared_output(source, files, item, texts))}
    fixed = [item.path for item in changed if _fixed_machine(source, files, item, texts)]
    missed = list(dict.fromkeys(name for item in changed for name in _not_copied(source, files, item, texts)))
    unread = list(dict.fromkeys(name for item in changed for name in Build(source, files, item.path, "Release", "x64").unread))
    copying = [item.path for item in changed if _copies_files(item)]
    modern = [path for path in files if path.lower().endswith(".slnx") and not NOT_AN_APP.search(path) and main.path.rsplit("/", 1)[-1] in source.read(path)
              and path not in texts and not re.search("arm64", source.read(path), re.I)]
    steps = []
    if shared:
        path, place = next(iter(shared.items()))
        steps.append(f"Give ARM64 its own output folder first. {_names(shared)} would write ARM64 and x64 files to the same place, such as {place}, so one build could replace or break the other.")
    if fixed:
        steps.append(f"Remove TargetMachine from {_names(fixed)}, or limit it to x64. It says MachineX64 for every platform, so the ARM64 build would stop with LNK1112. Without it, Visual Studio picks the right value.")
    steps += first_steps(report["findings"], "Otherwise the build stops on them.")
    if toolsets:
        steps.append(f"Choose a newer toolset for ARM64. {', '.join(sorted(toolsets))} cannot build ARM64 desktop apps.")
    steps += [f"Install the ARM64 build tools{' and ARM64 MFC libraries' if mfc else ''} in the Visual Studio Installer.",
              f"Build it: msbuild \"{build}\" /p:Configuration=Release /p:Platform=ARM64"]
    if any(item["code"] == "framework-cpp-cli" for item in report["findings"]):
        steps.insert(len(steps) - 1, "Install the .NET Framework 4.8.1 SDK as well. The C++/CLI code needs its ARM64 libraries.")
    if modern:
        steps.insert(len(steps) - 1, f"Add the ARM64 platform to {_names(modern)} in Configuration Manager. Portwright could not do it.")
    if missed:
        steps.append(f"Check the x64 settings in {_names(missed)}. They come from a shared file or another kind of condition, so they were not copied to ARM64.")
    if unread:
        steps.append(f"Check the x64 settings in {_names(unread)}. The projects use it, but Portwright could not read it.")
    if copying:
        steps.append(f"Check the build events in {_names(copying)}. They copy or write files, and the ARM64 build runs them too.")
    if leftovers:
        steps.append(f"Read the {leftovers} copied line(s) that still mention x64. Library folders, definitions and copy steps may need an Arm64 version.")
    if skipped:
        steps.append(f"The solution leaves out {_names(sorted(skipped))} for ARM64. Add ARM64 to any that the app needs.")
    steps.append("Run `portwright inspect` on the output folder, then test on a Windows on Arm PC.")
    solutions = len(edits) - len(changed)
    return {"path": count(len(edits), "file"), "edits": edits, "steps": steps, "tested": tested,
            "effect": f"This copies the x64 settings to ARM64 in {count(len(changed), 'project')}" + (f" and {count(solutions, 'solution')}." if solutions else ".")
            + " The x64 and x86 settings are not changed."}
