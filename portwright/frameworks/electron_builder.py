"""Propose the electron-builder change that adds a Windows Arm64 installer. Prints a diff and never writes to the target."""

import difflib
import json
import re

from .common import IGNORED, manifest as _manifest
from .electron import BUILDER_CONFIG, KNOWN_NATIVE, UPDATERS, custom_updaters, windows_block

SEPARATE_INSTALLERS = (26, 0, 0)  # first electron-builder with nsis.buildUniversalInstaller
EXECUTABLE = re.compile(r"""(?<![\w./@-])electron-builder(?:@[\w.^~-]+)?(?![\w./@:-])(?!["']\s*:)((?:(?!&&|\|\||;|\n|(?<![\w./@-])electron-builder(?![\w./@-])).)*)""")
# Documentation, tests, the app itself and files that hold no text can't start a build.
NO_BUILD_FILE = re.compile(r"(^|/)(src|tests?|__tests__|docs?|node_modules|vendor|locales?|i18n)/|(^|/)(package(-lock)?\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|changelog|license|readme)$"
                           r"|\.(md|mdx|rst|txt|html?|s?css|less|vue|svelte|[jt]sx|(test|spec|d)\.[cm]?[jt]s|map|svg|png|jpe?g|gif|webp|ico|icns|bmp|woff2?|ttf|otf|eot|mp[34]|wav|ogg|webm|zip|7z|gz|exe|dll|node|wasm|pdf|db|sqlite|bin|so|dylib)$", re.I)
BUILD_SERVICE = re.compile(r"^\.github/.+\.ya?ml$|(^|/)(\.?appveyor\.ya?ml|\.gitlab-ci\.yml|azure-pipelines[\w.-]*\.ya?ml|makefile|justfile|taskfile\.ya?ml)$|^\.circleci/", re.I)
# A settings file for another edition than the one that most people download.
VARIANT = re.compile(r"[.-](dev|development|debug|test|e2e|local|staging|alpha|beta|canary|nightly|preview|store|steam)[.-]", re.I)
ARCH_AWARE_UPDATER = (6, 6, 8)  # an earlier electron-updater installs the first .exe listed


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
            raise ValueError("Change the updater to choose by processor first (electron-updater 6.6.8 or newer does). "
                             "Otherwise x64 users can be given the Arm64 installer.")
        return None
    if updater is not None:
        return ("The app updates itself and its x64 installer name has no architecture, "
                "so separate installers could give x64 users the Arm64 build.")
    if builder < SEPARATE_INSTALLERS:
        return "Separate installers need electron-builder 26 or newer."
    return None


def _change(build: dict, versions) -> str | None:
    if 'extends' in build or any(not isinstance(build.get(k, {}), dict) for k in ('win', 'nsis')):
        raise ValueError('Review inherited or non-literal builder options manually.')
    windows = build.setdefault('win', {})
    targets = windows.get('target')
    original = targets if isinstance(targets, list) else [targets]
    before = json.dumps([t for t in original if isinstance(t, dict) and t.get('target') == 'nsis'])
    windows['target'], changed = _add_arm64(targets)
    if not changed:
        raise ValueError('No NSIS target without Arm64 was found.')
    nsis = build.get('nsis', {})
    names = (nsis.get('artifactName'), windows.get('artifactName'), build.get('artifactName'))
    reason = _combined_reason(names, *versions, before)
    if reason is None:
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


class _Node:
    """A value in a JSON or JSON5 file, and where it stands. `members` holds (key, start of the key or value, node)."""

    def __init__(self, value, start, end, members=()):
        self.value, self.start, self.end, self.members = value, start, end, list(members)

    def get(self, name):
        return next(((first, node) for key, first, node in self.members if key == name), None)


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
    """Edit only the lines that change, so the file keeps its comments and layout."""
    root, expected = _read(text), _read(text).value
    reason = _change(expected[inside] if inside else expected, versions)
    root = root.get(inside)[1] if inside else root
    if not root.get("win"):
        raise ValueError("The file has no `win` settings. Add an NSIS target for x64 and arm64 by hand.")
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
        if node.members:
            start = node.members[0][1]
            edits.append((start, start, value + "," + gap(start)))
        else:
            edits.append((node.start + 1, node.start + 1, f" {value} "))

    def both(quote):
        return f"[{quote}x64{quote}, {quote}arm64{quote}]"

    target = windows.get("target")
    quote = mark or '"'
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
        else:
            edits.append((place, place, pair("nsis", "{ " + pair("buildUniversalInstaller", "false") + " },") + gap(place)))
    for start, end, value in sorted(edits, reverse=True):
        text = text[:start] + value + text[end:]
    if _read(text).value != expected:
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
        parent = next((s for _, s in reversed(block[:position]) if re.match(r'^  \S', s)), '')
        if changed or pad != '    ' or parent.strip() != 'target:':
            raise ValueError('Ambiguous NSIS target list.')
        following = block[position + 1][1] if position + 1 < len(block) else ""
        children = []
        for _, child in block[position + 1:]:
            if child.strip() and not child.startswith('     '):
                break
            if child.strip():
                children.append(child)
        before = '\n'.join(children)
        arch = r'''(?:x64|ia32|arm64)'''
        inline = re.fullmatch(rf'      arch: *(?:\[({arch}(?:, *{arch})*)\]|({arch})) *', following)
        if children:
            multiline = (following.strip() == 'arch:' and len(children) > 1 and
                         all(re.fullmatch(rf'        - {arch} *', c) for c in children[1:]) and
                         lines[number:number + len(children)] == children)
            if ('target:' not in line or children[0] != following or
                    not (multiline or (inline and len(children) == 1))):
                raise ValueError('Expected a literal NSIS architecture list.')
        if "target:" not in line:
            lines[number - 1] = f"{pad}- target: nsis\n{pad}  arch: [x64, arm64]"
        elif inline:
            arches = [item.strip(" \"'") for item in (inline.group(1) or inline.group(2)).split(",") if item.strip()]
            if "arm64" in arches:
                raise ValueError('Expected an NSIS target without Arm64.')
            lines[number] = f"{pad}  arch: [{', '.join([*arches, 'arm64'])}]"
        elif re.match(r"\s+arch:\s*$", following):
            items = []
            for item_number, item in block[position + 2:]:
                if not re.match(r"\s+-\s*[\"']?(x64|ia32|arm64|armv7l)[\"']?\s*$", item):
                    break
                items.append((item_number, item))
            if not items or any("arm64" in item for _, item in items):
                raise ValueError('Expected an NSIS target without Arm64.')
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


def _literal_config(text: str) -> dict:
    """Accept only a single exported data literal. Never evaluate project JavaScript."""
    wrapper = re.fullmatch(r'\s*(?:module\.exports\s*=|export\s+default)\s*(\{.*\})\s*;?\s*', text, re.S)
    error = ValueError('Expected one exported literal object. Review computed or commented JavaScript manually.')
    if not wrapper:
        raise error
    # Translate the small supported subset to JSON, rejecting expressions, escapes,
    # duplicate keys, spreads and comments. Compare the parsed edit with the intended change.
    parts = []
    for token in re.findall(r'''"[^"\\\r\n]*"|'[^'\\\r\n]*'|[A-Za-z_$][\w$]*|\d+|\S''', wrapper[1]):
        if token[0] in "\"'":
            if len(token) < 2:
                raise error
            if any(c in token[1:-1] for c in '{}[]') and '${' not in token:
                raise error
            parts.append(json.dumps(token[1:-1]))
        elif token in ('true', 'false', 'null') or token.isdecimal() or token in '{}[]:,':
            parts.append(token)
        elif token.isidentifier() and parts and parts[-1] in ('{', ','):
            # Bare identifiers must be keys, never values in arrays.
            parts.append(json.dumps(token) + ' ')
        else:
            raise error
    if any(p.endswith(' ') and parts[i+1:i+2] != [':'] for i, p in enumerate(parts)):
        raise error

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise error
        return dict(pairs)

    try:
        return json.loads(''.join(parts), object_pairs_hook=unique)
    except json.JSONDecodeError as exc:
        raise error from exc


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
    expected = _literal_config(text)
    reason = _change(expected, versions)
    match = re.search(r"""^([ \t]*)["']?win["']?\s*:\s*\{""", text, re.M)
    if not match:
        raise ValueError("No simple NSIS target without Arm64 was found.")
    depth = _depth(text, match.start())
    section = _script_section(text, "win", depth)
    if not section:
        raise ValueError('Cannot locate the Windows target.')
    start, end = section
    nsis = _script_section(text, "nsis", depth)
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
    if _literal_config(text) != expected:
        raise ValueError('Could not verify the JavaScript edit.')
    return text, reason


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
    texts, scripts, found, rest = _build_files(source, files, several), {}, [], []
    for path, text in texts.items():
        if path.endswith("package.json"):
            own = _manifest(source, path).get("scripts", {})
            scripts.update({name: line for name, line in own.items() if isinstance(line, str) and EXECUTABLE.search(line)})
    clear = True
    for path, text in texts.items():
        text = "\n".join(line for line in text.splitlines() if not re.match(r"\s*(#|//|\*|/\*|(- )?name:)", line))
        if re.search(r"\.([cm]?js|ts|py)$", path):
            clear = clear and not (re.search(r"""["'`]electron-builder["'`]""", text) and re.search(r"\bbuild\s*\(|spawn|exec|\brun\w*\(", text))
            rest.append(text)
            continue
        text = re.sub(r"[\\`^][ \t]*\n\s*", " ", text)
        for match in EXECUTABLE.finditer(text):
            found.append((path, match[1]))
        for name, line in scripts.items():
            # Options after the name of a script go to the last command in it.
            for match in re.finditer(rf"\b(?:npm|pnpm|yarn|bun)\b[^\n&|;]*?\s{re.escape(name)}\s+(-[^\n&|;]*)", text):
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


def _shared_native(before, report) -> str | None:
    """With npmRebuild off, one build gives both processors the same copy of a native package."""
    native = [name for item in report["technologies"] if item["id"] == "electron" for name in item["native"] if name in KNOWN_NATIVE]
    if native and re.search(r"""^[^#/]*\bnpmRebuild["']?\s*:\s*false\b""", before, re.M):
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
    commands, rest, read = _commands(source, files, len(candidates) > 1) if candidates else (None, "", set())
    chosen = list(candidates)
    if len(candidates) > 1:
        chosen = _choose(commands, candidates)
        others = [path.rsplit("/", 1)[-1] for path in candidates if path not in chosen and not path.endswith("package.json")]
        if len(chosen) == 1 and others and _mentions(source, files, read, rest, others):
            chosen = list(candidates)
    if len(chosen) > 1:
        raise ValueError('Multiple candidate configurations; inspect the actual release command: ' + ', '.join(chosen))
    for path in chosen:
        before, name = candidates[path], path.rsplit("/", 1)[-1]
        is_script = re.search(r"\.([cm]?js|ts)$", name)
        try:
            other = _other_kinds(commands, candidates, path)
            if other and not re.search(r"""\btarget["']?\s*:""", "\n".join(line for _, line in windows_block(path, before))):
                raise ValueError(f"The file names no kind of package, and `{other}` doesn't make an NSIS installer. "
                                 + ("That command already builds for Arm64. Run it for the release too." if "arm64" in other else "Run that command for the release with `--arm64` too."))
            if 'buildUniversalInstaller' in before:
                raise ValueError('Existing buildUniversalInstaller policy; review installer names and updates manually.')
            after, reason = (_package_json(before, versions) if name == "package.json"
                             else _json(before, versions) if name.endswith((".json", ".json5"))
                             else _script(before, versions) if is_script else _yaml(path, before, versions))
        except ValueError as error:
            problems.append(f"{path}: {error}")
            continue
        diff = ''.join(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n'
                       for line in difflib.unified_diff(before.splitlines(True), after.splitlines(True), f'a/{path}', f'b/{path}'))
        result = {"path": path, "diff": diff, "combined_reason": reason, "effect": _effect(reason),
                  "steps": _steps(versions[1] is not None, bool(is_script), report)}
        result["steps"][:0] = [step for step in (_ignored(commands, candidates, path), _shared_native(before, report)) if step]
        written = next((other for other in files if re.search(r"^\.github/workflows/|(^|/)scripts?/", other) and source.sizes.get(other, 0) < 500_000
                        and re.search(rf"(writeFile\w*|set-content|out-file|writeJson\w*|sed -i)\b[^\n]*{re.escape(name)}", source.read(other), re.I)), None)
        if written:
            result["steps"].insert(0, f"{written} rewrites {name} during the build. Check that it keeps arm64.")
        others = [other for other in candidates if other != path]
        if others:
            result["steps"].append(f"This doesn't change {', '.join(others[:3])}. Decide if {'that build needs' if len(others) == 1 else 'those builds need'} Arm64 too.")
    if result is not None:
        return result
    raise ValueError(" ".join(problems) or "No electron-builder configuration was found.")
