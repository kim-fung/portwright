"""Small project changes for .NET apps."""

import io
import re

from ..pe import manifest_opts_in, read_binary
from ..sources import ARM64
from .common import plain_name
from .dotnet import Project, _solution_builds, applies_to_anycpu, framework_state, manifest_path, pinned, publish_command, shared_settings

ANY_CPU = re.compile(r"any ?cpu", re.I)
SETTING = '<supportedArchitectures xmlns="http://schemas.microsoft.com/SMI/2024/WindowsSettings">amd64 arm64</supportedArchitectures>'


def _text(source, path):
    data = source.read_bytes(path)
    try:
        # Keep a byte order mark and the original line endings so the patch applies.
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path}: expected UTF-8 text.") from error


def _blank_comments(text):
    """The same text, at the same offsets, without anything inside comments."""
    return re.sub(r"<!--.*?(?:-->|\Z)", lambda match: " " * len(match[0]), text, flags=re.S)


def _newline(text, position):
    """The line ending used there. Some files mix them, and a patch must not touch the other lines."""
    end = text.find("\n", position)
    return "\r\n" if text[end - 1:end] == "\r" or end < 0 and "\r\n" in text else "\n"


def _insert_after(text, match, lines):
    start = text.rfind("\n", 0, match.start()) + 1
    indent = re.match(r"[ \t]*", text[start:])[0]
    newline = _newline(text, match.end())
    return text[:match.end()] + "".join(f"{newline}{indent}{line}" for line in lines) + text[match.end():]


def _manifest(text, path):
    """Add the setting beside the app's existing Windows settings. This form works with every Visual Studio version."""
    plain = _blank_comments(text)
    if "supportedArchitectures" in plain:
        raise ValueError(f"{path}: already names supportedArchitectures. Review it by hand.")
    found = [match for match in re.finditer(r"<(?:[\w.-]+:)?windowsSettings\b[^<>]*>", plain) if not match[0].endswith("/>")]
    changes = []
    if len(found) == 1:
        start = text.rfind("\n", 0, found[0].start()) + 1
        indent = re.match(r"[ \t]*", text[start:])[0]
        end = found[0].end()
        changes.append(text[:end] + f"{_newline(text, end)}{indent}  {SETTING}" + text[end:])
    close = plain.rfind("</assembly>")
    if close >= 0:
        block = ['  <application xmlns="urn:schemas-microsoft-com:asm.v3">', "    <windowsSettings>", f"      {SETTING}", "    </windowsSettings>", "  </application>"]
        newline = _newline(text, max(text.rfind("\n", 0, close), 0))
        changes.append(text[:close] + newline.join(block) + newline + text[close:])
    # Windows ignores the setting in some positions, so only offer a result that the inspector accepts.
    for changed in changes:
        if manifest_opts_in(changed):
            return changed
    raise ValueError(f"{path}: expected a plain application manifest. Add supportedArchitectures by hand.")


def _others(project):
    """Platforms beside AnyCPU. Their builds must stay as they are."""
    return [name for name in project.platforms if name.lower().replace(" ", "") != "anycpu"]


def _verify(source, files, project, texts):
    """Refuse a change unless the finished project files show that it works and leaves the other builds alone."""
    path = project.path

    def read(name):
        return texts.get(name) or source.read(name)

    def last(name, value):
        return next((where["path"] for item, _, where in reversed(project.all(name)) if item.lower() == value), path)

    release, emulated = framework_state(project, files, project.build(None, "AnyCPU", texts), read), []
    if release["processor"] and release["processor"].lower() != "anycpu":
        raise ValueError(f"{path}: the {project.release} build sets PlatformTarget to {release['processor']}. Change it to AnyCPU first if the app has no x86 or x64 DLLs of its own.")
    if release["narrow"]:
        raise ValueError(f"{last('Prefer32Bit', 'true')}: turns on Prefer32Bit after the change. Turn it off there first.")
    if not release["native"]:
        names = [name for name in ("PlatformTarget", "Prefer32Bit", "PreferNativeArm64", "ApplicationManifest") if project.build(None, "AnyCPU", texts).value(name) is None]
        if not names:
            raise ValueError(f"{last('PreferNativeArm64', 'false')}: PreferNativeArm64 is turned off again after the change. Remove that first.")
        names = " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
        raise ValueError(f"{path}: {names} {'depend' if ' and ' in names else 'depends'} on a condition or an imported file, "
                         "so the result cannot be proven. Make the change by hand, then run `portwright inspect` on the build.")
    for name in project.configurations:
        state = framework_state(project, files, project.build(name, "AnyCPU", texts), read)
        if state["setting"] and state["narrow"]:
            raise ValueError(f"{path}: the {name} build would stop with MSB9902, because it turns on Prefer32Bit. Turn it off there first.")
        if state["setting"] and project.build(name, "AnyCPU", texts).on("NoWin32Manifest"):
            raise ValueError(f"{path}: the {name} build would stop with MSB9903, because it turns on NoWin32Manifest. Give the app a manifest first.")
        if not state["native"]:
            emulated.append(name if state["native"] is False else f"{name} (not certain)")
        for platform in _others(project):
            before = framework_state(project, files, project.build(name, platform), source.read)
            after = framework_state(project, files, project.build(name, platform, texts), read)
            if before["processor"] != after["processor"] or before["narrow"] != after["narrow"] and (after["processor"] or "anycpu").lower() == "anycpu" or after["setting"] and not before["setting"] or after["native"] and not before["native"]:
                raise ValueError(f"{path}: the change would also affect the {platform} build. Make it by hand for AnyCPU only.")
    return emulated


def _needs(source, files, project, report):
    """Refuse a change that would leave the app without something it loads today. Returns the references to check by hand."""
    blocker = next((item for item in report["findings"] if item["level"] == "blocker"), None)
    if blocker:
        raise ValueError(f"{blocker['title']}. The app works today because it runs emulated. Sort this out first: {blocker['fix']}")
    solutions = {where["path"]: platforms for where, platforms in _solution_builds(source, files, project)}
    arm = {plain_name(name) for name in files if ARM64.search(name) and name.lower().endswith(".dll")}
    seen, queue, missing = {project.path}, [project], []
    while queue:
        current = queue.pop()
        away = next((name for name in current.missing if name.startswith("../")), None)
        if away:
            raise ValueError(f"{current.path}: it uses {away.rsplit('/', 1)[-1]}, which is outside this folder. Run this on the folder that holds both.")
        missing += current.missing + current.unread
        for name in dict.fromkeys([*current.libraries, *current.copied]):
            if name not in current.libraries and plain_name(name) in arm:
                continue
            try:
                arch = read_binary(io.BytesIO(source.read_bytes(name))).arch
            except (ValueError, LookupError):
                missing.append(name)
                continue
            if arch in ("x86", "x64") and name in current.libraries:
                raise ValueError(f"{name}: the app uses this library, and it is built only for {arch}. A native Arm64 app cannot load it. Get an AnyCPU or Arm64 version first.")
            if arch in ("x86", "x64"):
                raise ValueError(f"{name}: the app ships this {arch} DLL, and a native Arm64 app cannot load it. Get an Arm64 version first. If only a separate program uses it, make the change by hand.")
        for name in sorted(current.references - seen):
            seen.add(name)
            if name.lower().endswith(".vcxproj"):
                raise ValueError(f"{name}: the app uses this C++ project, and an Arm64 process cannot load its x64 or x86 build. Add ARM64 to both, or make the change by hand.")
            if not re.search(r"\.(cs|vb|fs)proj$", name, re.I):
                continue
            item = Project(source, name, shared_settings(files), files)
            queue.append(item)
            release = project.release if project.release in item.configurations else None
            processor = item.build(release).value("PlatformTarget")
            if processor is None:
                raise ValueError(f"{name}: the app uses this project, and Portwright cannot tell which processor it is built for. Check that it is AnyCPU, then make the change by hand.")
            processor = processor or pinned(item)[0]
            if processor.lower() not in ("", "anycpu"):
                raise ValueError(f"{name}: the app uses this project, and it is built only for {processor}. Build it as AnyCPU first. A native Arm64 app cannot load it.")
            for where, platforms in _solution_builds(source, files, item):
                for platform, chosen in platforms.items():
                    beside = solutions.get(where["path"], {}).get(platform, "")
                    if ANY_CPU.fullmatch(beside) and not ANY_CPU.fullmatch(chosen) and (item.build(release, chosen).value("PlatformTarget") or "anycpu").lower() != "anycpu":
                        raise ValueError(f"{where['path']}:{where['line']}: builds {name} for {chosen}, and the app uses it. Choose Any CPU for it first. A native Arm64 app cannot load it.")
    return list(dict.fromkeys(missing))


def framework_change(source, files, project, report):
    path, text = project.path, _text(source, project.path)
    if framework_state(project, files, project.build(), source.read)["native"]:
        raise ValueError(f"{path}: the native setting is already on. `portwright check` lists what else the release needs.")
    missing = _needs(source, files, project, report)
    if pinned(project)[1]:
        raise ValueError(f"{path}: PlatformTarget names a processor. Change it to AnyCPU first if the app has no x86 or x64 DLLs of its own.")
    for name in ("NoWin32Manifest", "Win32Resource"):
        if project.all(name) and project.build().value(name) != "" and project.build().on(name) is not (False if name == "NoWin32Manifest" else None):
            raise ValueError(f"{path}: {name} stops the build from adding the native setting. Give the app a manifest first.")
    plain = _blank_comments(text)
    if re.search(r"<Prefer32Bit\s", plain):
        raise ValueError(f"{path}: Prefer32Bit has its own condition. Turn it off by hand, then add PreferNativeArm64.")
    edits, settled, after = [], False, text
    for match in reversed(list(re.finditer(r"<Prefer32Bit>\s*(true|false)\s*</Prefer32Bit>", plain, re.I))):
        group = plain[plain.rfind("<PropertyGroup", 0, match.start()):]
        condition = group[:group.find(">")]
        if applies_to_anycpu(condition):
            settled = settled or "Condition" not in condition
            after = after[:match.start(1)] + "false" + after[match.end(1):]
    manifests = list(dict.fromkeys(filter(None, (project.build(name).value("ApplicationManifest") for name in [project.release, *project.configurations]))))
    if manifests:
        # The manifest carries the setting from here on. Both together would add it twice.
        after = re.sub(r"(?<![ \t])[ \t]*<PreferNativeArm64>[^<]*</PreferNativeArm64>[ \t]*\r?\n?", "", after)
    plain = _blank_comments(after)
    output = re.search(r"<OutputType>[^<]*</OutputType>", plain)
    if not output:
        raise ValueError(f"{path}: OutputType is not set here. Add PreferNativeArm64 by hand.")
    group = plain.rfind("<PropertyGroup", 0, output.start())
    if "Condition" in plain[group:plain.find(">", group)]:
        raise ValueError(f"{path}: OutputType is inside a conditional group. Add PreferNativeArm64 by hand.")
    lines = []
    # Classic projects default to 32-bit when the setting is missing. SDK-style projects do not.
    inherited = any(value.lower() == "true" and where["path"] != path for value, _, where in project.all("Prefer32Bit"))
    if not settled and (not project.sdk or inherited):
        lines.append("<Prefer32Bit>false</Prefer32Bit>")
    for item in manifests:
        name = manifest_path(project, files, item)
        if not name:
            raise ValueError(f"{path}: cannot find its manifest, {item}. Add supportedArchitectures by hand.")
        before = _text(source, name)
        if not manifest_opts_in(before) and name not in [edit[0] for edit in edits]:
            edits.append((name, before, _manifest(before, name)))
    if not manifests and not project.build().on("PreferNativeArm64"):
        others = [name for name in ("PlatformTarget", "Prefer32Bit") for _, condition, _ in project.all(name) if not applies_to_anycpu(condition)]
        # Other builds must stay as they are. Visual Studio rejects this setting beside Prefer32Bit.
        only = " Condition=\"'$(Platform)' == 'AnyCPU'\"" if others else ""
        lines.append(f"<PreferNativeArm64{only}>true</PreferNativeArm64>")
    # Prefer32Bit has no effect on a build that names its processor.
    if lines and lines[0].startswith("<Prefer32Bit>") and not all(project.build(name, other).value("PlatformTarget") for name in project.configurations for other in _others(project)):
        lines[0] = "<Prefer32Bit Condition=\"'$(Platform)' == 'AnyCPU'\">false</Prefer32Bit>"
    if "Condition=" in "".join(lines) and not project.sdk and not re.search(r"<Platform\s[^<]*</Platform>", plain[:output.start()]):
        raise ValueError(f"{path}: the default Platform is not set before OutputType. Add PreferNativeArm64 for AnyCPU by hand.")
    if lines:
        after = _insert_after(after, output, lines)
    if after != text:
        edits.insert(0, (path, text, after))
    if not edits:
        raise ValueError(f"{path}: the native setting is already on. `portwright check` lists what else the release needs.")
    emulated = _verify(source, files, project, {name: changed for name, _, changed in edits})
    others = sorted({value for value, condition, _ in project.all("PlatformTarget") if not applies_to_anycpu(condition)})
    release = [f"Release the AnyCPU build. The {' and '.join(others)} build{'s' if len(others) > 1 else ''} will still run emulated."] if others else []
    wider = framework_state(project, files, project.build(), source.read)["narrow"]
    elsewhere = "x64 PCs run it as before." if wider is False else f"The app {'changes' if wider else 'may change'} from 32-bit to 64-bit on x64 PCs."
    native = [where["path"] for item in report["findings"] if item["code"] == "bundled-binary" for where in item["evidence"] if where["path"].lower().endswith(".dll") and where["excerpt"] != "not read"]
    first = []
    if any(item["code"] == "solution-without-anycpu" for item in report["findings"]):
        first.append("Add Any CPU to the solution. It does not build the app that way today, so users would not get this change yet.")
    if any(item["code"] == "package-can-force-x86" for item in report["findings"]):
        release.append("Check that the app is not x86. The .NET SDK can build it that way when a NuGet package brings native DLLs, and this change then has no effect.")
    if missing:
        release.append(f"Check that {missing[0]}{f' and {len(missing) - 1} more' if len(missing) > 1 else ''} can run on Arm64. The app uses it, but it could not be read here.")
    if emulated:
        release.append(f"Test the {project.release} build. {' and '.join(emulated)} will still run emulated.")
    if wider is not False:
        release.append("Test on an x64 PC as well. A 64-bit process cannot load 32-bit DLLs.")
    return {"path": ", ".join(item[0] for item in edits), "edits": edits,
            "effect": f"One AnyCPU build then runs natively on Arm64 PCs with Windows 11 24H2 or later. {elsewhere}",
            "steps": [*first, "Rebuild in Visual Studio 2022 17.11 or later.", *release,
                      "Run `portwright inspect` on the output folder. Some Visual Studio versions write this setting in a way Windows ignores.",
                      "Start the app on a Windows on Arm PC and check that Task Manager shows Arm64.",
                      "Test features that use native DLLs or COM. An Arm64 process cannot load x64 or x86 ones."
                      + (f" This repository has {native[0]}{f' and {len(native) - 1} more' if len(native) > 1 else ''}." if native else "")]}


def _modern(source, project):
    path, text = project.path, _text(source, project.path)
    if pinned(project)[1] or project.build().value("PlatformTarget") is None:
        raise ValueError(f"{path}: PlatformTarget names a processor. Remove it, or add ARM64 to Platforms, then publish for win-arm64.")
    options = " -c Release" + (" --self-contained" if project.family == "outdated" else "")
    steps = [f"Publish it: {publish_command(project, options)}", "Run `portwright inspect` on the publish folder.",
             "Add the same publish step to the release workflow.", "Test the app on a Windows on Arm PC."]
    match = re.search(r"<RuntimeIdentifiers>([^<$]*win[\d]*-x64[^<$]*)</RuntimeIdentifiers>", _blank_comments(text))
    if match:
        values = [value.strip() for value in match[1].split(";") if value.strip()]
        after = text[:match.start(1)] + ";".join([*values, "win-arm64"]) + text[match.end(1):]
        return {"path": path, "edits": [(path, text, after)], "effect": "This allows a win-arm64 build beside the existing ones.", "steps": steps}
    return {"path": path, "edits": [], "effect": "The project file needs no change. Publishing for win-arm64 is enough to try an Arm64 build.", "steps": steps}


def suggest(source, files, report):
    if report["targets"]:
        raise ValueError("The source already targets Arm64. Build that target and publish it.")
    project = Project(source, report["app"]["app"], shared_settings(files), files)
    if project.family == "framework":
        return framework_change(source, set(files), project, report)
    if project.family == "modern" or project.family == "outdated" and report["findings"] and report["route"] != "runtime":
        result = _modern(source, project)
        if any(item["level"] == "blocker" for item in report["findings"]):
            result["steps"].insert(0, "Sort out the blockers listed above. The Arm64 app would start, but fail when it needs them.")
        return result
    raise ValueError(f"{project.path}: no automatic change for this kind of app. `portwright check` lists the steps.")
