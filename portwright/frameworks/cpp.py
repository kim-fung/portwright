"""C and C++ projects: Visual Studio (MSBuild) and CMake."""

import posixpath
import re
import xml.etree.ElementTree as ET
from pathlib import PurePosixPath

from ..discovery import _project
from ..pe import library_arch
from ..sources import ARM64
from .common import (BUILD_OUTPUT, CPP, HELPER, MAX_NATIVE_READ, NOT_AN_APP, THIRD_PARTY, arm_runner_jobs, at, build_lines, choose, count, cpu_specific_code, evidence, finding, imported, likeness,
                     node_at, plain_name, read_xml, script_lines, shipped, simple, technology)
from .msbuild import Build

ARM_PLATFORMS = {"arm64", "arm64ec"}
OLD_TOOLSET = re.compile(r"v(90|100|110|120|140)(_|$)|v141_xp$")
X64_NAME = re.compile(r"(?<![a-z0-9])(x64|amd64|win64)(?![a-z0-9])", re.I)


class Project:
    """The parts of a .vcxproj that decide where it can be built. MSBuild is not evaluated."""

    def __init__(self, source, path, files):
        self.path = self.defined_in = path
        self.root = read_xml(source, path)
        self.pairs = self._pairs(self.root)
        if self.root and not self.pairs:
            # Some repositories keep the platform list in a shared property sheet.
            for name in imported(source, files, path):
                self.pairs = self._pairs(read_xml(source, name))
                if self.pairs:
                    self.defined_in = name
                    break
        self.platforms = {name.rpartition("|")[2].strip().lower() for name in self.pairs}
        nodes = list(self.root.iter()) if self.root else []
        self.kinds = {node.text.strip() for node in nodes if node.name == "ConfigurationType"}
        if nodes and not self.kinds:
            shared = [read_xml(source, name) for name in imported(source, files, path)]
            self.kinds = {node.text.strip() for root in shared if root for node in root.iter() if node.name == "ConfigurationType"}
        self.old_toolsets = {node.text.strip(): node for node in nodes if node.name == "PlatformToolset" and OLD_TOOLSET.match(node.text.strip())}
        self.names = {simple(PurePosixPath(path).stem), *(simple(node.text) for node in nodes if node.name in ("TargetName", "ProjectName", "RootNamespace"))}
        self.assembly = [node for node in nodes if node.name in ("MASM", "NASM", "YASM", "CustomBuild") and node.get("Include").lower().endswith((".asm", ".s"))]
        if self.assembly and "x64" in self.platforms:
            # Files left out of the x64 build are left out of an ARM64 copy of it as well.
            release = next((name.rpartition("|")[0] for name in self.pairs if name.lower() == "release|x64"), next(name.rpartition("|")[0] for name in self.pairs if name.lower().endswith("|x64")))
            build = Build(source, files, path, release.strip(), "x64")
            self.assembly = [node for node in self.assembly if build.test(node.get("Condition")) is not False and not any(
                item.name == "ExcludedFromBuild" and item.text.strip().lower() == "true" and build.test(item.get("Condition")) for item in node.children)]
        self.managed = [node for node in nodes if node.name == "CLRSupport" and node.text.strip().lower() not in ("", "false", "netcore")]
        self.linked = [node for group in nodes if group.name in ("ItemDefinitionGroup", "PropertyGroup") and "x64" in group.get("Condition").lower()
                       for node in group.iter() if node.name in ("AdditionalDependencies", "AdditionalLibraryDirectories", "LibraryPath")
                       and any(X64_NAME.search(part) and "$(platform)" not in part.lower() for part in node.text.split(";"))]

    @staticmethod
    def _pairs(root):
        return {node.get("Include"): node for node in root.iter() if node.name == "ProjectConfiguration"} if root else {}

    @property
    def builds_arm64(self):
        return bool(ARM_PLATFORMS & self.platforms)


def _library_folders(source, files, main):
    """Patterns for the repository folders and files that the project gives to the linker."""
    for path in [main.path, *imported(source, files, main.path)]:
        root = read_xml(source, path)
        for node in root.iter() if root else ():
            if node.name not in ("AdditionalLibraryDirectories", "LibraryPath", "AdditionalDependencies"):
                continue
            for part in node.text.split(";"):
                part = part.strip().strip('"').replace("\\", "/")
                start = re.match(r"\$\(\w+\)/?", part)
                part = part[start.end():] if start else posixpath.normpath(posixpath.join(posixpath.dirname(path), part)) if "/" in part or part and node.name != "AdditionalDependencies" else ""
                if part.strip("/") and "%(" not in part and part.count("$(") <= 3:
                    plain = "[^/]*".join(map(re.escape, re.split(r"(?:\$\(\w+\))+", part.strip("/"))))
                    yield re.compile(("(.*/)?" if start else "") + plain, re.I)


def _links(source, files, path):
    """Whether project settings or source files give a library of this name to the linker. None when some source files were not read."""
    if "linked" not in source.__dict__:
        named = []
        for item in files:
            root = read_xml(source, item) if item.lower().endswith((".vcxproj", ".props")) else None
            for node in root.iter() if root else ():
                named += node.text.split(";") if node.name == "AdditionalDependencies" else [node.get("Include")] if node.name == "Library" else []
        cpu_specific_code(source, files)
        for item in source.code_files:
            if source.sizes.get(item, 0) <= 2_000_000:
                named += re.findall(r'#[ \t]*pragma[ \t]+comment[ \t]*\([ \t]*lib[ \t]*,[ \t]*"([^"\n]+)"', source.read(item))
        names = {name.strip().strip('"').replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".lib") for name in named}
        # Settings such as $(Configuration) can be anything. A name with nothing else says too little.
        parts = [re.split(r"(?:\$\(\w+\))+", name) for name in names if name.count("$(") <= 3]
        source.linked = [re.compile("[^/]*".join(map(re.escape, item)) + r"\.lib") for item in parts if "".join(item)]
    if any(name.fullmatch(path.rsplit("/", 1)[-1].lower()) for name in source.linked):
        return True
    return False if len(source.code_files) == sum(1 for item in files if CPP.search(item)) else None


def _libraries(source, files, main=None):
    """Libraries kept in the repository. The Arm64 linker rejects an x64 one."""
    names = [path for path in [*files, *source.linked_libraries()] if path.lower().endswith(".lib") and not BUILD_OUTPUT.search(path)]
    arm = {plain_name(path): path for path in names if ARM64.search(path)}
    # An Arm64 copy settles it, unless the build only names the x64 file.
    names = [path for path in names if plain_name(path) not in arm or main and not ARM64.search(path)
             and _links(source, files, path) and _links(source, files, arm[plain_name(path)]) is False]
    wanted = "x64" if not main or "x64" in main.platforms else "x86"
    # Only a few are downloaded, so start with the ones whose folder or name fits.
    readable = sorted((path for path in names if source.sizes.get(path, 0) <= (2_000_000 if source.remote else MAX_NATIVE_READ)),
                      key=lambda path: bool(X64_NAME.search(path)) != (wanted == "x64"))[:12 if source.remote else 200]
    try:
        source.prefetch(readable)
    except (ValueError, LookupError, OSError):
        # The ones that failed count as unread below.
        pass
    found, unread = [], len(names) - len(readable)
    for path in readable:
        try:
            arch = library_arch(source.read_bytes(path))
        except (ValueError, LookupError):
            unread += 1
            continue
        if arch == wanted:
            found.append({"path": path, "line": None, "excerpt": arch})
    if not found:
        return []
    folders = list(_library_folders(source, files, main)) if main else []
    used = [item for item in found if any(folder.fullmatch(item["path"]) or folder.fullmatch(item["path"].rpartition("/")[0]) for folder in folders)]
    if used:
        # A folder can also hold libraries that nothing links.
        used = [item for item in used if _links(source, files, item["path"]) is not False]
    if used:
        place = "that the build links" if all(_links(source, files, item["path"]) for item in used) else "in the project's library folders"
        return [finding("x64-library", "blocker", f"{count(len(used), 'library', 'libraries')} {place} {'is' if len(used) == 1 else 'are'} {wanted} only",
                        "Build or download the Arm64 version of each one. The Arm64 linker rejects the others.", used, "dependency")]
    return [finding("x64-library", "review", f"{count(len(found), 'library', 'libraries')} in the repository {'is' if len(found) == 1 else 'are'} {wanted} only",
                    "Find out which ones the app links, and build or download their Arm64 versions.", found, "dependency")]


def assess_msbuild(source, files, repository_name=""):
    paths = [path for path in files if path.lower().endswith(".vcxproj")][:200]
    if not paths:
        return None
    source.prefetch(paths)
    projects = [item for item in (Project(source, path, files) for path in paths) if item.pairs]
    apps = [item for item in projects if {"Application", "DynamicLibrary"} & item.kinds and (
        item.path == getattr(source, "chosen", None) or not THIRD_PARTY.search(item.path) and not NOT_AN_APP.search(item.path))]
    if not apps:
        return technology("msbuild", "C++ (Visual Studio)", "supported", paths, app=None)
    wanted = simple(repository_name)

    def score(item):
        like = likeness(wanted, item.names)
        return (shipped(source, item.names), like == 1, "Application" in item.kinds, not HELPER.search(PurePosixPath(item.path).stem), like, "x64" in item.platforms,
                -item.path.count("/"), sum(1 for _ in item.root.iter()))

    main = choose(source, apps, lambda item: item.path, score)
    targets, findings = [], []
    name = PurePosixPath(main.path).name
    if main.builds_arm64:
        arm = [pair for pair in main.pairs if pair.rpartition("|")[2].strip().lower() in ARM_PLATFORMS]
        pair = next((item for item in arm if item.lower().startswith("release|")), arm[-1])
        targets.append(node_at(source, main.defined_in, main.pairs[pair]))
        solutions = [path for path in files if path.lower().endswith((".sln", ".slnx")) and not THIRD_PARTY.search(path)]
        if solutions and not any(re.search(r"\|[ \t]*ARM64|\"ARM64", source.read(path), re.I) for path in solutions[:8]):
            findings.append(finding("solution-without-arm64", "action", "The project defines ARM64, but no solution file does",
                                    "In Visual Studio, open Configuration Manager and add ARM64 as a solution platform.",
                                    [{"path": path, "line": None, "excerpt": ""} for path in solutions[:3]], "target"))
        if main.defined_in == main.path:
            findings += _configured_issues(source, files, main)
    else:
        pair = next((node for pair, node in main.pairs.items() if pair.lower().endswith("|x64")), next(iter(main.pairs.values())))
        findings.append(finding("add-arm64-platform", "action", f"{name} has no ARM64 configuration",
                                "In Visual Studio, open Configuration Manager, add the ARM64 platform and copy settings from x64."
                                if "x64" in main.platforms else "Add ARM64 in Configuration Manager. The project is 32-bit only, so check pointer-size assumptions too.",
                                [node_at(source, main.defined_in, pair)], "target"))
        if main.assembly:
            findings.append(finding("x64-assembly", "blocker", f"{count(len(main.assembly), 'assembly file is', 'assembly files are')} part of the build",
                                    "Replace each with C++ or Arm64 assembly, or build without it on Arm64 if there is a C++ fallback.",
                                    [node_at(source, main.path, node) for node in main.assembly], "code"))
        if main.old_toolsets:
            findings.append(finding("old-toolset", "review", f"The project uses {' and '.join(sorted(main.old_toolsets))}, which cannot build Arm64 desktop apps",
                                    "Choose v143 or newer for the ARM64 configuration. x64 and x86 can keep the old toolset.",
                                    [node_at(source, main.path, node) for node in main.old_toolsets.values()], "target"))
        if main.managed:
            findings.append(finding("framework-cpp-cli", "review", "The project mixes C++ with .NET Framework (C++/CLI)",
                                    "An Arm64 build needs the .NET Framework 4.8.1 SDK from the Visual Studio Installer, and .NET libraries built as AnyCPU.",
                                    [node_at(source, main.path, node) for node in main.managed], "dependency"))
        findings += _libraries(source, files, main)
        if main.linked:
            findings.append(finding("x64-library-path", "review", f"{count(len(main.linked), 'library setting names', 'library settings name')} an x64 folder or file",
                                    "Build or download the Arm64 version of each library and point the ARM64 configuration at it.",
                                    [node_at(source, main.path, node) for node in main.linked], "dependency"))
    missing = [item for item in projects if item is not main and "x64" in item.platforms and not item.builds_arm64 and not NOT_AN_APP.search(item.path)]
    if missing:
        findings.append(finding("other-projects", "review", f"{count(len(missing), 'other C++ project has', 'other C++ projects have')} x64 but not ARM64",
                                "Add ARM64 to each one the app needs, including static libraries.",
                                [{"path": item.path, "line": None, "excerpt": ""} for item in missing], "target"))
    code, coverage = cpu_specific_code(source, files)
    if targets:
        # An Arm64 configuration suggests this code already has a path. Keep it visible, not blocking.
        code = [{**item, "level": "review"} for item in code]
    result = technology("msbuild", "C++ (Visual Studio)", "supported", [main.path, *(item.path for item in apps if item is not main)],
                        targets, findings + code, app=main.path, desktop=True, program="Application" in main.kinds, shipped=shipped(source, main.names))
    result["limits"].append(f"{coverage}. MSBuild was not evaluated, so imported settings can be missed.")
    return result


def _configured_issues(source, files, main):
    """Reuse the precompiled-header and missing-library rules from the detailed workflow."""
    try:
        _, issues = _project(main.path, source.read(main.path), None, {path.casefold() for path in files})
    except (ValueError, KeyError, ET.ParseError):
        return []
    return [finding(item["code"], "action", item["title"], item["why"], item["evidence"][:4], "target") for item in issues]


COMMAND = re.compile(r"^[ \t]*((?:\w+_)?add_executable|add_library|project)[ \t]*\(\s*([^\s()]+)([^()]*)", re.M | re.I)


def _cmake_programs(source, lists):
    """Programs and shared libraries, as (name, evidence, whether it is a program)."""
    found, project = [], ""
    for path in lists:
        text, local = source.read(path), ""
        for match in COMMAND.finditer(text):
            command, name = match[1].lower(), match[2].strip('"')
            if command == "project":
                local = name
                project = project or name
                continue
            name = re.sub(r"\$\{(?:CMAKE_)?PROJECT_NAME\}", local or project, name)
            if NOT_AN_APP.search(path) or NOT_AN_APP.search(name) or re.search(r"\b(IMPORTED|ALIAS)\b", match[3]):
                continue
            if command != "add_library" or re.search(r"\b(SHARED|MODULE)\b", match[3]):
                renamed = re.search(rf"set_target_properties\s*\(\s*{re.escape(match[2])}\s[^()]*?\bOUTPUT_NAME\s+\"?([\w. -]+?)\"?\s*(?:\)|\n|[A-Z_]{{4,}})", text)
                found.append((name, at(path, text, match[0].strip().split("\n")[0]), command != "add_library", {name, renamed[1] if renamed else name}))
    return found


def assess_cmake(source, files, repository_name=""):
    # Flutter creates these files. They build an app only together with its Dart code, or are part of a plugin.
    dart = {path[:-len("pubspec.yaml")] for path in files if path.rsplit("/", 1)[-1] == "pubspec.yaml"}
    if dart:
        files = [path for path in files if not any(re.match(r"(windows|linux|android|ios|macos)/", path[len(folder):]) for folder in dart if path.startswith(folder))]
    lists = [path for path in files if path.rsplit("/", 1)[-1].lower() == "cmakelists.txt" and not THIRD_PARTY.search(path) and source.sizes.get(path, 0) < 1_000_000]
    if not lists:
        return None
    # Some projects define their programs in included files.
    lists += [path for path in files if re.search(r"(^|/)(?!Find)[^/]+\.cmake$", path) and not THIRD_PARTY.search(path) and source.sizes.get(path, 0) < 200_000]
    lists = sorted(lists, key=lambda path: (path.endswith(".cmake"), path.count("/"), path))[:120]
    presets = [path for path in files if re.search(r"(^|/)CMake(User)?Presets\.json$", path, re.I)]
    source.prefetch([*lists, *presets])
    programs = _cmake_programs(source, lists)
    if not programs:
        return technology("cmake", "C++ (CMake)", "preview", lists, app=None)
    wanted = simple(repository_name)
    _, main, _, titles = choose(source, programs, lambda item: item[1]["path"], lambda item: (
        shipped(source, set(map(simple, item[3]))), likeness(wanted, [simple(item[0])]) == 1, item[2], not HELPER.search(item[0]), likeness(wanted, [simple(item[0])]), -item[1]["path"].count("/")))
    arm = re.compile(r"clangarm64|aarch64-w64-mingw32|-A\s*\"?ARM64|GENERATOR_PLATFORM\S*ARM64|arm64-windows|(amd64|x64|x86)_arm64|vcvars\w*arm64|(?<![a-z])win(dows)?[-_]?arm64", re.I)
    targets, x64 = build_lines(source, files, arm) or arm_runner_jobs(source, files, re.compile(r"\b(cmake|ninja|msbuild)\b", re.I)), []
    for path in presets:
        for number, line in enumerate(source.read(path).splitlines(), 1):
            if re.search(r"\"(value|architecture|CMAKE_GENERATOR_PLATFORM|VCPKG_TARGET_TRIPLET|name)\"\s*:\s*\"[^\"]*arm64", line, re.I) and not re.search(r"mac|osx|darwin|linux|ios|android", line, re.I):
                targets.append(evidence(path, number, line))
            elif re.search(r"\"(value|architecture)\"\s*:\s*\"x64", line):
                x64.append(evidence(path, number, line))
    x64 += script_lines(source, files, re.compile(r"-A\s*\"?x64|x64-windows|vcvars64|GENERATOR_PLATFORM\S*x64|arch:\s*\"?(x64|amd64|win64)", re.I))
    flags = []
    for path in lists:
        for number, line in enumerate(source.read(path).splitlines(), 1):
            if re.search(r"/arch:(AVX|SSE)|-m(avx|sse|fma)", line, re.I) and not line.lstrip().startswith("#"):
                flags.append(evidence(path, number, line))
    findings = []
    if not targets:
        findings.append(finding("add-arm64-generator", "action", "No Windows Arm64 build was found",
                                "Configure with -A ARM64 (Visual Studio generator) or an Arm64 developer prompt (Ninja), and build dependencies for arm64-windows.",
                                (x64 or [main])[:4], "target"))
        findings += _libraries(source, files)
    if flags:
        findings.append(finding("x86-compiler-flags", "review", "The build sets x86 SIMD compiler flags", "Apply them only when the target processor is x86 or x64.", flags[:4], "code"))
    code, coverage = cpu_specific_code(source, files)
    if targets:
        code = [{**item, "level": "review"} for item in code]
    others = list(dict.fromkeys(item["path"] for _, item, *_ in programs if item["path"] != main["path"]))
    result = technology("cmake", "C++ (CMake)", "preview", [main["path"], *others], targets, findings + code, app=main["path"], desktop=True, program=True, shipped=shipped(source, set(map(simple, titles))))
    result["limits"].append(f"{coverage}. CMake was not run, so generated settings can be missed.")
    return result


# Build systems that are only recognized. Their files are not evaluated.
OTHER_BUILDS = (("qmake", r"\.pro$", r"^\s*TEMPLATE\s*[+]?=\s*(vc)?app\b|^\s*TARGET\s*="), ("Meson", r"(^|/)meson\.build$", r"\bexecutable\s*\("),
                ("Premake", r"(^|/)premake\d?\.lua$", r"\bkind\s*\(?\s*[\"'](WindowedApp|ConsoleApp)"), ("xmake", r"(^|/)xmake\.lua$", r"set_kind\([\"']binary|\btarget\("),
                ("SCons", r"(^|/)SConstruct$", r"\.Program\s*\("), ("Makefile", r"(^|/)(GNU)?makefile(\.(mingw|win\w*|msvc|vc))?$|(^|/)[^/]+\.mak$", r"\.exe\b|windres|mingw"))


def assess_other(source, files, repository_name=""):
    """C and C++ apps with another build system. The code and the workflows can still be read."""
    code = [path for path in files if CPP.search(path) and not THIRD_PARTY.search(path)]
    if not code:
        return None
    for name, pattern, program in OTHER_BUILDS if len(code) >= 3 else ():
        paths = sorted((path for path in files if re.search(pattern, path, re.I) and not THIRD_PARTY.search(path) and not NOT_AN_APP.search(path)
                        and source.sizes.get(path, 0) < 300_000), key=lambda path: (path.count("/"), path))[:20]
        source.prefetch(paths)
        paths = [path for path in paths if re.search(program, source.read(path), re.M | re.I)]
        if not paths:
            continue
        wanted = simple(repository_name)
        main = choose(source, paths, lambda path: path, lambda path: (likeness(wanted, {simple(path.rsplit("/", 1)[-1].rsplit(".", 1)[0])}), -path.count("/")))
        arm = re.compile(r"(amd64|x64|x86)_arm64|vcvars\w*arm64|aarch64-w64-mingw32|clangarm64|(?<![a-z])win(dows)?[-_]?arm64|arm64-windows", re.I)
        targets = build_lines(source, files, arm) or arm_runner_jobs(source, files, re.compile(r"\b(qmake\d?|meson|premake\d?|xmake|scons|n?make|jom|ninja|msbuild)\b", re.I))
        findings = [] if targets else [finding("add-arm64-compiler", "action", "No Windows Arm64 build was found",
                                               f"Run {name} with a compiler for Arm64: the Visual Studio Arm64 tools, or llvm-mingw. Build its libraries for Arm64 too.",
                                               [at(main, source.read(main), source.read(main).split("\n")[0])], "target"), *_libraries(source, files)]
        code_findings, coverage = cpu_specific_code(source, files)
        if targets:
            code_findings = [{**item, "level": "review"} for item in code_findings]
        result = technology("cpp", f"C++ ({name})", "preview", [main, *(path for path in paths if path != main)], targets, findings + code_findings, app=main, desktop=False, program=True)
        result["limits"].append(f"{coverage}. {name} files were not evaluated.")
        return result
    return _compiler_command(source, files, code)


COMPILER = re.compile(r"(?<![\w./-])(cl|clang-cl)(\.exe)?[\"']?\s[^#\n]*\.(c|cc|cpp|cxx)\b|(?<![\w./-])((x86_64-w64-mingw32-)?(gcc|g\+\+)|clang(\+\+)?)(\.exe)?[\"']?\s[^#\n]*\.exe\b", re.I)


# Libraries, single object files, tests of the compiler, and lines that only mention a command.
NOT_A_PROGRAM = re.compile(r"(^|\s)([/-](LD|c)|-shared)\b|\b(echo|write-host|findstr|grep|select-string)\b|(?<![a-z])(conftest|tests?|smoke|hello|probe|bench\w*|examples?|samples?|demos?)(?![a-z])", re.I)


def _compiler_command(source, files, code):
    """A program that a build script compiles without any project file."""
    commands = [item for item in script_lines(source, files, COMPILER) if not NOT_AN_APP.search(item["path"]) and not NOT_A_PROGRAM.search(item["excerpt"])]
    if not commands:
        return None
    arm = re.compile(r"(amd64|x64|x86)_arm64|vcvars\w*arm64|aarch64-w64-mingw32|clangarm64|--target=(aarch64|arm64)|arch:\s*\S*arm64|-arch[= ]arm64", re.I)
    targets = build_lines(source, files, arm) or arm_runner_jobs(source, files, COMPILER)
    findings = [] if targets else [finding("add-arm64-compiler", "action", "No Windows Arm64 build was found",
                                           "Run the same command with a compiler for Arm64: the Visual Studio Arm64 tools, or llvm-mingw. Build its libraries for Arm64 too.",
                                           commands[:4], "target"), *_libraries(source, files)]
    problems, coverage = cpu_specific_code(source, files)
    if targets:
        problems = [{**item, "level": "review"} for item in problems]
    result = technology("cpp", "C++ (compiler command)", "preview", [commands[0]["path"]], targets, findings + problems, app=commands[0]["path"], desktop=False, program=True, fallback=True)
    result["limits"].append(f"{coverage}. The build script was not run.")
    return result
