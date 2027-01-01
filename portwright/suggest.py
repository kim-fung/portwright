"""Write small, reviewable project changes. Nothing is applied to the target."""

import difflib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .check import check_source, choice, render_check, visible
from .frameworks import cpp_suggest, dotnet_suggest, electron_builder, electron_forge, go, rust, workflow_suggest
from .sources import LocalSource


def _electron(source, files, report):
    return (electron_forge if electron_forge.uses_forge(source, files) else electron_builder).suggest(source, files, report)


FIRST_FILE = "Before the release, check that your website, your download scripts and the app's own updater don't take the first file that fits, because GitHub lists `App-arm64.exe` before `App.exe`."
# Only these changes were tested with many generated projects, before .slnx files and folders such as Release64. The names are the ones in the report.
TESTED = ("C++ (Visual Studio)", ".NET Framework")
MAKERS = {"electron": _electron, "dotnet": dotnet_suggest.suggest, "msbuild": cpp_suggest.suggest}


def _diff(path, before, after):
    lines = difflib.unified_diff(before.splitlines(True), after.splitlines(True), f"a/{path}", f"b/{path}")
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)


def _needs_change(maker, source, report) -> bool:
    try:
        maker(source, source.checked, report)
    except ValueError as error:
        return "already" not in str(error)
    return True


def suggest(target: str, app: str | None = None, ci: bool = False) -> dict:
    if not Path(target).is_dir():
        raise ValueError("`suggest` needs a folder on this computer. Clone the repository first.")
    source = LocalSource(Path(target))
    source.chosen = choice(source, app)
    report = check_source(source)
    if not report["app"]:
        raise ValueError("No supported app was found. Run `portwright check` for details.")
    if ci and report["app"]["id"] == "electron" and not electron_forge.uses_forge(source, source.checked):
        raise ValueError("Electron apps can build x64 and Arm64 in the same job. Use `suggest` without --ci.")
    maker = MAKERS.get(report["app"]["id"])
    change = go.suggest(source, source.checked, report) if report["app"]["id"] == "go" else None
    if change:
        pass
    elif (ci or not maker) and report["app"]["id"] != "electron":
        # Other apps set the processor in the build command, so their build job is what has to change.
        change = workflow_suggest.suggest(source, source.checked, report, unchanged=bool(maker) and _needs_change(maker, source, report))
    else:
        change = maker(source, source.checked, report)
    flags = rust.with_flags(source, source.checked, report["app"]["app"]) if report["app"]["id"] == "rust" else None
    if flags:
        change = {**change, "edits": [*change["edits"], flags], "effect": f"{change['effect']} It also copies the setting for the C++ runtime in {flags[0]} to Arm64."}
    result = {"combined_reason": None, "steps": [], **change}
    # Go and Electron apps build every file of the release in one place. An installer for both processors has no second file.
    if result.pop("releases", report["app"]["id"] in ("go", "electron")) and not result["combined_reason"] and not any(item["code"] == "takes-first-file" for item in report["findings"]):
        result["steps"] = [*result["steps"], FIRST_FILE]
    for path, before, after in result.get("edits", ()):
        if path.lower().endswith(("proj", ".manifest", ".slnx")):
            try:
                ET.fromstring(re.sub(r"^\ufeff?\s*<\?xml[^>]*\?>", "", after))
            except ET.ParseError as error:
                raise ValueError(f"{path}: the change could not be verified.") from error
    if "edits" in result:
        result["diff"] = "".join(_diff(*edit) for edit in result.pop("edits"))
    # A build job is a first draft for every kind of app.
    supported = result.pop("tested", True) and report["app"]["name"].startswith(TESTED) and not result["path"].startswith(".github/")
    return {**result, "support": "supported" if supported else "preview", "report": report}


def render_suggestion(result: dict, *, include_diff: bool = True) -> str:
    diff = result["diff"].replace("\r\n", "\n").replace("\ufeff", "").rstrip("\n")
    preview = result["support"] == "preview"
    lines = [render_check(result["report"]), f"PORTWRIGHT SUGGESTION {result['path']} ({result['support']}, not applied)", result["effect"],
             *(["This kind of suggestion is in preview. Expect to fix something yourself."] if preview else []), ""]
    if include_diff and diff:
        lines += [*map(visible, diff.split("\n")), ""]
    if result["steps"]:
        lines += ["Then:", *(f"{number}. {step}" for number, step in enumerate(result["steps"], 1))]
    return "\n".join(lines) + "\n"
