"""Build for Windows Arm64 in GitHub Actions: copy the Windows job, or its entry in a build matrix, as projects do by hand.

Workflows are read as text, so that the patch keeps their comments and layout. Anything written in a form that isn't
understood stops the suggestion.
"""

import difflib
import itertools
import json
import posixpath
import re

from .common import ARM64, IGNORED, THIRD_PARTY, X64_WORD, count, first_steps, line_of, manifest
from ..sources import OTHER_SYSTEM, WINDOWS_WORD

JOB = re.compile(r"^( +)([\"']?)([\w-]+)\2:[ \t]*(#.*)?$")
RUNNER = re.compile(r"\bwindows-(latest|20\d\d)(-vs\d+)?(?![\w-])")
ARM_RUNNER = "windows-11-arm"
BUILD = re.compile(r"\b(cmake|ninja|nmake|msbuild|dotnet (build|publish)|cargo|tauri|pyinstaller|nuitka|cx_freeze|briefcase|go build|goreleaser|wails|make|meson|xmake|scons"
                   r"|premake5?|qmake|flutter build|fastforge|setup\.py|iscc|makensis|electron-builder|electron-forge|build[\w-]*\.(ps1|bat|cmd|py|sh)|(npm|yarn|pnpm|bun)( run)? [\w:-]*(build|dist|make|package)[\w:-]*)\b", re.I)
RELEASES = re.compile(r"action-gh-release|gh release upload|upload-release|release-action|tauri-action", re.I)
# A second run of these would publish the same version again, or move what the first one published.
PUBLISHES = re.compile(r"\b(cargo|npm|yarn|pnpm|bun|vsce|ovsx|uv|poetry|flit|hatch) publish|publish-(module|psresource)|nuget(\.exe)?[\"']? push|twine upload|pypi-publish|winget-?create|winget-releaser|choco push"
                       r"|\bgit( -\S+( [^\s-]\S*)?)* push\b|\bgit( -C \S+)? tag[ \t]+(-[afsm]\b|[\"'$\w])|git-auto-commit|add-and-commit|github-push-action|github-tag-action|create-tag|gh release (create|edit|delete)|gh api\b.*/releases\b.*\s-(X|f|F|-method)\b"
                       r"|create-release@|github-pages-deploy|create-pull-request|gh pr create|automatic-releases|semantic-release|vpk upload|deploy-pages|actions-gh-pages|pages deploy|webhook|butler push|docker push|aws s3 (cp|mv|sync)\s+(?!s3:)\S+\s+[\"']?s3:|az storage blob upload|\b(rsync|scp|sftp)\b.*@\S+:", re.I)
DRY = re.compile(r"dry[-_]?run[\"']?\s*[:=]\s*[\"']?true|--dry-run|--snapshot", re.I)
CHANGES = re.compile(r"GITHUB_(ENV|OUTPUT|PATH)|set-content|add-content|out-file|\.save\(|sed -i", re.I)
MAKES = re.compile(r"build|package|release|publish|deploy|dist|installer|windows", re.I)
OTHER = re.compile(r"android|apk\b|\bios\b|winget|choco", re.I)
REPORT = re.compile(r"test|result|coverage|report|\blogs?\b|sbom|dump", re.I)
TRIES = re.compile(r"test|lint|check|docs|clippy|fmt|autofix|codeql|smoke|bench", re.I)
WORD = re.compile(X64_WORD.replace("(?<![a-z0-9])", "(?<![a-z0-9$])").replace("|x86|win32|i686", "|x86-64") + r"(?!_msvc\d+_arm64)", re.I)
X86_WORD = re.compile(r"(?<![a-z0-9$])(x86|win32|i686|ia32)(?![a-z0-9]|[_-]64)", re.I)
DOWNLOAD = re.compile(r"://|(?<!\w)(curl|wget|invoke-webrequest|iwr|downloadfile|gh release download)\b", re.I)
GCC = re.compile(r"windows-gnu\b|win64_mingw|(?<!llvm[-_])mingw(?!-w64-clang|32-clang)", re.I)
# The MSYS2 environment, its packages and its folder. Each has an Arm64 counterpart.
MSYS = re.compile(r"mingw-w64-\S+|\bmsystem:\s*\S+|\bmsystem-\w+|/(ucrt64|mingw64|clang64)(?=/)|\bmingw32-make\b", re.I)
# Names that something else defines, or that a script gives to its own variables. Only their values are for a processor.
OTHER_FILE = re.compile(r"(?<![\w.-])[\w.-]*(?<![a-z])(?:linux|darwin|macos|mac|osx|android)(?![a-z])[\w.-]*", re.I)
NAME = re.compile(r"(?<![a-z])-?T?host=x64|-f ?win64\b|\S+://\S+|\$\{?(?:env:)?\w+\}?|%\w+%|\b(?:needs|secrets|vars|inputs|env|steps|matrix|github)\.[\w.-]+|(?<![\w-])[\w-]+(?=\s?=(?!=))|(?-i:[/-]D ?\w+)|(?<!\w)_WIN64\b", re.I)
KEY = re.compile(r"^\s*(?:- +)?[\w-]+(?=:(?:\s|$))")
# Values with a known Arm64 counterpart. Anything else that says x64 is the name of a file or folder.
KNOWN = [(re.compile(pattern, re.I), replacement) for pattern, replacement in (
    (r"([\"'])Visual Studio 1[0-7] 20\d\d Win64\1", r"\1Visual Studio 18 2026\1 -A ARM64"),
    (r"(-A[ =]?[\"']?)x64\b", r"\1ARM64"), (r"(GENERATOR_PLATFORM=[\"']?)x64\b", r"\1ARM64"), (r"(\bPlatform[=:][ ]?[\"']?)x64\b", r"\1ARM64"),
    # vcpkg has these only for x64.
    (r"(triplet\S*?[ =:]+[\"']?|:|installed[\\/])x64-windows(-static-md)?-release\b", r"\1arm64-windows\2"),
    (r"^(\s*host:\s*[\"']?)windows(?=[\"']?\s*(#.*)?$)", r"\1windows_arm64"), (r"(VC\.Tools\.)x86\.x64\b", r"\1ARM64"), (r"x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc"), (r"\bvcvars64\.bat", "vcvarsarm64.bat"), (r"(vcvarsall(?:\.bat)?[\"']?\s+)(x64|amd64|x86_amd64)\b", r"\1arm64"),
    (r"(win64_msvc\d+)_64\b", r"\1_arm64"), (r"(\bmsystem:\s*[\"']?)(UCRT64|MINGW64|CLANG64)\b", r"\1CLANGARM64"), (r"mingw-w64-(ucrt-|clang-)?x86_64-", "mingw-w64-clang-aarch64-"),
    (r"(msys64[\\/])(ucrt64|mingw64|clang64)\b", r"\1clangarm64"), (r"(?<![\w-])/(ucrt64|mingw64|clang64)(?=/)", "/clangarm64"), (r"((?<![a-z])(?:release|debug))64(?![\w])", r"\1ARM64"), (r"(?<![a-z0-9$])win64(?![a-z0-9_])", "win-arm64"))]
# GitHub's Windows Arm64 machine has only Visual Studio 2026. A command that fails to find 2022 does not always stop the job.
MACHINE = [(re.compile(pattern, re.I), replacement) for pattern, replacement in (
    (r"Program Files(?: \(x86\))?([\\/]+Microsoft Visual Studio[\\/]+)20\d\d(?=[\\/])", r"Program Files\g<1>18"),
    (r"Visual Studio 1[4-7]( 20\d\d)?", lambda match: "Visual Studio 18" + (" 2026" if match[1] else "")))]
OLD_RANGE = re.compile(r"\[1[4-7](\.\d+)*\s*,|\bvs-?version:\s*[\"']?(20[01]\d|202[0-5]|1[4-7])\b", re.I)
PROMPT = re.compile(r"\s*(?:-\s*)?uses:\s*[\"']?(ilammy/msvc-dev-cmd|egor-tensin/vs-shell|seanmiddleditch/gha-setup-vsdevenv|TheMrMilchmann/setup-msvc-dev)@", re.I)
NINJA = re.compile(r"\bmeson (setup|build)|-G[ =]?[\"']?(Ninja|MinGW|Unix)|CMAKE_GENERATOR\S*[:= ]+[\"']?(Ninja|MinGW|Unix)", re.I)
COMPILER = re.compile(r"vcvars|vsdevcmd|vs-?dev|msvc-dev|vs-shell|clang|msys2|\bCC\b|C(XX)?_COMPILER|TOOLCHAIN_FILE[=:]\s*(?!\S*vcpkg\.cmake)|--?preset|--vsenv", re.I)
TOOLS = (("setup-ruby", "The job sets up Ruby. Ruby for Windows Arm64 starts at version 3.4."),
         ("flutter-action", "Flutter has no ready-made download for Windows Arm64. Clone version 3.44 or later from GitHub instead of using this action, and check that `dart --version` says windows_arm64. Otherwise the job builds an x64 app without an error."),
         ("setup-msys2", "MSYS2 needs its CLANGARM64 packages. Check that each one exists."),
         ("install-qt-action", "Qt has Windows Arm64 builds from version 6.8."), ("aqt ", "Qt has Windows Arm64 builds from version 6.8. Use `windows_arm64` as the host for aqt."),
         ("gvsbuild", "gvsbuild can't build GTK for Arm64. MSYS2 has GTK for it, in its CLANGARM64 packages."))
QT = (6, 8)
NODE = 20
GO_BUILD = re.compile(r"\bgo(\.exe)? build\b|\bgoreleaser\b|\bwails3? build\b", re.I)
NODE_NAMES = {"dubnium": 10, "erbium": 12, "fermium": 14, "gallium": 16, "hydrogen": 18}
OWN_FILE = re.compile(r"[\w.+-]+\.(slnx?|\w+proj|pubxml|iss|nsi|wxs|ps1|bat|cmd|sh|py|spec|json|cmake|props|targets|ya?ml|toml|xml|ini|txt)\b", re.I)
# A step that should run once for the whole release. On a second machine it would do the same thing again.
ONCE = re.compile(r"publish|deploy|announce|notif|sentry|\bonce\b|\b(make|create|draft|new)[-_ ]+(a )?release|release[-_ ]?notes|\bupload(?!-artifact|\w* \w*\s*artifact)", re.I)
# `dotnet publish` only builds, and its folder often has the same name.
ONLY_BUILDS = re.compile(r"^\s*(-\s+)?name:(?!.*\b(to|store|upload)\b).*\n(?=(.*\n)*.*dotnet publish)|dotnet publish|-p(ublish)?[ =]never|[/-]p(roperty)?:Publish\w+|(-o|--output|path:)[ =]*\S*publish\S*|[\\/]publish\b(?!\.(?:ps1|sh|bat|cmd|py|js)\b|[\\/]\S*\.(?:ps1|sh|bat|cmd|py|js)\b)|\bpublish[\\/](?!\S*\.(?:ps1|sh|bat|cmd|py|js)\b)", re.I | re.M)
# What a release holds. Update feeds and lists of hashes count too, because apps that are already installed read them.
PACKAGE = re.compile(r"[^\s\"'`/\\,|]+\.(?:exe|zip|msi|7z|msix|msixbundle|appx|appxbundle|appinstaller|nupkg|pdb|whl|vsix|blockmap|asc|minisig|md5|msixupload|appxupload|tar\.\w+|tgz|sha\d+|txt|ya?ml|json|sig)\b|(?-i:(?<=[/\\\s])RELEASES\b)|SHA\d+SUMS", re.I)
FLUTTER = (3, 44)
PYTHON = 11
# A command that installs something and reports a failure with its exit code. Chocolatey also uses other codes when it succeeds.
INSTALLS = re.compile(r"(?!.*\bnuget add\b)\s*(?:&\s*)?(?:(?:python[\d.]*|py)(?:\.exe)?(?: -[\d.]+)? -m )?(?:pip3?|uv|npm|pnpm|yarn|vcpkg|conan|gem|dotnet|cargo)(?:\.exe|\.cmd)?\s(?:[^|;&]*\s)?(?:install|ci|sync|restore|add)\b[^|;&]*$", re.I)
# GitHub stops a job that uses these before its first step.
OFF = re.compile(r"\buses:\s*[\"']?(actions/(?:upload|download)-artifact@v[1-3])(?![\w-])")
SIGNS = re.compile(r"\bsigntool\b.*\bsign\b|trusted-signing|submit-signing-request|azuresigntool|code-?sign", re.I)
# What makes an app, and not only a library or its tests.
APP = re.compile(r"dotnet publish|msbuild|iscc|makensis|vpk pack|\bwix\b|candle|compress-archive|\b7z\b|createdump|build[\w-]*\.(ps1|bat|cmd|py|sh)", re.I)
TOOLSET = re.compile(r"<PlatformToolset>\s*(v14[0-4]\w*)\s*<", re.I)
# The commit of v0.5.1. A tag can move, and a copied job may hold secrets.
CHECK = "kim-fung/portwright@25b80d48aa161cf9927598d4afe0d87666c3c9ed # v0.5.1"
SEVERAL = re.compile(r"^(dist|out|output|releases?|artifacts?|packages?|installers?|signed|upload|target|bin|build)$|setup|install|test|result|report|symbols|\bpdbs?\b|packages?$|\blogs?\b|\bmsi\b|nuget", re.I)
# Tools that make a Windows app on another system.
CROSS = re.compile(r"\bpynsist\b|mingw|\bmakensis\b|\bwine(64)?\b|pc-windows-|--platform[= ]win32|\belectron-builder\b[^\n]*\s(--win(dows)?|-w)\b|\bpackaging/win[\w./-]*", re.I)
TELLS = re.compile(r"notif|announce|discord|slack|telegram", re.I)
WINDOWS_SIGNS = re.compile(r"signtool\b|trusted-signing|submit-signing-request", re.I)
ANCHOR = r"[^\s&,\[\]{}]+"
OTHER_SERVICE = re.compile(r"^(\.?appveyor\.ya?ml|\.gitlab-ci\.ya?ml|azure-pipelines[\w.-]*\.ya?ml|\.cirrus\.ya?ml|\.circleci/config\.ya?ml|Jenkinsfile)$", re.I)
WINDOWS_SCRIPT = re.compile(r"^(?!.*(test|setup|install|dep(s|end)|upload|sign))(.*/)?([^/]*(?<![a-z])win(dows|32|64)?(?![a-z])[^/]*\.(bat|cmd|ps1|sh)|Dockerfile[.-]win(dows|32|64)?)$", re.I)
FREEZERS = re.compile(r"\b(pyinstaller|nuitka|cx_freeze|briefcase)\b", re.I)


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
    return bool(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.sub(r"\s#.*", "", "\n".join(_code(block[slice(*_region(block, "needs"))]))).partition(":")[2]))


def _downloading(line):
    """True when the line only gets a file. A build command can hold an address too, such as that of a package feed."""
    return bool(DOWNLOAD.search(line)) and not BUILD.search(re.sub(r"\S+://\S+", "", line))


def _x86(text, electron=False):
    """True for a 32-bit build. Electron calls every Windows win32, so there it says nothing about the processor."""
    return any(not electron or match[0] != "win32" for match in X86_WORD.finditer(text.replace("(x86)", "")))


def _node_names(block):
    """True when one key of the matrix says `darwin` for a Mac and `win32` for Windows. Those are the names that Node.js and Python use, whatever the processor."""
    names = {}
    for first, last in _matrix(block)[2].values():
        for line in _code(block[first:last]):
            for key, value in re.findall(r"([\w-]+)[\"']?:\s*(\[[^\]]*\]|[\"']?[\w-]+)", line):
                names.setdefault(key, set()).update(re.findall(r"(?<![\w-])(?:win32|darwin)(?![\w-])", value))
    return {"win32", "darwin"} in names.values()


def _list(value):
    return value if isinstance(value, list) else []


def _x64_preset(source, files, lines, block):
    """The CMake preset of the job that is fixed to x64, as (name, path, line number), when the project has none for Arm64."""
    code = [line for line in [*(line for _, line in _shared(lines)), *_code(block)] if line.strip()]
    if not any(re.search("preset", line, re.I) for line in code):
        return None
    presets, pending, seen = {}, [path for path in files if re.search(r"(^|/)CMake(User)?Presets\.json$", path) and not THIRD_PARTY.search(path)], set()
    while pending:
        path = pending.pop()
        try:
            content = json.loads(source.read(path)) if path in files and path not in seen else None
        except ValueError:
            content = None
        seen.add(path)
        if not isinstance(content, dict):
            continue
        pending += [posixpath.normpath(posixpath.join(posixpath.dirname(path), name)) for name in _list(content.get("include")) if isinstance(name, str)]
        for kind in ("configurePresets", "buildPresets", "packagePresets", "testPresets", "workflowPresets"):
            for item in _list(content.get(kind)):
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    presets[kind, item["name"]] = path, item

    def chain(kind, name, known):
        """The preset and everything that it takes its settings from, nearest first. `known` holds those that were already there."""
        if not isinstance(name, str) or (kind, name) not in presets or (kind, name) in known:
            return
        known.add((kind, name))
        path, item = presets[kind, name]
        yield path, item
        above = item.get("inherits")
        for other in [above] if isinstance(above, str) else _list(above):
            yield from chain(kind, other, known)
        if isinstance(item.get("configurePreset"), str):
            yield from chain("configurePresets", item["configurePreset"], known)
        for step in _list(item.get("steps")):
            if isinstance(step, dict):
                yield from chain(f"{step.get('type')}Presets", step.get("name"), known)

    def processor(kind, name):
        """What the nearest setting for the processor says, and where."""
        for path, item in chain(kind, name, set()):
            architecture, variables = item.get("architecture"), item.get("cacheVariables")
            # With `external`, CMake leaves the choice to the developer prompt.
            given = None if isinstance(architecture, dict) and architecture.get("strategy") == "external" else architecture.get("value") if isinstance(architecture, dict) else architecture
            variables = variables if isinstance(variables, dict) else {}
            for value in (given, *(variables.get(key) for key in ("VCPKG_TARGET_TRIPLET", "CMAKE_GENERATOR_PLATFORM"))):
                value = value.get("value") if isinstance(value, dict) else value
                match = re.match(r"(x64|arm64)(?=-windows|$)", value, re.I) if isinstance(value, str) else None
                if match:
                    return match[1].lower(), path, line_of(source.read(path), f'"{value}"')
        return None

    found = {key: processor(*key) for key in presets}
    if any(item and item[0] == "arm64" for item in found.values()):
        return None
    for part in ([line for line in code if re.search("preset", line, re.I)], code):
        names = [key for key in presets if re.search(rf"(?<![\w.-]){re.escape(key[1])}(?![\w.-])", "\n".join(part))]
        if names:
            return next(((key[1], *found[key][1:]) for key in names if found[key]), None)
    return None


def _held_up(block, name) -> bool:
    """True when the job can only run after every build in the job `name` went well."""
    needs, condition = ("\n".join(_code(block[slice(*_region(block, key))])) for key in ("needs", "if"))
    if not re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", needs.partition(":")[2]):
        return False
    return not re.search(r"always\(\)|(?<!!)failure\(\)|!\s*cancelled\(\)", condition) or bool(re.search(rf"\bneeds(\.|\[['\"]){re.escape(name)}(?![\w-])", condition))


def _only_tells(lines, block, name) -> bool:
    """True when the job only sends a message, and no other job waits for it."""
    return bool(TELLS.search(name)) and not RELEASES.search("\n".join(block)) and not re.search(r"\bgh\s|actions/|\bnpm publish", "\n".join(block)) and not any(_waits(lines[a:b], name) for _, a, b in _blocks(lines))


def _own_list(block) -> bool:
    """True when the job has a list of machines or processors of its own, with x64 Windows and without Arm64 Windows."""
    text = "\n".join(_code(block))
    return "matrix." in _value(block, "runs-on") and not re.search(r"windows-\d+(-\w+)?-arm\b", text) \
        and any(WORD.search("\n".join(block[a:b])) for a, b, _ in _entries(block, RUNNER))


def _entry_risks(lines, block, name):
    """What a new entry in the build matrix can do to the release."""
    steps = []
    for a, b in _steps(block):
        step = "\n".join(_code(block[a:b]))
        # Signing for a Mac is no concern here.
        if SIGNS.search(step) and "matrix." in step and (WINDOWS_SIGNS.search(step) or not re.search(r"\bapple|macos|darwin|keychain|developer id|find-identity", step, re.I)):
            steps.append(f"The step `{_title(block[a:b])}` signs, and depends on the values in the list. Make sure that it runs for the new entry too, or the release can get an unsigned Arm64 app.")
            break
    own = [other for other, a, b in _blocks(lines) if other != name and _waits(lines[a:b], name) and _own_list(lines[a:b])]
    if own:
        steps.append(f"The {'job' if len(own) == 1 else 'jobs'} {', '.join(own[:4])} {'has a list' if len(own) == 1 else 'have lists'} of {'its' if len(own) == 1 else 'their'} own with x64 Windows. Add Windows Arm64 there too, or the release can come without it.")
    return steps


def _own_anchors(lines, new):
    """The copied job with names of its own for the YAML anchors that it defines. Later parts of the workflow keep using those of the first job."""
    # In a script, a line can start with `&` too. There it runs a command.
    place = r"^(\s*(?:-\s+|(?:-\s+)?[\"']?[\w-]+[\"']?:\s+)"
    anchor = re.compile(place + rf")&({ANCHOR})(?=\s|$)")
    names = {match[2] for line in _code(new) if (match := anchor.match(line))}
    text = "\n".join(lines)
    if any(re.search(rf"[&*]{re.escape(name)}_arm64(?=[\s,\[\]{{}}]|$)", text) for name in names):
        return new
    for name in names:
        new = [line if _comment(line) else re.sub(rf"{place}[&*]){re.escape(name)}(?=\s|$)", rf"\g<1>{name}_arm64", line) for line in new]
    return new


def _downloads(block):
    """Names of x64 files that the job downloads, with and without their extension."""
    names = set()
    for line in _code(block):
        if DOWNLOAD.search(line) and (_downloading(line) or re.search(r"curl|wget|invoke-webrequest|iwr", line, re.I)):
            for name in re.findall(r"[\w.+-]+", line):
                if WORD.search(name) and "." in name:
                    names.add(name.lower())
                    folder = re.sub(r"\.(zip|7z|exe|msi|tar\.\w+|tgz)$", "", name.lower())
                    if not WORD.fullmatch(folder):
                        names.add(folder)
    return names


def _convert(line, kept=()):
    """One line of the job, for Arm64. `kept` holds names of downloaded files, which may have no Arm64 version."""
    if _comment(line) or _downloading(line) or GCC.search(MSYS.sub("", line)) or re.match(r"\s*(-\s+)?(uses|id|needs):", line) \
            or re.match(r"\s*(-\s+)?if:", line) and re.search(r"\b(needs|inputs|vars|github)\.", line):
        return line
    names = []

    def keep(match):
        if not WORD.search(match[0]):
            return match[0]
        names.append(match[0])
        return f"\0{len(names) - 1}\0"

    line = KNOWN[0][0].sub(KNOWN[0][1], line)
    line = OTHER_FILE.sub(keep, line)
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
    if re.match(rf"\s*(-\s+)?[\"']?{key}[\"']?:\s*\{{(?!\{{)", line):
        return re.sub(r"(\b(?:group|name):\s*)((?:\$\{\{.*?\}\}|[^,{}])*(?:\}\}|[^,{}\s]))", lambda match: match[0] if ARM64.search(match[2]) else match[1] + _apart(match[2], extra), line, count=1)
    if re.match(rf"\s*(-\s+)?[\"']?{key}[\"']?:\s*([*&!\[]|[|>][-+]?\s*$)", line):
        raise ValueError(f"`{line.strip()[:60]}` is written in a way that Portwright can't change safely.")
    match = re.match(rf"(\s*(?:-\s+)?[\"']?{key}[\"']?:\s*)(\"[^\"]+\"|'[^']+'|[^\s\"'#|>].*?)(\s*(?:\s#.*)?)$", line)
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
        if uses is None:
            continue
        chosen = next((number for number in range(first, last) if re.search(r"\barch:", lines[number]) and not _comment(lines[number])), None)
        if chosen is not None:
            # The action also accepts names that have no counterpart, such as win64.
            lines[chosen] = re.sub(r"(\barch:\s*[\"']?)(win-arm64|aarch64|ARM64)\b", r"\1arm64", lines[chosen])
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


def _runtime(source, report, new, block, how):
    """A .NET project can name win-x64 itself. Then the commands of the job have to ask for win-arm64, or the build is x64 without an error."""
    path = (report.get("app") or {}).get("app", "")
    if not path.lower().endswith("proj"):
        return new, None
    fixed = next((number for number, line in enumerate(source.read(path).splitlines(), 1) if re.search(r"<RuntimeIdentifier>\s*win-x64\s*<", line, re.I)), None)
    if fixed is None or re.search(r"RuntimeIdentifier|\bdotnet\b[^\n]*\s(-r|--runtime|--arch|-a)\b", "\n".join(_code(block))):
        return new, None
    command = re.compile(r"(\bdotnet(?:\.exe)? (?:restore|build|publish|test))(?![\w-])")
    if how != "job" or not any(command.search(line) for line in _code(new)):
        return new, f"{path}, line {fixed}, sets the runtime to win-x64, so the job builds an x64 app even on an Arm64 machine. Pass `-p:RuntimeIdentifier=win-arm64` to the `dotnet` commands of the Arm64 build."
    new = [line if _comment(line) or re.match(r"\s*(-\s+)?name:", line) else command.sub(r"\1 -p:RuntimeIdentifier=win-arm64", line) for line in new]
    return new, f"{path}, line {fixed}, sets the runtime to win-x64. The copy asks for win-arm64 in its `dotnet` commands instead."


def _stopping(block, lines):
    """PowerShell goes on when a command such as `pip install` fails and another one follows. The job then builds an app without its packages."""
    shells = [line.split(":", 1)[1].strip() for line in _code([*lines[:next(number for number, line in enumerate(lines) if re.match(r"jobs:", line))], *block[slice(*_region(block, "defaults"))]]) if re.match(r"\s*shell:", line)]
    block, found = list(block), []
    for first, last in reversed(_steps(block)):
        step = block[first:last]
        run = next((number for number, line in enumerate(step) if re.match(r"\s*(-\s+)?run:\s*\|[+-]?\s*$", line)), None)
        shell = _value(step, "shell") or (shells[-1] if shells else "pwsh")
        if run is None or shell.strip("\"'") not in ("pwsh", "powershell"):
            continue
        end = _end(step, run, len(step), _indent(step[run]) + (2 if step[run].lstrip().startswith("- ") else 0))
        commands = [line for line in step[run + 1:end] if line.strip() and not _comment(line)]
        if len(commands) < 2 or any("LASTEXITCODE" in line or "PSNativeCommand" in line or "$?" in line or re.search(r"@[\"']\s*$", line) for line in commands):
            continue
        # A command that goes on in the next line can't be followed by another one.
        places = [number for number in range(run + 1, end) if INSTALLS.match(step[number]) and not step[number].rstrip().endswith(("`", ",", "(", "{")) and not step[number - 1].rstrip().endswith("`") and step[number] is not commands[-1]
                  and not next((line for line in step[number + 1:end] if line.strip() and not _comment(line)), "").lstrip().startswith(("|", "&&"))]
        for number in reversed(places):
            block.insert(first + number + 1, " " * _indent(step[number]) + "if ($LASTEXITCODE) { exit $LASTEXITCODE }")
        if not places:
            continue
        found.insert(0, _title(step))
    return block, found and f"The copy stops when an installation in {', '.join(f'`{title}`' for title in found[:3])} fails. Without that, PowerShell goes on, and the job can finish with an app that lacks its packages."


def _old_python(line):
    """The Python version in this line, when it is too old for Windows Arm64."""
    match = re.match(r"\s*python-version:\s*[\"']?3\.(\d+)(\.\d+)?[\"']?\s*(#.*)?$", line)
    return match if match and int(match[1]) < PYTHON else None


def _new_python(lines):
    return [re.sub(r"(python-version:\s*).*$", rf"\g<1>'3.{PYTHON}'", line) if _old_python(line) else line for line in lines]


def _python(block, how):
    code = _code(block)
    if not any("actions/setup-python" in line for line in code):
        return []
    given = next((line.split(":", 1)[1].strip().strip("\"'") for line in code if re.match(r"\s*python-version:\s*\S", line)), "")
    if how == "job" and given == f"3.{PYTHON}":
        return [f"The copy uses Python 3.{PYTHON}, the oldest version for Windows Arm64. Check that your packages work with it."]
    number = re.match(r"3\.(\d+)", given)
    return [] if number and int(number[1]) >= PYTHON else [f"The job sets up Python. Python for Windows Arm64 starts at version 3.{PYTHON}."]


def _old_qt(lines, block):
    """What to do when the job installs a version of Qt that has no files for Windows Arm64."""
    for first, last in _steps(block):
        step = _code(block[first:last])
        if not any("install-qt-action@" in line for line in step):
            continue
        given = _plain(_value(step, "version"))
        variable = re.fullmatch(r"\$\{\{\s*env\.([\w-]+)\s*\}\}", given)
        if variable:
            given = _plain(_value(_code(lines), re.escape(variable[1])))
        number = re.match(r"(\d+)\.(\d+)", given)
        if number and (int(number[1]), int(number[2])) < QT:
            return (f"The job installs Qt {given}, which has no files for Windows Arm64. Those start at Qt {QT[0]}.{QT[1]}. "
                    + ("Moving from Qt 5 to Qt 6 can need changes in the code, so find out first if the app builds with Qt 6." if number[1] == "5" else "Use a newer version for Arm64."))
        mingw = next((match[0] for line in step if (match := re.search(r"\bwin64_(llvm_)?mingw\b", line))), None)
        if mingw:
            return (f"The job installs Qt for MinGW (`{mingw}`). Qt's own files for Windows Arm64 are only for Visual Studio. "
                    "Use `win64_msvc2022_arm64` and build with Visual Studio, or take Qt from MSYS2's CLANGARM64 packages.")
    return None


def _node_version(text):
    """The first part of a Node.js version, such as 18 in `v18.17.0`, `^18.2` and `lts/hydrogen`. None when it isn't clear or can be a newer one too."""
    text = text.strip().strip("\"'").lower()
    number = re.fullmatch(r"[v^~=]*(\d+)(\.(\d+|x|\*))*", text)
    return int(number[1]) if number else NODE_NAMES.get(text.removeprefix("lts/"))


def _node_file(source, path):
    """The Node.js version that a file such as .nvmrc, .tool-versions or package.json asks for."""
    path = path.replace("\\", "/").removeprefix("./")
    if path not in source.files:
        return ""
    if path.endswith("package.json"):
        found = manifest(source, path)
        return next((str(found[key]["node"]) for key in ("volta", "engines") if isinstance(found.get(key), dict) and "node" in found[key]), "")
    line = next((line for line in source.read(path).splitlines() if re.match(r"\s*(nodejs|node)\s", line) or not path.endswith(".tool-versions") and line.strip() and not _comment(line)), "")
    return re.sub(r"^\s*(nodejs|node)\s+|\s#.*$", "", line)


def _old_node(source, lines, block):
    """What to do when the job installs a version of Node.js that has no files for Windows Arm64."""
    for first, last in _steps(block):
        step, path = _code(block[first:last]), None
        if any("actions/setup-node@" in line for line in step):
            given = _plain(_value(step, "node-version"))
            variable = re.fullmatch(r"\$\{\{\s*env\.([\w-]+)\s*\}\}", given)
            given = _plain(_value(_code(lines), re.escape(variable[1]))) if variable else given
            path = None if given else _plain(_value(step, "node-version-file"))
        elif any(re.search(r"\b(nvm|fnm) (install|use)\s*$", line) for line in step):
            given, path = "", ".nvmrc"
        else:
            continue
        number = _node_version(_node_file(source, path) if path else given)
        if number and number < NODE:
            return [f"The job installs Node.js {number}{f' because of {path}' if path else ''}, which has no files for Windows Arm64. Those start at version {NODE}. Use a newer one for Arm64."]
    return []


def _env(lines, name):
    """A variable under `env` in these lines of a step, a job or a whole workflow. Empty when it isn't there."""
    lines, inside = [line for line in _code(lines) if line.strip()], False
    depth = min(map(_indent, lines), default=0)
    for line in lines:
        if _indent(line) == depth:
            inside = re.match(r"\s*env:\s*(\{|#|$)", line)
        if inside and (match := re.search(rf"(?:^\s*|[{{,]\s*)[\"']?{name}[\"']?:\s*[\"']?(\$\{{\{{.*?\}}\}}|[^\s,}}#]+)", line)):
            return _plain(match[1])
    return ""


def _cgo(lines, block, new):
    """The values of CGO_ENABLED in the steps that build. A step counts for more than its job, and a job for more than the workflow."""
    steps = [_code(block[first:last]) for first, last in _steps(block)]
    shared, found = _env(block[1:], "CGO_ENABLED") or _env(lines, "CGO_ENABLED"), []
    for step in steps:
        text = "\n".join(step)
        here = re.findall(r"CGO_ENABLED\s*=\s*[\"']?(\d)", text)
        if here and re.search(r"GITHUB_ENV|\bgo env -w\b", text):
            shared = here[-1]
        own = _env([step[0].replace("-", " ", 1), *step[1:]], "CGO_ENABLED") if step else ""
        found.append((bool(GO_BUILD.search(text)), here or [own or shared]))
    # A script can build too. Then any step that says something counts.
    values = [value for builds, here in found if builds for value in here] or [value for _, here in found for value in here if value] or [shared]
    matrix, numbers = "\n".join(_code(new)), set()
    for value in values:
        name = re.search(r"\bmatrix\.([\w-]+)", value)
        numbers.update(name and re.findall(rf"(?<![\w-]){re.escape(name[1])}[\"']?:\s*[\"']?(\d)", matrix) or [value])
    return numbers


def _c_compiler(lines, block, new, report):
    """What to do when a Go app contains C code, and the job brings no compiler for it."""
    text = "\n".join(_code([*block, *new]))
    found = next((item for item in report["findings"] if item["code"] == "cgo"), None)
    if not found or re.search(r"llvm-mingw|clangarm64|\bzig\b", text, re.I):
        return []
    if _cgo(lines, block, new) == {"0"}:
        return []
    return [f"Go needs a C compiler for Windows Arm64 here, because of {found['evidence'][0]['path']}. GCC on GitHub's Windows machines only makes x64 programs. "
            "Install llvm-mingw in the Arm64 build, and set `CC` to its `aarch64-w64-mingw32-clang`."]


def _toolset(source, files, block, how):
    """Visual Studio projects that ask for build tools that GitHub's Arm64 machine doesn't have."""
    text = "\n".join(_code(block))
    scripts = [path for path in files if re.search(r"\.(bat|cmd|ps1|py)$", path, re.I) and re.search(rf"(?<![\w.-]){re.escape(path.rsplit('/', 1)[-1])}(?![\w-])", text)]
    if how == "entry" or not re.search(r"\bmsbuild\b|\bdevenv\b", text + "".join(source.read(path) for path in scripts if source.sizes.get(path, 0) < 500_000), re.I) or re.search(r"PlatformToolset[=:]", text):
        return []
    for path in files:
        if path.lower().endswith((".vcxproj", ".props")) and source.sizes.get(path, 0) < 2_000_000 and (match := TOOLSET.search(source.read(path))):
            return [f"{path} asks for the build tools {match[1]}. GitHub's Windows Arm64 machine only has v145. Add `/p:PlatformToolset=v145` to the MSBuild command, or the build stops with error MSB8020."]
    return []


def _with_flutter(block):
    """Flutter has no ready-made download for Windows Arm64, so its setup action fails there. Clone the same version instead, as LocalSend does."""
    block, notes = list(block), []
    for first, last in reversed(_steps(block)):
        step = block[first:last]
        text = "\n".join(_code(step))
        if not re.search(r"\buses:\s*[\"']?subosito/flutter-action@", text):
            continue
        version = (_value(step, "flutter-version") or _value(step, "channel") or "stable").strip("\"'")
        name = _value(step, r"(?:-\s+)?id")
        if "flutter-version-file" in text or "with: {" in text or name and f"steps.{name}." in "\n".join(block) or not re.fullmatch(r"[\w.-]+|\$\{\{\s*[\w.-]+\s*\}\}", version):
            continue
        if re.search(r"(^|\.)x$|^any$", version):
            version = "stable"
        elif (number := re.match(r"(\d+)\.(\d+)", version)) and (int(number[1]), int(number[2])) < FLUTTER:
            notes.append(f"The job uses Flutter {version}, which has no Arm64 tools for Windows. Update it to {FLUTTER[0]}.{FLUTTER[1]} or later first.")
        depth = " " * _indent(step[0])
        condition = next((line.strip().removeprefix("- ") for line in _code(step) if re.match(r"\s*(-\s+)?if:", line)), None)
        if condition and re.search(r"(?m)^\s*(?:-\s+)?if:.*\n( *)(?![\w-]+:(\s|$))\S", text):
            # The condition goes on in the next line.
            continue
        block[first:last] = [f"{depth}- name: Set up Flutter for Arm64", *([f"{depth}  {condition}"] if condition else []), f"{depth}  shell: pwsh", f"{depth}  run: |", *(f"{depth}    {line}" for line in (
            f'git clone --depth 1 --branch "{version}" https://github.com/flutter/flutter.git "$env:RUNNER_TEMP\\flutter"',
            '"$env:RUNNER_TEMP\\flutter\\bin" >> $env:GITHUB_PATH',
            '$dart = & "$env:RUNNER_TEMP\\flutter\\bin\\dart.bat" --version 2>&1 | Out-String',
            "if ($dart -notmatch 'windows_arm64') { throw \"This version of Flutter has no Arm64 tools: $dart\" }"))]
    return block, notes


def _named_apart(block):
    """Give artifacts of the copied job their own names, because two jobs cannot upload the same one."""
    block, own = list(block), _own(block)
    made = _uploaded(block)
    for first, last in reversed(_steps(block)):
        text = "\n".join(_code(block[first:last]))
        if "actions/upload-artifact@" not in text and not ("actions/download-artifact@" in text and _artifact(block[first:last]) in made):
            continue
        given = next((number for number in range(first, last) if re.match(r"\s*with:", block[number])), None)
        if given is None:
            continue
        if "{" in block[given]:
            if not re.search(r"\bname:", block[given]):
                block[given] = block[given].replace("{", "{ name: artifact-arm64,", 1)
                continue
            block[given] = re.sub(r"(\bname:\s*)((?:\$\{\{.*?\}\}|[^,{}])*(?:\}\}|[^,{}\s]))", lambda match: match[0] if _depends(match[2], own) else match[1] + _apart(match[2]), block[given], count=1)
            continue
        name = next((number for number in range(given + 1, last) if re.match(r"\s*[\"']?name[\"']?:", block[number]) and _indent(block[number]) > _indent(block[given])), None)
        if name is None:
            inner = next((line for line in block[given + 1:last] if line.strip() and not _comment(line)), "")
            block.insert(given + 1, " " * _indent(inner) + "name: artifact-arm64")
        elif not _depends(block[name], own):
            block[name] = _own_value(block[name], "name")
    return block


def _goes_on(step, number):
    """Whether a value continues on the next line."""
    after = next((line for line in step[number + 1:] if line.strip() and not _comment(line)), "")
    return _indent(after) > _indent(step[number]) + (2 if step[number].lstrip().startswith("- ") else 0)


def _app(step):
    """The one app that a step saves: a ZIP, an EXE or a folder. Empty when that isn't clear."""
    given = next((number for number, line in enumerate(step) if re.match(r"\s*with:\s*(#.*)?$", line)), len(step))
    place = next((number for number in range(given, len(step)) if re.match(r"\s*path:", step[number])), None)
    if place is None:
        return ""
    path = re.sub(r"\s+#.*$", "", step[place].split(":", 1)[1]).strip()
    if re.fullmatch(r"[|>][+-]?", path):
        inside = [line.strip() for line in _code(step[place + 1:_end(step, place, len(step), _indent(step[place]))]) if line.strip()]
        path = inside[0] if len(inside) == 1 else ""
    elif _goes_on(step, place):
        return ""
    path = _plain(path)
    # The names of steps and variables can't say whether this is one app.
    if not re.fullmatch(r"(?:[\w./\\ +-]|\$\{\{\s*[\w.-]+\s*\}\})+", path):
        return ""
    name = re.split(r"[\\/]", re.sub(r"\$\{\{.*?\}\}", "*", path).rstrip("\\/"))[-1]
    kind = re.search(r"\.(\w+)$", name)
    if SEVERAL.search(name) or not re.search(r"[a-z]", name, re.I) or kind and kind[1].lower() not in ("zip", "exe") and re.search(r"[a-z]", kind[1], re.I):
        return ""
    return path


def _with_check(block, packed=None):
    """Check the app before the job saves it, and say what was added. `packed` is the folder with the app, when the framework decides it."""
    block, added = list(block), []
    if any("kim-fung/portwright@" in line for line in _code(block)):
        return block, None
    saves = [(a, b) for a, b in _steps(block) if any("actions/upload-artifact@" in line for line in _code(block[a:b]))]
    if packed is not None:
        # What such a job saves is an installer or a package around the app.
        saves = [(a, b) for a, b in saves if not REPORT.search(_artifact(block[a:b]))][:1] if packed else []
    for first, last in reversed(saves):
        step = block[first:last]
        path = packed or _app(step)
        if not packed and path and any(path == _app(block[a:b]) and not re.search(r"^\s*(-\s+)?if:", "\n".join(block[a:b]), re.M) for a, b in saves if a < first):
            continue
        number = next((number for number, line in enumerate(step) if re.match(r"\s*(-\s+)?[\"']?if[\"']?:", line)), None)
        condition = step[number].strip().removeprefix("- ").strip() if number is not None else ""
        if not path or number is not None and _goes_on(step, number) or re.search(r":\s*[|>]|always\(|failure\(|cancelled\(", condition):
            continue
        depth = " " * _indent(step[0])
        gap = [""] if first and not block[first - 1].strip() else []
        block[first:first] = [f"{depth}- name: Check that {'this app' if len(saves) > 1 else 'the app'} is Arm64", *([f"{depth}  {condition}"] if condition else []),
                              f"{depth}  uses: {CHECK}", f"{depth}  with:", f"{depth}    path: '{path}'",
                              f"{depth}    fail: false # Remove this line after one good run. Then the job stops when the app isn't Arm64.", *gap]
        added.insert(0, path)
    if added:
        return block, f"The job checks {', '.join(f'`{path}`' for path in added)} with Portwright before it saves the app. For now, that step only warns. Remove `fail: false` after one good run, and the job stops when the app isn't Arm64. If there are several EXE files, add `main` to the step."
    return block, "Add a step with `kim-fung/portwright` before the job saves the app, and give it the folder, ZIP or EXE as `path`. It stops the job when the app isn't Arm64."


def _uploaded(block):
    return {_artifact(block[a:b]) for a, b in _steps(block) if any("actions/upload-artifact@" in line for line in _code(block[a:b]))} - {""}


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
    end = next((number for number in range(start + 1, len(block)) if block[number].strip() and not _comment(block[number]) and _indent(block[number]) <= _indent(block[start])), len(block))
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


def _candidates(source, files, builds=None, publishes=None):
    """Windows jobs that build something, best first, as (path, lines, job name, first line, last line, how to change it), and why others are left out.

    `builds` and `publishes` find commands of the project itself that build or release the app."""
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
            if not (BUILD.search(text) or builds and builds.search(text)) or re.search(r"windows-\d+(-\w+)?-arm\b", text):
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
            if _only_packs(block, text):
                reasons.append(f"The job {name} in {path} only packs libraries for NuGet, so a copy wouldn't give you an Arm64 app.")
                continue
            steps = [block[a:b] for a, b in _steps(block)]
            uploads = [step for step in steps if any("actions/upload-artifact@" in line for line in _code(step))]
            saves = bool(RELEASES.search(text) or publishes and publishes.search(text) or re.search(r"gh release create", text, re.I)) or any(not REPORT.search(_artifact(step)) for step in uploads)
            folders = re.findall(r"\bcmake\b[^\n]*?\s-S[ =]?[\"']?([^\s\"']+)", text)
            if not saves and folders and all(re.search(r"(^|[\\/])\w*tests?\b", folder, re.I) for folder in folders):
                reasons.append(f"The job {name} in {path} only builds and runs tests, so a copy wouldn't give you an Arm64 app.")
                continue
            if saves or MAKES.search(title) and not TRIES.search(title):
                small = re.search(r"(?<![a-z0-9])(x86|win32|32)(?![a-z0-9]|[_-]64)", f"{name} {_value(block, 'architecture')}", re.I)
                found.append(((bool(publishes and publishes.search(text)), saves, not small, not TRIES.search(title), "plugin" not in title.lower(), bool(re.search(r"release|publish|deploy|package|dist|installer", title, re.I)), how == "job", len(block)), path, lines, name, first, last, how))
    # A job that waits for another Windows job packs what that one built.
    first = [item for item in found if not any(_waits(item[2][item[4]:item[5]], other[3]) for other in found if other[1] == item[1] and other[3] != item[3])]
    return [item[1:] for item in sorted(found, key=lambda item: (*item[0][:2], item in first, *item[0][2:]), reverse=True)], reasons


def _listed(source, files, builds=None):
    """Jobs that build for Windows on machines from a list that is made somewhere else, as (path, job name, expression)."""
    found = []
    for path in files:
        if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
            lines = source.read(path).splitlines()
            try:
                blocks = _blocks(lines)
            except ValueError:
                continue
            for name, first, last in blocks:
                text = "\n".join(_code(lines[first + 1:last]))
                given = re.search(r"^\s*(?:matrix|include):\s*(?:[|>][+-]?\s*\n\s*)?[\"']?\$\{\{\s*([\s\S]*?)\s*\}\}", text, re.M)
                if given and "matrix." in _value(lines[first + 1:last], "runs-on") and WINDOWS_WORD.search(text) and (BUILD.search(text) or builds and builds.search(text)) \
                        and not OTHER.search(name) and not TRIES.search(f"{path.rsplit('/', 1)[-1]} {name}"):
                    found.append((path, name, " ".join(given[1].split())))
    return found


def _machine_list(source, files, first=None):
    """Where a file names GitHub's Windows machine outside `runs-on`, as (path, line number). Looks in the file `first` before the others. The number is None when several lines do and none is clearly for the release."""
    paths = [path for path in files if re.search(r"^\.github/workflows/[^/]+\.ya?ml$", path)]
    paths += [path for path in files if path not in paths and not IGNORED.search(path) and re.search(r"\.(py|[cm]?js|ts|json|ya?ml|sh|ps1)$", path)
              and re.search(r"^\.github/(actions|scripts)/|^(?!\.github/)(.*/)?(scripts?|ci|build|tools?)/", path) and source.sizes.get(path, 0) < 200_000]
    for path in sorted(paths, key=lambda path: path != first):
        found, key = [], ""
        for number, line in enumerate(source.read(path).splitlines(), 1):
            named = re.match(r"\s*(?:- +)?[\"']?([\w-]+)[\"']?\s*[:=]", line)
            if RUNNER.search(line) and not _comment(line) and not re.search(r"\b(runs-on|if|name|key):|==", line):
                found.append((number, key))
            # The lists inside JSON have keys such as "os" that say nothing.
            key = named[1] if named and not line.lstrip().startswith(("\"", "'")) else key
        release = [number for number, key in found if re.search(r"publish|release|deploy", key, re.I)]
        if found:
            return path, release[0] if len(release) == 1 else found[0][0] if len(found) == 1 else None
    return None


def _unknown_jobs(source, paths) -> str | None:
    """A job on a Windows machine whose commands Portwright doesn't know. One that saves a file is the best guess."""
    found = []
    for path in paths:
        lines = source.read(path).splitlines()
        number = next((number for number, line in enumerate(lines, 1) if RUNNER.search(line) and not _comment(line)), None)
        if number:
            found.append((0, f"{path}, line {number},"))
        try:
            blocks = _blocks(lines)
        except ValueError:
            continue
        for name, first, last in blocks:
            text = "\n".join(_code(lines[first + 1:last]))
            if RUNNER.search(text):
                found.append((1 + bool(RELEASES.search(text) or "actions/upload-artifact@" in text) - 2 * bool(OTHER.search(f"{path} {name}")), f"The job {name} in {path}"))
    return max(found, key=lambda item: item[0])[1] if found else None


def _nothing(source, files, builds=None) -> str:
    """Why there is no job to copy, and what to do instead."""
    message = "Portwright found no GitHub Actions job that it can copy for Windows Arm64. "
    listed = _listed(source, files, builds)
    place = _machine_list(source, files, listed[0][0] if listed else None)
    where = f"next to the Windows machine in {place[0]}{f', line {place[1]}' if place[1] else ''}" if place else "where that list is made"
    if listed:
        path, name, expression = listed[0]
        return f"{message}The job {name} in {path} takes its machines from `{expression if len(expression) <= 60 else expression[:57] + '...'}`. Add `{ARM_RUNNER}` {where}, with names of its own for the files."
    action = next((path for path in files if re.fullmatch(r"\.github/actions/.+\.ya?ml", path) and place and (builds or BUILD).search("\n".join(_code(source.read(path).splitlines())))), None)
    if action:
        return f"{message}{action} builds the app, on machines that a workflow chooses. Add `{ARM_RUNNER}` {where}, with names of its own for the files."
    paths = [path for path in files if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path)]
    for path in paths:
        lines = source.read(path).splitlines()
        try:
            blocks = _blocks(lines)
        except ValueError:
            continue
        for name, first, last in blocks:
            tool = next((match for line in _code(lines[first + 1:last]) if not re.match(r"\s*(-\s+)?name:", line) and (match := CROSS.search(line))), None)
            if tool and not RUNNER.search(_value(lines[first + 1:last], "runs-on")):
                return (f"{message}The job {name} in {path} builds the Windows app on another system, with `{tool[0].strip()}`. A copy on an Arm64 machine wouldn't change what it makes. "
                        f"Find out if its tools can build for Arm64, or add a job on `{ARM_RUNNER}` that builds the app there."
                        + (" GCC has no stable version for Windows Arm64, but llvm-mingw can build for it." if re.search("mingw", "\n".join(_code(lines[first + 1:last])), re.I) else ""))
    service = next((path for path in files if OTHER_SERVICE.match(path) and (re.search("appveyor", path, re.I) or re.search(r"\bwindows|msbuild|win(32|64)\b", source.read(path), re.I))), None)
    if service:
        return f"{message}{service} builds the Windows app, on another service. Add a GitHub Actions job on `{ARM_RUNNER}` that takes the same steps, with the Arm64 version of each tool and library."
    used = _unknown_jobs(source, paths)
    if used:
        return f"{message}{used} uses a Windows machine, but Portwright can't tell if the app is built there. If it is, add the same build on `{ARM_RUNNER}`, with names of its own for the files."
    script = next((path for path in sorted(files, key=lambda path: "dockerfile" in path.lower()) if WINDOWS_SCRIPT.match(path) and not THIRD_PARTY.search(path) and not IGNORED.search(path)), None)
    return (f"{message}No workflow {'here ' if paths else ''}builds the app for Windows. Add a job on `{ARM_RUNNER}` that builds it and saves the result"
            + (f". {script} may show the steps." if script else ", with the commands that you use on your own PC."))


def _only_packs(block, text):
    """Whether the job makes NuGet packages and no app."""
    text = "\n".join(line for line in text.splitlines() if not re.match(r"\s*(-\s+)?name:", line))
    if not re.search(r"\bdotnet pack\b|\bdotnet build\b[\s\S]*\.nupkg\b", text) or APP.search(text):
        return False
    if any(not match[0].lower().startswith("dotnet") for match in BUILD.finditer(text)):
        return False
    built, packed = ({name.lower() for name in re.findall(rf"\bdotnet {verb}\s+[\"']?([^\s\"']+\.(?:\w+proj|slnx?))\b", text)} for verb in ("build", "pack"))
    uploads = [block[a:b] for a, b in _steps(block) if any("actions/upload-artifact@" in line for line in _code(block[a:b]))]
    return not (built - packed and any(not REPORT.search(_artifact(step)) and not re.search(r"\.nupkg|\.trx|coverage|nuget", "\n".join(_code(step)), re.I) for step in uploads))


def _artifact(step):
    """The name under which a step saves its files, or nothing when it uses the default."""
    given = next((number for number, line in enumerate(step) if re.match(r"\s*with:", line)), len(step))
    match = re.search(r"\bname[\"']?:\s*((?:\$\{\{.*?\}\}|[^,}\n])+)", "\n".join(step[given:]))
    return match[1].strip().strip("\"'") if match else ""


def suggest(source, files, report, unchanged=False, packed=None, builds=None, publishes=None):
    """`unchanged` says that the project itself has no Arm64 setting yet. `packed` says where the build leaves the app, if that's known: see `_with_check`. See `_candidates` for the others."""
    # That module uses this one.
    from .workflow_release import protect, updates_with_tauri
    if any(item["path"].startswith(".github/") for item in report["targets"]):
        raise ValueError("A GitHub Actions workflow already builds for Windows Arm64. Run it and check the findings.")
    candidates, reasons = _candidates(source, files, builds, publishes)
    if not candidates:
        raise ValueError(reasons[0] if reasons else _nothing(source, files, builds))
    listed = {path for path, *_ in _listed(source, files, builds)}
    if listed and not listed & {item[0] for item in candidates}:
        # The app itself is built there. What is left may only be one of its parts.
        raise ValueError(_nothing(source, files, builds))
    path, lines, name, first, last, how = candidates[0]
    try:
        before = source.read_bytes(path).decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path} isn't UTF-8 text, so Portwright can't change it safely.") from error
    block, condition = lines[first:last], None
    if re.search(r"\bgoreleaser\b", "\n".join(_code(block)), re.I):
        raise ValueError("GoReleaser builds every version in one job, so the job doesn't need a copy. Add arm64 under `goarch` in the GoReleaser settings.")
    preset = _x64_preset(source, files, lines, block)
    if preset:
        raise ValueError(f"The job {name} in {path} builds with the CMake preset `{preset[0]}`, and {preset[1]}, line {preset[2]}, sets that to x64. A copy on an Arm64 machine would still build for x64. Add a preset for Arm64 first.")
    fixed = _listed_processor(block) if how == "job" else None
    if fixed:
        raise ValueError(f"The job {name} in {path} takes its processors from `{fixed[0]}`, and compares them in `{fixed[1]}`. Add ARM64 to that list instead of copying the job, and decide there what Arm64 needs.")
    if how == "job":
        start, end, new, new_name, steps = _copy_job(source, files, lines, name, first, last, packed(lines[first:last]) if packed else None)
        new = _own_anchors(lines, new)
        effect = f"This copies the job {name} to {new_name}. The copy runs on GitHub's Windows Arm64 machine and is meant to build for Arm64. The other jobs are not changed."
    else:
        start, end, new, lines, condition, steps = _add_entry(source, files, lines, first, last, how, packed is not None, early=updates_with_tauri(source, files, block))
        block = lines[first:last]
        steps += _entry_risks(lines, block, name)
        effect = f"This adds Windows Arm64 to the list that the job {name} builds{', on a Windows Arm64 machine' if how == 'runner' else ''}. The other entries are not changed."
    new, note = _runtime(source, report, new, block, how)
    if any(re.match(rf"\s*(-\s+)?([\"']?[\w-]+[\"']?:\s+)?&{ANCHOR}\s*(#.*)?$|\s*(-\s+)?[\"']?[\w-]+[\"']?:\s+&{ANCHOR}\s|\s*-\s+&{ANCHOR}\s", line) and not (how == "job" and line not in lines) for line in new):
        raise ValueError(f"The job {name} in {path} uses a YAML anchor. A copy would change what other parts of the workflow mean.")
    after = _spliced(before, lines, start, end, new)
    _checked(lines, after.splitlines(), name, how)
    safe, more, changed, releases = protect(source, files, after.splitlines(), name, new_name if how == "job" else name, how, condition)
    after = _retext(after, safe)
    steps += more
    others = sorted(changed - {name if how != "job" else new_name})
    effect = effect.replace("The other jobs are not changed.", f"The {'job' if len(others) == 1 else 'jobs'} {', '.join(others)} {'waits' if len(others) == 1 else 'wait'} for it. The other jobs are not changed.") if others else effect
    steps += _unset(source, files, lines, new if how == "job" else block, how)
    if note:
        steps.insert(0, note)
    elif unchanged:
        steps.insert(0, "Make the change that `suggest` gives without --ci first. This job builds the project as it is, so on its own it may give you an x64 app.")
    steps[:0] = first_steps(report["findings"], "Otherwise the build stops on them.")
    steps += _python(new if how == "job" else block, how) + (_old_node(source, lines, block) if how != "entry" else []) + _c_compiler(lines, block, new, report) + _toolset(source, files, block, how)
    old_qt = _old_qt(lines, new if how == "job" else block)
    steps[:0] = [old_qt] if old_qt else []
    steps += [note for tool, note in TOOLS if any(tool in line for line in _code(new if how == "job" else block)) and not (old_qt and note.startswith("Qt"))]
    text = "\n".join(_code(block))
    if how != "entry" and NINJA.search(text) and not COMPILER.search(text):
        steps.append("The job lets CMake find a compiler. On GitHub's Windows Arm64 machine that is GCC for x64. Run `vcvarsall.bat arm64` first, or name the compiler.")
    old = next((line for line in _code(new if how == "job" else block) if OLD_RANGE.search(line)), None)
    if how != "entry" and (old or any(pattern.search(text) for pattern, _ in MACHINE)):
        steps.append(f"GitHub's Windows Arm64 machine has only Visual Studio 2026. The job asks for an older version in `{old.strip()[:80]}`. Change that for Arm64." if old
                     else "GitHub's Windows Arm64 machine has only Visual Studio 2026, so the copied job uses that version." if how == "job"
                     else "GitHub's Windows Arm64 machine has only Visual Studio 2026. The job names an older version. Keep it for x64, and use 2026 for Arm64.")
    off = next((match[1] for line in _code(new if how == "job" else block) if (match := OFF.search(line))), None)
    if off:
        steps.append(f"The job uses {off}, which GitHub has switched off, so {'neither the original nor the copy can run' if how == 'job' else 'it can no longer run'}. Update it to v4 or later first. Its artifacts need different names, so read the notes of that version.")
    others = [other[2] for other in candidates[1:] if other[0] == path and not _waits(lines[other[3]:other[4]], name)]
    if others:
        steps.append(f"The {'job' if len(others) == 1 else 'jobs'} {', '.join(others[:4])} {'builds' if len(others) == 1 else 'build'} for Windows too, and may need the same change.")
    return {"path": path, "edits": [(path, before, after)], "effect": effect, "releases": releases,
            "steps": [*steps, "Check that no step of the new build publishes anything. Then run the workflow on a branch or in your fork, and download the result.",
                      "Run `portwright inspect` on it, because a job that succeeds can still contain x64 files. Then try it on a Windows on Arm PC."]}


def _listed_processor(block):
    """The list from which the job takes its processors, when something else makes it, and a line that compares one with x64."""
    for key, text in re.findall(r"(?m)^\s*([\w-]+):\s*[\"']?(\$\{\{\s*fromJSON\([^\n]*?\)\s*\}\})", "\n".join(_code(block)), re.I):
        line = next((line for line in _code(block) if re.search(rf"\bmatrix\.{re.escape(key)}(?![\w-])[^\n]{{0,8}}=", line) and WORD.search(line)), None)
        if line:
            return text[:60], line.strip()[:80]
    return None


def _retext(before, lines):
    """The text with these lines instead. Every line that stays keeps its own line ending."""
    raw, old = before.splitlines(keepends=True), before.splitlines()
    newline, result = "\r\n" if raw[0].endswith("\r\n") else "\n", []
    for kind, a, b, c, d in difflib.SequenceMatcher(None, old, lines, autojunk=False).get_opcodes():
        result += raw[a:b] if kind == "equal" else [line + newline for line in lines[c:d]]
    # The last line may have no line ending.
    result = [line if line.endswith(("\n", "\r")) or number == len(result) - 1 else line + newline for number, line in enumerate(result)]
    return "".join(result) if raw[-1].endswith(("\n", "\r")) else "".join(result).removesuffix(newline)


def _spliced(before, lines, start, end, new):
    """The text with lines `start` to `end` replaced, and with the changed ones among the others. Every other line keeps its own line ending."""
    raw = before.splitlines(keepends=True)
    raw = [given if given.rstrip("\r\n") == line else line + given[len(given.rstrip("\r\n")):] for given, line in zip(raw, lines)]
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
    if how != "job":
        # Every entry of the build matrix has to be there as it was, with one more.
        entries, now = ([block[a:b] for a, b, kind in _entries(block, re.compile("")) if kind == "item"] for block in (old[name], new[name]))
        for entry in entries:
            if entry not in now:
                raise ValueError("The change could not be verified.")
            now.remove(entry)
        if len(now) > 1:
            raise ValueError("The change could not be verified.")


def _unset(source, files, lines, block, how):
    """Settings outside the job, or missing ones, that make it build for x64."""
    text, steps = "\n".join(_code(block)), []
    top = _code(lines[:next(number for number, line in enumerate(lines) if re.match(r"jobs:", line))])
    if how != "job":
        given = next((line for key, line in _shared(lines) if _convert(line) != line), None)
        if given:
            steps.append(f"The workflow sets `{given.strip()[:60]}` for every job. The Arm64 build needs its own value, or it builds for x64.")
    default = next((line for line in top if re.match(r"\s+default:", line) and WORD.search(line)), None)
    if default and "inputs." in text:
        steps.append(f"The workflow has an input with `{default.strip()[:60]}`. Check that the Arm64 build doesn't use it.")
    for line in _code(block):
        name = re.search(r"\bmsbuild\b.*?([\w.+-]+\.slnx?)\b", line, re.I)
        path = next((path for path in files if name and path.lower().endswith(name[1].lower())), None)
        if path and not re.search(r"\bPlatform\b", text, re.I) and "|x64" in source.read(path) and "|Any CPU" not in source.read(path):
            steps.append(f"`{line.strip()[:80]}` doesn't name a platform, so MSBuild may choose x64. Add `/p:Platform=ARM64`.")
            break
    return steps


def _shared(lines):
    """The settings under `env` at the top of the workflow, as (name, line)."""
    start = next((number for number, line in enumerate(lines) if re.match(r"env:\s*(#.*)?$", line)), None)
    end = next((number for number in range(start + 1, len(lines)) if lines[number].strip() and not lines[number][0].isspace() and not _comment(lines[number])), len(lines)) if start is not None else 0
    settings = [line if re.search(r":\s*[\"']", line) else re.sub(r"\s+#.*$", "", line) for line in _code(lines[(start or 0) + 1:end])]
    return [(match[1], line) for line in settings if (match := re.match(r"\s+([\w-]+):\s*[^\s|>#]", line))]


def _region(block, key):
    """The lines of a setting of the job itself, as (first line, line after the last)."""
    depth = next((_indent(line) for line in block[1:] if line.strip() and not _comment(line)), 0)
    first = next((number for number, line in enumerate(block) if number and _indent(line) == depth and re.match(rf"\s*[\"']?{key}[\"']?:", line)), None)
    if first is None:
        return 0, 0
    last = next((number for number in range(first + 1, len(block)) if block[number].strip() and not _comment(block[number])
                 and (_indent(block[number]) < depth or _indent(block[number]) == depth and not block[number].lstrip().startswith("-"))), len(block))
    return first, last


def _copy_job(source, files, lines, name, first, last, packed=None):
    block, text = lines[first:last], "\n".join(lines)
    swapped = WORD.sub("arm64", name)
    names = (swapped, *(f"{swapped}-{number}" for number in range(2, 20))) if swapped != name else (f"{name}-arm64", f"{name}-windows-arm64", *(f"{name}-arm64-{number}" for number in range(2, 20)))
    new_name = next(item for item in names if not re.search(rf"^\s+[\"']?{re.escape(item)}[\"']?:", text, re.M))
    skipped, borrowed, cached = _left_out(block), [], []
    # PyInstaller builds for the machine it runs on, so its recipe works for both.
    own = {path.rsplit("/", 1)[-1].lower() for path in files}
    recipes = {name for name in re.findall(r"[\w.+-]+\.spec\b", "\n".join(_code(block))) if name.lower() in own and _convert(name).lower() not in own}
    for a, b in _steps(block):
        step = "\n".join(_code(block[a:b]))
        if "actions/download-artifact@" in step and _artifact(block[a:b]) not in _uploaded(block):
            borrowed += range(a, b)
        if re.search(r"/cache(/\w+)?@", step):
            cached += _keys(block, a, b)
            if re.search(r"\bkey[\"']?:\s*[|>]|[\"']key[\"']:|with:\s*\{", step):
                raise ValueError(f"The step `{_title(block[a:b])}` writes the name of its cache in a way that Portwright can't change safely. Both builds would share the cache.")
    waiting, kept, copy, pairs = range(*_region(block, "needs")), _downloads(block), [block[0].replace(name, new_name, 1)], []
    for number, line in enumerate(block[1:], 1):
        if any(a <= number < b for a, b in skipped):
            continue
        new = line
        if re.match(r"\s*runs-on:", line):
            new = RUNNER.sub(ARM_RUNNER, line, count=1)
        elif number not in waiting and number not in borrowed:
            new = _convert(line, [*kept, *recipes])
            pairs.append((line, new))
            # Both jobs run on Windows, so a cache without the processor in its name would mix their files.
            if number in cached and not re.search(r"runner\.arch", new) and not ARM64.search(new.split(" #")[0]):
                new = re.sub(r"\$\{\{\s*runner\.os\s*\}\}", "${{ runner.os }}-${{ runner.arch }}", new)
                if "runner.arch" not in new:
                    new = re.sub(r"^(\s*(?:(?:restore-)?key(?:s)?:\s*)?[\"']?)(?=[^\s\"'])", r"\1arm64-", new)
        copy.append(new)
    for key in ("concurrency", "name"):
        a, b = _region(copy, key)
        for number in range(a, b):
            copy[number] = _own_value(copy[number], "name", " (Arm64)") if key == "name" else _own_value(_own_value(copy[number], "concurrency"), "group")
    copy, notes = _with_flutter(_named_apart(_for_machine(_new_python(copy))))
    fresh = [(key, _convert(line)) for key, line in _shared(lines) if _convert(line) != line and not re.search(rf"^\s+{re.escape(key)}:", "\n".join(copy[slice(*_region(copy, "env"))]), re.M)]
    if fresh:
        # The whole workflow shares these. The copy gets its own values.
        a, b = _region(copy, "env")
        depth = _indent(copy[a]) if b else _indent(next(line for line in copy[1:] if line.strip() and not _comment(line)))
        place = a + 1 if b else _region(copy, "runs-on")[1]
        inner = _indent(next((line for line in copy[place:b] if line.strip() and not _comment(line)), " " * (depth + 2)))
        if b and not re.match(r"\s*env:\s*(#.*)?$", copy[a]):
            raise ValueError(f"The job {name} writes `env` on one line, which Portwright can't extend safely.")
        copy[place:place] = [*([] if b else [" " * depth + "env:"]), *(" " * inner + line.strip() for _, line in fresh)]
    steps = notes
    if skipped:
        titles = [f"`{_title(block[a:b])}`" for a, b in skipped]
        steps.append(f"The copy leaves out {', '.join(titles[:4])}{f' and {len(titles) - 4} more' if len(titles) > 4 else ''}, because two jobs would then publish or announce the same version twice. If your release needs the Arm64 file, let the job {name} collect it.")
        changing = next((block[a:b] for a, b in skipped if CHANGES.search("\n".join(_code(block[a:b])))), None)
        if changing:
            steps.append(f"`{_title(changing)}` also changes files or settings, such as a version. Keep that part if the build needs it.")
        rest = "\n".join(_code(copy))
        if not RELEASES.search(rest) and "actions/upload-artifact@" not in rest:
            steps.append("The copy doesn't save the app now. Add a step with `actions/upload-artifact`.")
    if re.search(r"^\s*[\w-]+:\s*write\b|secrets\.(?!GITHUB_TOKEN)", "\n".join(_code(copy)), re.M):
        steps.append(f"The copy has the same permissions and secrets as {name}. Remove the ones that it doesn't need.")
    a, b = _region(copy, "environment")
    if b:
        where = _value(copy[a:b], "environment") or _value(copy[a:b], "name")
        steps.append(f"The copy uses the environment{f' `{where}`' if where and '$' not in where else ''} of {name} too. If someone has to approve that, they may get two requests, and the release may wait for both.")
    signing = [_title(copy[a:b]) for a, b in _steps(copy) if SIGNS.search("\n".join(_code(copy[a:b])))]
    if signing:
        if _region(copy, "concurrency")[1]:
            steps.append(f"The copy has a `concurrency` group of its own, so it can run at the same time as {name}. If two builds must not sign at once, let the copy wait for {name} with `needs`.")
        steps.append(f"The copy also signs, in {', '.join(f'`{title}`' for title in signing[:3])}. Leave that out while you only try the build.")
    if borrowed:
        steps.append("The job uses files that another job made. If they are for x64, build them for Arm64 too.")
    steps += _missing(source, files, pairs) + _x64_lines(copy[1:], electron=packed is not None) + _scripts(source, files, block)
    gcc = next((line for line in _code(copy) if GCC.search(MSYS.sub("", line)) and not re.match(r"\s*(-\s+)?name:|\s*suppress-", line)), None)
    if gcc:
        steps.append(f"MSYS2's CLANGARM64 has Clang instead of GCC. Change what is still meant for GCC, such as `{gcc.strip()[:80]}`." if re.search(r"clangarm64", "\n".join(_code(copy)), re.I)
                     else "The job uses GCC, which has no stable version for Windows Arm64. Build with Visual Studio or llvm-mingw instead.")
    steps += _same_files(copy, _own(copy))
    copy, strict = _stopping(copy, lines)
    steps += [strict] if strict else []
    copy, note = _with_check(copy, packed)
    steps += [note] if note else []
    return last, last, ["", *copy], new_name, steps


def _keys(block, first, last):
    """The lines of a cache step that name the cache."""
    found, inside = [], None
    for number in range(first, last):
        line = block[number]
        if inside is not None and line.strip() and _indent(line) <= inside:
            inside = None
        if inside is not None and line.strip():
            found.append(number)
        elif re.match(r"\s*(key|restore-keys):\s*[^\s|>]", line):
            found.append(number)
        elif re.match(r"\s*restore-keys:", line):
            inside = _indent(line)
    return found


def _left_out(block):
    """Steps that publish something, and steps that use what those return."""
    steps, found = _steps(block), []
    for a, b in steps:
        # What a step is called says nothing about what it does.
        text = re.sub(r"\$\{\{.*?\}\}", "", "\n".join(line for line in _code(block[a:b]) if not re.match(r"\s*(-\s+)?name:", line) and not re.search(r"--dry-run|--snapshot", line)))
        once = re.search(r"ncipollo/release-action", text) and not re.search(r"allowUpdates:\s*[\"']?true", text)
        if DRY.search(text) or not once and not PUBLISHES.search(text):
            continue
        if BUILD.search(PUBLISHES.sub("", text)):
            raise ValueError(f"The step `{_title(block[a:b])}` builds and publishes at once. Split it first, so that a copy of the job doesn't publish the same version twice.")
        found.append((a, b))
    while True:
        names = {_value(block[a:b], r"(?:-\s+)?id") for a, b in found} - {""}
        more = [(a, b) for a, b in steps if (a, b) not in found and any(re.search(rf"\bsteps\.{re.escape(name)}\.", "\n".join(_code(block[a:b]))) for name in names)]
        if not more:
            return sorted(found)
        for a, b in more:
            text = "\n".join(_code(block[a:b]))
            if BUILD.search(text) or CHANGES.search(text):
                raise ValueError(f"The step `{_title(block[a:b])}` needs a value from `{_title(block[slice(*found[0])])}`, which also publishes something. Split that step first.")
        found += more


def _add_entry(source, files, lines, first, last, how, electron=False, early=False):
    """`early` puts the new entry first. What it writes badly is then written again by the others."""
    block = lines[first:last]
    matrix = _matrix(block)
    depth, end, keys = matrix
    electron = electron or _node_names(block)
    vectors = [key for key in keys if key not in ("include", "exclude")]
    wanted, old, number, pairs, values = RUNNER if how == "runner" else WORD, [], 1, [], {}
    runner = re.fullmatch(r"[\"']?\$\{\{\s*matrix\.([\w-]+)\s*\}\}[\"']?", _value(block, "runs-on"))
    if vectors and len(keys) > 1:
        # The new entry has to say everything, because another value in a list would add more builds than one.
        parsed = {key: _values(block, *keys[key]) for key in keys}
        lists, include, exclude = {key: parsed[key] for key in vectors}, parsed.get("include", []), parsed.get("exclude", [])
        if how == "runner" and not runner or None in parsed.values() or any(isinstance(value, dict) for values in lists.values() for value in values) or not all(isinstance(item, dict) for item in [*include, *exclude]):
            raise ValueError("The build matrix has a form that Portwright can't extend safely. Add the Arm64 build to it by hand.")
        made = _combinations(lists, include, exclude)
        fits = [item for item in made if not any(_x86(value, electron) for value in item.values())
                and (RUNNER.search(item.get(runner[1], "")) if how == "runner" else any(WORD.search(value) for value in item.values()))]
        fits.sort(key=lambda item: (not any(WORD.search(value) for value in item.values()), any(_plain(value).lower() == "debug" for value in item.values())))
        if not fits:
            raise ValueError("The build matrix has no entry for 64-bit Windows that Portwright could copy.")
        main = runner[1] if how == "runner" else next(key for key, value in fits[0].items() if WORD.search(value))
        entry = {}
        for key in [main, *(key for key in fits[0] if key != main)]:
            # The key says what the value is, such as a triplet.
            line = f"{key}: {fits[0][key]}"
            new = RUNNER.sub(ARM_RUNNER, line) if how == "runner" and key == main else _for_machine([_convert(line)])[0] if how == "runner" else _convert(line)
            entry[key] = new[len(key) + 2:]
            pairs.append((line, new))
        if _combinations(lists, [*include, entry], exclude) != [*made, entry]:
            raise ValueError("The build matrix can't take another entry without changing the others. Add the Arm64 build to it by hand.")
        changed, number = {key for key in entry if entry[key] != fits[0][key]}, len(fits)
        for key in _only_names(block, [key for key in entry if key not in changed]):
            entry[key], changed = _named_for_arm64(entry[key]), changed | {key}
        values = {key: (fits[0][key], entry[key]) for key in entry if key in changed}
        inside = _indent(next((line for line in block[keys["include"][0] + 1:keys["include"][1]] if line.strip() and not _comment(line)), "")) if "include" in keys else depth + 2
        if "include" in keys and "[" in block[keys["include"][0]]:
            raise ValueError("The build matrix has a form that Portwright can't extend safely. Add the Arm64 build to it by hand.")
        place = keys["include"][1] if "include" in keys else end
        new = [f"{' ' * inside}{'  ' if index else '- '}{key}: {value}" for index, (key, value) in enumerate(entry.items())]
        new, edit = [*([] if "include" in keys else [" " * depth + "include:"]), *new], (place, place)
    else:
        entries = _entries(block, wanted)
        # A 32-bit entry is no model for Arm64.
        fitting = [item for item in entries if item[2] == "list" or not _x86("\n".join(block[item[0]:item[1]]), electron)]
        if not fitting:
            raise ValueError("The build matrix has no entry for 64-bit Windows that Portwright could copy.")
        a, b, kind = next((item for item in fitting if WORD.search("\n".join(block[item[0]:item[1]]))), fitting[0])
        if kind == "list":
            line, key = block[a], re.match(r"\s*([\w-]+):", block[a])[1]
            match = re.search(rf"(?<=[\[,])(\s*)([\"']?)([^\s,\[\]\"']*{wanted.pattern}[^\s,\[\]\"']*)\2(?=\s*[,\]])", line, wanted.flags)
            if b != a + 1 or not match or not re.search(r"\[[^\[\]{}]*\]\s*(#.*)?$", line):
                raise ValueError("The build matrix has a form that Portwright can't extend safely. Add the Arm64 build to it by hand.")
            value = ARM_RUNNER if how == "runner" else _convert(f"{key}: {match[3]}")[len(key) + 2:]
            pairs = [(f"{key}: {match[3]}", f"{key}: {value}")]
            values = {key: (match[3], value)}
            comma = "" if re.search(r",[^ ]", line) else " "
            new, changed = [re.sub(r"\[\s*", lambda start: f"{start[0]}{match[2]}{value}{match[2]},{comma}", line, count=1) if early else f"{line[:match.end()]},{match[1] or ('' if re.search(r',[^ ]', line) else ' ')}{match[2]}{value}{match[2]}{line[match.end():]}"], {key}
            edit = (a, b)
        else:
            old, number = block[a:b], len(fitting)
            new = [_convert(line) for line in old]
            pairs = list(zip(old, new))
            if how == "runner":
                new = _for_machine([RUNNER.sub(ARM_RUNNER, line) for line in new])
            # A plain value belongs to the key above it. The keys inside a map are part of matrix.key.name.
            owner = next(key for key, (start, stop) in keys.items() if start < a < stop)
            prefix = "" if owner == "include" else f"{owner}."
            same = [key for line, before in zip(new, old) if line == before and (key := (re.match(r"\s*(?:-\s+)?([\w-]+):\s", line) or [None, None])[1])]
            for key in _only_names(block, [prefix + key for key in same]):
                place = next(index for index, line in enumerate(new) if re.match(rf"\s*(?:-\s+)?{key.removeprefix(prefix)}:\s", line))
                match = re.match(r"(\s*(?:-\s+)?[\w-]+:\s+)(\"[^\"]+\"|'[^']+'|[^\s\"'#|>&*!{].*?)(,?\s*(?:\s#.*)?)$", new[place])
                new[place] = match[1] + _named_for_arm64(match[2]) + match[3] if match else new[place]
            for line, before in zip(new, old):
                before, line = (dict(re.findall(r"([\w-]+):\s+([^\s,{}#]+)", item)) or {"": item.strip().removeprefix("- ").strip()} for item in (before, line))
                values.update({prefix + key if key else owner: (before[key], line[key]) for key in line if key in before and before[key] != line[key]})
            changed = {f"{owner}.{key}" if owner != "include" and key else key or owner for line, before in zip(new, old) if line != before
                       for key in (re.findall(r"([\w-]+):\s", line) or [""])}
            edit = (min(start for start, _, _ in _entries(block, re.compile("")) if keys[owner][0] < start < keys[owner][1]),) * 2 if early else (b, b)
    condition = _only_arm64(block, values)
    block, titles = _for_every_windows(block, values, condition, number)
    steps = _after_entry(source, files, block, new, old, changed, number, how, pairs, electron, condition)
    if titles:
        steps.insert(0, f"{', '.join(f'`{title}`' for title in titles[:3])}{f' and {len(titles) - 3} more' if len(titles) > 3 else ''} {'was' if len(titles) == 1 else 'were'} only for the x64 machine, and now {'runs' if len(titles) == 1 else 'run'} on every Windows machine.")
    return first + edit[0], first + edit[1], new, [*lines[:first], *block, *lines[last:]], condition, steps


def _only_names(block, keys):
    """Matrix values that only end up in the names of jobs, steps and artifacts. Two entries with the same one can't be told apart."""
    a, b = _matrix_lines(block)
    rest = [*_code(block[:a]), *_code(block[b:])]
    used = {key: [line for line in rest if re.search(rf"\bmatrix\.{re.escape(key)}(?![\w-])", line)] for key in keys}
    return [key for key, found in used.items() if found and all(re.match(r"\s*(-\s+)?name:", line) for line in found) and not re.search(r"\bmatrix\s*\)|\bmatrix\[", "\n".join(rest))]


def _named_for_arm64(value):
    return value if ARM64.search(value) else _apart(value, " Arm64" if " " in value or _plain(value)[:1].isupper() and "-" not in value else "-arm64")


def _only_arm64(block, values):
    """An expression that is true for the new entry of the build matrix, and for no other."""
    given = "\n".join(_code(block[slice(*_matrix_lines(block))]))
    for key in sorted(values, key=lambda key: (values[key][1] != ARM_RUNNER, not re.search(r"arch|target|platform", key, re.I))):
        value = _plain(values[key][1])
        if re.fullmatch(r"[\w.+-]+", value) and not re.search(rf"(?<![\w.+-]){re.escape(value)}(?![\w.+-])", given):
            return f"matrix.{key} == '{value}'"
    return None


def _for_every_windows(block, values, condition, number):
    """The steps of the job, also for the new entry: conditions that only let the x64 machine in, and artifacts with the same name for both."""
    block, titles, own = list(block), [], _own(block, values)
    given = "\n".join(_code(block[slice(*_matrix_lines(block))]))
    # Linux can have the same value, such as a processor. Then a condition is for more than Windows.
    names = {key: old for key, (old, _) in values.items() if number == 1 and len(RUNNER.findall(given)) == 1 and len(re.findall(rf"(?<![\w.+-]){re.escape(_plain(old))}(?![\w.+-])", given)) == 1}
    for first, last in _steps(block):
        step = block[first:last]
        place = next((number for number, line in enumerate(step) if re.match(r"\s*(-\s+)?if:", line)), None)
        given = step[place] if place is not None else ""
        new = given
        for key, old in names.items():
            new = re.sub(rf"\bmatrix\.{re.escape(key)}\s*==\s*'{re.escape(_plain(old))}'", "runner.os == 'Windows'", new)
        others = "\n".join(_code([*step[:place], new, *step[place + 1:]])) if new != given else ""
        # What is only for x64 has to be looked at first.
        if new != given and not WORD.search(others) and not RUNNER.search(others) and not PUBLISHES.search(others) and not ONCE.search(ONLY_BUILDS.sub("", others)):
            block[first + place] = new
            titles.append(_title(step))
        if not condition or not any("actions/upload-artifact@" in line for line in _code(step)) or not _for_windows(step):
            continue
        given = next((number for number, line in enumerate(step) if re.match(r"\s*with:", line)), len(step))
        for index in range(given, len(step)):
            match = re.match(r"(\s*name:\s*)([^\s\"'#|>&*!{][^\"'#]*?|\"[^\"]+\")(\s*(?:\s#.*)?)$", step[index]) if index > given else None
            if match and not _depends(match[2], own):
                words = WORD.findall(match[2])
                value = (WORD.sub(lambda word: f"${{{{ {condition} && 'arm64' || '{word[0]}' }}}}", match[2]) if len(words) == 1 and "${{" not in match[2]
                         else _apart(match[2], f"${{{{ {condition} && '-arm64' || '' }}}}"))
                block[first + index] = match[1] + value + match[3]
    return block, titles


def _matrix_lines(block):
    places = _matrix(block)[2].values()
    return min(first for first, _ in places), max(last for _, last in places)


def _after_entry(source, files, block, new, old, changed, number, how, pairs, electron=False, condition=None):
    # On one machine, runner.arch is the same for every entry.
    steps, own = [], _own(block, changed) - ({"runner.arch"} if how == "entry" else set())
    text = "\n".join(_code(block))
    line = next((line for line in _code(block) if PUBLISHES.search(line) and not re.match(r"\s*(-\s+)?name:", line)), None)
    if line:
        steps.append(f"The job also publishes, for example in `{line.strip()[:80]}`. Make sure that the Arm64 build doesn't publish the same version again.")
    if number > 1:
        steps.append(f"The job makes {number} builds for 64-bit Windows. This adds one for Arm64. Add the others if you ship them.")
    if how == "entry":
        steps.append("The job runs on an x64 machine, and tools such as PyInstaller only build for the machine they run on. Run the Arm64 build on windows-11-arm." if FREEZERS.search(text)
                     else "The job runs on an x64 machine. It can build the Arm64 app but can't start it, so skip tests there.")
        if any(re.search(r"vcvarsall|^\s*arch:", line) and "matrix." in line for line in _code(block)):
            steps.append("On an x64 machine, `vcvarsall.bat` needs `amd64_arm64` to build for Arm64, not `arm64`.")
    else:
        prompt = next((step for step in (block[a:b] for a, b in _steps(block)) if any(PROMPT.match(line) for line in _code(step)) and not re.search(r"\barch:", "\n".join(_code(step))) or re.search(r"vcvars64\.bat", "\n".join(_code(step)), re.I)), None)
        if prompt:
            steps.append(f"The step `{_title(prompt)}` sets up the compiler for x64. Choose arm64 for the Arm64 machine, or the build is x64.")
    caches = [(a, b) for a, b in _steps(block) if re.search(r"/cache(/\w+)?@", "\n".join(_code(block[a:b])))]
    shared = next((block[number].strip() if number is not None else _title(block[a:b]) for a, b in caches for number in _keys(block, a, b) or ([None] if not _depends("\n".join(_code(block[a:b])), own) else [])
                   if number is None or not _depends(block[number], own)), None)
    if shared:
        steps.append(f"The cache name in `{shared[:80]}` is the same for both processors. Add `${{{{ runner.arch }}}}` to it." if how == "runner"
                     else f"The cache name in `{shared[:80]}` is the same for both processors. Add the processor to it.")
    rest = [line for line in _code(block) if line not in new and line not in old and not (condition and condition in line)]
    fixed = [line for line in rest if _windows(line) and re.search(r"==|!=|contains|startsWith|endsWith| -(eq|ne|match|like) ", line) and (WORD.search(line) or how == "runner" and RUNNER.search(line))]
    if fixed:
        steps.append(f"{count(len(fixed), 'line')} in the job {'checks' if len(fixed) == 1 else 'check'} for the x64 machine or processor, such as `{fixed[0].strip()[:90]}`. Decide what Arm64 needs there.")
    names = [_artifact(block[a:b]) or "artifact" for a, b in _steps(block) if any("actions/upload-artifact@" in line for line in _code(block[a:b])) and _for_windows(block[a:b])]
    same = next((name for name in names if not _depends(name, own)), None)
    if same:
        steps.append(f"Give the Arm64 artifact its own name. `{same}` would be the same for both processors.")
    ranges = [range(*lines) for lines in _matrix(block)[2].values()]
    outside = [line for index, line in enumerate(block) if not any(index in part for part in ranges) and line not in fixed and not RUNNER.search(line)]
    return steps + _missing(source, files, pairs) + _same_files(block, own) + _x64_lines(outside, "line in the job", electron) + _scripts(source, files, block)


def _for_windows(step) -> bool:
    """False when the condition or the name of a step says that it is for another system."""
    given = " ".join([*(line for line in _code(step) if re.match(r"\s*(-\s+)?if:", line)), _title(step)])
    return not OTHER_SYSTEM.search(given) or bool(WINDOWS_WORD.search(given))


def _windows(line):
    """False when a line is only about another system, such as x86_64-apple-darwin."""
    return not (OTHER_SYSTEM.search(line) or "apple" in line) or bool(WINDOWS_WORD.search(line))


def _x64_lines(block, what="copied line", electron=False):
    block = [line for line in block if _windows(line)]
    downloads = [line for line in _code(block) if _downloading(line) and WORD.search(line)]
    left = [line for line in _code(block) if (WORD.search(line) or _x86(line, electron)) and line not in downloads and not re.search(r"vswhere|\bhost=x64", line)]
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
    scripts = "\n".join(source.read(path) for path in files if re.search(r"(^|/)package\.json$", path) and path.count("/") < 3)
    for old, new in pairs:
        if old == new:
            continue
        for before, after in zip(OWN_FILE.finditer(old), OWN_FILE.finditer(new)):
            if before[0] != after[0] and before[0].lower() in names and after[0].lower() not in names:
                found[after[0]] = before[0]
        for pattern, given in ((r"(?:--preset[ =]|preset:\s*)[\"']?([\w.-]+)", presets), (r"\b(?:npm|yarn|pnpm|bun)(?: run)? ([\w:.-]+)", scripts)):
            for before, after in zip(re.finditer(pattern, old), re.finditer(pattern, new)):
                if before[1] != after[1] and f'"{after[1]}"' not in given:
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
            lines = [(number, line.strip()) for number, line in enumerate(content.splitlines(), 1) if WORD.search(line) and not re.match(r"\s*(#|//|;|rem\b|::)", line, re.I) and not ARM64.search(line)]
            # A ready-made file for x64 stops the build. Other lines may only name a folder.
            lines.sort(key=lambda item: not re.search(r"\.(whl|zip|exe|dll|lib|7z|msi)\b", item[1], re.I))
            found += [(path, *lines[0])] if lines else []
            publishing += [path] if PUBLISHES.search(content) else []
    steps = [f"{publishing[0]} seems to publish something. Make sure that the Arm64 build doesn't publish the same version again."] if publishing else []
    if found:
        one = len(found) == 1
        found.sort(key=lambda item: not re.search(r"\.(whl|zip|exe|dll|lib|7z|msi)\b", item[2], re.I))
        names = ", ".join(path for path, *_ in found[:3]) + (" and others" if len(found) > 3 else "")
        steps.append(f"Check {names}. The job uses {'it' if one else 'them'}, and {'it mentions' if one else 'they mention'} x64, for example in {found[0][0]}, line {found[0][1]}: `{found[0][2][:100]}`.")
    return steps


def _same_files(block, own):
    """Files that go to the release under a name that may be the same for both processors."""
    for first, last in _steps(block):
        text = "\n".join(_code(block[first:last]))
        if not RELEASES.search(text) or "tauri-action" in text:
            continue
        text = re.sub(r"\$\{\{(.*?)\}\}", lambda match: "arm64" if _depends(match[1], own) else "*", text)
        if re.search(r"removeArtifacts:\s*[\"']?true", text):
            return ["The job deletes the files that are already in the release, so the second build would delete those of the first. Turn off `removeArtifacts`."]
        names = PACKAGE.findall(text)
        # Release notes are the same for both.
        same = [name for name in names if not _depends(name, own) and not re.match(r"(release[-_]?)?(notes|changelog|body)|package\.json", name, re.I)]
        if same or not names and not _depends(text, own):
            clear = next((name for name in same if not name.startswith(("*", ".", "$"))), None)
            return [f"The job sends files to a release. Give the Arm64 file its own name, or it can replace the x64 file.{f' {clear} is the same for both.' if clear else ''}"]
    return []
