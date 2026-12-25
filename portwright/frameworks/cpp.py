"""C and C++ projects: Visual Studio (MSBuild) and CMake."""

import re
import xml.etree.ElementTree as ET
from pathlib import PurePosixPath

from .common import THIRD_PARTY, at, cpu_specific_code, evidence, finding, imported, script_lines, technology
from ..discovery import _project

ARM_PLATFORMS = ("arm64", "arm64ec")
NOT_AN_APP = re.compile(r"(^|[/._-])(unit|g)?(tests?|testing|benchmarks?|samples?|demo|examples?|fuzz\w*|setup|installer|uninstall\w*)([/._-]|proj|$)", re.I)


def _name(element):
    return element.tag.rsplit("}", 1)[-1]


def _read(source, path, files=()):
    text = source.read(path)
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None
    try:
        root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text))
    except ET.ParseError:
        return None
    configurations = [item.get("Include") or "" for item in root.iter() if _name(item) == "ProjectConfiguration"]
    if not configurations:
        # Some repositories keep the platform list in a shared property sheet.
        for name in imported(source, files, path, text):
            shared = source.read(name)
            if "ProjectConfiguration " in shared:
                return {**(_read(source, name) or {}), "path": path, "defined_in": name, "text": shared, "kinds": re.findall(r"<ConfigurationType>\s*(\w+)", text)}
    kinds = [(item.text or "").strip() for item in root.iter() if _name(item) == "ConfigurationType"]
    assembly = [item.get("Include") or "" for item in root.iter()
                if _name(item) in ("MASM", "NASM", "YASM", "CustomBuild") and (item.get("Include") or "").lower().endswith((".asm", ".s"))]
    linked = []
    for group in root.iter():
        if _name(group) in ("ItemDefinitionGroup", "PropertyGroup") and "x64" in (group.get("Condition") or "").lower():
            for item in group.iter():
                if _name(item) in ("AdditionalDependencies", "AdditionalLibraryDirectories", "LibraryPath"):
                    linked += [part.strip() for part in (item.text or "").split(";")
                               if re.search(r"(?<![a-z0-9])(x64|amd64|win64)(?![a-z0-9])", part, re.I) and "$(platform)" not in part.lower()]
    return {"path": path, "defined_in": path, "text": text, "configurations": configurations, "kinds": kinds, "assembly": assembly,
            "linked": list(dict.fromkeys(linked)),
            "platforms": {item.split("|")[-1].lower() for item in configurations}}


def assess_msbuild(source, files, repository_name=""):
    paths = [path for path in files if path.lower().endswith(".vcxproj")][:120]
    if not paths:
        return None
    source.prefetch(paths)
    projects = [item for item in (_read(source, path, files) for path in paths) if item and item.get("platforms")]
    own = [item for item in projects if not THIRD_PARTY.search(item["path"]) and not NOT_AN_APP.search(item["path"])]
    apps = [item for item in own if {"Application", "DynamicLibrary"} & set(item["kinds"])]
    if not apps:
        return technology("msbuild", "C++ (Visual Studio)", "supported", paths, app=None)

    def score(item):
        name = re.sub(r"[^a-z0-9]", "", PurePosixPath(item["path"]).stem.lower())
        wanted = re.sub(r"[^a-z0-9]", "", repository_name.lower())
        return (bool(wanted) and name == wanted, "Application" in item["kinds"], bool(wanted) and (wanted in name or name in wanted), "x64" in item["platforms"], -item["path"].count("/"), len(item["text"]))

    main = max(apps, key=score)
    targets, findings = [], []
    arm = [pair for pair in main["configurations"] if pair.split("|")[-1].lower() in ARM_PLATFORMS]
    if arm:
        targets.append(at(main["defined_in"], main["text"], f'"{next((item for item in arm if item.lower().startswith("release|")), arm[-1])}"'))
        solutions = [path for path in files if path.lower().endswith((".sln", ".slnx")) and not THIRD_PARTY.search(path)]
        if solutions and not any(re.search(r"\|\s*ARM64|\"ARM64", source.read(path), re.I) for path in solutions[:8]):
            findings.append(finding("solution-without-arm64", "action", "The project defines ARM64, but no solution file does",
                                    "In Visual Studio, open Configuration Manager and add ARM64 as a solution platform.",
                                    [{"path": path, "line": None, "excerpt": ""} for path in solutions[:3]], "target"))
        if main["defined_in"] == main["path"]:
            findings += _configured_issues(files, main)
    else:
        pair = next((item for item in main["configurations"] if item.lower().endswith("|x64")), None) or next(iter(main["configurations"]), "")
        findings.append(finding("add-arm64-platform", "action", f"{PurePosixPath(main['path']).name} has no ARM64 configuration",
                                "In Visual Studio, open Configuration Manager, add the ARM64 platform and copy settings from x64."
                                if "x64" in main["platforms"] else "Add ARM64 in Configuration Manager. The project is 32-bit only, so check pointer-size assumptions too.",
                                [at(main["defined_in"], main["text"], f'"{pair}"')], "target"))
    missing = [item for item in projects if item is not main and "x64" in item["platforms"] and not set(ARM_PLATFORMS) & item["platforms"]
               and not NOT_AN_APP.search(item["path"])]
    if missing:
        findings.append(finding("other-projects", "review", f"{len(missing)} other C++ project(s) have x64 but not ARM64",
                                "Add ARM64 to each one the app needs, including static libraries.",
                                [{"path": item["path"], "line": None, "excerpt": ""} for item in missing], "target"))
    if not arm and main["assembly"]:
        findings.append(finding("x64-assembly", "blocker", f"{len(main['assembly'])} assembly file(s) are part of the build",
                                "Replace each with C++ or Arm64 assembly, or build without it on Arm64 if there is a C++ fallback.",
                                [at(main["path"], main["text"], name) for name in main["assembly"]], "code"))
    linked = [(item, name) for item in ([main] if not arm else []) for name in item["linked"]]
    if linked:
        findings.append(finding("x64-library-path", "review", f"{len(linked)} library path(s) or file(s) are named for x64",
                                "Build or download the Arm64 version of each library and point the ARM64 configuration at it.",
                                [at(item["path"], item["text"], name) for item, name in linked], "dependency"))
    code, coverage = cpu_specific_code(source, files)
    if targets:
        # An Arm64 configuration suggests this code already has a path. Keep it visible, not blocking.
        code = [{**item, "level": "review"} for item in code]
    result = technology("msbuild", "C++ (Visual Studio)", "supported", [main["path"], *(item["path"] for item in apps if item is not main)],
                        targets, findings + code, app=main["path"], desktop=True)
    result["limits"].append(f"{coverage}. MSBuild was not evaluated, so imported settings can be missed.")
    return result


def _configured_issues(files, main):
    """Reuse the precompiled-header and missing-library rules from the detailed workflow."""
    try:
        _, issues = _project(main["path"], main["text"], None, {path.casefold() for path in files})
    except (ValueError, KeyError, ET.ParseError):
        return []
    return [finding(item["code"], "action", item["title"], item["why"], item["evidence"][:4], "target") for item in issues]


def assess_cmake(source, files, repository_name=""):
    lists = [path for path in files if path.rsplit("/", 1)[-1].lower() == "cmakelists.txt" and not THIRD_PARTY.search(path)]
    if not lists:
        return None
    lists = sorted(lists, key=lambda path: (path.count("/"), path))[:40]
    presets = [path for path in files if re.search(r"(^|/)CMake(User)?Presets\.json$", path, re.I)]
    source.prefetch([*lists, *presets])
    programs = []
    for path in lists:
        text = source.read(path)
        match = re.search(r"^\s*(add_executable|qt\d?_add_executable|kde_add_executable|wx_add_executable)\s*\(\s*([^\s)]+)", text, re.M | re.I)
        if match and not NOT_AN_APP.search(path) and not NOT_AN_APP.search(match[2]):
            programs.append(at(path, text, match[0].strip()))
    if not programs:
        return technology("cmake", "C++ (CMake)", "preview", lists, app=None)
    targets, x64 = [], []
    arm = re.compile(r"-A\s*\"?ARM64|GENERATOR_PLATFORM\S*ARM64|arm64-windows|(amd64|x64|x86)_arm64|vcvars\w*arm64|win(dows)?[-_]?arm64", re.I)
    for item in script_lines(source, files, arm):
        targets.append(item)
    for path in presets:
        for number, line in enumerate(source.read(path).splitlines(), 1):
            if re.search(r"\"(value|architecture|CMAKE_GENERATOR_PLATFORM|VCPKG_TARGET_TRIPLET|name)\"\s*:\s*\"[^\"]*(arm64)[^\"]*\"", line, re.I) and not re.search(r"mac|osx|darwin|linux|ios|android", line, re.I):
                targets.append(evidence(path, number, line))
            elif re.search(r"\"(value|architecture)\"\s*:\s*\"x64", line):
                x64.append(evidence(path, number, line))
    x64 += script_lines(source, files, re.compile(r"-A\s*\"?x64|x64-windows|vcvars64|GENERATOR_PLATFORM\S*x64|arch:\s*\"?(x64|amd64|win64)", re.I))
    flags = []
    for path in lists:
        text = source.read(path)
        for number, line in enumerate(text.splitlines(), 1):
            if re.search(r"/arch:(AVX|SSE)|-m(avx|sse|fma)\w*", line, re.I) and not line.lstrip().startswith("#"):
                flags.append(evidence(path, number, line))
    findings = []
    if not targets:
        findings.append(finding("add-arm64-generator", "action", "No Windows Arm64 build was found",
                                "Configure with -A ARM64 (Visual Studio generator) or an Arm64 developer prompt (Ninja), and build dependencies for arm64-windows.",
                                (x64 or programs)[:4], "target"))
    if flags:
        findings.append(finding("x86-compiler-flags", "review", "The build sets x86 SIMD compiler flags", "Apply them only when the target processor is x86 or x64.", flags[:4], "code"))
    code, coverage = cpu_specific_code(source, files)
    if targets:
        code = [{**item, "level": "review"} for item in code]
    result = technology("cmake", "C++ (CMake)", "preview", [item["path"] for item in programs], targets, findings + code, app=programs[0]["path"], desktop=True)
    result["limits"].append(f"{coverage}. CMake was not run, so generated settings can be missed.")
    return result
