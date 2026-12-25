"""Small project changes for .NET apps."""

import re

from .dotnet import Project, applies_to_anycpu, pinned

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
    if "supportedArchitectures" in text:
        raise ValueError(f"{path}: already names supportedArchitectures. Review it by hand.")
    plain = re.sub(r"<!--.*?-->", lambda match: " " * len(match[0]), text, flags=re.S)
    found = [match for match in re.finditer(r"<((?:[\w.-]+:)?)windowsSettings\b[^>]*>", plain) if not match[0].endswith("/>")]
    if len(found) > 1:
        raise ValueError(f"{path}: has several windowsSettings elements. Add the setting by hand.")
    if found:
        start = text.rfind("\n", 0, found[0].start()) + 1
        indent = re.match(r"[ \t]*", text[start:])[0]
        newline = "\r\n" if "\r\n" in text else "\n"
        end = found[0].end()
        return text[:end] + f"{newline}{indent}  {SETTING}" + text[end:]
    close = plain.rfind("</assembly>")
    if close < 0:
        raise ValueError(f"{path}: expected a plain application manifest.")
    newline = "\r\n" if "\r\n" in text else "\n"
    block = ['  <application xmlns="urn:schemas-microsoft-com:asm.v3">', "    <windowsSettings>", f"      {SETTING}", "    </windowsSettings>", "  </application>"]
    return text[:close] + newline.join(block) + newline + text[close:]


def _framework(source, files, project):
    path, text = project.path, _text(source, project.path)
    if pinned(project):
        raise ValueError(f"{path}: PlatformTarget names a processor. Change it to AnyCPU first if the app has no x86 or x64 DLLs of its own.")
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
    output = re.search(r"<OutputType>[^<]*</OutputType>", after)
    if not output:
        raise ValueError(f"{path}: OutputType is not set here. Add PreferNativeArm64 by hand.")
    group = after.rfind("<PropertyGroup", 0, output.start())
    if "Condition" in after[group:after.find(">", group)]:
        raise ValueError(f"{path}: OutputType is inside a conditional group. Add PreferNativeArm64 by hand.")
    lines = []
    # Classic projects default to 32-bit when the setting is missing. SDK-style projects do not.
    if not settled and not project.sdk:
        lines.append("<Prefer32Bit>false</Prefer32Bit>")
    manifest = project.text("ApplicationManifest")
    if manifest:
        name = "/".join(part for part in (path.rpartition("/")[0], manifest.replace("\\", "/")) if part)
        if name not in files:
            raise ValueError(f"{path}: cannot find its manifest, {manifest}. Add supportedArchitectures by hand.")
        before = _text(source, name)
        edits.append((name, before, _manifest(before, name)))
    else:
        lines.append("<PreferNativeArm64>true</PreferNativeArm64>")
    if lines:
        after = _insert_after(after, output, lines)
    if after != text:
        edits.insert(0, (path, text, after))
    others = sorted({value for value, condition, _ in project.all("PlatformTarget") if not applies_to_anycpu(condition)})
    release = [f"Release the AnyCPU build. The {' and '.join(others)} build{'s' if len(others) > 1 else ''} will still run emulated."] if others else []
    return {"path": ", ".join(item[0] for item in edits), "edits": edits,
            "effect": "One AnyCPU build then runs natively on Arm64 PCs with Windows 11 24H2 or later, and as before everywhere else.",
            "steps": ["Rebuild in Visual Studio 2022 17.11 or later.", *release,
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
    if any(value.lower() in ("x64", "x86") for value, _, _ in project.all("PlatformTarget")):
        raise ValueError(f"{path}: PlatformTarget names a processor. Remove it, or add ARM64 to Platforms, then publish for win-arm64.")
    return {"path": path, "edits": [], "effect": "The project file needs no change. Publishing with -r win-arm64 is enough to try an Arm64 build.", "steps": steps}


def suggest(source, files, report):
    if report["targets"]:
        raise ValueError("The source already targets Arm64. Build that target and publish it.")
    shared = {path for path in files if path.rsplit("/", 1)[-1] in ("Directory.Build.props", "Directory.Build.targets")}
    project = Project(source, report["app"]["app"], shared, files)
    if project.framework and not project.modern:
        return _framework(source, set(files), project)
    return _modern(source, project)
