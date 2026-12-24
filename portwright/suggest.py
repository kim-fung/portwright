"""Propose the electron-builder change that adds a Windows Arm64 installer. Prints a diff and never writes to the target."""

import difflib
import json
import re
from pathlib import Path

from .check import BUILDER_CONFIG, IGNORED, UPDATERS, LocalSource, custom_updaters, windows_block

SEPARATE_INSTALLERS = (26, 0, 0)  # first electron-builder with nsis.buildUniversalInstaller
ARCH_AWARE_UPDATER = (6, 6, 8)  # an earlier electron-updater installs the first .exe listed


def _arches(value) -> list[str]:
    return [value] if isinstance(value, str) else list(value or [])


def _add_arm64(targets) -> tuple[list, bool]:
    result, changed = [], False
    for target in [targets] if isinstance(targets, (str, dict)) else list(targets or ["nsis"]):
        entry = {"target": target} if isinstance(target, str) else dict(target)
        arches = _arches(entry.get("arch")) or ["x64"]
        if entry.get("target") == "nsis" and "arm64" not in arches:
            entry["arch"] = [*arches, "arm64"]
            changed = True
            result.append(entry)
        else:
            result.append(target)
    return result, changed


def _version(value) -> tuple[int, ...]:
    """Lowest version a simple range allows. Anything unclear counts as too old."""
    match = re.fullmatch(r"[\^~]?(\d+)\.(\d+)\.(\d+)(?:-[\w.-]+)?", str(value).strip())
    return tuple(int(part) for part in match.groups()) if match else (0, 0, 0)


def _tool_versions(source) -> tuple[tuple[int, ...], tuple[int, ...] | None]:
    builders, updaters = [], []
    for path in source.files:
        if path.rsplit("/", 1)[-1] != "package.json" or IGNORED.search(path):
            continue
        manifest = json.loads(source.read(path))
        if not isinstance(manifest, dict):
            continue
        packages = {**(manifest.get("devDependencies") or {}), **(manifest.get("dependencies") or {})}
        if "electron-builder" in packages:
            builders.append(_version(packages["electron-builder"]))
        for name in UPDATERS & set(packages):
            updaters.append(_version(packages[name]) if name == "electron-updater" else (0, 0, 0))
    if custom_updaters(source, source.files):
        updaters.append((0, 0, 0))
    return min(builders, default=(0, 0, 0)), min(updaters, default=None)


def _combined_reason(patterns, builder, updater, before: str = "") -> str | None:
    """Explain why one combined installer is needed, or return None when separate installers are safe."""
    if "x64" in before and "ia32" in before:
        return ("The app already ships one installer for several processors. "
                "Splitting it would change what existing users download.")
    pattern = next((value for value in patterns if value), None)
    if pattern and "${arch}" not in pattern:
        return "The custom installer name has no ${arch}, so separate installers would overwrite each other."
    if pattern:
        if builder < SEPARATE_INSTALLERS:
            raise ValueError("Upgrade to electron-builder 26 or newer first, so separate installers can be built.")
        if updater is not None and updater < ARCH_AWARE_UPDATER:
            raise ValueError("Change the updater to choose by processor first (electron-updater 6.6.8 or newer does). "
                             "Otherwise x64 users can be given the Arm64 installer.")
        return None
    if updater is not None:
        return ("The app updates itself and its x64 installer name has no architecture, "
                "so separate installers could give x64 users the Arm64 build.")
    if builder < SEPARATE_INSTALLERS:
        return "Separate installers need electron-builder 26 or newer."
    return None


def _package_json(text: str, versions) -> tuple[str, str | None]:
    manifest = json.loads(text)
    indent = re.search(r"\n([ \t]+)\"", text)
    unit = indent.group(1) if indent else "  "

    def dump(value):
        body = json.dumps(value, indent="\t" if "\t" in unit else len(unit), ensure_ascii=False)
        return body + ("\n" if text.endswith("\n") else "")

    if dump(manifest) != text:
        raise ValueError("package.json uses custom formatting, so a clean diff cannot be generated.")
    build = manifest["build"]
    windows = build.setdefault("win", {})
    before = json.dumps([target for target in windows.get("target") or [] if isinstance(target, dict)
                         and target.get("target") == "nsis"]) if isinstance(windows.get("target"), list) else ""
    windows["target"], changed = _add_arm64(windows.get("target"))
    if not changed:
        raise ValueError("No NSIS target without Arm64 was found.")
    nsis = build.get("nsis") or {}
    names = (nsis.get("artifactName"), windows.get("artifactName"), build.get("artifactName"))
    reason = _combined_reason(names, *versions, before)
    if reason is None:
        build.setdefault("nsis", {})["buildUniversalInstaller"] = False
    return dump(manifest), reason


def _yaml_value(text: str, block: str | None, key: str) -> str | None:
    if block is None:
        match = re.search(rf"^{key}:\s*(\S.*)$", text, re.M)
    else:
        section = re.search(rf"^{block}:[ \t]*\n((?:[ \t]+.*\n|[ \t]*\n)*)", text + "\n", re.M)
        match = re.search(rf"^\s+{key}:\s*(\S.*)$", section.group(1), re.M) if section else None
    return match.group(1) if match else None


def _yaml(path: str, text: str, versions) -> tuple[str, str | None]:
    block = windows_block(path, text)
    lines = text.split("\n")
    changed, before = False, ""
    for position, (number, line) in enumerate(block):
        match = re.match(r"(\s*)-\s*(?:target:\s*)?[\"']?nsis[\"']?\s*$", line)
        if not match:
            continue
        pad = match.group(1)
        following = block[position + 1][1] if position + 1 < len(block) else ""
        for _, item in block[position + 1:]:
            if re.match(r"\s*-\s*(target:|[\"']?(?!x64|ia32|arm64|armv7l)\w)", item):
                break
            before += item
        inline = re.match(r"\s+arch:\s*(?:\[([^\]]*)\]|([\w-]+))\s*$", following)
        if "target:" not in line:
            lines[number - 1] = f"{pad}- target: nsis\n{pad}  arch: [x64, arm64]"
        elif inline:
            arches = [item.strip(" \"'") for item in (inline.group(1) or inline.group(2)).split(",") if item.strip()]
            if "arm64" in arches:
                continue
            lines[number] = f"{pad}  arch: [{', '.join([*arches, 'arm64'])}]"
        elif re.match(r"\s+arch:\s*$", following):
            items = []
            for item_number, item in block[position + 2:]:
                if not re.match(r"\s+-\s*[\"']?(x64|ia32|arm64|armv7l)[\"']?\s*$", item):
                    break
                items.append((item_number, item))
            if not items or any("arm64" in item for _, item in items):
                continue
            last, item = items[-1]
            lines[last - 1] = item + "\n" + re.match(r"\s*", item).group() + "- arm64"
        else:
            lines[number - 1] = f"{line}\n{pad}  arch: [x64, arm64]"
        changed = True
    if not changed:
        raise ValueError("No simple NSIS target without Arm64 was found.")
    names = [_yaml_value(text, block_name, "artifactName") for block_name in ("nsis", "win", None)]
    reason = _combined_reason(names, *versions, before)
    result = "\n".join(lines)
    if reason is None:
        if re.search(r"^nsis:[ \t]*$", result, re.M):
            result = re.sub(r"^nsis:[ \t]*$", "nsis:\n  buildUniversalInstaller: false", result, count=1, flags=re.M)
        else:
            result = result.rstrip("\n") + "\nnsis:\n  buildUniversalInstaller: false\n"
    return result, reason


def _depth(text: str, offset: int) -> int:
    return text.count("{", 0, offset) - text.count("}", 0, offset)


def _script_section(text: str, key: str, depth: int) -> tuple[int, int] | None:
    """Return the offsets inside `key: { ... }` at the given brace depth."""
    for match in re.finditer(rf"""(?<![\w.])["']?{key}["']?\s*:\s*\{{""", text):
        if _depth(text, match.start()) == depth:
            level = 0
            for offset in range(match.end() - 1, len(text)):
                level += {"{": 1, "}": -1}.get(text[offset], 0)
                if level == 0:
                    return match.end(), offset
    return None


def _script_target(body: str) -> str:
    """Add Arm64 to a literal NSIS target. Anything computed is left for a person."""
    unsupported = ValueError("No simple NSIS target without Arm64 was found.")
    if re.search(r"^\s*//.*\btarget\b|/\*", body, re.M):
        raise unsupported
    match = re.search(r"\btarget\s*:\s*", body)
    if not match:
        raise unsupported
    head, rest = body[:match.end()], body[match.end():]
    single = re.match(r"""(["'])nsis\1""", rest)
    if single:
        quote = single.group(1)
        return f"{head}[{{ target: {quote}nsis{quote}, arch: [{quote}x64{quote}, {quote}arm64{quote}] }}]{rest[single.end():]}"
    if not rest.startswith("["):
        raise unsupported
    level = 0
    for end, character in enumerate(rest):
        level += {"[": 1, "]": -1}.get(character, 0)
        if level == 0:
            break
    items, tail = rest[:end + 1], rest[end + 1:]
    entry = re.search(r"""\{[^{}]*\btarget\s*:\s*(["'])nsis\1[^{}]*\}""", items)
    if entry:
        quote, value = entry.group(1), entry.group()
        if "arm64" in value:
            raise unsupported
        arch = re.search(r"""(\barch\s*:\s*\[[^\]]*["'])(\s*,?\s*\])""", value)
        if arch:
            separator = re.search(r"""(\n\s*)["'][^"'\n]*["']$""", arch.group(1))
            join = "," + (separator.group(1) if separator else " ")
            changed = value[:arch.end(1)] + join + f"{quote}arm64{quote}" + value[arch.end(1):]
        elif re.search(r"\barch\b", value):
            raise unsupported
        else:
            changed = re.sub(r"""(\btarget\s*:\s*(["'])nsis\2)""", rf"\1, arch: [{quote}x64{quote}, {quote}arm64{quote}]", value, count=1)
        return head + items[:entry.start()] + changed + items[entry.end():] + tail
    bare = re.search(r"""(?<=[\[,\s])(["'])nsis\1(?=\s*[,\]])""", items)
    if not bare:
        raise unsupported
    quote = bare.group(1)
    changed = f"{{ target: {quote}nsis{quote}, arch: [{quote}x64{quote}, {quote}arm64{quote}] }}"
    return head + items[:bare.start()] + changed + items[bare.end():] + tail


def _script(text: str, versions) -> tuple[str, str | None]:
    match = re.search(r"""^([ \t]*)["']?win["']?\s*:\s*\{""", text, re.M)
    if not match:
        raise ValueError("No simple NSIS target without Arm64 was found.")
    depth = _depth(text, match.start())
    start, end = _script_section(text, "win", depth)
    nsis = _script_section(text, "nsis", depth)
    name = r"""\bartifactName\s*:\s*(["'`])(.*?)\1"""
    names = []
    for section in (nsis, (start, end)):
        body = text[slice(*section)] if section else ""
        found = re.search(name, body)
        if "artifactName" in body and not found:
            raise ValueError("The installer name is computed, so its effect cannot be checked.")
        names.append(found.group(2) if found else None)
    names.append(next((item.group(2) for item in re.finditer(name, text) if _depth(text, item.start()) == depth), None))
    entry = re.search(r"""\{[^{}]*\btarget\s*:\s*(["'])nsis\1[^{}]*\}""", text[start:end])
    reason = _combined_reason(names, *versions, entry.group() if entry else "")
    edits = [(start, end, _script_target(text[start:end]))]
    if reason is None:
        pad = match.group(1)
        if nsis:
            inner = re.match(r"\n([ \t]*)", text[nsis[0]:nsis[1]])
            lead = "\n" + inner.group(1) if inner else " "
            edits.append((nsis[0], nsis[0], f"{lead}buildUniversalInstaller: false,"))
        else:
            edits.append((match.start(), match.start(), f"{pad}nsis: {{ buildUniversalInstaller: false }},\n"))
    for first, last, value in sorted(edits, reverse=True):
        text = text[:first] + value + text[last:]
    return text, reason


def suggest(target: str) -> dict:
    source = LocalSource(Path(target))
    problems = []
    versions = _tool_versions(source)
    for path in source.files:
        if IGNORED.search(path):
            continue
        name = path.rsplit("/", 1)[-1]
        is_yaml = BUILDER_CONFIG.search(path) and name.endswith((".yml", ".yaml"))
        is_script = BUILDER_CONFIG.search(path) and re.search(r"\.([cm]?js|ts)$", name)
        if not is_yaml and not is_script and name != "package.json":
            if BUILDER_CONFIG.search(path):
                problems.append(f"{path}: edit this file by hand; this format is not supported.")
            continue
        text = (source.root / path).read_bytes().decode("utf-8")
        before = text.replace("\r\n", "\n")
        if name == "package.json":
            manifest = json.loads(before)
            if not isinstance(manifest, dict) or not isinstance(manifest.get("build"), dict):
                continue
        elif not windows_block(path, before):
            continue
        try:
            after, reason = (_package_json(before, versions) if name == "package.json"
                             else _script(before, versions) if is_script else _yaml(path, before, versions))
        except ValueError as error:
            problems.append(f"{path}: {error}")
            continue
        diff = "\n".join(difflib.unified_diff(before.split("\n"), after.split("\n"), f"a/{path}", f"b/{path}", lineterm=""))
        return {"path": path, "diff": diff + "\n", "combined_reason": reason,
                "updates": versions[1] is not None, "script": bool(is_script)}
    raise ValueError(" ".join(problems) or "No electron-builder configuration was found.")


def render_suggestion(result: dict) -> str:
    if result["combined_reason"]:
        effect = ("This keeps one installer and adds Arm64 to it, so the download will be much larger.\n"
                  f"Why: {result['combined_reason']}")
    else:
        effect = "This builds separate x64 and Arm64 installers."
    checks = [
        "- Build it, and confirm every native file in the Arm64 package is ARM64.",
        "- Launch the Arm64 app on a Windows on Arm device and try its main task.",
    ]
    if result["updates"]:
        checks.append("- Test an update on both x64 and Arm64, starting from an app version people already have installed.")
    if result["script"]:
        checks.insert(0, "- This file is code. Check that nothing else in it, or in a file it imports, overrides these settings.")
    return "\n".join([
        f"PORTWRIGHT SUGGESTION {result['path']} (not applied)",
        effect,
        "",
        result["diff"].rstrip("\n"),
        "",
        "Before merging:",
        *checks,
    ]) + "\n"
