"""Propose the change that builds an Electron Forge app for Windows Arm64. Forge builds for the processor it runs on, so the build job is what has to change."""

import json
import posixpath
import re

from . import workflow_suggest
from .common import line_of, manifest as _manifest
from .electron import BUILDER_CONFIG, FORGE_CONFIG, KNOWN_NATIVE, LOCKFILES, windows_block

NODE = 20  # the first Node.js for Windows Arm64
# The first node-gyp that finds Visual Studio 2026: https://github.com/nodejs/node-gyp/releases/tag/v12.1.0
GYP = (12, 1)
GYP_VERSION = re.compile(r"""node-gyp@(?:npm:)?[\^~]?(\d+)\.(\d+)|node-gyp"\s*:\s*\{\s*"version"\s*:\s*"(\d+)\.(\d+)""")


def uses_forge(source, files) -> bool:
    """True when Electron Forge makes the Windows app. A project can also have electron-builder settings, and then those come first."""
    if any(BUILDER_CONFIG.search(path) and windows_block(path, source.read(path)) for path in files):
        return False
    manifests = [_manifest(source, path) for path in files if path.rsplit("/", 1)[-1] == "package.json"]
    packages = {name for manifest in manifests for name in (*manifest.get("devDependencies", {}), *manifest.get("dependencies", {}))}
    forge = any(FORGE_CONFIG.search(path) for path in files) or "@electron-forge/cli" in packages
    # Other tools read the `build` entry of a package.json too.
    builder = "electron-builder" in packages or not forge or any("electron-builder" in str(manifest.get("scripts")) for manifest in manifests)
    return forge and not (builder and any(isinstance(manifest.get("build"), dict) for manifest in manifests))


def _code(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not re.match(r"\s*(//|#|\*|/\*)", line))


def _settings(source, files) -> tuple[dict[str, str], dict[str, str]]:
    """The Forge settings by file, and the project's own files that they load."""
    found, loaded = {path: source.read(path) for path in files if FORGE_CONFIG.search(path)}, {}
    for path in files:
        if path.rsplit("/", 1)[-1] == "package.json":
            settings = _manifest(source, path).get("config")
            forge = settings.get("forge") if isinstance(settings, dict) else None
            if isinstance(forge, dict):
                found[path] = json.dumps(forge, indent=2)
    for path, text in found.items():
        for name in re.findall(r"""["'](\.{1,2}/[\w./-]+)["']""", text):
            own = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
            target = next((item for item in (own, *(own + end for end in (".js", ".ts", ".cjs", ".mjs"))) if item in files and re.search(r"\.([cm]?js|ts)$", item)), None)
            if target and target not in found:
                loaded[target] = source.read(target)
    return found, loaded


def _scripts(source, files) -> dict[str, tuple[str, str]]:
    """The scripts in package.json, as name: (file, command)."""
    scripts = {}
    for path in files:
        if path.rsplit("/", 1)[-1] == "package.json":
            scripts.update({name: (path, command) for name, command in _manifest(source, path).get("scripts", {}).items() if isinstance(command, str)})
    return scripts


def _new_yarn(source, files) -> bool:
    """True for Yarn 2 and later, which has no `publish` command of its own and runs the script with that name."""
    return any(path.rsplit("/", 1)[-1] == ".yarnrc.yml" for path in files) or any(
        re.match(r"yarn@([2-9]|\d\d)", str(_manifest(source, path).get("packageManager"))) for path in files if path.rsplit("/", 1)[-1] == "package.json")


def _runs(scripts, verbs, new_yarn=False) -> re.Pattern:
    """Finds commands that run Electron Forge, also through a script in package.json or a script that calls that one."""
    pattern = rf"\belectron-forge ({verbs})\b"
    names = set()
    while True:
        every = "|".join(map(re.escape, sorted(names)))
        # Without `run`, `publish` sends a package to npm.
        short = "|".join(map(re.escape, sorted(names - {"publish"})))
        search = re.compile(pattern + (rf"|(?:\b(?:npm|yarn|pnpm|bun)\b[^\n&|;]{{0,80}}?\s)?\brun(?:-script)?\s+(?:-\S+\s+)*(?:{every})(?![\w:.-])" if every else "")
                            + (rf"|\b(?:yarn|pnpm|bun)\s+(?:workspace\s+\S+\s+|-\S+\s+(?:[\w@/.-]+\s+)?){{0,4}}(?:{short})(?![\w:.-])" if short else "")
                            + (r"|\byarn\s+workspace\s+\S+\s+publish(?![\w:.-])" if new_yarn and "publish" in names else ""))
        more = {name for name, (_, command) in scripts.items() if search.search(command) and not workflow_suggest.TRIES.search(name)} - names
        if not more:
            return search
        names |= more


def _fixed_path(text) -> str | None:
    """A line that names the x64 folder, unless the lines next to it do the same for Arm64."""
    lines = _code(text).splitlines()
    for number, line in enumerate(lines):
        if re.search(r"\bwin(32|dows)?-x64\b", line) and not re.search(r"setupExe|[=!]==?\s*[\"']", line) and "arm64" not in "\n".join(lines[max(0, number - 2):number + 3]):
            return line.strip()
    return None


def suggest(source, files, report) -> dict:
    folder = report["app"]["app"].rpartition("/")[0]
    parts, loaded = _settings(source, files)
    settings, scripts, yarn = _code("\n".join(parts.values())), _scripts(source, files), _new_yarn(source, files)

    def packed(job):
        """Where Forge leaves the app before it makes installers from it. Empty when the project chose another place."""
        if re.search(r"\b(outDir|buildIdentifier)\b", settings):
            return ""
        text = re.sub(r"(?i)(\$env:GITHUB_WORKSPACE|\$\{?GITHUB_WORKSPACE\}?|\$\{\{\s*github\.workspace\s*\}\})/", "", _code("\n".join(job)).replace("\\", "/"))
        named = [match[1] for match in re.finditer(r"(?<![\w./$}-])(?:\./)?((?:[\w.-]+/)+)out/make\b", text)]
        config = next((path.rpartition("/")[0] for path in files if FORGE_CONFIG.search(path)), folder)
        return f"{named[0] if named else f'{config}/' if config else ''}out/*-win32-arm64"

    try:
        change = workflow_suggest.suggest(source, files, report, packed=packed, builds=_runs(scripts, "make|publish", yarn), publishes=_runs(scripts, "publish", yarn))
    except ValueError as error:
        if "found no GitHub Actions job" not in str(error):
            raise
        raise ValueError(f"{error} Electron Forge needs no setting for Arm64: "
                         "run `npx electron-forge make --platform=win32 --arch=arm64`, then check the result with `portwright inspect`.") from error
    workflow = _code(source.read(change["path"]))
    config = settings + "\n" + "\n".join(source.read(path) for path in files if path.rsplit("/", 1)[-1] == "package.json")
    both = next((line.strip() for line in workflow.splitlines() if not re.search(r"--platform[= ][\"']?(darwin|mas|linux)", line) and re.search(r"--arch[= ][\"']?(x64,\s*arm64|arm64,\s*x64)\b", line)), None)
    if both:
        raise ValueError(f"The build already asks for x64 and Arm64, in `{both[:80]}`. If that runs on Windows too, you have an Arm64 app. Check it with `portwright inspect`.")
    steps = []
    publishing = _runs(scripts, "publish", yarn).search(workflow)
    if publishing:
        steps.append(f"`{publishing[0].strip()}` publishes the release{'' if 'electron-forge' in publishing[0] else ' with `electron-forge publish`'}. While you try the Arm64 build, use `electron-forge make` instead.")
    fixed = next(((path, name) for name, (path, command) in scripts.items() if "electron-forge" in command and re.search(r"--arch[= ][\"']?(x64|ia32)\b", command)
                  and not re.search(r"--platform[= ][\"']?(darwin|mas|linux)", command)), None)
    if fixed:
        steps.append(f"The script `{fixed[1]}` in {fixed[0]} asks for x64 with `--arch`. The Arm64 build must not use it, or it makes an x64 app.")
    node = re.search(r"node-version:\s*[\"']?v?(\d+)(?![\w-])", workflow)
    if node and int(node[1]) < NODE:
        steps.append(f"The job uses Node.js {node[1]}. Node.js for Windows Arm64 starts at version {NODE}, so update it first.")
    native = [name for item in report["technologies"] if item["id"] == "electron" for name in item["native"] if name in KNOWN_NATIVE]
    locks = "\n".join(source.read(path) for path in files if path.rsplit("/", 1)[-1] in LOCKFILES)
    old = [f"{major}.{minor}" for major, minor in ((match[1] or match[3], match[2] or match[4]) for match in GYP_VERSION.finditer(locks)) if (int(major), int(minor)) < GYP]
    if native and old:
        steps.append(f"The app has packages with native code, such as {native[0]}. One without a ready-made Arm64 file is compiled, and GitHub's Windows Arm64 machine only has Visual Studio 2026. "
                     f"node-gyp finds that from version {GYP[0]}.{GYP[1]}, and the project has {old[0]}. If the installation fails there, update `@electron/rebuild` to 4.0.4 or later, or skip the script of a package that you don't need.")
    if re.search(r"maker-squirrel|MakerSquirrel", config):
        given = re.search(r"\bsetupExe[\"']?\s*:\s*([^\n]+)", settings + "\n" + _code("\n".join(loaded.values())))
        fixed = given and re.search(r"x64|win64|amd64", given[1], re.I)
        # Some jobs or hooks give the installer its name later.
        named = given and re.search(r"arch", given[1], re.I) or re.search(r"\.arch\b", settings) or re.search(r"(?:^|[/\\\s\"'])[^/\\\s\"']*(?:x64|win64|arm64)[^/\\\s\"']*\.exe\b", re.sub(r"\$\{\{.*?\}\}", "x", workflow), re.M)
        steps.append((f"The Squirrel maker always calls the installer `{given[1].strip().rstrip(',')[:70]}`. Put the real processor in `setupExe`. " if fixed
                      else "" if named else "Set `setupExe` in the Squirrel maker to a name with the processor in it. Without that, both installers get the same name. ")
                     + "Squirrel's update files, `RELEASES` and the `.nupkg`, have the same names for both processors. Keep the two apart, or people can get an update for the wrong one.")
    places = []
    for path, text in {**parts, **loaded}.items():
        line = _fixed_path(text)
        if line:
            places.append(f"{path}{f', line {line_of(source.read(path), line)},' if line in source.read(path) else ''} in `{line[:90]}`")
    if places:
        steps.append(f"The x64 name is fixed in {' and '.join(places[:3])}. Let it follow the processor.")
    feed = next((match[0] for text in (workflow, config) if (match := re.search(r"\blatest\.yml\b", text))), None)
    if feed:
        steps.append("The build mentions `latest.yml`. If your apps read that file to update themselves, give the Arm64 build its own file, "
                     "and check that x64 users can never get the Arm64 installer: older versions take the first `.exe` in the list.")
    change["steps"] = [*steps, *change["steps"]]
    return change
