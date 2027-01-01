"""Propose the electron-builder change that adds a Windows Arm64 installer. Prints a diff and never writes to the target."""

import difflib
import json
import re

from . import javascript
from .common import IGNORED, manifest as _manifest
from .electron import BUILDER_CONFIG, KNOWN_NATIVE, UPDATERS, custom_updaters, windows_block
from .javascript import Computed, Node as _Node

SEPARATE_INSTALLERS = (26, 0, 0)  # first electron-builder with nsis.buildUniversalInstaller
EXECUTABLE = re.compile(r"""(?<![\w./@-])electron-builder(?:@[\w.^~-]+)?(?![\w./@:-])(?!["']\s*:)((?:(?!&&|\|\||;|\n|(?<![\w./@-])electron-builder(?![\w./@-])).)*)""")
# Documentation, tests and files that hold no text can't start a build. Some projects keep their release scripts in src.
NO_BUILD_FILE = re.compile(r"(^|/)(tests?|__tests__|docs?|node_modules|vendor|locales?|i18n)/|(^|/)(package(-lock)?\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|changelog|license|readme)$"
                           r"|\.(md|mdx|rst|txt|html?|s?css|less|vue|svelte|[jt]sx|(test|spec|d)\.[cm]?[jt]s|map|svg|png|jpe?g|gif|webp|ico|icns|bmp|woff2?|ttf|otf|eot|mp[34]|wav|ogg|webm|zip|7z|gz|exe|dll|node|wasm|pdf|db|sqlite|bin|so|dylib)$", re.I)
BUILD_SERVICE = re.compile(r"^\.github/.+\.ya?ml$|(^|/)(\.?appveyor\.ya?ml|\.gitlab-ci\.yml|azure-pipelines[\w.-]*\.ya?ml|makefile|justfile|taskfile\.ya?ml)$|^\.circleci/", re.I)
# A settings file for another edition than the one that most people download.
VARIANT = re.compile(r"[.-](dev|development|debug|test|e2e|local|staging|alpha|beta|canary|nightly|preview|store|steam)[.-]", re.I)
ALREADY = ("The NSIS target already has Arm64, so there is nothing to add. Unless `buildUniversalInstaller` is false, electron-builder puts both versions in one installer. "
           "Build it, then run `portwright inspect` on it.")
FIRST_EXE = re.compile(r"\*\.exe\b.*(\bhead\s+-(n\s*)?1(?!\d)|-first\s+1(?!\d))", re.I)
ARCH_AWARE_UPDATER = (6, 6, 4)  # an earlier electron-updater installs the first .exe listed


def _arches(value) -> list[str]:
    return [value] if isinstance(value, str) else list(value or [])


def _add_arm64(targets) -> tuple[list, bool]:
    result, changed = [], False
    if targets is None:
        targets = 'nsis'
    for target in [targets] if isinstance(targets, (str, dict)) else list(targets):
        if not isinstance(target, (str, dict)):
            raise ValueError('Expected literal Windows targets.')
        entry = {"target": target} if isinstance(target, str) else dict(target)
        arches = _arches(entry.get("arch")) or ["x64"]
        if entry.get('target') == 'nsis' and not changed and 'arm64' in arches:
            raise ValueError(ALREADY)
        if entry.get('target') == 'nsis' and (changed or 'arm64' in arches or not set(arches) <= {'x64', 'ia32'}):
            raise ValueError('Expected one NSIS target without Arm64.')
        if entry.get("target") == "nsis" and "arm64" not in arches:
            entry["arch"] = [*arches, "arm64"]
            changed = True
            result.append(entry)
        else:
            result.append(target)
    return result, changed


def _version(value) -> tuple[int, ...]:
    """Lowest version a simple range allows. Anything unclear counts as too old."""
    match = re.fullmatch(r"[\^~]?(\d+)\.(\d+)\.(\d+)", str(value).strip())
    return tuple(int(part) for part in match.groups()) if match else (0, 0, 0)


def _tool_versions(source) -> tuple[tuple[int, ...], tuple[int, ...] | None]:
    builders, updaters = [], []
    for path in source.files:
        if path.rsplit("/", 1)[-1] != "package.json" or IGNORED.search(path):
            continue
        manifest = _manifest(source, path)
        packages = {**manifest.get("devDependencies", {}), **manifest.get("dependencies", {})}
        if "electron-builder" in packages:
            builders.append(_version(packages["electron-builder"]))
        for name in UPDATERS & set(packages):
            updaters.append(_version(packages[name]) if name == "electron-updater" else (0, 0, 0))
    if custom_updaters(source, [path for path in source.files if not IGNORED.search(path)]):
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
            raise ValueError("Change the updater to choose by processor first (electron-updater 6.6.4 or newer does). "
                             "Otherwise x64 users can be given the Arm64 installer.")
        return None
    if updater is not None:
        return ("The app updates itself and its x64 installer name has no architecture, "
                "so separate installers could give x64 users the Arm64 build.")
    if builder < SEPARATE_INSTALLERS:
        return "Separate installers need electron-builder 26 or newer."
    return None


def _written_out(value) -> bool:
    if isinstance(value, dict):
        return None not in value and all(map(_written_out, value.values()))
    return all(map(_written_out, value)) if isinstance(value, list) else not isinstance(value, Computed)


def _check_written_out(build: dict, inherited: dict) -> None:
    """Stop when a setting that decides about the installer is only known when the file runs."""
    def stop(name, value):
        code = value[None][0] if isinstance(value, dict) and None in value else value
        raise ValueError(f"The file works out `{name}` when it runs{f', in `{code.code[:60]}`' if isinstance(code, Computed) else ''}. Add arm64 to the NSIS target by hand.")

    if "win" not in build:
        raise ValueError("The `win` settings are in another file or object. Add arm64 to the NSIS target there by hand." if "win" in inherited
                         else "The file has no `win` settings. Add an NSIS target for x64 and arm64 by hand.")
    windows, nsis = build["win"], build.get("nsis", inherited.get("nsis", {}))
    for name, value in (("win", windows), ("nsis", nsis)):
        if isinstance(value, Computed) or isinstance(value, dict) and None in value:
            stop(name, value)
    if isinstance(windows, dict) and not _written_out(windows.get("target")):
        stop("win.target", windows["target"])
    names = [(f"{block}artifactName", value.get("artifactName")) for block, value in (("nsis.", nsis), ("win.", windows), ("", {**inherited, **build})) if isinstance(value, dict)]
    name, value = next(((name, value) for name, value in names if value), (None, None))
    if isinstance(value, Computed):
        stop(name, value)


def _change(build: dict, versions, inherited: dict | None = None) -> str | None:
    """Add Arm64 to the settings. `inherited` holds settings from another object, which are used where `build` has none."""
    settings = {**(inherited or {}), **build}
    if 'extends' in settings or any(not isinstance(settings.get(k, {}), dict) for k in ('win', 'nsis')):
        raise ValueError('Review inherited or non-literal builder options manually.')
    windows = build.setdefault('win', {})
    targets = windows.get('target')
    original = targets if isinstance(targets, list) else [targets]
    before = json.dumps([t for t in original if isinstance(t, dict) and t.get('target') == 'nsis'])
    windows['target'], changed = _add_arm64(targets)
    if not changed:
        raise ValueError('No NSIS target without Arm64 was found.')
    nsis = settings.get('nsis', {})
    if 'buildUniversalInstaller' in nsis:
        raise ValueError('Existing buildUniversalInstaller policy; review installer names and updates manually.')
    names = (nsis.get('artifactName'), windows.get('artifactName'), settings.get('artifactName'))
    reason = _combined_reason(names, *versions, before)
    if reason is None:
        if 'nsis' in settings and 'nsis' not in build:
            raise ValueError('The `nsis` settings are in another file or object. Add `buildUniversalInstaller: false` there, and arm64 to the NSIS target here, by hand.')
        build.setdefault('nsis', {})['buildUniversalInstaller'] = False
    return reason


def _package_json(text: str, versions) -> tuple[str, str | None]:
    manifest = json.loads(text)
    indent = re.search(r"\n([ \t]+)\"", text)
    unit = indent.group(1) if indent else "  "

    def dump(value):
        body = json.dumps(value, indent="\t" if "\t" in unit else len(unit), ensure_ascii=False)
        return body + ("\n" if text.endswith("\n") else "")

    if dump(manifest) != text:
        return _json(text, versions, "build")
    reason = _change(manifest['build'], versions)
    return dump(manifest), reason


JSON5 = re.compile(r"""[\s\ufeff]+|//[^\n]*|/\*[\s\S]*?\*/|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|([A-Za-z_$][\w$]*)|([+-]?\d+(?:\.\d+)?(?![\w.]))|([{}\[\]:,])""")


def _read(text: str) -> _Node:
    """Read JSON, or JSON5 with comments, single quotes and bare names. Never evaluates anything."""
    error = ValueError("Portwright can't read this file safely. Add arm64 to the NSIS target by hand.")
    tokens, position = [], 0
    while position < len(text):
        match = JSON5.match(text, position)
        if not match:
            raise error
        if match.lastindex:
            tokens.append((match.lastindex, match[0], match.start(), match.end()))
        position = match.end()
    tokens.append((0, "", len(text), len(text)))

    def plain(token):
        if token[0] != "'":
            return json.loads(token)
        return json.loads('"' + token[1:-1].replace("\\'", "'").replace('"', '\\"') + '"')

    def value(number):
        kind, token, start, end = tokens[number]
        if kind in (1, 3):
            return _Node(plain(token), start, end), number + 1
        if kind == 2 and token in ("true", "false", "null"):
            return _Node(json.loads(token), start, end), number + 1
        if token not in ("{", "["):
            raise error
        members, number, close = [], number + 1, "}" if token == "{" else "]"
        while tokens[number][1] != close or tokens[number][0] != 4:
            key, first = None, tokens[number][2]
            if token == "{":
                if tokens[number][0] not in (1, 2) or tokens[number + 1][1] != ":":
                    raise error
                key = plain(tokens[number][1]) if tokens[number][0] == 1 else tokens[number][1]
                number += 2
            node, number = value(number)
            members.append((key, first, node))
            if tokens[number][1] == ",":
                number += 1
            elif tokens[number][1] != close:
                raise error
        items = {key: node.value for key, _, node in members} if token == "{" else [node.value for *_, node in members]
        if len(items) != len(members):
            raise ValueError("The file uses a setting twice.")
        return _Node(items, start, tokens[number][3], members), number + 1

    try:
        node, number = value(0)
    except (IndexError, json.JSONDecodeError) as problem:
        raise error from problem
    if tokens[number][0] or not isinstance(node.value, dict):
        raise error
    return node


def _json(text: str, versions, inside: str | None = None) -> tuple[str, str | None]:
    return _edit(text, versions, lambda text: (_read(text), {}), inside)


def _edit(text: str, versions, read, inside: str | None = None) -> tuple[str, str | None]:
    """Edit only the lines that change, so the file keeps its comments and layout."""
    (root, inherited), expected = read(text), read(text)[0].value
    _check_written_out(expected[inside] if inside else expected, inherited)
    reason = _change(expected[inside] if inside else expected, versions, inherited)
    root = root.get(inside)[1] if inside else root
    place, windows = root.get("win")
    mark, edits = text[place] if text[place] in "\"'" else "", []

    def pair(name, value):
        return f"{mark}{name}{mark}: {value}"

    def gap(start):
        """The line break and indent before `start`, or a space when something else is in front of it on the line."""
        line = text[text.rfind("\n", 0, start) + 1:start]
        return " " if line.strip() else "\n" + line

    def first(node, value):
        """Put something first in an object, in the style of what is there."""
        if node.members or node.spreads:
            start = min([start for _, start, _ in node.members] + [start for start, *_ in node.spreads])
            if text[node.start + 1:start].strip():
                # A comment belongs to the setting below it.
                edits.append((node.start + 1, node.start + 1, gap(start) + value + ","))
            else:
                edits.append((start, start, value + "," + gap(start)))
        else:
            edits.append((node.start + 1, node.start + 1, f" {value} "))

    def both(quote):
        return f"[{quote}x64{quote}, {quote}arm64{quote}]"

    target = windows.get("target")
    quote = mark or max("\"'", key=text.count)
    if target is None:
        first(windows, pair("target", f"[{{ {pair('target', quote + 'nsis' + quote)}, {pair('arch', both(quote))} }}]"))
    else:
        target, listed = target[1], isinstance(target[1].value, list)
        for entry in [node for *_, node in target.members] if listed else [target]:
            before, after = ("", "") if listed else ("[", "]")
            if entry.value == "nsis":
                literal = text[entry.start:entry.end]
                edits.append((entry.start, entry.end, f"{before}{{ {pair('target', literal)}, {pair('arch', both(literal[0]))} }}{after}"))
            elif isinstance(entry.value, dict) and entry.value.get("target") == "nsis":
                start, name = entry.get("target")
                arch, literal = entry.get("arch"), text[name.start]
                items = arch[1].members if arch and isinstance(arch[1].value, list) else []
                if before:
                    edits.append((entry.start, entry.start, before))
                if items:
                    edits.append((items[-1][2].end, items[-1][2].end, "," + gap(items[-1][1]) + f"{literal}arm64{literal}"))
                elif arch:
                    edits.append((arch[1].start, arch[1].end, both(literal)))
                else:
                    edits.append((name.end, name.end, "," + gap(start) + pair("arch", both(literal))))
                if after:
                    edits.append((entry.end, entry.end, after))
    if reason is None:
        nsis = root.get("nsis")
        if nsis:
            first(nsis[1], pair("buildUniversalInstaller", "false"))
        elif re.search(r"^[ \t]*(//[^\n]*|(/?\*[^\n]*)?\*/)[ \t]*\n[ \t]*\Z", text[:place], re.M):
            edits.append((windows.end, windows.end, "," + gap(place) + pair("nsis", "{ " + pair("buildUniversalInstaller", "false") + " }")))
        else:
            edits.append((place, place, pair("nsis", "{ " + pair("buildUniversalInstaller", "false") + " },") + gap(place)))
    for start, end, value in sorted(edits, reverse=True):
        text = text[:start] + value + text[end:]
    if read(text)[0].value != expected:
        raise ValueError("The change could not be verified.")
    return text, reason


def _yaml_value(text: str, block: str | None, key: str) -> str | None:
    if block is None:
        match = re.search(rf"^{key}:\s*(\S.*)$", text, re.M)
    else:
        section = re.search(rf"^{block}:[ \t]*\n((?:[ \t]+.*\n|[ \t]*\n)*)", text + "\n", re.M)
        match = re.search(rf"^\s+{key}:\s*(\S.*)$", section.group(1), re.M) if section else None
    return match.group(1) if match else None


def _yaml(path: str, text: str, versions) -> tuple[str, str | None]:
    block = windows_block(path, text)
    if (len(re.findall(r'^win:', text, re.M)) != 1 or len(re.findall(r'^nsis:', text, re.M)) > 1
            or re.search(r'''(?m)^(?:nsis:[ \t]*\S|extends:|---|\.\.\.)|<<:|[ \t][&*]\w|["'](?:win|nsis|artifactName)["']\s*:''', text)):
        raise ValueError('Expected plain YAML win and nsis mappings without aliases or inheritance.')
    if re.search(r'^nsis:', text, re.M) and not re.search(r'^nsis: *\n  \S', text, re.M):
        raise ValueError('Expected a two-space indented nsis mapping.')
    lines = text.split("\n")
    changed, before = False, ""
    options = [line for _, line in block[1:] if line.strip() and not line.lstrip().startswith('#')]
    if (re.fullmatch(r'win: *(#.*)?', block[0][1]) and options and min(len(line) - len(line.lstrip()) for line in options) == 2
            and not any(re.match(r"""\s*["']?target["']?\s*:""", line) for line in options)):
        # electron-builder makes an NSIS installer when nothing else is asked for.
        lines[block[0][0] - 1] += "\n  target:\n    - target: nsis\n      arch: [x64, arm64]"
        block, changed = [], True
    elif sum(bool(re.fullmatch(r'  target: *', line)) for _, line in block) != 1:
        raise ValueError('Expected a simple Windows target list.')
    for position, (number, line) in enumerate(block):
        match = re.match(r"(\s*)-\s*(?:target:\s*)?[\"']?nsis[\"']?\s*$", line)
        if not match:
            continue
        pad = match.group(1)
        parent = next((s for _, s in reversed(block[:position]) if re.match(r'^  [^\s-]', s)), '')
        # YAML allows the items of a list right below its name, without more space in front.
        if changed or len(pad) not in (2, 4) or "\t" in pad or parent.strip() != 'target:':
            raise ValueError('Ambiguous NSIS target list.')
        following = block[position + 1][1] if position + 1 < len(block) else ""
        children = []
        for _, child in block[position + 1:]:
            if child.strip() and not child.startswith(f'{pad} '):
                break
            if child.strip():
                children.append(child)
        before = '\n'.join(children)
        arch = r'''(?:x64|ia32|arm64)'''
        inline = re.fullmatch(rf'{pad}  arch: *(?:\[({arch}(?:, *{arch})*)\]|({arch})) *', following)
        if children:
            multiline = (following.strip() == 'arch:' and len(children) > 1 and
                         all(re.fullmatch(rf'{pad}    - {arch} *', c) for c in children[1:]) and
                         lines[number:number + len(children)] == children)
            if ('target:' not in line or children[0] != following or
                    not (multiline or (inline and len(children) == 1))):
                raise ValueError('Expected a literal NSIS architecture list.')
        if "target:" not in line:
            lines[number - 1] = f"{pad}- target: nsis\n{pad}  arch: [x64, arm64]"
        elif inline:
            arches = [item.strip(" \"'") for item in (inline.group(1) or inline.group(2)).split(",") if item.strip()]
            if "arm64" in arches:
                raise ValueError(ALREADY)
            lines[number] = f"{pad}  arch: [{', '.join([*arches, 'arm64'])}]"
        elif re.match(r"\s+arch:\s*$", following):
            items = []
            for item_number, item in block[position + 2:]:
                if not re.match(r"\s+-\s*[\"']?(x64|ia32|arm64|armv7l)[\"']?\s*$", item):
                    break
                items.append((item_number, item))
            if any("arm64" in item for _, item in items):
                raise ValueError(ALREADY)
            if not items:
                raise ValueError('Expected a literal NSIS architecture list.')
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


def _script(text: str, versions, load=None) -> tuple[str, str | None]:
    """Edit a JavaScript or TypeScript file whose Windows settings are written out in full."""
    return _edit(text, versions, lambda text: javascript.read(text, load))


def _effect(reason):
    if reason:
        return ("This keeps one installer and adds Arm64 to it, so the download will be much larger.\n"
                f"Why: {reason}")
    return "This builds separate x64 and Arm64 installers."


def _steps(updates, script, report):
    steps = ["Check the architecture of the packaged app with `portwright inspect`. Test separate helper processes too.",
             "Launch the Arm64 app on a Windows on Arm device and try its main task."]
    if updates:
        steps.append("Test an update on both x64 and Arm64, starting from an app version people already have installed.")
    if script:
        steps.insert(0, "Check the release command for flags that override this configuration.")
    broken = next((item for item in report["findings"] if item["code"] == "installer-loses-files"), None)
    if broken:
        steps.insert(0, f"Before you build: {broken['title']}. {broken['fix']}")
    return steps


def _other_kind(path: str, text: str) -> bool:
    """True when a file only lists other kinds of Windows packages, such as one for the Microsoft Store."""
    block = "\n".join(line for _, line in windows_block(path, text) if not re.match(r"\s*(#|//)", line))
    return (bool(re.search(r"""\btarget["']?\s*:""", block)) and "nsis" not in block and "(" not in block and "..." not in block
            and bool(re.search(r"""(?<![\w-])(appx|msi|msiWrapped|msix|portable|zip|7z|squirrel|dir)(?![\w-])""", block)))


def _inherits(path, candidates) -> bool:
    """True when a file takes its Windows targets from another one, so that a change there counts for both."""
    text = candidates[path]
    base = re.search(r"""^\s*["']?extends["']?\s*:\s*["']?(?:\./)?([\w.-]+)["']?\s*,?\s*$""", text, re.M)
    if not base or re.search(r"\b(target|artifactName)\b|\bnsis\b", text):
        return False
    return f"{path.rpartition('/')[0]}/{base[1]}".lstrip("/") in candidates


def _starts_builder(text) -> bool:
    """True when a script starts electron-builder by itself, and not as a plain command."""
    return bool(re.search(r"""["'`]electron-builder["'`]""", text) and re.search(r"\bbuild\s*\(|spawn|exec|\brun\w*\(", text))


def _asks_for_32_bit(source, files) -> str | None:
    """A command that builds for 32-bit PCs too. A list of processors in the settings file replaces that choice."""
    for path, text in _build_files(source, files, True).items():
        text = "\n".join(line for line in text.splitlines() if not re.match(r"\s*(#|//|\*|/\*)", line))
        # The processor can come from the build matrix.
        chosen = path.endswith((".yml", ".yaml")) and re.search(r"[^\n]*\s--(win(dows)?\s+--)?\$\{\{\s*matrix\.[^\n]*", text)
        if chosen and re.search(r"\bia32\b", text):
            return f"`{chosen[0].strip()[:90]}` in {path}"
        # A hook can compare with Arch.ia32 without asking for it.
        script = re.search(r"\.([cm]?js|ts)$", path) and _starts_builder(text)
        for command in re.split(r"[\n&|;]+", re.sub(r"[\\`^][ \t]*\n\s*", " ", text)):
            asked = re.search(r"(?<![\w-])--ia32\b", command) or script and re.search(r"(?<!=)(?<!= )(?<!case )\bArch(?:\.|\[[\"'])ia32\b(?![\"']?\]?\s*[=:])|\bia32[\"']?\s*:\s*true\b", command)
            if asked and (not re.search(r"(?<![\w-])(--(mac(os)?|linux)|-[ml]+)\b", command) or re.search(r"(?<![\w-])--win(dows)?\b", command)):
                return f"`{command.strip()[:90]}` in {path}"
    return None


def _nsis_arches(path, text, load) -> set[str]:
    """The processors of the NSIS target in the changed settings. Comments and other targets don't count."""
    if path.endswith((".yml", ".yaml")):
        lines = [re.sub(r"(^|\s)#.*$", "", line) for _, line in windows_block(path, text)]
        start = next((number for number, line in enumerate(lines) if re.match(r"\s*-\s*target:\s*[\"']?nsis[\"']?\s*$", line)), len(lines))
        depth = len(lines[start]) - len(lines[start].lstrip()) if start < len(lines) else 0
        end = next((number for number in range(start + 1, len(lines)) if lines[number].strip() and len(lines[number]) - len(lines[number].lstrip()) <= depth), len(lines))
        return set(re.findall(r"\b(?:x64|ia32|arm64)\b", "\n".join(lines[start:end])))
    build = json.loads(text)["build"] if path.endswith("package.json") else _read(text).value if path.endswith((".json", ".json5")) else javascript.read(text, load)[0].value
    targets = build["win"]["target"]
    return {arch for target in (targets if isinstance(targets, list) else [targets]) if isinstance(target, dict) and target.get("target") == "nsis" for arch in _arches(target.get("arch"))}


def _several(source, chosen, candidates) -> str:
    """What to do when the build files don't say which settings make the installer."""
    message = "Multiple candidate configurations. The build commands don't settle which one makes your installer: " + ", ".join(chosen) + ". "
    if len({path.rpartition("/")[0] for path in chosen}) == len(chosen):
        return message + "Find the folder that your release is built in, and run `suggest` again with `--app` and the package.json in that folder."
    return message + "Find the one that your release command uses, and add arm64 to the NSIS target in it by hand."


def _no_installer(files, candidates) -> str:
    """What to do when electron-builder makes something else than an installer."""
    kinds = {path: sorted(set(re.findall(r"(?<![\w-])(appx|msi|msiWrapped|msix|portable|zip|7z|squirrel|dir)(?![\w-])", "\n".join(line for _, line in windows_block(path, text))))) for path, text in candidates.items()}
    message = "electron-builder doesn't make an NSIS installer here: " + ", ".join(f"{path} asks for {' and '.join(f'`{kind}`' for kind in found)}" for path, found in kinds.items()) + ". "
    if all(found == ["dir"] for found in kinds.values()):
        script = next((path for path in files if re.search(r"\.(nsi|iss|wxs)$", path, re.I)), None)
        return (message + "That gives a folder with the app. Run it with `--win --arm64` to get one for Arm64"
                + (f", and make a second installer from it. {script} seems to make the present one, and needs another name for the new file." if script else ", and pack it under a name of its own."))
    return message + "Add arm64 to that target by hand, and give the new file a name of its own."


def _without_settings(source, files, report) -> str:
    """What to do when there are no electron-builder settings for Windows."""
    script = next((path for path in sorted(files, key=lambda path: (not re.search(r"(?<![a-z])win", path.rsplit("/", 1)[-1], re.I), path)) if re.search(r"\.([cm]?js|ts)$", path) and not IGNORED.search(path) and source.sizes.get(path, 0) < 500_000
                   and re.search(r"""^(?!\s*(//|\*|import type\b)).*(\bfrom\s*|\brequire\(\s*)["'](electron-packager|@electron/packager)["']""", source.read(path), re.M)
                   and re.search(r"win32|windows", source.read(path), re.I)), None)
    if script or any("Electron Packager" in item["name"] for item in report["technologies"]):
        return (f"No electron-builder configuration was found. The project uses Electron Packager{f', in {script}' if script else ''}, and Portwright can't change that. Give it `arch: 'arm64'` (`--arch=arm64` in a command) for a second Windows build, "
                "and make an installer from that folder under a name of its own. Update files such as `RELEASES` have the same name for both processors, so keep them apart.")
    return "No electron-builder configuration with a `win` part was found. If a script makes the Windows app, let it build for arm64 too, and check the result with `portwright inspect`."


def _build_files(source, files, several) -> dict[str, str]:
    """What can start electron-builder: package.json and the workflows, and with several settings files also other build scripts."""
    texts = {}
    for path in files:
        if re.search(r"(^|/)package\.json$", path):
            texts[path] = "\n".join(line for line in _manifest(source, path).get("scripts", {}).values() if isinstance(line, str))
        elif re.search(r"^\.github/workflows/[^/]+\.ya?ml$", path) or several and BUILD_SERVICE.search(path):
            texts[path] = source.read(path)
    if several:
        called = "\n".join(texts.values()).replace("\\", "/")
        for path in files:
            script = re.fullmatch(r"(.+)\.([cm]?js|ts|ps1|sh|bat|cmd|py)", path)
            if script and not BUILDER_CONFIG.search(path) and source.sizes.get(path, 0) < 500_000 and (
                    re.search(r"(^|/)(scripts?|ci|tools?|release)/", path) or path.rsplit("/", 1)[-1] in called or "/" in path and script[1] in called):
                texts[path] = source.read(path)
    return texts


def _mentions(source, files, read, rest, names) -> bool:
    """True when something that isn't read as a command names another settings file, or puts such a name together."""
    search = re.compile(rf"(?<![\w-])({'|'.join(map(re.escape, names))})|electron-builder[.-](\$|%|[\"'`]\s*\+)")
    if search.search(rest):
        return True
    return any(search.search("\n".join(line for line in source.read(path).splitlines() if not re.match(r"\s*(#|//|\*|/\*)", line))) for path in files
               if path not in read and not BUILDER_CONFIG.search(path) and not NO_BUILD_FILE.search(path) and source.sizes.get(path, 0) < 500_000)


def _commands(source, files, several=False) -> tuple[list[tuple[str, str]] | None, str, set[str]]:
    """What build commands for Windows pass to electron-builder, as (file, options), all other text of the build files, and which files those are.

    The commands are None when a script of the project starts electron-builder by itself."""
    texts, scripts, found, rest = _build_files(source, files, several), [], [], []
    for path, text in texts.items():
        if path.endswith("package.json"):
            own = _manifest(source, path).get("scripts", {})
            scripts += [(path, name, line) for name, line in own.items() if isinstance(line, str) and EXECUTABLE.search(line)]
    clear = True
    for path, text in texts.items():
        text = "\n".join(line for line in text.splitlines() if not re.match(r"\s*(#|//|\*|/\*|(- )?name:)", line))
        if re.search(r"\.([cm]?js|ts|py)$", path):
            clear = clear and not _starts_builder(text)
            rest.append(text)
            continue
        text = re.sub(r"[\\`^][ \t]*\n\s*", " ", text)
        for match in EXECUTABLE.finditer(text):
            found.append((path, match[1]))
        own = _manifest(source, path).get("scripts", {}) if path.endswith("package.json") else {}
        for owner, name, line in scripts:
            # Options after the name of a script go to the last command in it.
            for match in re.finditer(rf"\b(?:npm|pnpm|yarn|bun)\b[^\n&|;]*?\s{re.escape(name)}\s+(-[^\n&|;]*)", text):
                if owner != path and name in own and not re.search(r"\sworkspaces?\s|\s(--(filter|workspaces?|prefix|cwd|dir)|-[wCFr])\b", match[0]):
                    # A package runs its own script, not one of the same name in another package.
                    continue
                found.append((path, [item[1] for item in EXECUTABLE.finditer(line)][-1] + " " + match[1]))
                text = text.replace(match[1], " " * len(match[1]))
        rest.append(EXECUTABLE.sub(" ", text))
    result = []
    for path, options in found:
        options = options.replace('\\"', '"')
        if re.match(r"\s*(install-app-deps|node-gyp-rebuild|create-self-signed-cert|--version|--help)\b", options):
            continue
        if re.search(r"\s(--(mac(os)?|linux)|-[mlo]+)\b", options) and not re.search(r"\s(--win(dows)?|-[mlo]*w[mlo]*)\b", options):
            continue
        result.append((path, options))
    return result if clear else None, "\n".join(rest), set(texts)


def _used(commands, candidates) -> set[str] | None:
    """The settings files that these commands use. An empty name is the default one. None when a command isn't clear."""
    found = set()
    for path, options in commands or ():
        given = re.search(r"""\s(?:--config|-c)(?:=|\s+)["']?([^\s"',]+)""", options)
        if not given:
            found.add("")
            continue
        if re.search(r"[$%{]", given[1]):
            return None
        name = given[1].replace("\\", "/").removeprefix("./")
        folder = path.rpartition("/")[0] if path.endswith("package.json") else None
        matches = [item for item in candidates if (item == f"{folder}/{name}".lstrip("/") if folder is not None else item == name or item.endswith(f"/{name}"))]
        found.add(matches[0] if len(matches) == 1 else f"?{name}")
    return found if commands is not None else None


def _choose(commands, candidates: dict[str, str]) -> list[str]:
    """Leave out files that can't be the one that builds the installer for the release."""
    paths = [path for path, text in candidates.items() if not _other_kind(path, text)] or list(candidates)
    if len({path.rpartition("/")[0] for path in paths}) > 1:
        return paths
    used = _used(commands, candidates)
    default = _default(paths)
    chosen = [path for path in paths if used and (path in used or "" in used and path in default)]
    if len(paths) == 1:
        # The other files make other kinds of packages. This one still has to be in use.
        return paths if paths == default and not used or paths == chosen else list(candidates)
    # A second command can build a test version next to the real one.
    variants = all(VARIANT.search(path.rsplit("/", 1)[-1]) for path in paths if path not in default)
    if used and "" in used and len(default) == 1 and variants and used <= {"", *candidates}:
        return default
    return chosen if len(chosen) == 1 and len(used) == 1 else paths


def _default(paths) -> list[str]:
    """Without --config, electron-builder reads `build` in package.json, or else electron-builder.yml and its siblings."""
    return [path for path in paths if path.endswith("package.json")] or [path for path in paths if re.search(r"(^|/)electron-builder\.\w+$", path)]


def _ignored(commands, candidates, chosen) -> str | None:
    """A command that names the installer itself. electron-builder then doesn't read the architectures in the file."""
    for path, options in commands or ():
        if not (_used([(path, options)], candidates) or set()) & {chosen, "" if len(candidates) == 1 or chosen in _default(list(candidates)) else chosen}:
            continue
        named = re.search(r"""\s(?:--win(?:dows)?|-[mlo]*w[mlo]*)[= ]+["']?(?:[\w:]+\s+)*nsis(:\w+)?(?![\w-])""", options)
        if named and not re.search(r"--arm64\b|:arm64\b|--\$|arch\b", options):
            return (f"A command in {path} runs `electron-builder{options.rstrip()[:70]}`. Because it names `nsis{named[1] or ''}`, electron-builder ignores the architectures in the settings file. "
                    + (f"Remove `{named[1]}` and add `--x64 --arm64`." if named[1] else "Remove `nsis` from the command, or add `--x64 --arm64`."))
    return None


def _packed_before(commands) -> str | None:
    """The command that makes an installer from a folder that is ready. With two processors in the settings, it would put the same app in both installers."""
    return next((f"`electron-builder{options.rstrip()[:90]}` in {path}" for path, options in commands or () if re.search(r"\s(--prepackaged|--pd)\b", options)), None)


def _other_kinds(commands, candidates, chosen) -> str | None:
    """The command, when every one for these settings names other kinds of packages than the default installer."""
    found = []
    for path, options in commands or ():
        folder = re.search(r"\s--dir\b", options)
        # A command that only tries out the app says nothing about the release.
        if folder and not re.search(r"\s--win(dows)?\b", options) or not (_used([(path, options)], candidates) or set()) & {chosen, "" if chosen in _default(list(candidates)) else chosen}:
            continue
        named = re.search(r"""\s(?:--win(?:dows)?|-[mlo]*w[mlo]*)[= ]+["']?((?:[a-z][\w:]*(?:\s+|(?=["'])|$))+)""", options, re.I)
        found.append(f"electron-builder{options.rstrip()[:70]}" if folder or named and not re.search(r"\bnsis\b", named[1]) else None)
    return next((line for line in found if "arm64" in line), found[0]) if found and all(found) else None


def _kind_elsewhere(source, files, named) -> str | None:
    """Where the build chooses the kind of package by itself. `named` says that the settings file names one, which only an option for this setting replaces."""
    override = re.compile(r"(?<![\w-])(?:-c|--config)\.win\.target\b")
    kind = re.compile(r"""(?<![\w-])(?:--win(?:dows)?|-w)["']?[=, ]+["']?(?!nsis\b)(?:appx|msi|msiWrapped|msix|portable|zip|7z|squirrel|nsis-web)(?![\w-])""")
    for path, text in _build_files(source, files, True).items():
        text = "\n".join(line for line in text.splitlines() if not re.match(r"\s*(#|//|\*|/\*)", line))
        if not named and re.search(r"\.([cm]?js|ts|py)$", path) and _starts_builder(text):
            return f"{path}, which starts electron-builder,"
        for line in text.splitlines():
            # `_other_kinds` already looked at the commands in package.json.
            if override.search(line) or not named and not path.endswith("package.json") and kind.search(line):
                return f"`{line.strip()[:90]}` in {path}"
    return None


def _another_app(source, files, report, path) -> str | None:
    """The app that the report is about, when these settings belong to another one, such as a template that the app gives to its users."""
    app, folder = report["app"]["app"], path.rpartition("/")[0]
    own = f"{folder}/package.json".lstrip("/")
    if own == app or own not in files or getattr(source, "chosen", None):
        return None
    packages = _manifest(source, own)
    return app if "electron" in {**packages.get("devDependencies", {}), **packages.get("dependencies", {})} else None


def _shared_native(before, report) -> str | None:
    """With npmRebuild off, one build gives both processors the same copy of a native package."""
    native = [name for item in report["technologies"] if item["id"] == "electron" for name in item["native"] if name in KNOWN_NATIVE]
    # A hook can rebuild the packages instead, and `extraMetadata` is about the package.json of the app.
    settings = re.sub(r"/\*.*?\*/|\bextraMetadata[\"']?\s*:\s*\{[^{}]*\}", "", before, flags=re.S)
    if native and re.search(r"""^[^#/]*\bnpmRebuild["']?\s*:\s*false\b""", settings, re.M) and not re.search(r"\bbefore(Pack|Build)[\"']?\s*[:(]", settings):
        return (f"`npmRebuild` is off, so electron-builder doesn't prepare native packages such as {native[0]} for each processor. The Arm64 app can then get x64 files. "
                "Turn it on, or build the Arm64 version in its own job on a Windows Arm64 machine.")
    return None


def suggest(source, files, report) -> dict:
    problems = []
    versions = _tool_versions(source)
    candidates, result = {}, None
    for path in files:
        name = path.rsplit("/", 1)[-1]
        is_yaml = BUILDER_CONFIG.search(path) and name.endswith((".yml", ".yaml"))
        is_script = BUILDER_CONFIG.search(path) and re.search(r"\.([cm]?js|ts)$", name)
        is_json = BUILDER_CONFIG.search(path) and name.endswith((".json", ".json5"))
        if not is_yaml and not is_script and not is_json and name != "package.json":
            if BUILDER_CONFIG.search(path):
                problems.append(f"{path}: edit this file by hand; this format is not supported.")
            continue
        text = source.read(path)
        if '\ufffd' in text:
            raise ValueError(f'{path}: expected UTF-8 text.')
        before = text.replace("\r\n", "\n")
        if name == "package.json":
            if not isinstance(_manifest(source, path).get("build"), dict):
                continue
        elif not windows_block(path, before):
            continue
        candidates[path] = before
    inheriting = [path for path in candidates if _inherits(path, candidates)]
    candidates = {path: text for path, text in candidates.items() if path not in inheriting}
    if candidates and all(_other_kind(path, text) for path, text in candidates.items()):
        raise ValueError(_no_installer(files, candidates))
    commands, rest, read = _commands(source, files, len(candidates) > 1) if candidates else (None, "", set())
    chosen = list(candidates)
    if len(candidates) > 1:
        chosen = _choose(commands, candidates)
        others = [path.rsplit("/", 1)[-1] for path in candidates if path not in chosen and not path.endswith("package.json")]
        if len(chosen) == 1 and others and _mentions(source, files, read, rest, others):
            chosen = list(candidates)
    if len(chosen) > 1 and getattr(source, "chosen", None):
        own = [path for path in chosen if path.rpartition("/")[0] == source.chosen.rpartition("/")[0]]
        chosen = own if len(own) == 1 else chosen
    if len(chosen) > 1:
        raise ValueError(_several(source, chosen, candidates))
    for path in chosen:
        before, name = candidates[path], path.rsplit("/", 1)[-1]
        is_script = re.search(r"\.([cm]?js|ts)$", name)
        try:
            other = _other_kinds(commands, candidates, path)
            named = re.search(r"""\btarget["']?\s*:""", "\n".join(line for _, line in windows_block(path, before)))
            app = _another_app(source, files, report, path)
            if app:
                raise ValueError(f"These settings are for another app than {app}, and Portwright found none for that one. If you want to change this app, choose it with `--app {path.rpartition('/')[0]}/package.json`.")
            packed = _packed_before(commands)
            if packed:
                raise ValueError(f"{packed} makes the installer from an app folder that is ready. With arm64 in this file, x64 and Arm64 installers would hold the same app. "
                                 "Leave the file as it is. Build the app for arm64 first, then run that command a second time with `--arm64` and the Arm64 folder.")
            place = None if other and not named else _kind_elsewhere(source, files, bool(named))
            if place:
                raise ValueError(f"{'' if named else 'The file names no kind of package, and '}{place} can choose {'the kind of package instead of this file' if named else 'another kind than the NSIS installer'}. "
                                 "If the build makes an NSIS installer, ask for x64 and arm64 there by hand.")
            if other and not named:
                raise ValueError(f"The file names no kind of package, and `{other}` doesn't make an NSIS installer. "
                                 + ("That command already builds for Arm64. Run it for the release too." if "arm64" in other else "Run that command for the release with `--arm64` too."))
            if 'buildUniversalInstaller' in before:
                raise ValueError('Existing buildUniversalInstaller policy; review installer names and updates manually.')
            after, reason = (_package_json(before, versions) if name == "package.json"
                             else _json(before, versions) if name.endswith((".json", ".json5"))
                             else _script(before, versions, javascript.loader(source, path)) if is_script else _yaml(path, before, versions))
            lost = None if "ia32" in _nsis_arches(path, after, javascript.loader(source, path)) else _asks_for_32_bit(source, files)
            if lost:
                raise ValueError(f"{lost} also builds for 32-bit PCs, and a list of processors in this file would replace that choice. Write x64, ia32 and arm64 for the NSIS target by hand.")
        except ValueError as error:
            problems.append(f"{path}: {error}")
            continue
        diff = ''.join(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n'
                       for line in difflib.unified_diff(before.splitlines(True), after.splitlines(True), f'a/{path}', f'b/{path}'))
        result = {"path": path, "diff": diff, "combined_reason": reason, "effect": _effect(reason),
                  "steps": _steps(versions[1] is not None, bool(is_script), report)}
        result["steps"][:0] = [step for step in (_ignored(commands, candidates, path), _shared_native(before, report)) if step]
        first = next(((other, number) for other in files if reason is None and re.search(r"^\.github/.+\.ya?ml$", other)
                      for number, line in enumerate(source.read(other).splitlines(), 1) if FIRST_EXE.search(line) and not line.lstrip().startswith("#")), None)
        if first:
            result["steps"].insert(0, f"{first[0]}, line {first[1]}, takes the first `.exe` that it finds. That can now be the Arm64 one, so choose the file by its name there.")
        written = next((other for other in files if re.search(r"^\.github/workflows/|(^|/)scripts?/", other) and source.sizes.get(other, 0) < 500_000
                        and re.search(rf"(writeFile\w*|set-content|out-file|writeJson\w*|sed -i)\b[^\n]*{re.escape(name)}", source.read(other), re.I)), None)
        if written:
            result["steps"].insert(0, f"{written} rewrites {name} during the build. Check that it keeps arm64.")
        others = [other for other in candidates if other != path]
        if others:
            result["steps"].append(f"This doesn't change {', '.join(others[:3])}. Decide if {'that build needs' if len(others) == 1 else 'those builds need'} Arm64 too.")
    if result is not None:
        return result
    raise ValueError(" ".join(problems) or _without_settings(source, files, report))
