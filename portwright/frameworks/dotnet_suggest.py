"""Small project changes for .NET apps."""

import re

from ..pe import manifest_opts_in
from .dotnet import Project, applies_to_anycpu, manifest_path, pinned

SETTING = '<supportedArchitectures xmlns="http://schemas.microsoft.com/SMI/2024/WindowsSettings">amd64 arm64</supportedArchitectures>'


def _text(source, path):
    data = source.read_bytes(path)
    try:
        # Keep a byte order mark and the original line endings so the patch applies.
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path}: expected UTF-8 text.") from error


def _insert_after(text, match, lines):
    start = text.rfind("\n", 0, match.start()) + 1
    indent = re.match(r"[ \t]*", text[start:])[0]
    end = text.find("\n", match.end())
    end = len(text) if end < 0 else end + 1
    newline = "\r\n" if "\r\n" in text else "\n"
    return text[:end] + "".join(f"{indent}{line}{newline}" for line in lines) + text[end:]


def _manifest(text, path):
    """Add the setting beside the app's existing Windows settings. This form works with every Visual Studio version."""
    plain = re.sub(r"<!--.*?(?:-->|\Z)", lambda match: " " * len(match[0]), text, flags=re.S)
    if "supportedArchitectures" in plain:
        raise ValueError(f"{path}: already names supportedArchitectures. Review it by hand.")
    newline = "\r\n" if "\r\n" in text else "\n"
    found = [match for match in re.finditer(r"<(?:[\w.-]+:)?windowsSettings\b[^<>]*>", plain) if not match[0].endswith("/>")]
    changes = []
    if len(found) == 1:
        start = text.rfind("\n", 0, found[0].start()) + 1
        indent = re.match(r"[ \t]*", text[start:])[0]
        end = found[0].end()
        changes.append(text[:end] + f"{newline}{indent}  {SETTING}" + text[end:])
    close = plain.rfind("</assembly>")
    if close >= 0:
        block = ['  <application xmlns="urn:schemas-microsoft-com:asm.v3">', "    <windowsSettings>", f"      {SETTING}", "    </windowsSettings>", "  </application>"]
        changes.append(text[:close] + newline.join(block) + newline + text[close:])
    # Windows ignores the setting in some positions, so only offer a result that the inspector accepts.
    for changed in changes:
        if manifest_opts_in(changed):
            return changed
    raise ValueError(f"{path}: expected a plain application manifest. Add supportedArchitectures by hand.")


def _framework(source, files, project, report):
    path, text = project.path, _text(source, project.path)
    if pinned(project)[1]:
        raise ValueError(f"{path}: PlatformTarget names a processor. Change it to AnyCPU first if the app has no x86 or x64 DLLs of its own.")
    if project.on("NoWin32Manifest"):
        raise ValueError(f"{path}: NoWin32Manifest stops the build from adding the native setting. Give the app a manifest first.")
    if re.search(r"<Prefer32Bit\s", text):
        raise ValueError(f"{path}: Prefer32Bit has its own condition. Turn it off by hand, then add PreferNativeArm64.")
    inherited = [where["path"] for value, _, where in project.all("Prefer32Bit") if value.lower() == "true" and where["path"] != path]
    if any(name.lower().endswith(".targets") for name in inherited):
        raise ValueError(f"{inherited[0]}: turns on Prefer32Bit after the project is read. Turn it off there first.")
    edits, settled = [], False

    def turn_off(match):
        nonlocal settled
        group = text[text.rfind("<PropertyGroup", 0, match.start()):]
        condition = group[:group.find(">")]
        if not applies_to_anycpu(condition):
            return match[0]
        settled = settled or "Condition" not in condition
        return f"{match[1]}false{match[3]}"

    after = re.sub(r"(<Prefer32Bit>\s*)(true|false)(\s*</Prefer32Bit>)", turn_off, text, flags=re.I)
    if project.text("ApplicationManifest"):
        # The manifest carries the setting from here on. Both together would add it twice.
        after = re.sub(r"[ \t]*<PreferNativeArm64>[^<]*</PreferNativeArm64>[ \t]*\r?\n?", "", after)
    output = re.search(r"<OutputType>[^<]*</OutputType>", after)
    if not output:
        raise ValueError(f"{path}: OutputType is not set here. Add PreferNativeArm64 by hand.")
    group = after.rfind("<PropertyGroup", 0, output.start())
    if "Condition" in after[group:after.find(">", group)]:
        raise ValueError(f"{path}: OutputType is inside a conditional group. Add PreferNativeArm64 by hand.")
    lines = []
    # Classic projects default to 32-bit when the setting is missing. SDK-style projects do not.
    if not settled and (not project.sdk or inherited):
        lines.append("<Prefer32Bit>false</Prefer32Bit>")
    if project.text("ApplicationManifest"):
        name = manifest_path(project, files)
        if not name:
            raise ValueError(f"{path}: cannot find its manifest, {project.text('ApplicationManifest')}. Add supportedArchitectures by hand.")
        before = _text(source, name)
        edits.append((name, before, _manifest(before, name)))
    elif not project.on("PreferNativeArm64"):
        others = [name for name in ("PlatformTarget", "Prefer32Bit") for _, condition, _ in project.all(name) if not applies_to_anycpu(condition)]
        if others and not project.sdk and not re.search(r"<Platform\s[^<]*</Platform>", after[:output.start()]):
            raise ValueError(f"{path}: the default Platform is not set before OutputType. Add PreferNativeArm64 for AnyCPU by hand.")
        # Other builds must stay as they are. Visual Studio rejects this setting beside Prefer32Bit.
        only = " Condition=\"'$(Platform)' == 'AnyCPU'\"" if others else ""
        lines.append(f"<PreferNativeArm64{only}>true</PreferNativeArm64>")
    if lines:
        after = _insert_after(after, output, lines)
    if after != text:
        edits.insert(0, (path, text, after))
    if not edits:
        raise ValueError(f"{path}: the native setting is already on. `portwright check` lists what else the release needs.")
    others = sorted({value for value, condition, _ in project.all("PlatformTarget") if not applies_to_anycpu(condition)})
    release = [f"Release the AnyCPU build. The {' and '.join(others)} build{'s' if len(others) > 1 else ''} will still run emulated."] if others else []
    wider = "<Prefer32Bit>false" in after and after.count("<Prefer32Bit>false") != text.count("<Prefer32Bit>false")
    elsewhere = "The app changes from 32-bit to 64-bit on x64 PCs." if wider else "x64 PCs run it as before."
    first = []
    if any(item["code"] == "solution-without-anycpu" for item in report["findings"]):
        first.append("Add Any CPU to the solution. It does not build the app that way today, so users would not get this change yet.")
    if wider:
        release.append("Test on an x64 PC as well. A 64-bit process cannot load 32-bit DLLs.")
    return {"path": ", ".join(item[0] for item in edits), "edits": edits,
            "effect": f"One AnyCPU build then runs natively on Arm64 PCs with Windows 11 24H2 or later. {elsewhere}",
            "steps": [*first, "Rebuild in Visual Studio 2022 17.11 or later.", *release,
                      "Run `portwright inspect` on the output folder. Some Visual Studio versions write this setting in a way Windows ignores.",
                      "Start the app on a Windows on Arm PC and check that Task Manager shows Arm64.",
                      "Test features that use native DLLs or COM. An Arm64 process cannot load x64 or x86 ones."]}


def _modern(source, project):
    path, text = project.path, _text(source, project.path)
    steps = ["Publish it: dotnet publish -c Release -r win-arm64", "Run `portwright inspect` on the publish folder.",
             "Add the same publish step to the release workflow.", "Test the app on a Windows on Arm PC."]
    match = re.search(r"<RuntimeIdentifiers>([^<$]*win[\d]*-x64[^<$]*)</RuntimeIdentifiers>", text)
    if match:
        values = [value.strip() for value in match[1].split(";") if value.strip()]
        after = text[:match.start(1)] + ";".join([*values, "win-arm64"]) + text[match.end(1):]
        return {"path": path, "edits": [(path, text, after)], "effect": "This allows a win-arm64 build beside the existing ones.", "steps": steps}
    if pinned(project)[1]:
        raise ValueError(f"{path}: PlatformTarget names a processor. Remove it, or add ARM64 to Platforms, then publish for win-arm64.")
    return {"path": path, "edits": [], "effect": "The project file needs no change. Publishing with -r win-arm64 is enough to try an Arm64 build.", "steps": steps}


def suggest(source, files, report):
    if report["targets"]:
        raise ValueError("The source already targets Arm64. Build that target and publish it.")
    shared = {path for path in files if path.rsplit("/", 1)[-1] in ("Directory.Build.props", "Directory.Build.targets")}
    project = Project(source, report["app"]["app"], shared, files)
    if project.family == "framework":
        return _framework(source, set(files), project, report)
    if project.family == "modern":
        return _modern(source, project)
    raise ValueError(f"{project.path}: no automatic change for this kind of app. `portwright check` lists the steps.")
