"""Build for Windows Arm64 in GitHub Actions: copy the Windows job, or its entry in a build matrix, as projects do by hand.

Workflows are read as text, so that the patch keeps their comments and layout. Anything written in a form that isn't
understood stops the suggestion.
"""

import itertools
import re

from .common import ARM64, X64_WORD, count
from ..sources import OTHER_SYSTEM, WINDOWS_WORD

JOB = re.compile(r"^( +)([\"']?)([\w-]+)\2:[ \t]*(#.*)?$")
RUNNER = re.compile(r"\bwindows-(latest|20\d\d)(-vs\d+)?(?![\w-])")
ARM_RUNNER = "windows-11-arm"
BUILD = re.compile(r"\b(cmake|ninja|nmake|msbuild|dotnet (build|publish)|cargo|tauri|pyinstaller|nuitka|cx_freeze|briefcase|go build|goreleaser|wails|make|meson|xmake|scons"
                   r"|premake5?|qmake|setup\.py|iscc|makensis|electron-builder|electron-forge|build[\w-]*\.(ps1|bat|cmd|py|sh)|(npm|yarn|pnpm|bun)( run)? [\w:-]*(build|dist|make|package)[\w:-]*)\b", re.I)
RELEASES = re.compile(r"action-gh-release|gh release upload|upload-release|release-action|tauri-action", re.I)
# A second run of these would publish the same version again, or move what the first one published.
PUBLISHES = re.compile(r"\b(cargo|npm|yarn|pnpm|bun|vsce|ovsx) publish|nuget(\.exe)?[\"']? push|twine upload|pypi-publish|winget-?create|winget-releaser|choco push|git push|git tag\s+(-[afsm]\b|[\"'$\w])"
                       r"|gh release (create|edit|delete)|create-release@|automatic-releases|semantic-release|deploy-pages|actions-gh-pages|pages deploy|webhook|butler push|docker push|aws s3|az storage|\b(rsync|scp|sftp)\b"
                       r"|git-auto-commit|ad-m/github-push-action", re.I)
MAKES = re.compile(r"build|package|release|publish|deploy|dist|installer|windows", re.I)
OTHER = re.compile(r"android|apk\b|\bios\b|winget|choco", re.I)
REPORT = re.compile(r"test|result|coverage|report|\blogs?\b|sbom|dump", re.I)
TRIES = re.compile(r"test|lint|check|docs|clippy|fmt|autofix|codeql|smoke|bench", re.I)
WORD = re.compile(X64_WORD.replace("(?<![a-z0-9])", "(?<![a-z0-9$])").replace("|x86|win32|i686", "|x86-64") + r"(?!_msvc\d+_arm64)", re.I)
X86_WORD = re.compile(r"(?<![a-z0-9$])(x86|win32|i686|ia32)(?![a-z0-9]|[_-]64)", re.I)
DOWNLOAD = re.compile(r"://|(?<!\w)(curl|wget|invoke-webrequest|iwr|downloadfile|gh release download)\b", re.I)
GCC = re.compile(r"windows-gnu\b|win64_mingw|(?<!llvm[-_])mingw(?!-w64-clang)", re.I)
# Names that something else defines, or that a script gives to its own variables. Only their values are for a processor.
NAME = re.compile(r"\bhost=x64|\$\{?(?:env:)?\w+\}?|%\w+%|\b(?:needs|secrets|vars|inputs|env|steps|matrix|github)\.[\w.-]+|(?<![\w-])[\w-]+(?=\s?=(?!=))|(?-i:[/-]D ?\w+)|(?<!\w)_WIN64\b", re.I)
KEY = re.compile(r"^\s*(?:- +)?[\w-]+(?=:(?:\s|$))")
# Values with a known Arm64 counterpart. Anything else that says x64 is the name of a file or folder.
KNOWN = [(re.compile(pattern, re.I), replacement) for pattern, replacement in (
    (r"([\"'])Visual Studio 1[0-7] 20\d\d Win64\1", r"\1Visual Studio 18 2026\1 -A ARM64"),
    (r"(-A[ =]?[\"']?)x64\b", r"\1ARM64"), (r"(GENERATOR_PLATFORM=[\"']?)x64\b", r"\1ARM64"), (r"(\bPlatform[=:][ ]?[\"']?)x64\b", r"\1ARM64"),
    # vcpkg has these only for x64.
    (r"(triplet\S*?[ =:]+[\"']?|:|installed[\\/])x64-windows(-static-md)?-release\b", r"\1arm64-windows\2"),
    (r"x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc"), (r"\bvcvars64\.bat", "vcvarsarm64.bat"), (r"(vcvarsall(?:\.bat)?[\"']?\s+)(x64|amd64|x86_amd64)\b", r"\1arm64"),
    (r"(win64_msvc\d+)_64\b", r"\1_arm64"), (r"(\bmsystem:\s*[\"']?)(UCRT64|MINGW64|CLANG64)\b", r"\1CLANGARM64"), (r"mingw-w64-(ucrt-|clang-)?x86_64-", "mingw-w64-clang-aarch64-"),
    (r"((?<![a-z])(?:release|debug))64(?![\w])", r"\1ARM64"), (r"(?<![a-z0-9$])win64(?![a-z0-9_])", "win-arm64"))]
# GitHub's Windows Arm64 machine has only Visual Studio 2026. A command that fails to find 2022 does not always stop the job.
MACHINE = [(re.compile(pattern, re.I), replacement) for pattern, replacement in (
    (r"Program Files(?: \(x86\))?([\\/]+Microsoft Visual Studio[\\/]+)20\d\d(?=[\\/])", r"Program Files\g<1>18"),
    (r"Visual Studio 1[4-7]( 20\d\d)?", lambda match: "Visual Studio 18" + (" 2026" if match[1] else "")))]
OLD_RANGE = re.compile(r"\[1[4-7](\.\d+)*\s*,|\bvs-?version:\s*[\"']?(20[01]\d|202[0-5]|1[4-7])\b", re.I)
PROMPT = re.compile(r"\s*(?:-\s*)?uses:\s*[\"']?(ilammy/msvc-dev-cmd|egor-tensin/vs-shell|seanmiddleditch/gha-setup-vsdevenv|TheMrMilchmann/setup-msvc-dev)@", re.I)
NINJA = re.compile(r"-G[ =]?[\"']?(Ninja|MinGW|Unix)|CMAKE_GENERATOR\S*[:= ]+[\"']?(Ninja|MinGW|Unix)", re.I)
COMPILER = re.compile(r"vcvars|vsdevcmd|vs-?dev|msvc-dev|vs-shell|clang|msys2|\bCC\b|C(XX)?_COMPILER|toolchain|--?preset", re.I)
TOOLS = (("actions/setup-python", "The job sets up Python. Python for Windows Arm64 starts at version 3.11."), ("setup-ruby", "The job sets up Ruby. Ruby for Windows Arm64 starts at version 3.4."),
         ("setup-msys2", "MSYS2 needs its CLANGARM64 packages. Check that each one exists."),
         ("install-qt-action", "Qt has Windows Arm64 builds from version 6.8. Set `host` to windows_arm64."), ("aqt ", "Qt has Windows Arm64 builds from version 6.8. Use `windows_arm64` as the host for aqt."))
OWN_FILE = re.compile(r"[\w.+-]+\.(slnx?|\w+proj|pubxml|iss|nsi|wxs|ps1|bat|cmd|sh|py|spec|json|cmake|props|targets|ya?ml|toml|xml|ini|txt)\b", re.I)
PACKAGE = re.compile(r"[^\s\"'/\\,|]+\.(?:exe|zip|msi|7z|msix)\b", re.I)


def _comment(line):
    return line.lstrip().startswith("#")


def _code(lines):
    return [line for line in lines if not _comment(line)]


def _indent(line):
    return len(line) - len(line.lstrip())


def _end(lines, first, last, depth):
    """The line after the last one that belongs here. Comments and empty lines above the next part belong to that part."""
    while last > first + 1 and (not lines[last - 1].strip() or _comment(lines[last - 1]) and _indent(lines[last - 1]) <= depth):
        last -= 1
    return last


def _blocks(lines):
    """The jobs of a workflow as (name, first line, line after the last), counted from 0."""
    start = next((number for number, line in enumerate(lines) if re.match(r"jobs:\s*(#.*)?$", line)), None)
    if start is None:
        return []
    jobs, depth = [], None
    for number in range(start + 1, len(lines)):
        line = lines[number]
        if not line.strip() or _comment(line):
            continue
        if not line[0].isspace():
            jobs.append((None, number))
            break
        depth = _indent(line) if depth is None else depth
        if _indent(line) == depth:
            match = JOB.match(line)
            if not match:
                raise ValueError(f"It writes a job as `{line.strip()[:60]}`, which Portwright can't copy safely.")
            jobs.append((match[3], number))
    else:
        jobs.append((None, len(lines)))
    return [(name, first, _end(lines, first, last, depth)) for (name, first), (_, last) in zip(jobs, jobs[1:])]


def _steps(block):
    """The steps of a job as (first line, line after the last), counted from 0."""
    start = next((number for number, line in enumerate(block) if re.match(r"\s+steps:\s*(#.*)?$", line)), None)
    found, depth, number = [], None, len(block)
    for number in range(start + 1, len(block)) if start is not None else ():
        line = block[number]
        if not line.strip() or _comment(line):
            continue
        depth = _indent(line) if depth is None else depth
        if _indent(line) < depth or _indent(line) == depth and not line.lstrip().startswith("-"):
            break
        if _indent(line) == depth:
            found.append(number)
    else:
        number = len(block)
    return [(first, _end(block, first, last, depth)) for first, last in zip(found, [*found[1:], number])]


def _value(block, key):
    return next((match[1].split(" #")[0].strip() for line in block if (match := re.match(rf"\s*{key}:\s*(.+)$", line))), "")


def _title(step):
    """What to call a step in a message."""
    lines = [line.strip().removeprefix("- ") for line in _code(step) if line.strip()]
    name = next((line for line in lines if line.startswith("name:")), None)
    if name:
        return name[5:].strip().strip("\"'")[:70]
    line = next((line for line in lines if not re.match(r"(if|id|shell|env|with)\b|run:\s*[|>]?[-+]?$", line)), lines[0])
    return re.sub(r"^(uses|run):\s*", "", line).strip("\"'")[:70]


def _waits(block, name):
    return bool(re.search(rf"^\s*needs:.*(?<![\w-]){re.escape(name)}(?![\w-])|^\s*-\s*{re.escape(name)}\s*$", "\n".join(block), re.M))


def _downloads(block):
    """Names of x64 files that the job downloads, with and without their extension."""
    names = set()
    for line in _code(block):
        if DOWNLOAD.search(line):
            for name in re.findall(r"[\w.+-]+", line):
                if WORD.search(name) and "." in name:
                    names.add(name.lower())
                    folder = re.sub(r"\.(zip|7z|exe|msi|tar\.\w+|tgz)$", "", name.lower())
                    if not WORD.fullmatch(folder):
                        names.add(folder)
    return names


def _convert(line, kept=()):
    """One line of the job, for Arm64. `kept` holds names of downloaded files, which may have no Arm64 version."""
    if _comment(line) or DOWNLOAD.search(line) or GCC.search(re.sub(r"mingw-w64-\S+", "", line)) or re.match(r"\s*(-\s+)?(uses|id|needs):", line) \
            or re.match(r"\s*(-\s+)?if:", line) and re.search(r"\b(needs|inputs|vars|github)\.", line):
        return line
    names = []

    def keep(match):
        if not WORD.search(match[0]):
            return match[0]
        names.append(match[0])
        return f"\0{len(names) - 1}\0"

    line = KNOWN[0][0].sub(KNOWN[0][1], line)
    line = NAME.sub(keep, KEY.sub(keep, line))
    for name in sorted(kept, key=len, reverse=True):
        line = re.sub(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", keep, line, flags=re.I)
    for pattern, replacement in KNOWN[1:]:
        line = pattern.sub(replacement, line)
    line = WORD.sub(lambda match: "ARM64" if match[0].isupper() and match[0] != "X86_64" else "aarch64" if match[0].lower() == "x86_64" else "arm64", line)
    # A name can stand inside another one, so put the last one back first.
    for number in range(len(names) - 1, -1, -1):
        line = line.replace(f"\0{number}\0", names[number])
    return line


def _apart(value, extra="-arm64"):
    """A YAML value with `extra` at the end, before the extension of a file name and the closing quote."""
    return re.sub(r"(\.(?:exe|zip|msi|msix|7z))?([\"']?)$", lambda match: extra + (match[1] or "") + match[2], value, count=1)


def _own_value(line, key, extra="-arm64"):
    """`key: value` with a value of its own, unless the value already depends on the processor."""
    match = re.match(rf"(\s*(?:-\s+)?{key}:\s*)(\"[^\"]+\"|'[^']+'|[^\s\"'#|>].*?)(\s*(?:\s#.*)?)$", line)
    if not match or ARM64.search(match[2]) or "runner.arch" in match[2]:
        return line
    return match[1] + _apart(match[2], extra) + match[3]


def _for_machine(lines):
    """Lines that name a Visual Studio version, for the Arm64 machine. The developer prompt actions set up x64 unless told otherwise."""
    lines = list(lines)
    for number, line in enumerate(lines):
        for pattern, replacement in MACHINE if not _comment(line) else ():
            line = pattern.sub(replacement, line)
        lines[number] = line
    for first, last in reversed(_steps(lines)):
        uses = next((number for number in range(first, last) if PROMPT.match(lines[number]) and not _comment(lines[number])), None)
        if uses is None or any(re.search(r"\barch:", line) for line in _code(lines[first:last])):
            continue
        depth = _indent(lines[first]) + 2
        given = next((number for number in range(first, last) if re.match(r"\s*with:", lines[number])), None)
        if given is None:
            lines[uses + 1:uses + 1] = [" " * depth + "with:", " " * (depth + 2) + "arch: arm64"]
        elif "{" in lines[given]:
            lines[given] = lines[given].replace("{", "{ arch: arm64,", 1)
        else:
            inner = next((line for line in lines[given + 1:last] if line.strip() and not _comment(line)), " " * (depth + 2))
            lines.insert(given + 1, " " * _indent(inner) + "arch: arm64")
    return lines


def _named_apart(block):
    """Give artifacts of the copied job their own names, because two jobs cannot upload the same one."""
    block, own = list(block), _own(block)
    for first, last in reversed(_steps(block)):
        if not any("actions/upload-artifact@" in line for line in _code(block[first:last])):
            continue
        given = next((number for number in range(first, last) if re.match(r"\s*with:", block[number])), None)
        if given is None:
            continue
        if "{" in block[given]:
            block[given] = re.sub(r"(\bname:\s*)((?:\$\{\{.*?\}\}|[^,{}])*(?:\}\}|[^,{}\s]))", lambda match: match[0] if _depends(match[2], own) else match[1] + _apart(match[2]), block[given], count=1)
            continue
        name = next((number for number in range(given + 1, last) if re.match(r"\s*name:", block[number])), None)
        if name is None:
            inner = next((line for line in block[given + 1:last] if line.strip()), "")
            block.insert(given + 1, " " * _indent(inner) + "name: artifact-arm64")
        elif not _depends(block[name], own):
            block[name] = _own_value(block[name], "name")
    return block


def _own(block, keys=()):
    """Expressions that differ between the x64 and the Arm64 build. `keys` are the matrix values that differ."""
    own = {"runner.arch", *(f"matrix.{key}" for key in keys)}
    for _ in range(2):
        own |= {f"env.{match[1]}" for line in _code(block) if (match := re.match(r"\s*([\w-]+):\s*(.+)$", line)) and _depends(match[2], own)}
    return own


def _depends(text, own):
    text = re.sub(r"\$env:(\w+)|%(\w+)%", lambda match: f"env.{match[1] or match[2]} ", text)
    return bool(ARM64.search(text)) or any(re.search(rf"\b{re.escape(item)}(?![\w-])", text) for item in own)


def _matrix(block):
    """The build matrix as (indent of its keys, line after its last one, {key: (first line, line after the last)}). None without a written list."""
    start = next((number for number, line in enumerate(block) if re.match(r"\s*matrix:\s*(#.*)?$", line)), None)
    if start is None:
        return None
    end = next((number for number in range(start + 1, len(block)) if block[number].strip() and _indent(block[number]) <= _indent(block[start])), len(block))
    first = next((line for line in block[start + 1:end] if line.strip() and not _comment(line)), None)
    if first is None:
        return None
    depth, found = _indent(first), []
    for number in range(start + 1, end):
        line = block[number]
        if line.strip() and not _comment(line) and _indent(line) <= depth and not (line.lstrip().startswith("-") and _indent(line) == depth and found):
            match = re.match(r"\s*([\w-]+):", line)
            if not match:
                return None
            found.append((match[1], number))
    keys = {key: (number, _end(block, number, last, depth)) for (key, number), last in zip(found, [*(number for _, number in found[1:]), end])}
    return depth, max(last for _, last in keys.values()), keys


def _flow(text):
    """The parts of a list or map that is written on one line."""
    return [part.strip() for part in re.findall(r"(?:[^,\"']|\"[^\"]*\"|'[^']*')+", text) if part.strip()]


def _values(block, first, last):
    """The values of a matrix key. A map becomes a dict. None when a value is more than plain text."""
    head, found, inner = re.sub(r"(^|\s)#.*$", "", re.sub(r"^\s*[\w-]+:\s*", "", block[first])).strip(), [], 0
    if head:
        return _flow(head[1:-1]) if re.fullmatch(r"\[[^\[\]{}]*\]", head) else None
    for line in _code(block[first + 1:last]):
        line = re.sub(r"\s+#.*$", "", line)
        if not line.strip():
            continue
        match = re.match(r"(\s*-\s+)(.*)$", line)
        if match and (not found or _indent(line) == start):
            start, text = _indent(line), match[2]
            if re.fullmatch(r"\{[^{}\[\]]*\}", text):
                pairs = [re.fullmatch(r"([\w-]+):\s+(.+)", part) for part in _flow(text[1:-1])]
                if not all(pairs):
                    return None
                found.append({pair[1]: pair[2] for pair in pairs})
                inner = None
                continue
            pair = re.fullmatch(r"([\w-]+):\s+(.+)", text)
            found.append({pair[1]: pair[2]} if pair else text)
            inner = len(match[1]) if pair else None
        else:
            pair = re.fullmatch(r"([\w-]+):\s+(.+)", line.strip())
            if not pair or not found or inner is None or _indent(line) != inner:
                return None
            found[-1][pair[1]] = pair[2]
    texts = [text for item in found for text in (item.values() if isinstance(item, dict) else [item])]
    return found if not any(re.match(r"[|>{\[&*!]|[\w-]+:(\s|$)", text) for text in texts) else None


def _plain(value):
    return value.strip("\"'")


def _combinations(vectors, include, exclude):
    """What GitHub builds for a matrix."""
    def fits(item, wanted):
        return all(key in item and _plain(item[key]) == _plain(value) for key, value in wanted.items())
    result = [dict(zip(vectors, values)) for values in itertools.product(*vectors.values())]
    result = [item for item in result if not any(fits(item, wanted) for wanted in exclude)]
    base = [dict(item) for item in result]
    for extra in include:
        targets = [number for number, item in enumerate(base) if fits(item, {key: value for key, value in extra.items() if key in vectors})]
        for number in targets:
            result[number].update(extra)
        if not targets:
            result.append(dict(extra))
    return result


def _entries(block, wanted):
    """Values in the build matrix that match `wanted`, as (first line, line after the last, kind), counted from 0."""
    found = []
    for key, (first, last) in ((_matrix(block) or (0, 0, {}))[2]).items():
        if key == "exclude":
            continue
        if "[" in block[first] and wanted.search("\n".join(_code(block[first:last]))):
            found.append((first, last, "list"))
            continue
        items = [number for number in range(first + 1, last) if re.match(r"\s*-\s", block[number])]
        items = [number for number in items if _indent(block[number]) == _indent(block[items[0]])]
        for number, after in zip(items, [*items[1:], last]):
            after = _end(block, number, after, _indent(block[number]))
            if wanted.search("\n".join(_code(block[number:after]))):
                found.append((number, after, "item"))
    return found


def _candidates(source, files):
    """Windows jobs that build something, best first, as (path, lines, job name, first line, last line, how to change it), and why others are left out."""
    found, reasons = [], []
    for path in files:
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
            continue
        lines = source.read(path).splitlines()
        try:
            blocks = _blocks(lines)
        except ValueError as error:
            if RUNNER.search("\n".join(_code(lines))):
                reasons.append(f"{path} can't be copied. {error}")
            continue
        for name, first, last in blocks:
            block = lines[first + 1:last]
            text = "\n".join(_code(block))
            runner = _value(block, "runs-on")
            if not BUILD.search(text) or re.search(r"windows-\d+(-\w+)?-arm\b", text):
                continue
            if RUNNER.search(runner) and "${{" not in runner:
                if ARM64.search(name):
                    continue
                how = "entry" if any(WORD.search("\n".join(block[a:b])) for a, b, _ in _entries(block, WORD)) else "job"
            elif "matrix." in runner and _entries(block, RUNNER):
                how = "runner"
            else:
                continue
            title = f"{path.rsplit('/', 1)[-1]} {name}"
            if OTHER.search(title):
                continue
            steps = [block[a:b] for a, b in _steps(block)]
            uploads = [step for step in steps if any("actions/upload-artifact@" in line for line in _code(step))]
            saves = bool(RELEASES.search(text) or re.search(r"gh release create", text, re.I)) or any(not REPORT.search(_artifact(step)) for step in uploads)
            if saves or MAKES.search(title) and not TRIES.search(title):
                found.append(((saves, not TRIES.search(title), "plugin" not in title.lower(), bool(re.search(r"release|publish|deploy|package|dist|installer", title, re.I)), how == "job", len(block)), path, lines, name, first, last, how))
    # A job that waits for another Windows job packs what that one built.
    first = [item for item in found if not any(_waits(item[2][item[4]:item[5]], other[3]) for other in found if other[1] == item[1] and other[3] != item[3])]
    return [item[1:] for item in sorted(found, key=lambda item: (item[0][0], item in first, *item[0][1:]), reverse=True)], reasons


def _artifact(step):
    """The name under which a step saves its files, or nothing when it uses the default."""
    given = next((number for number, line in enumerate(step) if re.match(r"\s*with:", line)), len(step))
    match = re.search(r"\bname:\s*((?:\$\{\{.*?\}\}|[^,}\n])+)", "\n".join(step[given:]))
    return match[1].strip().strip("\"'") if match else ""


def suggest(source, files, report, unchanged=False):
    """`unchanged` says that the project itself has no Arm64 setting yet."""
    if any(item["path"].startswith(".github/") for item in report["targets"]):
        raise ValueError("A GitHub Actions workflow already builds for Windows Arm64. Run it and check the findings.")
    candidates, reasons = _candidates(source, files)
    if not candidates:
        raise ValueError(reasons[0] if reasons else "Portwright found no GitHub Actions job that it can copy for Windows Arm64. `portwright check` lists the steps.")
    path, lines, name, first, last, how = candidates[0]
    try:
        before = source.read_bytes(path).decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path} isn't UTF-8 text, so Portwright can't change it safely.") from error
    block = lines[first:last]
    if how == "job":
        start, end, new, new_name, steps = _copy_job(source, files, lines, name, first, last)
        effect = f"This copies the job {name} to {new_name}. The copy runs on GitHub's Windows Arm64 machine and is meant to build for Arm64. The other jobs are not changed."
    else:
        start, end, new, steps = _add_entry(source, files, lines, first, last, how)
        effect = f"This adds Windows Arm64 to the list that the job {name} builds{', on a Windows Arm64 machine' if how == 'runner' else ''}. The other entries are not changed."
    if any(re.match(r"\s*(-\s+)?([\w-]+:\s+)?&[\w-]+\s*(#.*)?$|\s*(-\s+)?[\w-]+:\s+&[\w-]+\s", line) for line in new):
        raise ValueError(f"The job {name} in {path} uses a YAML anchor. A copy would change what other parts of the workflow mean.")
    after = _spliced(before, start, end, new)
    _checked(lines, after.splitlines(), name, how)
    if unchanged:
        steps.insert(0, "Make the change that `suggest` gives without --ci first. This job builds the project as it is, so on its own it may give you an x64 app.")
    if any(item["level"] == "blocker" for item in report["findings"]):
        steps.insert(0, "Sort out the blockers listed above. The build will stop on them.")
    steps += [note for tool, note in TOOLS if any(tool in line for line in _code(block))]
    text = "\n".join(_code(block))
    if how != "entry" and NINJA.search(text) and not COMPILER.search(text):
        steps.append("The job lets CMake find a compiler. On GitHub's Windows Arm64 machine that is GCC for x64. Run `vcvarsall.bat arm64` first, or name the compiler.")
    old = next((line for line in _code(new if how == "job" else block) if OLD_RANGE.search(line)), None)
    if how != "entry" and (old or any(pattern.search(text) for pattern, _ in MACHINE)):
        steps.append(f"GitHub's Windows Arm64 machine has only Visual Studio 2026. The job asks for an older version in `{old.strip()[:80]}`. Change that for Arm64." if old
                     else "GitHub's Windows Arm64 machine has only Visual Studio 2026, so the copied job uses that version." if how == "job"
                     else "GitHub's Windows Arm64 machine has only Visual Studio 2026. The job names an older version. Keep it for x64, and use 2026 for Arm64.")
    others = [other[2] for other in candidates[1:] if other[0] == path and other[5] != "job"]
    if others:
        steps.append(f"The job {others[0]} builds for Windows too. It may need the same change.")
    return {"path": path, "edits": [(path, before, after)], "effect": effect,
            "steps": [*steps, "Run the workflow on a branch or in your fork, and download the result.",
                      "Run `portwright inspect` on it, because a job that succeeds can still contain x64 files. Then try it on a Windows on Arm PC."]}


def _spliced(before, start, end, new):
    """The text with lines `start` to `end` replaced. Every other line keeps its own line ending."""
    raw = before.splitlines(keepends=True)
    newline = "\r\n" if raw[start - 1].endswith("\r\n") else "\n"
    head, tail = "".join(raw[:start]), "".join(raw[end:])
    if not head.endswith(("\n", "\r")):
        head += newline
    return head + newline.join(new) + (newline if tail or raw[-1].endswith(("\n", "\r")) else "") + tail


def _checked(before, after, name, how):
    """Stop when the change would touch another job, or use a name twice."""
    old, new = ({job: lines[first:last] for job, first, last in _blocks(lines)} for lines in (before, after))
    if len(new) != len(_blocks(after)) or len(new) != len(old) + (how == "job") or any(new.get(job) != block for job, block in old.items() if job != name or how == "job"):
        raise ValueError("The change could not be verified.")


def _region(block, key):
    """The lines of a setting of the job itself, as (first line, line after the last)."""
    depth = next((_indent(line) for line in block[1:] if line.strip() and not _comment(line)), 0)
    first = next((number for number, line in enumerate(block) if number and _indent(line) == depth and re.match(rf"\s*{key}:", line)), None)
    if first is None:
        return 0, 0
    last = next((number for number in range(first + 1, len(block)) if block[number].strip() and not _comment(block[number])
                 and (_indent(block[number]) < depth or _indent(block[number]) == depth and not block[number].lstrip().startswith("-"))), len(block))
    return first, last


def _copy_job(source, files, lines, name, first, last):
    block, text = lines[first:last], "\n".join(lines)
    swapped = WORD.sub("arm64", name)
    new_name = next(item for item in ((swapped, f"{swapped}-2", f"{swapped}-3") if swapped != name else (f"{name}-arm64", f"{name}-windows-arm64", f"{name}-arm64-2")) if not re.search(rf"^\s+[\"']?{re.escape(item)}[\"']?:", text, re.M))
    skipped, borrowed = _left_out(block), []
    for a, b in _steps(block):
        if any("actions/download-artifact@" in line for line in _code(block[a:b])):
            borrowed += range(a, b)
    waiting, kept, copy, pairs = range(*_region(block, "needs")), _downloads(block), [block[0].replace(name, new_name, 1)], []
    for number, line in enumerate(block[1:], 1):
        if any(a <= number < b for a, b in skipped):
            continue
        new = line
        if re.match(r"\s*runs-on:", line):
            new = RUNNER.sub(ARM_RUNNER, line, count=1)
        elif number not in waiting and number not in borrowed:
            new = _convert(line, kept)
            pairs.append((line, new))
            # Both jobs run on Windows, so a cache name with only the system would mix their files.
            if re.match(r"\s*(key|restore-keys):|\s+\$\{\{\s*runner\.os\s*\}\}-", new) and "runner.arch" not in new:
                new = re.sub(r"\$\{\{\s*runner\.os\s*\}\}", "${{ runner.os }}-${{ runner.arch }}", new)
        copy.append(new)
    for key in ("concurrency", "name"):
        a, b = _region(copy, key)
        for number in range(a, b):
            copy[number] = _own_value(copy[number], "name", " (Arm64)") if key == "name" else _own_value(_own_value(copy[number], "concurrency"), "group")
    copy = _named_apart(_for_machine(copy))
    steps = []
    if skipped:
        titles = [f"`{_title(block[a:b])}`" for a, b in skipped]
        steps.append(f"The copy leaves out {', '.join(titles[:4])}{f' and {len(titles) - 4} more' if len(titles) > 4 else ''}, because two jobs would then publish or announce the same version twice. If your release needs the Arm64 file, let the job {name} collect it.")
        rest = "\n".join(_code(copy))
        if not RELEASES.search(rest) and "actions/upload-artifact@" not in rest:
            steps.append("The copy doesn't save the app now. Add a step with `actions/upload-artifact`.")
    if re.search(r"^\s*[\w-]+:\s*write\b|secrets\.(?!GITHUB_TOKEN)", "\n".join(_code(copy)), re.M):
        steps.append(f"The copy has the same permissions and secrets as {name}. Remove the ones that it doesn't need.")
    if borrowed:
        steps.append("The job uses files that another job made. If they are for x64, build them for Arm64 too.")
    steps += _missing(source, files, pairs) + _x64_lines(copy[1:]) + _scripts(source, files, block)
    if any(GCC.search(re.sub(r"mingw-w64-clang-\S+", "", line)) for line in _code(copy)):
        steps.append("The job uses GCC, which has no stable version for Windows Arm64. Build with Visual Studio or llvm-mingw instead.")
    steps += _same_files(copy, _own(copy))
    for other, start, end in _blocks(lines):
        if other != name and _waits(lines[start:end], name):
            steps.append(f"The job {other} waits for {name}. Add {new_name} to its `needs`, and let it collect the new file.")
            break
    return last, last, ["", *copy], new_name, steps


def _left_out(block):
    """Steps that publish something, and steps that use what those return."""
    steps, found = _steps(block), []
    for a, b in steps:
        text = "\n".join(_code(block[a:b]))
        once = re.search(r"ncipollo/release-action", text) and not re.search(r"allowUpdates:\s*[\"']?true", text)
        if not once and not PUBLISHES.search(text):
            continue
        if BUILD.search(PUBLISHES.sub("", text)):
            raise ValueError(f"The step `{_title(block[a:b])}` builds and publishes at once. Split it first, so that a copy of the job doesn't publish the same version twice.")
        found.append((a, b))
    while True:
        names = {_value(block[a:b], r"(?:-\s+)?id") for a, b in found} - {""}
        more = [(a, b) for a, b in steps if (a, b) not in found and any(re.search(rf"\bsteps\.{re.escape(name)}\.", "\n".join(_code(block[a:b]))) for name in names)]
        if not more:
            return sorted(found)
        found += more


def _add_entry(source, files, lines, first, last, how):
    block = lines[first:last]
    matrix = _matrix(block)
    depth, end, keys = matrix
    vectors = [key for key in keys if key not in ("include", "exclude")]
    wanted, old, number = RUNNER if how == "runner" else WORD, [], 1
    runner = re.fullmatch(r"[\"']?\$\{\{\s*matrix\.([\w-]+)\s*\}\}[\"']?", _value(block, "runs-on"))
    if vectors and len(keys) > 1:
        # The new entry has to say everything, because another value in a list would add more builds than one.
        parsed = {key: _values(block, *keys[key]) for key in keys}
        lists, include, exclude = {key: parsed[key] for key in vectors}, parsed.get("include", []), parsed.get("exclude", [])
        if how == "runner" and not runner or None in parsed.values() or any(isinstance(value, dict) for values in lists.values() for value in values) or not all(isinstance(item, dict) for item in [*include, *exclude]):
            raise ValueError("The build matrix has a form that Portwright can't extend safely. Add the Arm64 build to it by hand.")
        made = _combinations(lists, include, exclude)
        fits = [item for item in made if not any(X86_WORD.search(value) for value in item.values())
                and (RUNNER.search(item.get(runner[1], "")) if how == "runner" else any(WORD.search(value) for value in item.values()))]
        fits.sort(key=lambda item: not any(WORD.search(value) for value in item.values()))
        if not fits:
            raise ValueError("The build matrix has no entry for 64-bit Windows that Portwright could copy.")
        main = runner[1] if how == "runner" else next(key for key, value in fits[0].items() if WORD.search(value))
        entry = {key: RUNNER.sub(ARM_RUNNER, fits[0][key]) if how == "runner" and key == main else _for_machine([_convert(fits[0][key])])[0] if how == "runner" else _convert(fits[0][key])
                 for key in [main, *(key for key in fits[0] if key != main)]}
        if _combinations(lists, [*include, entry], exclude) != [*made, entry]:
            raise ValueError("The build matrix can't take another entry without changing the others. Add the Arm64 build to it by hand.")
        changed, number = {key for key in entry if entry[key] != fits[0][key]}, len(fits)
        inside = _indent(next((line for line in block[keys["include"][0] + 1:keys["include"][1]] if line.strip() and not _comment(line)), "")) if "include" in keys else depth + 2
        if "include" in keys and "[" in block[keys["include"][0]]:
            raise ValueError("The build matrix has a form that Portwright can't extend safely. Add the Arm64 build to it by hand.")
        place = keys["include"][1] if "include" in keys else end
        new = [f"{' ' * inside}{'  ' if index else '- '}{key}: {value}" for index, (key, value) in enumerate(entry.items())]
        new, edit = [*([] if "include" in keys else [" " * depth + "include:"]), *new], (place, place)
    else:
        entries = _entries(block, wanted)
        # A 32-bit entry is no model for Arm64.
        fitting = [item for item in entries if item[2] == "list" or not X86_WORD.search("\n".join(block[item[0]:item[1]]))]
        if not fitting:
            raise ValueError("The build matrix has no entry for 64-bit Windows that Portwright could copy.")
        a, b, kind = next((item for item in fitting if WORD.search("\n".join(block[item[0]:item[1]]))), fitting[0])
        if kind == "list":
            line, key = block[a], re.match(r"\s*([\w-]+):", block[a])[1]
            match = re.search(rf"(?<=[\[,])(\s*)([\"']?)([^\s,\[\]\"']*{wanted.pattern}[^\s,\[\]\"']*)\2(?=\s*[,\]])", line, wanted.flags)
            if b != a + 1 or not match or not re.search(r"\[[^\[\]{}]*\]\s*(#.*)?$", line):
                raise ValueError("The build matrix has a form that Portwright can't extend safely. Add the Arm64 build to it by hand.")
            value = ARM_RUNNER if how == "runner" else _convert(match[3])
            new, changed = [f"{line[:match.end()]},{match[1] or (' ' if ', ' in line else '')}{match[2]}{value}{match[2]}{line[match.end():]}"], {key}
            edit = (a, b)
        else:
            old, number = block[a:b], len(fitting)
            new = [_convert(line) for line in old]
            if how == "runner":
                new = _for_machine([RUNNER.sub(ARM_RUNNER, line) for line in new])
            # A plain value belongs to the key above it. The keys inside a map are part of matrix.key.name.
            owner = next(key for key, (start, stop) in keys.items() if start < a < stop)
            changed = {f"{owner}.{key}" if owner != "include" and key else key or owner for line, before in zip(new, old) if line != before
                       for key in (re.findall(r"([\w-]+):\s", line) or [""])}
            edit = (b, b)
    return first + edit[0], first + edit[1], new, _after_entry(source, files, block, new, old, changed, number, how)


def _after_entry(source, files, block, new, old, changed, number, how):
    steps, own = [], _own(block, changed)
    text = "\n".join(_code(block))
    match = PUBLISHES.search(text)
    if match:
        line = next(line for line in _code(block) if PUBLISHES.search(line))
        steps.append(f"The job also publishes, for example in `{line.strip()[:80]}`. Make sure that the Arm64 build doesn't publish the same version again.")
    if number > 1:
        steps.append(f"The job makes {number} builds for 64-bit Windows. This adds one for Arm64. Add the others if you ship them.")
    if not re.search(r"fail-fast:\s*[\"']?false", text):
        steps.append("If the Arm64 build fails, GitHub also stops the other builds in the list. Set `fail-fast: false` while you try it.")
    if how == "entry":
        steps.append("The job runs on an x64 machine. It can build the Arm64 app but can't start it, so skip tests there.")
        if any(re.search(r"vcvarsall|^\s*arch:", line) and "matrix." in line for line in _code(block)):
            steps.append("On an x64 machine, `vcvarsall.bat` needs `amd64_arm64` to build for Arm64, not `arm64`.")
    rest = [line for line in _code(block) if line not in new and line not in old]
    fixed = [line for line in rest if _windows(line) and re.search(r"==|!=|contains|startsWith|endsWith| -(eq|ne|match|like) ", line) and (WORD.search(line) or how == "runner" and RUNNER.search(line))]
    if fixed:
        steps.append(f"{count(len(fixed), 'line')} in the job {'checks' if len(fixed) == 1 else 'check'} for the x64 machine or processor, such as `{fixed[0].strip()[:90]}`. Decide what Arm64 needs there.")
    names = [_artifact(block[a:b]) or "artifact" for a, b in _steps(block) if any("actions/upload-artifact@" in line for line in _code(block[a:b]))]
    same = next((name for name in names if not _depends(name, own)), None)
    if same:
        steps.append(f"Give the Arm64 artifact its own name. `{same}` would be the same for both processors.")
    ranges = [range(*lines) for lines in _matrix(block)[2].values()]
    outside = [line for index, line in enumerate(block) if not any(index in part for part in ranges) and line not in fixed and not RUNNER.search(line)]
    return steps + _same_files(block, own) + _x64_lines(outside, "line in the job") + _scripts(source, files, block)


def _windows(line):
    """False when a line is only about another system, such as x86_64-apple-darwin."""
    return not (OTHER_SYSTEM.search(line) or "apple" in line) or bool(WINDOWS_WORD.search(line))


def _x64_lines(block, what="copied line"):
    block = [line for line in block if _windows(line)]
    downloads = [line for line in _code(block) if DOWNLOAD.search(line) and WORD.search(line)]
    left = [line for line in _code(block) if (WORD.search(line) or X86_WORD.search(line.replace("(x86)", ""))) and line not in downloads and not re.search(r"vswhere|\bhost=x64", line)]
    steps = []
    if downloads:
        steps.append(f"The job downloads {count(len(downloads), 'file')} for x64. Use the Arm64 version of anything that the app ships or links. A build tool can stay x64, because Windows on Arm emulates it.")
    if left:
        many = f"the {len(left)} {what.replace('line', 'lines', 1)} that still mention"
        steps.append(f"Check {many if len(left) > 1 else f'the {what} that still mentions'} x64 or x86, such as `{left[0].strip()[:80]}`.")
    return steps


def _missing(source, files, pairs):
    """Files and CMake presets of the project that only exist for x64."""
    names, found = {path.rsplit("/", 1)[-1].lower() for path in files}, {}
    presets = "\n".join(source.read(path) for path in files if re.search(r"(^|/)CMake(User)?Presets\.json$", path, re.I))
    for old, new in pairs:
        if old == new:
            continue
        for before, after in zip(OWN_FILE.finditer(old), OWN_FILE.finditer(new)):
            if before[0] != after[0] and before[0].lower() in names and after[0].lower() not in names:
                found[after[0]] = before[0]
        for before, after in zip(re.finditer(r"--preset[ =][\"']?([\w.-]+)", old), re.finditer(r"--preset[ =][\"']?([\w.-]+)", new)):
            if before[1] != after[1] and not re.search(rf"\"name\"\s*:\s*\"{re.escape(after[1])}\"", presets):
                found[after[1]] = before[1]
    steps = [f"The copy uses {new}, which the project doesn't have yet. Make it from {old}." for new, old in list(found.items())[:3]]
    return steps + ([f"The same goes for {count(len(found) - 3, 'more name')}."] if len(found) > 3 else [])


def _scripts(source, files, block):
    """The project's own scripts that the job runs and that mention x64 or publish something."""
    text, found, publishing = "\n".join(_code(block)), [], []
    for path in files:
        name = path.rsplit("/", 1)[-1]
        if re.search(r"\.(ps1|bat|cmd|py|sh|spec|iss|nsi|[cm]?js|ts)$", name, re.I) and re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) and source.sizes.get(path, 0) < 500_000:
            content = source.read(path)
            found += [path] if WORD.search(content) else []
            publishing += [path] if PUBLISHES.search(content) else []
    steps = [f"{publishing[0]} seems to publish something. Make sure that the Arm64 build doesn't publish the same version again."] if publishing else []
    if found:
        one = len(found) == 1
        steps.append(f"Check {', '.join(found[:3])}{' and others' if len(found) > 3 else ''}. The job uses {'it' if one else 'them'}, and {'it mentions' if one else 'they mention'} x64.")
    return steps


def _same_files(block, own):
    """Files that go to the release under a name that may be the same for both processors."""
    for first, last in _steps(block):
        text = "\n".join(_code(block[first:last]))
        if not RELEASES.search(text) or "tauri-action" in text:
            continue
        text = re.sub(r"\$\{\{(.*?)\}\}", lambda match: "arm64" if _depends(match[1], own) else "*", text)
        names = PACKAGE.findall(text)
        same = [name for name in names if not _depends(name, own)]
        if same or not names and not _depends(text, own):
            clear = next((name for name in same if not name.startswith(("*", ".", "$"))), None)
            return [f"The job sends files to a release. Give the Arm64 file its own name, or it can replace the x64 file.{f' {clear} is the same for both.' if clear else ''}"]
    return []
