"""Write small, reviewable project changes. Nothing is applied to the target."""

import difflib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .check import check_source, choice, render_check, visible
from .frameworks import cpp_suggest, dotnet_suggest, electron_builder
from .sources import LocalSource

MAKERS = {"electron": electron_builder.suggest, "dotnet": dotnet_suggest.suggest, "msbuild": cpp_suggest.suggest}


def _diff(path, before, after):
    lines = difflib.unified_diff(before.splitlines(True), after.splitlines(True), f"a/{path}", f"b/{path}")
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)


def suggest(target: str, app: str | None = None) -> dict:
    if not Path(target).is_dir():
        raise ValueError("`suggest` needs a folder on this computer. Clone the repository first.")
    source = LocalSource(Path(target))
    source.chosen = choice(source, app)
    report = check_source(source)
    if not report["app"]:
        raise ValueError("No supported app was found. Run `portwright check` for details.")
    maker = MAKERS.get(report["app"]["id"])
    if maker is None:
        raise ValueError(f"No automatic change for {report['app']['name']} yet. `portwright check` lists the steps.")
    result = {"combined_reason": None, "steps": [], **maker(source, source.checked, report)}
    for path, before, after in result.get("edits", ()):
        if path.lower().endswith(("proj", ".manifest", ".slnx")):
            try:
                ET.fromstring(re.sub(r"^\ufeff?\s*<\?xml[^>]*\?>", "", after))
            except ET.ParseError as error:
                raise ValueError(f"{path}: the change could not be verified.") from error
    if "edits" in result:
        result["diff"] = "".join(_diff(*edit) for edit in result.pop("edits"))
    return {**result, "report": report}


def render_suggestion(result: dict, *, include_diff: bool = True) -> str:
    diff = result["diff"].replace("\r\n", "\n").replace("\ufeff", "").rstrip("\n")
    lines = [render_check(result["report"]), f"PORTWRIGHT SUGGESTION {result['path']} (not applied)", result["effect"], ""]
    if include_diff and diff:
        lines += [*map(visible, diff.split("\n")), ""]
    if result["steps"]:
        lines += ["Then:", *(f"{number}. {step}" for number, step in enumerate(result["steps"], 1))]
    return "\n".join(lines) + "\n"
