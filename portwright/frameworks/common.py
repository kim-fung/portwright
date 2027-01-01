"""Rules and helpers shared by every framework."""

import io
import json
import posixpath
import re
from xml.parsers import expat

from ..pe import read_binary
from ..sources import ARM64, ARM64_ASSET, OTHER_SYSTEM, WINDOWS_WORD

IGNORED = re.compile(r"(^|/)(tests?|__tests__|unittests?|fixtures?|testdata|examples?|samples?|demos?|docs?|benchmarks?)/|\.(test|spec)\.", re.I)
THIRD_PARTY = re.compile(r"(^|/)(third[_-]?party|3rd[_-]?party|externals?|extern|ext|vendor(ed)?|bundled[_-]\w+|deps|dependencies|submodules|contrib|libs?|libraries)/|(^|/)packages/[^/]+\.\d+\.\d+[^/]*/", re.I)
SCRIPTS = re.compile(r"(^|/)(\.github/workflows/[^/]+\.ya?ml|appveyor\.ya?ml|\.appveyor\.ya?ml|azure-pipelines[^/]*\.ya?ml|[^/]+\.(cmd|bat|ps1|cake|nuke|iss|wxs|wixproj|pubxml))$", re.I)
CPP = re.compile(r"\.(c|cc|cpp|cxx|h|hh|hpp|hxx|inl|ipp)$", re.I)
X86_CODE = re.compile(r"#\s*include\s*[<\"](imm|emm|xmm|pmm|tmm|smm|nmm|wmm|amm|avx\w*)intrin\.h[>\"]|(?<!\w)_mm(256|512)?_\w+\s*\("
                      r"|(?<!\w)__asm(?!\w)|(?<!\w)(__readgsqword|__readfsdword|__cpuid(ex|_count)?|__?rdtscp?|_xgetbv|_u?mul128)\s*\("
                      r"|(?<!\w)(ctx|context|threadcontext)\s*(\.|->)\s*[RE](ip|sp|ax)\b", re.I)
# A quick test, because most files contain none of these.
X86_WORDS = ("intrin.h", "_mm", "__asm", "__readgsqword", "__readfsdword", "__cpuid", "_rdtsc", "_xgetbv", "mul128", "Rip", "Rsp", "Rax", "Eip", "Esp", "Eax")
OTHER_SYSTEM_SCRIPT = re.compile(r"linux|macos|darwin|osx|android|freebsd|flatpak|snap|debian|ubuntu", re.I)
# A processor test in the preprocessor. An include guard such as FAST_SSE_H is not one.
GUARDED = re.compile(r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif)\b(?![ \t]*\w+_H(PP|XX)?_*[ \t]*$)[^\n]*(?<![a-z])(x86|x64|amd64|m_ix86|ix86|i386|arm|aarch64|neon|s?sse|avx|simd|intel(?!_?gpu))"
                     r"|sse2neon|simde", re.I | re.M)
NOT_CODE = re.compile(r"(^[ \t]*#[ \t]*include[^\n]*)|//[^\n]*|/\*.*?(?:\*/|\Z)|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.S | re.M)
CPU_FILE = re.compile(r"(^|[/_.-])(sse\w*|avx\w*|simd|x64|amd64|x86_64|intrin\w*)([/_.-]|$)", re.I)
BUILD_OUTPUT = re.compile(r"(^|/)(obj|target|bin/((x64|x86|arm64|any ?cpu)/)?(debug|release)|((x64|x86|win32|arm64)/)?(debug|release))/", re.I)
CPU_FOLDER = re.compile(r"(^|.*/)(sse\w*|avx\w*|x86(_64)?|x64|amd64|intel)/", re.I)
ARM_FOLDER = re.compile(r"(neon|arm\w*|aarch64)/", re.I)
MAX_NATIVE_READ = 8_000_000
MAX_XML = 1_000_000
# Stands for the top folder of the repository in a value that was worked out from $(MSBuildThisFileDirectory).
REPOSITORY = "$repo/"
NOT_AN_APP = re.compile(r"(^|[/._-])(unit|g)?(tests?|testing|benchmarks?|samples?|demos?|examples?|playground|fuzz\w*|setup|installer|uninstall\w*|updater)([/._-]|proj|$)"
                        r"|(?-i:[A-Za-z0-9]Tests?)(?=[/._-]|proj|$)|(^|/)_?build\.(cs|vb|fs)proj$", re.I)
OTHER_SYSTEM_APP = re.compile(r"(?<![a-z])(linux|mac(osx?)?|osx|apple|darwin|android|ios|gtk|cocoa|wasm|browser|n3ds|vita|psp|libretro|baremetal\w*)(?![a-z])", re.I)
INSTALLER = re.compile(r"[a-z0-9](Installer|Setup|Updater)$")
HELPER = re.compile(r"helper|updat|crash|handler|launcher|loader|watchdog|service|daemon|agent|(^|[._-])cli$|console|tool|util|proxy|elevat|process$|hook|plugin|extension", re.I)


def manifest(source, path) -> dict:
    """What a package.json says. A file that isn't plain JSON, such as a template, counts as an empty one, so that it can't stop a check of the app."""
    try:
        found = json.loads(source.read(path))
    except ValueError:
        return {}
    if not isinstance(found, dict):
        return {}
    return {key: {} if key in ("dependencies", "devDependencies", "scripts") and not isinstance(value, dict) else value for key, value in found.items()}


def unread_manifests(source, files) -> list[str]:
    """Each package.json that `manifest` skips, the ones nearest to the top first."""
    found = []
    for path in sorted((path for path in files if path.rsplit("/", 1)[-1] == "package.json" and (not source.remote or path in getattr(source, "cache", ()))), key=lambda path: (path.count("/"), path))[:40]:
        try:
            json.loads(source.read(path))
        except ValueError:
            found.append(path)
    return found


class Node:
    """An XML element that remembers its line number."""

    __slots__ = ("name", "attributes", "text", "line", "children")

    def __init__(self, name, attributes, line):
        self.name, self.attributes, self.text, self.line, self.children = name, attributes, "", line, []

    def get(self, name):
        return self.attributes.get(name, "")

    def iter(self):
        pending = [self]
        while pending:
            node = pending.pop()
            yield node
            pending.extend(reversed(node.children))

    def value(self, name):
        return next((item.text.strip() for item in self.children if item.name == name), "")


def parse_xml(text: str) -> Node | None:
    """The document's top element, or None if this is not plain, reasonably sized XML."""
    if len(text) > MAX_XML:
        return None
    parser = expat.ParserCreate()
    parser.buffer_text = True
    stack = [Node("", {}, 0)]

    def start(name, attributes):
        if len(stack) > 64:
            raise ValueError("nested too deeply")
        node = Node(name.rpartition(":")[2], attributes, parser.CurrentLineNumber)
        stack[-1].children.append(node)
        stack.append(node)

    def characters(data):
        stack[-1].text += data

    def doctype(*_):
        raise ValueError("document types are not allowed")

    parser.StartElementHandler, parser.EndElementHandler = start, lambda _: stack.pop()
    parser.CharacterDataHandler, parser.StartDoctypeDeclHandler = characters, doctype
    try:
        parser.Parse(text, True)
    except (expat.ExpatError, ValueError):
        return None
    return stack[0].children[0]


def read_xml(source, path) -> Node | None:
    cache = source.__dict__.setdefault("documents", {})
    if path not in cache:
        text = source.read(path)
        cache[path] = parse_xml(text), re.split(r"\r\n|\r|\n", text)
    return cache[path][0]


def node_at(source, path, node) -> dict:
    """Evidence for an element returned by read_xml."""
    return evidence(path, node.line, source.documents[path][1][node.line - 1])


def simple(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def plain_name(path: str) -> str:
    """A file name without its processor, so the x64 and Arm64 copies of a library compare as equal."""
    return re.sub(r"[-_.]?(x64|x86_64|amd64|win64|x86|win32|arm64|aarch64)(?![a-z0-9])", "", path.replace("\\", "/").rsplit("/", 1)[-1].lower())


def count(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def likeness(wanted: str, names) -> float:
    """How closely a project is named after its repository: 1 when equal, 0 when unrelated."""
    return max((len(wanted) / len(name) for name in names if wanted and wanted in name), default=0)


def shipped(source, names) -> bool:
    """Whether the main program in the release has one of these names."""
    inside = getattr(source, "inside", None) or {}
    program = inside.get("program", "").rsplit("/", 1)[-1] if inside.get("main") else ""
    name = simple(plain_name(re.sub(r"\.exe$", "", program, flags=re.I)))
    return bool(name) and any(name == item or name == simple(plain_name(item)) for item in names)


def choose(source, items, path, score):
    """The person's own choice of app, or the best guess."""
    wanted = getattr(source, "chosen", None)
    windows = [item for item in items if not OTHER_SYSTEM_APP.search("/".join(path(item).split("/")[-2:]))]
    return next((item for item in items if path(item) == wanted), None) or max(windows or items, key=score)


def evidence(path: str, number: int, line: str, pattern=None) -> dict:
    """A line of a file. The end of a long one is shown when that is where the pattern matches."""
    line = line.strip()
    match = pattern.search(line) if pattern and len(line) > 160 else None
    start = max(0, min(match.end() + 20, len(line)) - 160) if match and match.end() > 160 else 0
    return {"path": path, "line": number, "excerpt": line[start:start + 160]}


def line_of(text: str, needle: str, start: int = 0) -> int:
    offset = text.find(needle, start)
    return text.count("\n", 0, offset) + 1 if offset >= 0 else 1


def at(path: str, text: str, needle: str) -> dict:
    number = line_of(text, needle)
    return evidence(path, number, text.split("\n")[number - 1])


def is_comment(line: str) -> bool:
    return line.lstrip().lower().startswith(("#", "//", "*", "<!--", "rem ", "::", ";"))


def finding(code: str, level: str, title: str, fix: str = "", where=(), needs: str | None = None) -> dict:
    """level: blocker (a native build needs this first), action (the change itself) or review."""
    return {"code": code, "level": level, "title": title, "fix": fix, "needs": needs, "evidence": list(where)}


def updates(findings) -> list[dict]:
    """Packages that have to change for an Arm64 build. Unlike a blocker, each one has a version or a replacement that works."""
    return [item for item in findings if item["level"] == "action" and item["needs"] == "dependency"]


def first_steps(findings, effect) -> list[str]:
    """What to do before the change that `suggest` writes. `effect` says what happens otherwise."""
    waiting = [f"Sort out the blockers listed above. {effect}"] if any(item["level"] == "blocker" for item in findings) else []
    return waiting + ([f"Make the package changes listed above. {effect}"] if updates(findings) else [])


def technology(identifier, name, support, projects=(), targets=(), findings=(), **extra) -> dict:
    return {"id": identifier, "name": name, "support": support, "projects": list(projects), "targets": list(targets),
            "findings": list(findings), "limits": [], **extra}


def source_files(source) -> list[str]:
    return [path for path in source.files if not IGNORED.search(path)]


def imported_file(source, files, value, current, path, guess=True) -> str:
    """The repository file that an Import in `current` names, while building the project at `path`. Empty when it is not one."""
    names = source.__dict__.setdefault("folded", {})
    if not names:
        names.update({item.casefold(): item for item in source.files})
    value = value.replace("\\", "/")
    named = re.match(r"\$\((?!MSBuild|ProjectDir)\w+\)/", value)
    folders = [posixpath.dirname(current)]
    above = re.fullmatch(r"\$\(\[MSBuild\]::GetPathOfFileAbove\(['\"]?([\w.]+)['\"]?\s*(,.*)?\)\)", value) or re.fullmatch(
        r"\$\(\[MSBuild\]::GetDirectoryNameOfFileAbove\(['\"]?\$\(MSBuildThisFileDirectory\)['\"]?\s*,\s*['\"]?([\w.]+)['\"]?\s*()\)\)/+\1", value)
    if value.startswith(REPOSITORY):
        value, folders = value[len(REPOSITORY):], [""]
    elif above:
        # The usual way to continue with the same file in a parent folder. Without a second argument, the search starts here.
        folder = posixpath.dirname(folders[0]) if above[2] or above[1].lower() == posixpath.basename(current).lower() else folders[0]
        value, folders = above[1], [folder]
        while folder:
            folder = posixpath.dirname(folder)
            folders.append(folder)
    elif re.match(r"\$\((MSBuildThisFileDirectory|MSBuildProjectDirectory|ProjectDir)\)", value):
        value = value.split(")", 1)[1].lstrip("/")
        folders = [posixpath.dirname(current), posixpath.dirname(path)]
    elif re.match(r"\$\(\w+\)", value):
        # $(SolutionDir), or a name the repository gives to its own root folder.
        if "solution_folders" not in source.__dict__:
            source.solution_folders = sorted({item.rpartition("/")[0] for item in files if item.lower().endswith((".sln", ".slnx"))})[:20]
        solutions = source.solution_folders
        value, folders = value.split(")", 1)[1].lstrip("/"), [*solutions, ""]
    if not value or "$(" in value:
        return ""
    found = next(filter(None, (names.get(posixpath.normpath(posixpath.join(folder, value)).casefold()) for folder in folders)), "")
    if guess and not found and named and value.count("/"):
        # A folder with a name of its own, such as $(SrcPath). Only one file can be meant.
        ending = "/" + posixpath.normpath(value).casefold()
        same = [name for key, name in names.items() if key.endswith(ending)]
        found = same[0] if len(same) == 1 else ""
    return found


def imported(source, files, path) -> list[str]:
    """Repository files that an MSBuild project imports by a plain path, a few levels deep."""
    found, queue = [], [path]
    while queue and len(found) < 12:
        current = queue.pop(0)
        root = read_xml(source, current)
        for node in root.iter() if root else ():
            name = imported_file(source, files, node.get("Project"), current, path) if node.name == "Import" else ""
            if name and name != path and name not in found:
                found.append(name)
                queue.append(name)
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


ARM_RUNNER = re.compile(r"\bwindows-\d+(-vs\d+)?-arm\b", re.I)
NOT_A_BUILD = re.compile(r"!=|(?<!\w)-(ne|notmatch|notlike)\b|(?<!\w)(write-(host|output|warning|error|verbose)|throw|curl|wget|invoke-webrequest|iwr|dotnet test|download|remove-item|rmdir|rm|del|rd)\b"
                         # The title of a workflow step, rather than a one-word value in a build matrix.
                         r"|^\s*(-\s*)?name:\s*\S+\s+\S"
                         r"|unsupported|not (yet )?(supported|available)|(?<!\w)echo\b(?!.*>>)", re.I)
CONDITION = re.compile(r"\s*(-\s*)?(els)?if\b", re.I)
BUILDS = re.compile(r"\b(dotnet|msbuild|cargo|cmake|pyinstaller|nuitka|cx_freeze|electron-builder|electron-forge|tauri|devenv|ninja|nmake|vcvars\w*|DotNet(Core)?(Publish|Build)|ISCC|vswhere)\b", re.I)


CALLED = re.compile(r"\s*uses:\s*[\"']?\./(\.github/workflows/[\w.-]+\.ya?ml)")


def _called(source, files, lines) -> list[str]:
    """The lines of the workflows that these lines call, and of the ones that those call."""
    found, seen = list(lines), set()
    for line in found:
        match = CALLED.match(line)
        if match and match[1] in files and match[1] not in seen and len(seen) < 20:
            seen.add(match[1])
            found += source.read(match[1]).splitlines()
    return found[len(lines):]


def arm_runner_jobs(source, files, build) -> list[dict]:
    """Workflow jobs that run on a Windows Arm64 machine and have a line that matches `build`."""
    found = []
    for path in files:
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
            continue
        text = source.read(path)
        if not ARM_RUNNER.search(text):
            continue
        lines, excluded, job = text.splitlines(), _excluded(text), []
        start = next((index for index, line in enumerate(lines) if line.startswith("jobs:")), len(lines)) + 1
        for number, line in [*enumerate(lines[start:], start + 1), (0, "  end:")]:
            if re.match(r" {1,4}[\w-]+:\s*(#.*)?$", line) and len(line) - len(line.lstrip()) <= (job[0][2] if job else 4):
                runner = next((item for item in job if ARM_RUNNER.search(item[1]) and item[0] not in excluded and not is_comment(item[1])), None)
                called = _called(source, files, [item[1] for item in job]) if runner else []
                steps = [line for line in [*(item[1] for item in job), *called] if build.search(line) and not is_comment(line) and not re.match(r"\s*(-\s*)?name:", line)]
                named = any(ARM64.search(line) or ARM_RUNNER.search(line) for line in called if not is_comment(line))
                if runner and steps and (named or not any(re.search(X64_WORD, step, re.I) for step in steps) or any(ARM64.search(step) for step in steps)):
                    found.append(evidence(path, *runner[:2]))
                job = []
            job.append((number, line, len(line) - len(line.lstrip())))
    return found


def build_lines(source, files, pattern) -> list[dict]:
    """Script lines that really build something the pattern names, or list it for a build. Naming it is not enough."""
    found, scripts = [], {}
    # A bundled library's own build files say nothing about the app.
    for item in script_lines(source, [path for path in files if not THIRD_PARTY.search(path)], pattern):
        path = item["path"]
        if path not in scripts:
            text = source.read(path)
            workflow = path.lower().endswith((".yml", ".yaml"))
            scripts[path] = _excluded(text) if workflow else set() if BUILDS.search(text) or not path.lower().endswith((".cmd", ".bat", ".ps1")) else None
        line = source.read(path).splitlines()[item["line"] - 1].strip()
        line = re.sub(r"\s#\s.*", "", line) if path.lower().endswith((".yml", ".yaml", ".ps1")) else line
        # The address of a download says nothing about what is built here.
        if not pattern.search(re.sub(r"https?://[^\s\"'`]+", "", line)):
            continue
        if scripts[path] is not None and item["line"] not in scripts[path] and not NOT_A_BUILD.search(line) and not (CONDITION.match(line) and not BUILDS.search(line)):
            found.append(item)
    return found


def _excluded(text) -> set[int]:
    """Lines of a workflow that its build matrix leaves out, or that only run on another system."""
    lines, depth, other = set(), None, False
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if depth is not None and (indent < depth or indent == depth and not line.lstrip().startswith("-")):
            depth = None
        if indent <= 2 and re.match(r"\s*(-\s*job:|[\w-]+:\s*$)", line):
            other = False
        system = re.match(r"\s*(?:runs-on|vmImage)\s*:\s*(.*)", line, re.I)
        if system:
            other = bool(re.search(r"mac|ubuntu|linux", system[1], re.I)) and not re.search(r"win|matrix", system[1], re.I)
        match = re.match(r"\s*(?:-\s*)?exclude\s*:\s*(.*)", line, re.I)
        if match:
            depth = indent if not match[1] else depth
            lines.add(number)
        elif depth is not None or other and not re.search(r"(?<!dar)win", line, re.I):
            lines.add(number)
    return lines


def script_lines(source, files, pattern) -> list[dict]:
    """Lines in build scripts and workflows that match a pattern, ignoring comments."""
    found = []
    scripts = [path for path in files if SCRIPTS.search(path)]
    source.prefetch(scripts)
    for path in scripts:
        if OTHER_SYSTEM_SCRIPT.search(path.rsplit("/", 1)[-1]):
            continue
        for number, line in enumerate(source.read(path).splitlines(), 1):
            if pattern.search(line) and not is_comment(line) and (not OTHER_SYSTEM_SCRIPT.search(line) or re.search(r"(?<!dar)win", line, re.I)):
                found.append(evidence(path, number, line, pattern))
    return found


def bundled_finding(source, files) -> list[dict]:
    """EXE and DLL files kept in the repository. AnyCPU and Arm64 files are not a problem."""
    wrong_system = re.compile(r"(^|/)((darwin|mac|osx|linux)[^/]*|x86-(unicode|ansi))/", re.I)
    names = [path for path in files if re.search(r"\.(exe|dll|node|pyd|sys)$", path, re.I)
             and not ARM64.search(path) and not wrong_system.search(path) and (source.remote or not BUILD_OUTPUT.search(path))]
    readable = [path for path in names if source.sizes.get(path, 0) <= (2_000_000 if source.remote else MAX_NATIVE_READ)][:12 if source.remote else 200]
    source.prefetch(readable)
    where, unread = [], [path for path in names if path not in set(readable)]
    for path in readable:
        try:
            arch = read_binary(io.BytesIO(source.read_bytes(path))).arch
        except (ValueError, LookupError):
            # For example a Git LFS pointer.
            unread.append(path)
            continue
        if arch not in ("arm64", "arm64x", "anycpu"):
            where.append({"path": path, "line": None, "excerpt": arch})
    if not where and not unread:
        return []
    title = f"{count(len(where), 'Windows binary', 'Windows binaries')} in the repository {'is' if len(where) == 1 else 'are'} not Arm64"
    if not where:
        title = f"{count(len(unread), 'Windows binary', 'Windows binaries')} in the repository could not be read"
        where = [{"path": path, "line": None, "excerpt": "not read"} for path in unread]
    elif unread:
        title += f", and {len(unread)} more {'was' if len(unread) == 1 else 'were'} not read"
    return [finding("bundled-binary", "review", title,
                    "Find out which ones ship with the app. An Arm64 app cannot load an x64 or x86 DLL; a separate EXE can run emulated.",
                    where[:40], "dependency")]


def _without_32_bit_branches(code):
    """Blank the lines that only a 32-bit compiler sees. Arm64 defines _WIN64, as x64 does."""
    if "_WIN64" not in code:
        return code
    lines, branches = [], []
    for line in code.split("\n"):
        match = re.match(r"[ \t]*#[ \t]*(ifdef|ifndef|if|elif|else|endif)\b(.*)", line)
        if not match:
            lines.append("" if False in branches else line)
            continue
        word, test = match[1], re.sub(r"[\s()]|defined", "", match[2])
        if word.startswith("if"):
            branches.append({"_WIN64": word != "ifndef", "!_WIN64": False}.get(test))
        elif branches and word == "endif":
            branches.pop()
        elif branches:
            # What follows a 64-bit branch is 32-bit. An #elif after a 32-bit branch can be anything.
            branches[-1] = False if branches[-1] else True if word == "else" and branches[-1] is False else None
        lines.append(line)
    return "\n".join(lines)


MULTIPLIES = re.compile(r"(?<!\w)_u?mul128(?=\s*\()")
# What Microsoft's compiler says about these names when it builds for Arm64. Any other name can be anything.
FOR_ARM64 = {**dict.fromkeys(("_M_X64", "_M_AMD64", "_M_IX86", "__x86_64__", "__x86_64", "__amd64__", "__i386__", "_M_ARM", "_M_ARM64EC"), 0), **dict.fromkeys(("_M_ARM64", "_WIN32", "_WIN64", "_MSC_VER"), 1)}

NOT_MICROSOFT = dict.fromkeys(("__GNUC__", "__clang__", "__MINGW32__", "__MINGW64__", "__SIZEOF_INT128__", "__aarch64__", "__linux__", "__APPLE__"), 0)


def _true_for_arm64(test, known):
    """What a preprocessor test gives for Windows Arm64: 1, 0, or 0.5 when only the project knows."""
    test = re.sub(r"\bdefined\s*\(\s*(\w+)\s*\)|\bdefined\s+(\w+)", lambda match: match[1] or match[2], test)
    tokens, position = re.findall(r"&&|\|\||[!()](?!=)|(?:(?!&&|\|\|)[^!()\s]|!=)+", test), 0

    def one():
        nonlocal position
        token = tokens[position]
        position += 1
        if token == "!":
            return 1 - one()
        value = known.get(token, int(token) and 1 if token.isdecimal() else 0.5)
        if token == "(":
            value = either()
            position += 1
        # A comparison or a call, such as `_MSC_VER >= 1900`, isn't worked out.
        while position < len(tokens) and tokens[position] not in ("&&", "||", ")"):
            value, position = 0.5, position + 1
            if tokens[position - 1] == "(":
                either()
                position += 1
        return value

    def both():
        nonlocal position
        value = one()
        while position < len(tokens) and tokens[position] == "&&":
            position += 1
            value = min(value, one())
        return value

    def either():
        nonlocal position
        value = both()
        while position < len(tokens) and tokens[position] == "||":
            position += 1
            value = max(value, both())
        return value

    try:
        value = either()
        return value if position == len(tokens) else 0.5
    except (IndexError, RecursionError):
        return 0.5


def _for_arm64(code, surely=False):
    """The code without the lines that an Arm64 build leaves out. Every line keeps its length.

    With `surely`, only the lines that Microsoft's compiler compiles for certain.
    """
    names, known = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)\b(?!\()[ \t]*(\S*)", re.M), FOR_ARM64
    for _ in range(3):
        kept = _compiled(code, known)
        # A name that the file only defines for x64, such as HAS_UMUL128, says the same as a check for x64.
        alive = [match.groups() for match in names.finditer(kept)]
        gone = {match[1] for match in names.finditer(code)} - {name for name, value in alive if value != "0"}
        gone = {name for name in gone if name not in dict(alive) or not re.search(rf"#[ \t]*ifn?def[ \t]+{name}\b|\bdefined\b[ \t(]*{name}\b", code)}
        if gone <= set(known):
            break
        known = {**known, **dict.fromkeys(gone - set(known), 0)}
    if surely:
        # A header that is read only once starts with a test for a name that it then defines.
        once = re.findall(r"^[ \t]*#[ \t]*(?:ifndef[ \t]+|if[ \t]+![ \t]*defined[ \t]*\(?[ \t]*)(\w+)\b[^\n]*\n\s*#[ \t]*define[ \t]+\1\b", code, re.M)
        kept = _compiled(code, {**known, **NOT_MICROSOFT, **dict.fromkeys(once, 0)}, 1)
    return kept


def _compiled(code, known, least=0.5):
    lines, branches = [], []
    joined = re.sub(r"^[ \t]*#[ \t]*(?:el)?if(?:[^\n]*\\\r?\n)+", lambda match: re.sub(r"\\\r?\n", lambda end: " " * len(end[0]), match[0]), code, flags=re.M)
    for line in joined.split("\n"):
        match = re.match(r"[ \t]*#[ \t]*(ifdef|ifndef|if|elif|else|endif)\b(.*)", line)
        if match:
            word = match[1]
            value = 1 if word in ("else", "endif") else _true_for_arm64(match[2], known)
            value = 1 - value if word == "ifndef" else value
            if word.startswith("if"):
                branches.append((value, value))
            elif word == "endif":
                branches[-1:] = []
            elif branches:
                # Only the first branch that is true counts.
                before = branches[-1][1]
                branches[-1] = min(value, 1 - before), max(before, value)
        lines.append(" " * len(line) if not match and any(now < least for now, _ in branches) else line)
    return "\n".join(lines)


def _own_multiplication(code) -> set[str]:
    """Which of the two functions this code defines itself."""
    return {*re.findall(r"^[ \t]*#[ \t]*define[ \t]+(_u?mul128)\b", code, re.M), *re.findall(r"[\w*&>][\s*&]+(_u?mul128)\s*\([^;{}()]*\)[^;{}()=]*\{", code)}


def _without_multiplication(code, own):
    """Blank the calls of `_mul128` and `_umul128` that an Arm64 build leaves out, or for which the project has a function of its own."""
    kept = _for_arm64(code)
    return MULTIPLIES.sub(lambda match: match[0] if kept[match.start():match.end()] == match[0] and match[0] not in own else " " * len(match[0]), code)


WINDOWS_MACROS = {"_WIN32", "_WIN64", "WIN32", "WIN64", "_MSC_VER"}
NEUTRAL_MACRO = re.compile(r"__cplusplus|_?N?DEBUG|_?UNICODE|\w+_H(PP|XX)?_*|\w*INTEL_?GPU\w*")


def _branch(word, test, plain):
    """What the two sides of a preprocessor test say: open (nothing about the processor), checked, or never (not compiled on Windows)."""
    names = {name for name in re.findall(r"[A-Za-z_]\w*", test) if name != "defined"}
    denied = len(re.findall(r"!(?!=)", test))
    negative = (word == "ifndef") != bool(denied)
    # Today's Visual Studio decides the simple tests. One for an old version, or a mix, can mean anything.
    simple_test = not re.search(r"<|==|!=", test) and denied in (0, len(re.findall(r"\b_?(?:WIN32|WIN64|MSC_VER)\b", test)))
    if names and names <= WINDOWS_MACROS and simple_test:
        return ("never", "open") if negative else ("open", "never")
    if names and all(name in plain or NEUTRAL_MACRO.fullmatch(name) for name in names):
        return "open", "open"
    # A processor, another system or compiler, or a name of the project's own, which can stand for any of them.
    return "checked", "checked"


def _open_code(code):
    """The first x86 code that Windows compiles without any processor check around it. A check somewhere else in the file does not help it."""
    if re.search(r"sse2neon|simde", code, re.I):
        return None
    # A test can go on in the next line. Keep the length, so that positions stay the same.
    code = re.sub(r"^[ \t]*#[ \t]*(?:el)?if(?:[^\n]*\\\r?\n)+", lambda match: re.sub(r"\\\r?\n", lambda end: " " * len(end[0]), match[0]), code, flags=re.M)
    # A name that the file defines without testing for a processor anywhere is not a processor check either.
    plain = set() if GUARDED.search(code) else set(re.findall(r"^[ \t]*#[ \t]*define[ \t]+(\w+)", code, re.M))
    branches, offset, macro = [], 0, False
    for line in code.split("\n"):
        match = re.match(r"[ \t]*#[ \t]*(ifdef|ifndef|if|elif|else|endif|define)\b(.*)", line)
        word = match[1] if match else ""
        # A macro is only compiled where it is used.
        macro = word == "define" or macro
        if word.startswith("if"):
            branches.append(_branch(word, match[2], plain))
        elif word == "elif" and branches:
            branches[-1] = "checked", "checked"
        elif word == "else" and branches:
            branches[-1] = branches[-1][::-1]
        elif word == "endif" and branches:
            branches.pop()
        elif not macro and all(side[0] == "open" for side in branches) and (found := X86_CODE.search(line)):
            return X86_CODE.search(code, offset + found.start())
        macro = macro and line.rstrip().endswith("\\")
        offset += len(line) + 1
    return None


def cpu_specific_code(source, files) -> tuple[list[dict], str]:
    """Find code that only compiles for x86 or x64. When a repository is too large to download, only read files whose names suggest it."""
    if "x86_code" in source.__dict__:
        return source.x86_code
    names = [path for path in files if CPP.search(path)]
    chosen = names[:6000] if not names or source.load_all() else [path for path in names if CPU_FILE.search(path)][:25]
    readable = []
    try:
        source.prefetch(chosen)
        readable = chosen
    except (ValueError, LookupError, OSError):
        # One file that cannot be downloaded is no reason to stop.
        failed = 0
        for path in chosen:
            try:
                # Each try can take seconds when the server is busy.
                if failed < 3 or path in getattr(source, "cache", ()):
                    source.read_bytes(path)
                    readable.append(path)
            except (ValueError, LookupError, OSError):
                failed += 1
    source.code_files = chosen = readable
    open_code, guarded, own_functions = [], [], {}

    def plain(text):
        # Comments and strings often mention these names. Keep the line numbers.
        return NOT_CODE.sub(lambda match: match[1] or "\n" * match[0].count("\n") or " ", text)

    for path in chosen:
        if source.sizes.get(path, 0) <= 2_000_000 and "mul128" in (text := source.read(path)):
            # A library only knows the functions in its own folder.
            place = path.rpartition("/")[0] if THIRD_PARTY.search(path) else ""
            own_functions.setdefault(place, set()).update(_own_multiplication(_for_arm64(plain(text), surely=True)))
    for path in chosen:
        if source.sizes.get(path, 0) > 2_000_000:
            continue
        text = source.read(path)
        if not any(word in text for word in X86_WORDS) or not X86_CODE.search(text):
            continue
        code = plain(text)
        if "mul128" in code:
            code = _without_multiplication(code, own_functions[path.rpartition("/")[0] if THIRD_PARTY.search(path) else ""])
        code = _without_32_bit_branches(code)
        unchecked = _open_code(code)
        if unchecked and CPU_FILE.search(path.rsplit("/", 1)[-1]) and GUARDED.search(code):
            # A file for one processor is often only included or built for it.
            unchecked = None
        match = unchecked or X86_CODE.search(code)
        if match:
            number = code.count("\n", 0, match.start()) + 1
            entry = evidence(path, number, text.split("\n")[number - 1])
            folder = CPU_FOLDER.match(path)
            # A library that keeps each processor in a folder of its own picks the right one when it is built.
            beside = folder and any(item.startswith(folder[1]) and ARM_FOLDER.match(item, len(folder[1])) for item in names)
            (guarded if beside or not unchecked else open_code).append(entry)
    result = []
    own = [item for item in open_code if not THIRD_PARTY.search(item["path"])]
    other = [item for item in open_code if THIRD_PARTY.search(item["path"])]
    if own:
        result.append(finding("x86-code", "blocker", f"{count(len(own), 'file uses', 'files use')} x86 instructions or registers without a processor check",
                              "Keep that code for x64 builds and add an Arm64 path. For SSE code, a header such as sse2neon can be enough.",
                              own, "code"))
    if other:
        result.append(finding("x86-code-in-library", "review", f"{count(len(other), 'bundled library file uses', 'bundled library files use')} x86 instructions",
                              "Check whether the library already supports Arm64 through a build option or a newer version.", other, "code"))
    if guarded:
        result.append(finding("guarded-x86-code", "review", f"{count(len(guarded), 'file has', 'files have')} x86 code behind a build condition",
                              "Confirm that Arm64 has a working path. An x64-only branch can leave a function missing.", guarded))
    coverage = f"{len(chosen)} of {len(names)} C/C++ files were read"
    if len(chosen) < min(len(names), 6000):
        coverage += ". Check a local copy to scan them all"
    source.x86_code = result, coverage
    return source.x86_code


X64_WORD = r"(?<![a-z0-9])(x64|x86_64|amd64|win64|x86|win32|i686)(?![a-z0-9])"
X64_FILE = re.compile(rf"(?<![^\s\"'`()])[^\s\"'`()]*{X64_WORD}[^\s\"'`()/\\]{{0,200}}\.(zip|7z|exe|msi|dll|nupkg|whl|tar\.\w+|tgz)\b", re.I)
DOWNLOADS = re.compile(r"(?<!\w)(curl|wget|invoke-webrequest|iwr|start-bitstransfer|downloadfile|gh release download|bitsadmin|aria2c|urlretrieve|urlopen|fetch|https\.get|axios|fetchcontent_\w+|externalproject_add|cpmaddpackage|file\s*\(\s*download)\b", re.I)
BUILD_TOOL = re.compile(r"nsis|inno|cmake|ninja|python-?\d|llvm|nasm|yasm|jom|wix|s?ccache|node-v|upx|vswhere|rustup|nuget\.exe|flex_?bison|msys|mingw|jdk|perl|git-|7z\d|dotnet-|sdk|signtool|codecov|vc_?redist", re.I)
DOWNLOAD_SCRIPT = re.compile(r"^(scripts?|build|tools?|ci|packaging|installer|dist)/([^/]+/)?[^/]+\.([cm]?js|ts|py|sh)$", re.I)
# Where a script gets its files: an address, `gh release download --repo`, or the input of a download action.
RELEASES = re.compile(r"github\.com/([\w.-]+/[\w.-]+?)/releases|(?:--repo|-R)[ =][\"']?([\w.-]+/[\w.-]+)|repos/([\w.-]+/[\w.-]+)/releases|^\s*repo(?:sitory)?:\s*[\"']?([\w.-]+/[\w.-]+)", re.I)
# Names of files that an app is built with or loads. Other downloads are often separate programs, which can run emulated.
LINKED = re.compile(r"(?<![a-z])(deps|dependencies|runtimes?|libs?|libraries|gtk\d?|qt\d?|bundle|prebuil[td]s?|dlls?|devel?|shared|third[-_]?party)(?![a-z])", re.I)
PYTHON_LIBRARY = re.compile(r"/(lib(?!re)|py)\w|[-_.]py$", re.I)
MAX_RELEASES = 5
# A list of files for each system, with one for Windows x64.
PLATFORM_LIST = re.compile(r"(^|/)[\w.-]*(lock|binar(y|ies)|manifest|checksums?|sources?|platforms?|artifacts?|prebuil[td]s?|downloads?|deps|dependencies|tools)[\w.-]*\.json$", re.I)
X64_KEY = re.compile(r"[\"'](win(dows|32)?[-_]?(x64|x86_64|amd64))[\"']\s*:", re.I)
ARM64_KEY = re.compile(r"[\"']win(dows|32)?[-_]?(arm64|aarch64)[\"']\s*:", re.I)
OTHER_ARM64_KEY = re.compile(r"[\"'](darwin|mac(os)?|osx|linux)[-_]?(arm64|aarch64)[\"']\s*:", re.I)
# An address that ends in the middle of a string and goes on in the next line.
UNFINISHED = re.compile(r"/[\"'][ \t]*[+\\]?[ \t]*$")


def _family(name):
    """A file name without its processor and version, to compare the files of different releases."""
    return re.sub(rf"{X64_WORD}|arm64|aarch64|[\W\d_]", "", name, flags=re.I).lower()


def _arm64_files(source, repositories) -> dict:
    """Windows Arm64 files in recent releases of other projects, as {repository: names}. A project that could not be read is left out."""
    urls = {f"https://api.github.com/repos/{name}/releases?per_page=6": name for name in sorted(repositories)[:MAX_RELEASES]}
    found = {}
    for url, releases in source.look_up(list(urls)).items():
        names = [asset.get("name", "") for item in releases if isinstance(item, dict) for asset in item.get("assets") or []] if isinstance(releases, list) else []
        if names:
            found[urls[url]] = [name for name in names if ARM64_ASSET.search(name) and (WINDOWS_WORD.search(name) or not OTHER_SYSTEM.search(name))]
    return found


def _platform_lists(source, files, own) -> tuple[list[dict], list[dict]]:
    """JSON files that say where to get a part for each system, and have Arm64 for other systems only. The second list holds parts that may well have an Arm64 version."""
    missing, maybe = [], []

    def walk(value, around):
        if not isinstance(value, dict):
            return
        keys = [f'"{key}":' for key in value]
        around = [*around[-3:], " ".join(item for item in value.values() if isinstance(item, str))]
        near = " ".join(around)
        if any(map(X64_KEY.match, keys)) and any(map(OTHER_ARM64_KEY.match, keys)) and not any(map(ARM64_KEY.match, keys)):
            entry = json.dumps(next(item for key, item in value.items() if X64_KEY.match(f'"{key}":')))
            address = re.search(r"github\.com/([\w.-]+/[\w.-]+)", f"{entry} {near}")
            # A program of its own can run emulated. The app loads everything else.
            separate = re.search(r"\.exe\b", entry, re.I) or BUILD_TOOL.search(entry) or "registry.npmjs.org" in f"{entry} {near}"
            parts.append((address[1].lower().removesuffix(".git") if address else None, "://" in f"{entry} {near}" and not separate))
        for item in value.values():
            walk(item, around)
    for path in [path for path in files if PLATFORM_LIST.search(path) and not THIRD_PARTY.search(path) and source.sizes.get(path, 0) < 200_000 and not path.endswith("package-lock.json")][:20]:
        text = source.read(path)
        match = X64_KEY.search(text)
        # A list of the project's own downloads says nothing about a part.
        mine = own and f"github.com/{own}/" in text.lower() or re.search(r"[\"']signature[\"']\s*:", text)
        if not match or "://" not in text or mine:
            continue
        parts = []
        try:
            walk(json.loads(text), [])
        except (ValueError, RecursionError):
            continue
        ready = _arm64_files(source, {project for project, _ in parts if project})
        # Its own releases show whether a project has one. For another website, the list is all there is to go by.
        gone = any(loaded and (not project or ready.get(project) == []) for project, loaded in parts)
        if parts:
            (missing if gone else maybe).append(at(path, text, match[0]))
    return missing, maybe


def download_findings(source, files, name="", kind="") -> list[dict]:
    """Files for x64 or x86 PCs that a build script downloads. An app that ships or links one needs the Arm64 version."""
    found, electron = [], kind == "electron"
    own = getattr(source, "repository", "").lower()
    tables, listed = _platform_lists(source, files, own)
    paths = [path for path in files if SCRIPTS.search(path) and not OTHER_SYSTEM_SCRIPT.search(path.rsplit("/", 1)[-1])]
    paths += [path for path in files if DOWNLOAD_SCRIPT.search(path) and path not in paths and source.sizes.get(path, 0) < 200_000
              and not OTHER_SYSTEM_SCRIPT.search(path.rsplit("/", 1)[-1])][:25]
    if kind == "python":
        # An app that runs from source often gets its libraries when it starts.
        paths += sorted((path for path in files if path.endswith(".py") and path.count("/") <= 1 and path not in paths and source.sizes.get(path, 0) < 200_000), key=lambda path: (path.count("/"), path))[:40]
    paths += [path for path in files if re.search(r"(^|/)CMakeLists\.txt$|\.cmake$", path) and not THIRD_PARTY.search(path) and source.sizes.get(path, 0) < 200_000][:80]
    source.prefetch(paths)
    for path in paths:
        text = source.read(path)
        if not DOWNLOADS.search(text) and not (kind == "python" and "/releases/download/" in text):
            continue
        lines, project = text.splitlines(), None
        # Other npm packages often download the project's own program this way. Nobody installs an Electron app from npm.
        if electron and re.search(r"[\"']win32-x64[\"']\s*:", text) and not re.search(r"[\"']win32-arm64[\"']\s*:", text) and re.search(r"[\"'](darwin|linux)-arm64[\"']\s*:", text):
            (listed if re.search(r"\.exe\b", text, re.I) else tables).append(at(path, text, re.search(r"[\"']win32-x64[\"']\s*:", text)[0]))
        for number, line in enumerate(lines, 1):
            address = RELEASES.search(line)
            project = next(filter(None, address.groups())).lower().removesuffix(".git") if address else None if "://" in line else project
            match = X64_FILE.search(line)
            if not match or is_comment(line) or ARM64.search(line):
                continue
            named = re.split(r"[/=]", match[0])[-1]
            # An address, the target of a download command, or a variable that holds nothing but the file name.
            goes_on = number > 1 and "://" in lines[number - 2] and UNFINISHED.search(lines[number - 2].rstrip())
            if not (goes_on or "://" in match[0] or DOWNLOADS.search(line) or re.fullmatch(rf"\s*(\$|set |const |let )?[\w:]+\s*[=:]\s*[\"']?{re.escape(named)}[\"']?;?\s*", line, re.I)):
                continue
            # Skip the app's own downloads, and files that the script also gets for Arm64.
            if BUILD_TOOL.search(named) or OTHER_SYSTEM.search(named) and not WINDOWS_WORD.search(named) or re.sub(X64_WORD, "arm64", named, flags=re.I).lower() in text.lower():
                continue
            mine = project == own if project and own else simple(project.split("/")[1]) == simple(name) if project else simple(name) in simple(match[0])
            if name and mine:
                continue
            found.append((project, named, evidence(path, number, line)))
    published, result, unknown = _arm64_files(source, {project for project, _, _ in found if project}), [], []
    for project, named, where in found:
        ready = published.get(project)
        same = [item for item in ready or [] if _family(item) == _family(named)]
        if same or ready and re.search(r"[${]", named):
            result.append(finding("arm64-download", "review", f"{project} also publishes an Arm64 version of a file that the build downloads",
                                  f"Use {(same or ready)[0]} for the Arm64 build.", [where], "dependency"))
        elif ready == [] and (LINKED.search(f"{where['excerpt']} {project}") or kind == "python" and PYTHON_LIBRARY.search(project)):
            result.append(finding("download-without-arm64", "blocker", f"{project} publishes no Windows Arm64 version of a file that the build needs",
                                  f"The build downloads {named}. Ask its maintainers for an Arm64 version, build one yourself, or get the same libraries from another source.", [where], "dependency"))
        else:
            unknown.append(where)
    if tables:
        result.append(finding("download-without-arm64", "blocker", "A list of downloads has no Windows Arm64 version of a file",
                              "Its list names Arm64 for other systems only. Build and publish the Windows Arm64 version first.", tables, "dependency"))
    if listed:
        result.append(finding("listed-downloads", "review", "A list of downloads has Arm64 files for other systems, but not for Windows",
                              "Look for a Windows Arm64 version of each one, and add it to the list.", listed, "dependency"))
    if unknown:
        result.append(finding("x64-download", "review", f"The build downloads {count(len(unknown), 'file', 'files')} for x64 or x86 PCs",
                              "If the app ships or links one, it needs the Arm64 version. A separate EXE can run emulated.", unknown, "dependency"))
    return list({item["title"]: item for item in result}.values())


# Libraries that only work with their own kernel driver, where they come from, a word that every use of them has, and how a project uses them.
DRIVER_LIBRARIES = {"WinDivert": ("basil00/windivert", "divert", re.compile(r"#\s*include\s*[<\"][^>\"\n]*windivert\.h|-lWinDivert\b|\bWinDivert\.lib\b|^[ \t]*[\"']?pydivert\b|\bname = \"windivert(-sys)?\"|/(divert-go|windivert-go|godivert)\b(?![^\n]*// indirect)", re.I | re.M))}
CRATE = r"^{0}(-sys)?(\.\w+)*[ \t]*=|^\[[^\]\n]*dependencies\.{0}(-sys)?\]"


def _own_crate(source, files, name, lock) -> bool:
    """Whether a Cargo.toml next to this lock file asks for the crate itself, also on Arm64."""
    manifests = [path for path in files if path.startswith(lock[:-len("Cargo.lock")]) and path.rsplit("/", 1)[-1] == "Cargo.toml" and not THIRD_PARTY.search(path)][:80]
    source.prefetch(manifests)
    for path in manifests:
        text = source.read(path)
        for match in re.finditer(CRATE.format(name.lower()), text, re.M):
            section = text[text.rfind("\n[", 0, match.end()) + 1:].split("\n")[0]
            if "target_arch" not in section or "aarch64" in section:
                return True
    return False


def _for_another(lines, number) -> bool:
    """Whether another package asks for the one in this line, by the comments that pip-compile and uv write."""
    said = lines[number - 1].partition("#")[2]
    for line in lines[number:number + 20]:
        if not line.lstrip().startswith("#"):
            break
        said += line
    return bool(re.search(r"\bvia\b", said)) and not re.search(r"-r |pyproject\.toml|setup\.(py|cfg)", said)


def driver_library_findings(source, files) -> list[dict]:
    """Libraries that need a driver which nobody has published for Arm64. Emulation does not help, because Windows cannot emulate drivers."""
    paths = [path for path in files if not THIRD_PARTY.search(path) and (
        re.search(r"(^|/)(Makefile[^/]*|CMakeLists\.txt|Cargo\.lock|go\.mod|requirements[^/]*\.txt|pyproject\.toml|[^/]+\.(vcxproj|cmake|mk))$", path, re.I)
        or CPP.search(path) and (not source.remote or path in getattr(source, "cache", ()))) and source.sizes.get(path, 0) < 1_000_000]
    source.prefetch(paths)
    found = []
    for name, (project, word, pattern) in DRIVER_LIBRARIES.items():
        where, sure = [], []
        for path in paths:
            text = source.read(path)
            lines = text.splitlines() if word in text.lower() else []
            comment = ("//", "/*", "*") if CPP.search(path) else ("#",)
            number = next((number for number, line in enumerate(lines, 1) if word in line.lower() and pattern.search(line) and not line.lstrip().startswith(comment)), None)
            if number:
                where.append(evidence(path, number, lines[number - 1]))
                # These files also list what other packages use, sometimes on other systems and processors only.
                if _own_crate(source, files, name, path) if path.endswith("Cargo.lock") else not (path.endswith(".txt") and _for_another(lines, number)):
                    sure.append(where[-1])
        if not where or _arm64_files(source, {project}).get(project):
            continue
        if sure:
            found.append(finding("driver-without-arm64", "blocker", f"{name} has no Arm64 driver",
                                 "Windows on Arm cannot emulate drivers, so this part does not work in the x64 app either. Ask its maintainers for a signed Arm64 driver, or offer the app without the features that use it.", sure, "dependency"))
        else:
            found.append(finding("driver-without-arm64", "review", f"A package that the app uses can bring {name}, which has no Arm64 driver",
                                 "Windows on Arm cannot emulate drivers. Find out if that package uses it on Arm64 too, and what stops working without it.", where, "dependency"))
    return found


PACKAGE_RULES = re.compile(r"\.(wxs|wxi)$|appx_?manifest[^/]*(\.xml(\.in)?)?$", re.I)
X64_RULE = re.compile(r"<\?\s*(else)?if\b[^?]*=\s*\"?(x64|amd64)\b|\bProcessorArchitecture\s*=\s*\"x64\"", re.I)


def installer_findings(source, files) -> list[dict]:
    """Installers that refuse Windows on Arm, list x64 files by name, or have rules only for x64."""
    found, named, ruled = [], [], []
    # One installer can be split over several files, so a rule for Arm64 in any file of a folder counts for all of them.
    packages = [path for path in files if PACKAGE_RULES.search(path) and source.sizes.get(path, 0) < 1_000_000 and not THIRD_PARTY.search(path)]
    ready = {posixpath.dirname(path) for path in packages if "arm64" in source.read(path).lower()}
    for path in files:
        if path in packages and posixpath.dirname(path) not in ready:
            ruled += [evidence(path, number, line) for number, line in enumerate(source.read(path).splitlines(), 1)
                      if X64_RULE.search(line) and not is_comment(line)][:1]
        if path.lower().endswith((".wxs", ".iss", ".nsi")) and source.sizes.get(path, 0) < 1_000_000:
            for number, line in enumerate(source.read(path).splitlines(), 1):
                if re.search(r"(?<![a-z0-9])(x64|amd64|win64)(?![a-z0-9])[\w.-]*\.(dll|exe|sys)\b", line, re.I) and not is_comment(line):
                    named.append(evidence(path, number, line))
        if not path.lower().endswith(".iss"):
            continue
        for number, line in enumerate(source.read(path).splitlines(), 1):
            match = re.match(r"\s*ArchitecturesAllowed\s*=\s*(.+)", line, re.I)
            if match and not re.search(r"arm64|x64compatible|x86compatible|win64|\{", match[1], re.I):
                found.append(evidence(path, number, line))
    result = []
    if named:
        result.append(finding("installer-x64-files", "review", "The installer lists x64 files by name",
                              "An Arm64 installer needs the Arm64 version of each one.", named, "delivery"))
    if ruled:
        result.append(finding("installer-x64-rules", "review", "The installer knows x64 but not Arm64",
                              "Add the same rules for arm64. Without them, an Arm64 installer can use the x86 settings or be marked as x64.", ruled, "delivery"))
    if not found:
        return result
    return [*result, finding("installer-refuses-arm", "action", "The installer refuses to run on Windows on Arm",
                    "Inno Setup treats x64 as Intel PCs only. Use arm64 for an Arm64 build, or x64compatible to allow the emulated app.",
                    found, "delivery")]


def driver_findings(source, files) -> list[dict]:
    """Windows on Arm cannot emulate kernel drivers."""
    own, other = [], []
    projects = {path.rsplit("/", 1)[-1].lower()[:-8] for path in files if path.lower().endswith(".vcxproj")}
    for path in files:
        if path.lower().endswith(".inf") and source.sizes.get(path, 0) < 1_000_000:
            text = source.read(path)
            match = re.search(r"NTamd64", text, re.I)
            if match and not re.search(r"NTarm64", text, re.I):
                named = {name.lower() for name in re.findall(r"(?<![\w-])([\w-]{1,64})\.sys\b", text, re.I)}
                (own if named & projects else other).append(at(path, text, match[0]))
    result = []
    if own:
        result.append(finding("kernel-driver", "blocker", "The app's driver has no Arm64 version",
                              "Windows on Arm cannot emulate kernel drivers. Build and sign an Arm64 driver, or turn off the feature that needs it.",
                              own, "code"))
    if other:
        result.append(finding("driver-package", "review", "A driver setup file lists x64 but not Arm64",
                              "Windows on Arm cannot use an x64 driver. Find out whether the app needs this one; Windows already has drivers for many devices.", other, "code"))
    return result
