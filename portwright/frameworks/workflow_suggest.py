"""Build for Windows Arm64 in GitHub Actions: copy the Windows job, or its entry in a build matrix, as projects do by hand."""

import re

from .common import ARM64, X64_WORD, count, is_comment

JOB = re.compile(r"^( +)([\w-]+):[ \t]*(#.*)?$")
RUNNER = re.compile(r"\bwindows-(latest|20\d\d)(-vs\d+)?\b")
ARM_RUNNER = "windows-11-arm"
BUILD = re.compile(r"\b(cmake|ninja|nmake|msbuild|dotnet (build|publish)|cargo|tauri|pyinstaller|nuitka|cx_freeze|briefcase|go build|goreleaser|wails|make|meson|xmake|scons"
                   r"|premake5?|qmake|setup\.py|iscc|makensis|electron-builder|electron-forge|build[\w-]*\.(ps1|bat|cmd|py|sh)|(npm|yarn|pnpm|bun)( run)? [\w:-]*(build|dist|make|package)[\w:-]*)\b", re.I)
SAVES = re.compile(r"upload-artifact|action-gh-release|gh release (upload|create)|upload-release-asset|release-action|tauri-action", re.I)
MAKES = re.compile(r"build|package|release|publish|deploy|dist|installer|windows", re.I)
OTHER = re.compile(r"android|apk\b|\bios\b|winget|choco", re.I)
REPORT = re.compile(r"test|result|coverage|report|\blogs?\b|sbom|dump", re.I)
TRIES = re.compile(r"test|lint|check|docs|clippy|fmt|autofix|codeql|smoke|bench", re.I)
WORD = re.compile(X64_WORD.replace("(?<![a-z0-9])", "(?<![a-z0-9$])").replace("|x86|win32|i686", "|x86-64") + r"(?!_msvc\d+_arm64)", re.I)
X86_WORD = re.compile(r"(?<![a-z0-9$])(x86|win32|i686|ia32)(?![a-z0-9]|[_-]64)", re.I)
DOWNLOAD = re.compile(r"://|(?<!\w)(curl|wget|invoke-webrequest|iwr|downloadfile|gh release download)\b", re.I)
GCC = re.compile(r"windows-gnu\b|win64_mingw|(?<!llvm-)mingw(?!-w64-clang)", re.I)
# Values with a known Arm64 counterpart. Anything else that says x64 is a name.
KNOWN = [(re.compile(pattern, re.I), replacement) for pattern, replacement in (
    (r"(-A[ =]?[\"']?)x64\b", r"\1ARM64"), (r"(GENERATOR_PLATFORM=[\"']?)x64\b", r"\1ARM64"), (r"(\bPlatform[=:][ ]?[\"']?)x64\b", r"\1ARM64"),
    (r"x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc"), (r"\bvcvars64\.bat", "vcvarsarm64.bat"), (r"(vcvarsall(?:\.bat)?[\"']?\s+)(x64|amd64|x86_amd64)\b", r"\1arm64"),
    (r"(win64_msvc\d+)_64\b", r"\1_arm64"), (r"(\bmsystem:\s*[\"']?)(UCRT64|MINGW64|CLANG64)\b", r"\1CLANGARM64"), (r"mingw-w64-(ucrt-|clang-)?x86_64-", "mingw-w64-clang-aarch64-"),
    (r"((?<![a-z])(?:release|debug))64(?![\w])", r"\1ARM64"), (r"(?<![a-z0-9$])win64(?![a-z0-9_])", "win-arm64"))]
# GitHub's Windows Arm64 machine has only Visual Studio 2026. A command that fails to find 2022 does not always stop the job.
MACHINE = [(re.compile(pattern, re.I), replacement) for pattern, replacement in (
    (r"Program Files(?: \(x86\))?([\\/]+Microsoft Visual Studio[\\/]+)20\d\d(?=[\\/])", r"Program Files\g<1>18"),
    (r"Visual Studio 1[4-7]( 20\d\d)?", lambda match: "Visual Studio 18" + (" 2026" if match[1] else "")))]
PROMPT = re.compile(r"\s*(?:-\s*)?uses:\s*[\"']?(ilammy/msvc-dev-cmd|egor-tensin/vs-shell|seanmiddleditch/gha-setup-vsdevenv|TheMrMilchmann/setup-msvc-dev)@", re.I)
NINJA = re.compile(r"-G[ =]?[\"']?(Ninja|MinGW|Unix)|CMAKE_GENERATOR\S*[:= ]+[\"']?(Ninja|MinGW|Unix)", re.I)
COMPILER = re.compile(r"vcvars|vsdevcmd|vs-?dev|msvc-dev|vs-shell|clang|msys2|\bCC\b|C(XX)?_COMPILER|toolchain|--?preset", re.I)
TOOLS = (("actions/setup-python", "The job sets up Python. Python for Windows Arm64 starts at version 3.11."), ("setup-ruby", "The job sets up Ruby. Ruby for Windows Arm64 starts at version 3.4."),
         ("setup-msys2", "MSYS2 needs its CLANGARM64 packages. Check that each one exists."),
         ("install-qt-action", "Qt has Windows Arm64 builds from version 6.8. Set `host` to windows_arm64."))


def _blocks(lines):
    """The jobs of a workflow as (name, first line, line after the last), counted from 0."""
    start = next((number for number, line in enumerate(lines) if re.match(r"jobs:\s*(#.*)?$", line)), None)
    if start is None:
        return []
    jobs, depth = [], None
    for number in range(start + 1, len(lines)):
        line = lines[number]
        if not line.strip() or is_comment(line):
            continue
        if not line[0].isspace():
            jobs.append((None, number))
            break
        match = JOB.match(line)
        if match and (depth is None or len(match[1]) == depth):
            depth = len(match[1])
            jobs.append((match[2], number))
    else:
        jobs.append((None, len(lines)))
    found = []
    for (name, first), (_, last) in zip(jobs, jobs[1:]):
        # Comments and empty lines above the next job belong to that job.
        while last > first + 1 and (not lines[last - 1].strip() or lines[last - 1].startswith(" " * depth + "#")):
            last -= 1
        found.append((name, first, last))
    return found


def _value(block, key):
    return next((match[1].split(" #")[0].strip() for line in block if (match := re.match(rf"\s*{key}:\s*(.+)$", line))), "")


def _indent(line):
    return len(line) - len(line.lstrip())


def _downloads(block):
    """Names of x64 files that the job downloads, with and without their extension."""
    names = set()
    for line in block:
        if DOWNLOAD.search(line) and not is_comment(line):
            for name in re.findall(r"[\w.+-]+", line):
                if WORD.search(name) and "." in name:
                    names |= {name.lower(), re.sub(r"\.(zip|7z|exe|msi|tar\.\w+|tgz)$", "", name.lower())}
    return names


def _convert(line, kept=()):
    """One line of the job, for Arm64. `kept` holds names of downloaded files, which may have no Arm64 version."""
    if is_comment(line) or DOWNLOAD.search(line) or GCC.search(re.sub(r"mingw-w64-\S+", "", line)) or any(name in line.lower() for name in kept):
        return line
    for pattern, replacement in KNOWN:
        line = pattern.sub(replacement, line)
    return WORD.sub(lambda match: "ARM64" if match[0].isupper() and match[0] != "X86_64" else "aarch64" if match[0].lower() == "x86_64" else "arm64", line)


def _for_machine(lines):
    """Lines that name a Visual Studio version, for the Arm64 machine. The developer prompt actions set up x64 unless told otherwise."""
    result, number = [], 0
    for number, line in enumerate(lines):
        if not is_comment(line):
            for pattern, replacement in MACHINE:
                line = pattern.sub(replacement, line)
        result.append(line)
        if PROMPT.match(line) and not is_comment(line):
            depth = _indent(line) + 2 * line.lstrip().startswith("-")
            end = next((other for other in range(number + 1, len(lines)) if lines[other].strip() and _indent(lines[other]) < depth), len(lines))
            step = lines[number + 1:end]
            if not any(re.match(r"\s*arch:", item) for item in step) and not any(re.match(r"\s*with:", item) for item in step):
                result += [" " * depth + "with:", " " * (depth + 2) + "arch: arm64"]
        elif re.match(r"\s*with:\s*$", line) and number and PROMPT.match(lines[number - 1]):
            inner = next((item for item in lines[number + 1:] if item.strip()), "")
            depth = _indent(inner)
            step = []
            for item in lines[number + 1:]:
                if item.strip() and _indent(item) < depth:
                    break
                step.append(item)
            if not any(re.match(r"\s*arch:", item) for item in step):
                result.append(" " * depth + "arch: arm64")
    return result


def _named_apart(block):
    """Give artifacts of the copied job their own names, because two jobs cannot upload the same one."""
    result, depth = [], None
    apart = {match[1] for line in block if (match := re.match(r"\s*([\w-]+):\s*(.+)$", line)) and ARM64.search(match[2])}
    for line in block:
        if re.match(r"\s*(-\s*)?uses:\s*[\"']?actions/upload-artifact@", line):
            depth = _indent(line) + 2 * line.lstrip().startswith("-")
        elif depth is not None and line.strip() and _indent(line) < depth:
            depth = None
        match = depth is not None and re.match(r"(\s+name:\s*)(\"[^\"]+\"|'[^']+'|[^\s\"'#].*?)(\s*(?:\s#.*)?)$", line)
        if match and _indent(line) > depth and not ARM64.search(match[2]) and "runner.arch" not in match[2] \
                and not apart & set(re.findall(r"\benv\.([\w-]+)", match[2])):
            line = match[1] + re.sub(r"(\.(?:exe|zip|msi|msix|7z))?([\"']?)$", r"-arm64\1\2", match[2], count=1) + match[3]
        result.append(line)
    return result


def _entries(block, wanted):
    """Values in the build matrix that match `wanted`, as (first line, line after the last, kind), counted from 0."""
    start = next((number for number, line in enumerate(block) if re.match(r"\s*matrix:\s*(#.*)?$", line)), None)
    if start is None:
        return []
    end = next((number for number in range(start + 1, len(block)) if block[number].strip() and _indent(block[number]) <= _indent(block[start])), len(block))
    found, number, excluded = [], start + 1, None
    while number < end:
        line = block[number]
        if excluded is not None and line.strip() and _indent(line) <= excluded and not line.lstrip().startswith("-"):
            excluded = None
        if re.match(r"\s*exclude:", line):
            excluded = _indent(line)
        if excluded is None and not is_comment(line):
            if re.match(r"\s*[\w-]+:\s*\[[^\[\]{}]*\]\s*(#.*)?$", line) and wanted.search(line):
                found.append((number, number + 1, "list"))
            elif re.match(r"\s*-\s", line):
                last = number + 1
                while last < end and (not block[last].strip() or _indent(block[last]) > _indent(line)):
                    last += 1
                while not block[last - 1].strip():
                    last -= 1
                text = "\n".join(item for item in block[number:last] if not is_comment(item))
                if wanted.search(text):
                    found.append((number, last, "item"))
                number = last
                continue
        number += 1
    return found


def _candidates(source, files):
    """Windows jobs that build something, best first, as (path, lines, job name, first line, last line, how to change it)."""
    found = []
    for path in files:
        if not re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
            continue
        lines = source.read(path).splitlines()
        for name, first, last in _blocks(lines):
            block = lines[first + 1:last]
            text = "\n".join(line for line in block if not is_comment(line))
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
            artifacts = _artifact_names(block, True)
            saves = bool(SAVES.search(text.replace("upload-artifact", ""))) or any(not REPORT.search(artifact) for artifact in artifacts)
            if saves or MAKES.search(title) and not TRIES.search(title):
                found.append(((saves, not TRIES.search(title), "plugin" not in title.lower(), bool(re.search(r"release|publish|deploy|package|dist|installer", title, re.I)), how == "job", len(block)), path, lines, name, first, last, how))
    # A job that waits for another Windows job packs what that one built.
    first = [item for item in found if not any(_waits(item[2][item[4]:item[5]], other[3]) for other in found if other[1] == item[1] and other[3] != item[3])]
    return [item[1:] for item in sorted(found, key=lambda item: (item[0][0], item in first, *item[0][1:]), reverse=True)]


def _waits(block, name):
    return bool(re.search(rf"^\s*needs:.*(?<![\w-]){re.escape(name)}(?![\w-])|^\s*-\s*{re.escape(name)}\s*$", "\n".join(block), re.M))


def suggest(source, files, report):
    if any(item["path"].startswith(".github/") for item in report["targets"]):
        raise ValueError("A GitHub Actions workflow already builds for Windows Arm64. Run it and check the findings.")
    candidates = _candidates(source, files)
    if not candidates:
        raise ValueError("Portwright found no GitHub Actions job that it can copy for Windows Arm64. `portwright check` lists the steps.")
    path, lines, name, first, last, how = candidates[0]
    before = source.read_bytes(path).decode("utf-8")
    block, new_name = lines[first:last], None
    if how == "job":
        changed, new_name, copy = _copy_job(lines, name, first, last)
        effect = f"This copies the job {name} to {new_name}, which runs on GitHub's Windows Arm64 machine and builds for Arm64. The other jobs are not changed."
    else:
        changed, copy, more = _copy_entry(lines, first, last, how)
        effect = f"This adds Windows Arm64 to the list that the job {name} builds{', on a Windows Arm64 machine' if how == 'runner' else ''}. The other entries are not changed."
    newline = "\r\n" if "\r\n" in before else "\n"
    after = newline.join(changed) + (newline if before.endswith("\n") else "")
    steps = ["Sort out the blockers listed above. The build will stop on them."] if any(item["level"] == "blocker" for item in report["findings"]) else []
    if how == "job":
        steps += _after_job(source, files, lines, name, new_name, block, copy)
    else:
        steps += _after_entry(source, files, block, copy, how, more)
    steps += [note for tool, note in TOOLS if any(tool in line for line in block)]
    text = "\n".join(line for line in block if not is_comment(line))
    if how != "entry" and NINJA.search(text) and not COMPILER.search(text):
        steps.append("The job lets CMake find a compiler. On GitHub's Windows Arm64 machine that is GCC for x64. Run `vcvarsall.bat arm64` first, or name the compiler.")
    if any(pattern.search(text) for pattern, _ in MACHINE) and how != "entry":
        steps.append("GitHub's Windows Arm64 machine has only Visual Studio 2026" + (", so the copied job uses that version." if how == "job" else ". The job names an older version, which has to depend on the machine."))
    others = [other[2] for other in candidates[1:] if other[0] == path and other[5] != "job" and SAVES.search("\n".join(other[1][other[3]:other[4]]))]
    if others:
        steps.append(f"The job {others[0]} builds for Windows too. It may need the same change.")
    return {"path": path, "edits": [(path, before, after)], "effect": effect,
            "steps": [*steps, "Run the workflow on a branch or in your fork, and download the result.", "Run `portwright inspect` on it, because a job that succeeds can still contain x64 files. Then try it on a Windows on Arm PC."]}


def _copy_job(lines, name, first, last):
    text = "\n".join(lines)
    swapped = WORD.sub("arm64", name)
    new_name = next(item for item in (swapped if swapped != name else f"{name}-arm64", f"{name}-windows-arm64", f"{name}-arm64-copy") if not re.search(rf"^\s+{re.escape(item)}:", text, re.M))
    kept, copy = _downloads(lines[first:last]), [lines[first].replace(name, new_name, 1)]
    for line in lines[first + 1:last]:
        if re.match(r"\s*runs-on:", line):
            copy.append(RUNNER.sub(ARM_RUNNER, line, count=1))
            continue
        line = _convert(line, kept)
        # Both jobs run on Windows, so a cache name with only the system would mix their files.
        if re.match(r"\s*(key|restore-keys):|\s+\$\{\{\s*runner\.os\s*\}\}-", line) and "runner.arch" not in line:
            line = re.sub(r"\$\{\{\s*runner\.os\s*\}\}", "${{ runner.os }}-${{ runner.arch }}", line)
        copy.append(line)
    copy = _named_apart(_for_machine(copy))
    return [*lines[:last], "", *copy, *lines[last:]], new_name, copy


def _copy_entry(lines, first, last, how):
    block = lines[first:last]
    wanted = RUNNER if how == "runner" else WORD
    entries = _entries(block, wanted)
    # A 32-bit entry is no model for Arm64.
    fitting = [item for item in entries if item[2] == "list" or not X86_WORD.search("\n".join(block[item[0]:item[1]]))] or entries
    start, end, kind = next((item for item in fitting if WORD.search("\n".join(block[item[0]:item[1]]))), fitting[0])
    if kind == "list":
        line = block[start]
        match = re.search(rf"(?<=[\[,])(\s*)([\"']?)([^\s,\[\]\"']*{wanted.pattern}[^\s,\[\]\"']*)\2", line, wanted.flags)
        value = ARM_RUNNER if how == "runner" else _convert(match[3])
        space = match[1] or (" " if ", " in line else "")
        copy = [f"{line[:match.end()]},{space}{match[2]}{value}{match[2]}{line[match.end():]}"]
        changed = [*block[:start], *copy, *block[end:]]
        copy = [f"{re.match(r'[^:]*:', line)[0]} {value}"]
    else:
        copy = [_convert(line) for line in block[start:end]]
        if how == "runner":
            copy = _for_machine([RUNNER.sub(ARM_RUNNER, line) for line in copy])
        changed = [*block[:end], *copy, *block[end:]]
    return [*lines[:first], *changed, *lines[last:]], copy, (block[start:end] if kind == "item" else [], len(fitting) if kind == "item" else 1)


def _after_entry(source, files, block, copy, how, more):
    steps, (old, number) = [], more
    if number > 1:
        steps.append(f"The list has {number} entries for 64-bit Windows. This copies one of them. Add the others if you ship them.")
    keys = {match[1] for line, original in zip(copy, old or [""] * len(copy)) if line != original and (match := re.match(r"\s*(?:-\s*)?([\w-]+):", line))}
    rest = [line for line in block if line not in copy and line not in old and not is_comment(line)]
    fixed = [line for line in rest if re.search(r"(==|!=|contains|startsWith)", line) and RUNNER.search(line)]
    if fixed and how == "runner":
        steps.append(f"{count(len(fixed), 'line')} in the job {'names' if len(fixed) == 1 else 'name'} the x64 machine, such as `{fixed[0].strip()[:90]}`. Let {'it' if len(fixed) == 1 else 'them'} run on {ARM_RUNNER} too.")
    names = _artifact_names(block)
    if any(not any(re.search(rf"matrix\.{re.escape(key)}\b", name) for key in keys) for name in names):
        name = next(name for name in names if not any(re.search(rf"matrix\.{re.escape(key)}\b", name) for key in keys))
        steps.append(f"Give the Arm64 artifact its own name. `{name}` would be the same for both processors.")
    steps += _x64_lines([line for line in rest if not RUNNER.search(line) and "matrix." not in line and not re.match(r"\s*-?\s*[\w-]+:\s*\[", line)], "line in the job")
    return steps + _scripts(source, files, block)


def _artifact_names(block, every=False):
    names, depth = [], None
    for line in block:
        if re.match(r"\s*(-\s*)?uses:\s*[\"']?actions/upload-artifact@", line):
            depth = _indent(line) + 2 * line.lstrip().startswith("-")
        elif depth is not None and line.strip() and _indent(line) < depth:
            depth = None
        elif depth is not None and _indent(line) > depth and (match := re.match(r"\s+name:\s*(.+)$", line)):
            names += [match[1].strip().strip("\"'")] if every or "runner.arch" not in match[1] else []
    return names


def _x64_lines(block, what):
    downloads = [line for line in block if DOWNLOAD.search(line) and WORD.search(line) and not is_comment(line)]
    left = [line for line in block if (WORD.search(line) or X86_WORD.search(line.replace("(x86)", ""))) and line not in downloads and not is_comment(line)]
    steps = []
    if downloads:
        steps.append(f"The job downloads {count(len(downloads), 'file')} for x64. Use the Arm64 version of anything that the app ships or links. A build tool can stay x64, because Windows on Arm emulates it.")
    if left:
        steps.append(f"Check the {count(len(left), what, what.replace('line', 'lines', 1))} that still {'mentions' if len(left) == 1 else 'mention'} x64 or x86.")
    return steps


def _scripts(source, files, block):
    """The project's own scripts that the job runs and that mention x64."""
    text, found = "\n".join(line for line in block if not is_comment(line)), []
    for path in files:
        name = path.rsplit("/", 1)[-1]
        if re.search(r"\.(ps1|bat|cmd|py|sh|spec|iss|nsi|[cm]?js|ts)$", name, re.I) and re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) \
                and source.sizes.get(path, 0) < 500_000 and WORD.search(source.read(path)):
            found.append(path)
    if not found:
        return []
    one = len(found) == 1
    return [f"Check {', '.join(found[:3])}{' and others' if len(found) > 3 else ''}. The job uses {'it' if one else 'them'}, and {'it mentions' if one else 'they mention'} x64."]


def _after_job(source, files, lines, name, new_name, block, copy):
    steps = _x64_lines(copy, "copied line") + _scripts(source, files, block)
    if any(GCC.search(re.sub(r"mingw-w64-clang-\S+", "", line)) and not is_comment(line) for line in copy):
        steps.append("The job uses GCC, which has no stable version for Windows Arm64. Build with Visual Studio or llvm-mingw instead.")
    same = _same_files(copy)
    if same:
        steps.append(f"Give the Arm64 download its own name. Another {same} would clash with the x64 file in the release.")
    for other, start, end in _blocks(lines):
        if other != name and _waits(lines[start:end], name):
            steps.append(f"The job {other} waits for {name}. Add {new_name} to its `needs`, and let it collect the new file.")
            break
    return steps


def _same_files(copy):
    """A file that goes to the release with a name that does not say Arm64."""
    inside = False
    for line in copy:
        inside = inside or bool(re.search(r"action-gh-release|upload-release-asset|release-action", line))
        match = re.search(r"gh release (?:upload|create)\s+(.+)", line)
        text = re.sub(r"\$\{\{.*?\}\}", "*", match[1] if match else line if inside else "")
        for name in re.findall(r"[^\s\"'/\\]+\.(?:exe|zip|msi|7z|msix)\b", text):
            if not ARM64.search(name) and name.strip("*").strip(".") not in ("exe", "zip", "msi", "7z", "msix"):
                return name
    return ""
