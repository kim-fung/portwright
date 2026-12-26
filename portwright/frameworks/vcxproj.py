"""Settings in a Visual Studio C++ project that ARM64 lacks and x64 has."""

import html
import posixpath
import re
import xml.etree.ElementTree as ET

NS = {"m": "http://schemas.microsoft.com/developer/msbuild/2003"}


def _xml(text: str) -> ET.Element:
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("DTD/entity declarations are outside the supported manifest scope.")
    return ET.fromstring(text)


def _pair(condition: str | None) -> str:
    if not condition:
        return "*"
    match = re.fullmatch(
        r"""\s*['"]\$\(\s*Configuration\s*\)\|\$\(\s*Platform\s*\)['"]\s*==\s*['"]([^'"]+)['"]\s*""",
        condition, re.I,
    )
    return match.group(1) if match else "?"


def _line(text: str, needle: str, start: int = 0) -> int:
    offset = text.find(needle, start)
    if offset < 0:
        raise ValueError(f"Cannot locate source evidence for {needle!r}.")
    return text.count("\n", 0, offset) + 1


def _evidence(path: str, line: int, text: str) -> dict:
    return {"path": path, "line": line, "excerpt": text.splitlines()[line - 1].strip()}


def _item_line(text: str, source: str) -> int:
    pattern = r"""<(?:[\w.-]+:)?ClCompile\b[^>]*\bInclude\s*=\s*(['"])(.*?)\1"""
    for match in re.finditer(pattern, text):
        if html.unescape(match.group(2)) == source:
            return text.count("\n", 0, match.start()) + 1
    raise ValueError(f"Cannot locate the compile item for {source!r}.")


def missing_arm64_settings(path: str, text: str, files: set) -> list[dict]:
    """What an ARM64 configuration lacks. `files` holds every path in the project, in lower case."""
    tree = _xml(text)
    configurations = [e.attrib["Include"] for e in tree.findall(".//m:ProjectConfiguration", NS)]
    arm = [pair for pair in configurations if pair.split("|")[-1].upper() == "ARM64"]
    pch_modes = {}
    relative_libraries = {}
    for group in tree.findall("m:ItemDefinitionGroup", NS):
        pair = _pair(group.get("Condition"))
        if pair not in arm:
            continue
        pch_modes[pair] = group.findtext("m:ClCompile/m:PrecompiledHeader", namespaces=NS)
        for node in group.findall("m:Link/m:AdditionalDependencies", NS):
            for value in (node.text or "").split(";"):
                value = value.strip()
                if value.lower().endswith(".lib") and ("\\" in value or "/" in value) and "$(" not in value:
                    relative_libraries.setdefault(value, []).append(pair)
    items = []
    for item in tree.findall("m:ItemGroup/m:ClCompile", NS):
        modes = {_pair(e.get("Condition")): e.text for e in item.findall("m:PrecompiledHeader", NS)}
        if "Include" in item.attrib:
            items.append((item.attrib["Include"], modes))
    missing = []
    no_creator = []
    for pair in arm:
        if pch_modes.get(pair) != "Use":
            continue
        configuration = pair.split("|")[0]
        if not any(modes.get(pair, modes.get("*")) == "Create" for _, modes in items):
            no_creator.append(pair)
        for source, modes in items:
            if pair in modes or "*" in modes or "?" in modes:
                continue
            reference = {
                value for key, value in modes.items()
                if key in {f"{configuration}|x64", f"{configuration}|Win32"}
            }
            if len(reference) == 1 and next(iter(reference)) in {"Create", "NotUsing"}:
                missing.append({
                    "source": source, "configuration": pair, "value": next(iter(reference)),
                    "line": _item_line(text, source),
                })
    findings = []
    if missing or no_creator:
        ordered = sorted(missing, key=lambda item: (item["value"] != "Create", item["line"]))
        evidence_lines = list(dict.fromkeys(item["line"] for item in ordered))
        if not evidence_lines:
            evidence_lines = [_line(text, "<PrecompiledHeader>Use</PrecompiledHeader>")]
        findings.append({
            "code": "arm64-pch-metadata", "level": "source-backed",
            "title": "ARM64 lacks some of the x64 precompiled header settings",
            "why": "Some files create or skip the precompiled header only for x64. Give ARM64 the same per-file settings, or the build stops.",
            "evidence": [_evidence(path, line, text) for line in evidence_lines],
            "configurations_without_creator": no_creator,
            "proposed_overrides": missing,
            "limits": "Simple equality conditions only; imported properties and compiler behavior are not evaluated.",
        })
    for library, pairs in relative_libraries.items():
        name = posixpath.normpath(posixpath.join(posixpath.dirname(path), library.replace("\\", "/")))
        if not name.startswith("..") and name.casefold() not in files:
            findings.append({
                "code": "missing-native-input", "level": "source-backed",
                "title": f"A library the project links to is not in the repository: {library}",
                "why": "Find out where it comes from, then get or build an Arm64 version.",
                "evidence": [_evidence(path, _line(text, library), text)],
                "configurations": pairs,
                "limits": "May be generated by another step; this is not an observed linker failure.",
            })
    return findings
