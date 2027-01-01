"""Read the settings object that a JavaScript or TypeScript file exports. Nothing is run: a value that the file works out stays `Computed`."""

import json
import posixpath
import re

TOKEN = re.compile(r"""(?P<skip>[\s\ufeff]+|//[^\n]*|/\*[\s\S]*?\*/|\A\#![^\n]*)|(?P<string>"(?:[^"\\\n]|\\[\s\S])*"|'(?:[^'\\\n]|\\[\s\S])*')|(?P<name>[A-Za-z_$][\w$]*)|(?P<number>\.?\d[\w.]*)"""
                   r"""|(?P<mark>\.\.\.|=>|[=!]==?|[<>]=|\?\.|(?:\?\?|&&|\|\||\*\*|<<|>>>?|[-+*%&|^])=|\?\?|&&|\|\||\+\+|--|[^\s\w"'`$/])""")
REGEX = re.compile(r"/(?:[^/\\\[\n]|\\[^\n]|\[(?:[^\]\\\n]|\\[^\n])*\])+/\w*")
PAIRS = {"{": "}", "[": "]", "(": ")"}
# After one of these words, a slash starts a regular expression.
BEFORE_VALUE = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "do", "else", "instanceof", "await", "yield"}
UNREADABLE = "Portwright can't read this file safely. Add arm64 to the NSIS target by hand."
MAX_DEPTH = 3  # files that take their settings from one another


class Node:
    """A value in a settings file, and where it stands. `members` holds (key, start of the key or value, node)."""

    def __init__(self, value, start, end, members=(), spreads=()):
        self.value, self.start, self.end, self.members = value, start, end, list(members)
        # Parts of an object that can hold any setting, as (position, name or None, code): `...base` and `[key]: value`.
        # In `value`, their code stands under the key None.
        self.spreads = list(spreads)

    def get(self, name):
        return next(((first, node) for key, first, node in self.members if key == name), None)


class Computed:
    """A value that is only known when the file runs. It equals another one with the same code."""

    def __init__(self, code):
        self.code = " ".join(code.split())

    def __eq__(self, other):
        return isinstance(other, Computed) and self.code == other.code

    def __hash__(self):
        return hash(self.code)


def _template(text, start, code=None) -> int:
    """The position after a template literal, which can hold code with more of them. Adds that code to the list `code`."""
    position, depth, first = start + 1, 0, 0
    while position < len(text):
        if not depth:
            if text[position] == "\\":
                position += 2
            elif text[position] == "`":
                return position + 1
            elif text.startswith("${", position):
                position, depth = position + 2, 1
                first = position
            else:
                position += 1
        elif text[position] in "\"'":
            match = TOKEN.match(text, position)
            if not match:
                break
            position = match.end()
        elif text[position] == "`":
            position = _template(text, position)
        elif text[position] == "/":
            # A comment, a division or a regular expression. None of them belongs in a setting.
            break
        else:
            depth += {"{": 1, "}": -1}.get(text[position], 0)
            if not depth and code is not None:
                code.append(text[first:position])
            position += 1
    raise ValueError(UNREADABLE)


def _tokens(text) -> list[tuple[str, str, int, int]]:
    """The parts of the file as (kind, text, start, end), without comments."""
    found, position = [], 0
    while position < len(text):
        match = TOKEN.match(text, position)
        if match:
            kind, end = match.lastgroup, match.end()
        elif text[position] == "`":
            kind, end = "template", _template(text, position)
        else:
            kind, last = "mark", found[-1] if found else ("mark", ";")
            end = position + 1
            if text[position] != "/" or last[1] in (")", "}", "++", "--"):
                # After these, a slash can be a division or a regular expression.
                raise ValueError(UNREADABLE)
            if last[0] == "mark" and last[1] != "]" or last[1] in BEFORE_VALUE:
                match = REGEX.match(text, position)
                if not match:
                    raise ValueError(UNREADABLE)
                kind, end = "regex", match.end()
        if kind != "skip":
            found.append((kind, text[position:end], position, end))
        position = end
    return [*found, ("end", "", len(text), len(text))]


class _Reader:
    def __init__(self, text):
        self.text, self.tokens = text, _tokens(text)
        # The token that closes each bracket, and how deep each token is.
        self.close, self.depth, opened = {}, [], []
        for number, (kind, token, *_) in enumerate(self.tokens):
            if kind == "mark" and token in PAIRS.values():
                if not opened or PAIRS[self.tokens[opened[-1]][1]] != token:
                    raise ValueError(UNREADABLE)
                self.close[opened.pop()] = number
            self.depth.append(len(opened))
            if kind == "mark" and token in PAIRS:
                opened.append(number)
        if opened:
            raise ValueError(UNREADABLE)

    def is_mark(self, number, *marks):
        return self.tokens[number][0] == "mark" and self.tokens[number][1] in marks

    def words(self, number, *words):
        """True when these tokens stand here, at the top level of the file."""
        return self.depth[number] == 0 and [token[1] for token in self.tokens[number:number + len(words)]] == list(words)

    def line(self, number):
        return self.text.count("\n", 0, self.tokens[number][2]) + 1

    def after(self, number):
        """The token at the end of the expression that starts here: a comma, or the bracket that closes what it is in."""
        while not self.is_mark(number, ",", *PAIRS.values()):
            if self.tokens[number][0] == "end":
                raise ValueError(UNREADABLE)
            number = self.close.get(number, number) + 1
        return number

    def _typed(self, first, last):
        """True for `as const` and `satisfies Type`, which don't change a value."""
        return first == last or self.tokens[first][1] in ("as", "satisfies") and self.tokens[first][0] == "name" and first + 1 < last and all(
            kind in ("name", "string") or token in (".", "[", "]", "<", ">", "|") for kind, token, *_ in self.tokens[first + 1:last])

    def value(self, number):
        """The value that starts here, and the token after it."""
        last = self.after(number)
        if last == number:
            raise ValueError(UNREADABLE)
        kind, token, start, end = self.tokens[number]
        node, after = None, number + 1
        if self.is_mark(number, "{"):
            node, after = self.object(number)
        elif self.is_mark(number, "["):
            node, after = self.list(number)
        elif kind == "name" and token in ("true", "false", "null") or kind == "number":
            try:
                node = Node(json.loads(token), start, end)
            except ValueError:
                pass
        elif kind in ("string", "template"):
            known = _string(token)
            node = None if known is None else Node(known, start, end)
        if node is None or not self._typed(after, last):
            first, final = self.tokens[number][2], self.tokens[last - 1][3]
            node = Node(Computed(self.text[first:final]), first, final)
        return node, last

    def list(self, number):
        first, close, members = number, self.close[number], []
        number += 1
        while number < close:
            node, last = self.value(number)
            members.append((None, self.tokens[number][2], node))
            number = last + 1 if self.is_mark(last, ",") else last
        return Node([node.value for *_, node in members], self.tokens[first][2], self.tokens[close][3], members), close + 1

    def object(self, number):
        first, close, members, spreads = number, self.close[number], [], []
        number += 1
        while number < close:
            start = self.tokens[number][2]
            if self.is_mark(number, "...", "["):
                last = self.after(number + 1 if self.is_mark(number, "...") else self.close[number] + 1)
                name = self.tokens[number + 1][1] if self.is_mark(number, "...") and last == number + 2 and self.tokens[number + 1][0] == "name" else None
                spreads.append((start, name, " ".join(self.text[start:self.tokens[last - 1][3]].split())))
            else:
                while (self.is_mark(number, "*") or self.tokens[number][1] in ("async", "get", "set")) and not self.is_mark(number + 1, ":", ",", "(", "}"):
                    number += 1
                kind, key, _, end = self.tokens[number]
                key = _string(key) if kind == "string" else key
                if kind not in ("string", "name", "number") or key is None:
                    raise ValueError(UNREADABLE)
                if self.is_mark(number + 1, ":"):
                    node, last = self.value(number + 2)
                elif self.is_mark(number + 1, ",", "}"):
                    node, last = Node(Computed(key), start, end), number + 1
                elif self.is_mark(number + 1, "("):
                    last = self.after(number + 1)
                    if not self.is_mark(last - 1, "}"):
                        raise ValueError(UNREADABLE)
                    node = Node(Computed(self.text[start:self.tokens[last - 1][3]]), start, self.tokens[last - 1][3])
                else:
                    raise ValueError(UNREADABLE)
                members.append((key, start, node))
            number = last + 1 if self.is_mark(last, ",") else last
        items = {key: node.value for key, _, node in members}
        if len(items) != len(members):
            raise ValueError("The file uses a setting twice.")
        if spreads:
            items[None] = [Computed(code) for *_, code in spreads]
        return Node(items, self.tokens[first][2], self.tokens[close][3], members, spreads), close + 1

    def ends(self, number):
        """True when nothing after this token belongs to the statement before it."""
        while self.tokens[number][1] in ("as", "satisfies") and self.tokens[number + 1][0] == "name":
            number += 2
            while self.is_mark(number, ".") and self.tokens[number + 1][0] == "name":
                number += 2
        kind, token, start, _ = self.tokens[number]
        return kind == "end" or self.is_mark(number, ";") or kind == "name" and token not in ("in", "instanceof", "as", "satisfies") and "\n" in self.text[self.tokens[number - 1][3]:start]

    def exported(self):
        """The first token of what the file exports."""
        found = [number + 3 for number in range(len(self.tokens)) if self.words(number, "module", ".", "exports") and self.is_mark(number + 3, "=")]
        found += [number + 1 for number in range(len(self.tokens)) if self.words(number, "export", "default")]
        others = [number for number, (kind, token, *_) in enumerate(self.tokens) if token.strip("\"'`") == "exports"]
        if len(found) != 1 or len(others) > 1 or others and others[0] + 1 != found[0]:
            raise ValueError("The file doesn't export its settings in one place. Add arm64 to the NSIS target by hand.")
        return found[0] + 1

    def declared(self, name):
        """The first token of the value of a constant, and the token of its name."""
        found = [number + 1 for number in range(len(self.tokens) - 1) if self.depth[number] == 0 and self.tokens[number][1] in ("const", "let", "var") and self.tokens[number + 1][1] == name]
        if len(found) != 1:
            return None
        number = found[0] + 1
        if self.is_mark(number, ":"):
            while not self.is_mark(number, "=", ";", "=>") and self.tokens[number][0] != "end":
                number = self.close.get(number, number) + 1
        return (number + 1, found[0]) if self.is_mark(number, "=") else None

    def required(self, name):
        """The file that a name stands for, when it is another file of the project."""
        for number in range(len(self.tokens)):
            if self.words(number, "import", name, "from") and self.tokens[number + 3][0] == "string":
                return _string(self.tokens[number + 3][1])
        place = self.declared(name)
        if place and self.words(place[0], "require", "(") and self.tokens[place[0] + 2][0] == "string" and self.is_mark(place[0] + 3, ")") and self.ends(place[0] + 4):
            return _string(self.tokens[place[0] + 2][1])
        return None

    def check_uses(self, name, known):
        """Stop when the file can change the settings after it wrote them down. `known` are the places where the name has to be."""
        uses = re.compile(rf"(?<![\w$.]){re.escape(name)}(?![\w$])(?!\.(?!(?:win|nsis|artifactName|extends)\b))")
        for number, (kind, token, *_) in enumerate(self.tokens):
            if kind == "template":
                code = []
                _template(token, 0, code)
                if not any(map(uses.search, code)):
                    continue
            elif kind != "name" or token != name or number in known or number and self.is_mark(number - 1, ".", "?."):
                continue
            elif self.is_mark(number + 1, ":") and self.is_mark(number - 1, "{", ","):
                continue
            elif self.is_mark(number + 1, ".") and self.tokens[number + 2][1] not in ("win", "nsis", "artifactName", "extends"):
                continue
            elif (self.is_mark(number + 1, ".") and self.tokens[number + 2][1] in ("win", "nsis") and self.is_mark(number + 3, ".")
                  and self.tokens[number + 4][1] not in ("target", "artifactName", "buildUniversalInstaller")):
                continue
            raise ValueError(f"Line {self.line(number)} uses `{name}` again and can change the Windows settings. Add arm64 to the NSIS target by hand.")


def _string(token) -> str | None:
    """The text of a string, or None when it holds code or an unusual escape."""
    inner = token[1:-1]
    if token[0] == "`":
        if re.search(r"(?<!\\)(\\\\)*\$\{", inner):
            return None
        inner = inner.replace("\\`", "`").replace("\\$", "$").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    try:
        return json.loads('"' + re.sub(r'\\(.)|"', lambda match: '\\"' if match[0] == '"' else "'" if match[1] == "'" else match[0], inner) + '"')
    except ValueError:
        return None


def read(text, load=None, depth=0) -> tuple[Node, dict]:
    """The object that the file exports, and the settings it takes from other objects.

    `load` gives the text of another file, as in `require('./base')`, and a way to load files from there."""
    try:
        return _read(text, load, depth)
    except (IndexError, RecursionError) as problem:
        raise ValueError(UNREADABLE) from problem


def _read(text, load, depth):
    reader = _Reader(text)
    number, known, inherited = reader.exported(), set(), {}
    name = reader.tokens[number][1] if reader.tokens[number][0] == "name" and reader.ends(number + 1) else None
    if name:
        place = reader.declared(name)
        if not place:
            raise ValueError(f"The file exports `{name}`, and Portwright can't tell what that is. Add arm64 to the NSIS target by hand.")
        known |= {number, place[1]}
        number = place[0]

    def other(base, where):
        """The settings in an object of this file, or of another one."""
        place = reader.declared(base)
        if place and reader.is_mark(place[0], "{"):
            node, after = reader.object(place[0])
            if not reader.ends(after) or node.spreads:
                raise ValueError(f"Portwright can't tell what `{base}` holds. Add arm64 to the NSIS target by hand.")
            reader.check_uses(base, {place[1], where})
            return node.value
        path = reader.required(base)
        found = load(path) if load and path and path.startswith(".") and depth < MAX_DEPTH else None
        if not found:
            raise ValueError(f"The settings include `{base}`, and Portwright can't tell what that holds. Add arm64 to the NSIS target by hand.")
        reader.check_uses(base, {where, *(index for index, token in enumerate(reader.tokens) if token[1] == base and reader.depth[index] == 0 and reader.tokens[index - 1][1] in ("const", "let", "var", "import"))})
        node, more = _read(found[0], found[1], depth + 1)
        return {**more, **node.value}

    start = reader.tokens[number][2]
    if reader.words(number, "Object", ".", "assign", "("):
        # Object.assign({}, base, { … }): the last object wins.
        close, number = reader.close[number + 3], number + 4
        if not reader.ends(close + 1):
            raise ValueError(UNREADABLE)
        while (last := reader.after(number)) != close and last + 1 != close:
            if reader.tokens[number][0] == "name" and last == number + 1:
                inherited.update(other(reader.tokens[number][1], number))
            elif not (reader.is_mark(number, "{") and last == number + 2):
                raise ValueError(f"The settings include `{' '.join(text[reader.tokens[number][2]:reader.tokens[last - 1][3]].split())[:60]}`, which the file works out. Add arm64 to the NSIS target by hand.")
            number = last + 1
        complete = reader.is_mark(number, "{") and reader.close[number] + 1 == last
    else:
        complete = reader.is_mark(number, "{") and reader.ends(reader.close[number] + 1)
    if not complete:
        raise ValueError(f"The file works out its settings in `{text[start:].splitlines()[0].strip()[:60]}`. Add arm64 to the NSIS target by hand.")
    node, _ = reader.object(number)
    if name:
        reader.check_uses(name, known)
    for start, base, code in node.spreads:
        if not base or any(key in ("win", "nsis", "artifactName", "extends") and first < start for key, first, _ in node.members):
            raise ValueError(f"`{code[:60]}` can change the Windows settings when the file runs. Add arm64 to the NSIS target by hand.")
        inherited.update(other(base, next(index for index, token in enumerate(reader.tokens) if token[2] == start) + 1))
    return node, inherited


def loader(source, path):
    """Loads the files that a file of the project names."""
    def load(name):
        own = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
        target = next((item for item in (own, *(own + end for end in (".js", ".cjs", ".mjs", ".ts"))) if item in source.sizes and re.search(r"\.([cm]?js|ts)$", item)), None)
        return (source.read(target).replace("\r\n", "\n"), loader(source, target)) if target else None
    return load
