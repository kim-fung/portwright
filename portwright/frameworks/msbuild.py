"""Work out the settings of one build configuration from its project files. MSBuild is not run.

Anything that depends on a value outside those files is reported as unknown (None), never guessed.
"""

import posixpath
import re

from .common import REPOSITORY, imported_file, parse_xml, read_xml

REFERENCE = re.compile(r"\$\((\w+)\)")
TOKEN = re.compile(r"\s*(?:('[^']*')|(==|!=|\(|\)|!|,)|([^\s'()!=,]+(?:\([^()]*\))?))")
# MSBuild gives these no value of its own before the project is read, so "not set" means empty.
EMPTY_UNTIL_SET = {
    "platformtarget", "prefer32bit", "prefernativearm64", "applicationmanifest", "nowin32manifest", "win32resource", "outputtype", "targetframework",
    "targetframeworks", "targetframeworkversion", "runtimeidentifier", "runtimeidentifiers", "platforms", "configurations", "outdir", "intdir", "targetname",
}
# Imports that come with Visual Studio, the .NET SDK or a NuGet package. They leave these settings alone, apart from the defaults handled below.
STANDARD_IMPORT = re.compile(r"^\$\((MSBuild(Tools|Extensions|Bin|SDKs|ProjectExtensions|Framework)|VCTargets|VSTools|VSINSTALL|UserRootDir|FSharp|NuGet|Windows\w*Sdk|DevEnvDir)"
                             r"|(^|/)(\.nuget|packages)/|\$\(\w*packages?(dir|directory|root|path|folder)?\)|(^|/)(Microsoft|Sdk|NuGet|Xamarin|WiX)\.[^/]*$|\.user(\.props)?$", re.I)
TRUE, FALSE = {"true", "on", "yes", "!false", "!off", "!no"}, {"false", "off", "no", "!true", "!on", "!yes"}
MAX_CONDITION, MAX_STEPS, MAX_VALUE = 1000, 50_000, 4000


def nearest(source, folder, name):
    """The closest file of that name in a folder or its parents. MSBuild stops at the first one."""
    if "settings_files" not in source.__dict__:
        source.settings_files = {path.casefold(): path for path in source.files if path.casefold().rsplit("/", 1)[-1].startswith("directory.build.")}
    while True:
        path = source.settings_files.get(posixpath.join(folder, name).casefold())
        if path:
            return path
        if not folder:
            return ""
        folder = posixpath.dirname(folder)


class Build:
    """Property values for one configuration and platform. `texts` replaces files, to test a change before offering it."""

    def __init__(self, source, files, path, configuration="Release", platform="AnyCPU", texts=None):
        self.source, self.files, self.path, self.texts = source, files, path, texts or {}
        self.fixed = {"configuration": configuration, "platform": platform}
        self.values = dict(self.fixed)
        self.reading, self.seen, self.steps, self.unset = [], {}, 0, ""
        # Imports whose settings are unknown.
        self.unread = []
        root = self._root(path)
        if not root:
            return
        imports = " ".join(node.get("Project") for node in root.iter() if node.name == "Import")
        sdk = root.get("Sdk") or any(node.name == "Sdk" or node.name == "Import" and node.get("Sdk") for node in root.children)
        if sdk or re.search(r"Microsoft\.(Common|Cpp\.Default)\.props", imports):
            self._inherited("Directory.Build.props")
        if sdk:
            # The .NET SDK does this before it reads the project.
            if platform.lower() in ("x64", "x86", "arm", "arm64") and self.values.get("platformtarget", "") == "":
                self.values["platformtarget"] = platform
            if self.values.get("prefer32bit", "") == "":
                self.values["prefer32bit"] = "false"
        self._file(path, True)
        self._finish()
        name = nearest(source, posixpath.dirname(path), "Directory.Build.rsp")
        if "directory.build.rsp" in source.outside or name and re.search(r"[-/]p(roperty)?:", source.read(name), re.I):
            self._unknown("Directory.Build.rsp")

    def _finish(self):
        # By now MSBuild has filled in its own defaults, so "not set" no longer means empty.
        self.unset = None
        self._inherited("Directory.Build.targets")

    def _inherited(self, name):
        path = nearest(self.source, posixpath.dirname(self.path), name)
        if path:
            self._file(path, True)
        elif name.lower() in self.source.outside and name not in self.unread:
            self._unknown(name)

    def _unknown(self, name):
        """A file that could not be read may set anything. C++ projects keep what is known, because `suggest` lists the file instead."""
        self.unread.append(name)
        if not self.path.lower().endswith(".vcxproj"):
            self.unset = None
            self.values = {key: value if key in self.fixed else None for key, value in self.values.items()}

    def value(self, name):
        """The final value, an empty string when it is not set, or None when it cannot be known."""
        value = self.values.get(name.lower(), None if self.unread and not self.path.lower().endswith(".vcxproj") else "")
        return None if self.steps > MAX_STEPS or value is None or "$(" in value else value

    def text(self, name):
        """Like value, but references that have no known value are left in the text."""
        return self.values.get(name.lower(), "")

    def on(self, name):
        value = self.value(name)
        return None if value is None else value.lower() == "true"

    def _root(self, path):
        return parse_xml(self.texts[path]) if path in self.texts else read_xml(self.source, path)

    def _file(self, path, applies):
        # MSBuild ignores a second import of the same file.
        if not path or self.seen.get(path) or len(self.reading) > 12:
            return
        applies = both(applies, None if path in self.seen else True)
        self.seen[path] = applies
        root = self._root(path)
        if root and path not in self.reading:
            self.reading.append(path)
            self._read(root.children, applies)
            self.reading.pop()

    def _read(self, nodes, applies):
        for node in nodes:
            self.steps += 1
            if self.steps > MAX_STEPS:
                return
            here = both(applies, self.test(node.get("Condition")))
            if here is False:
                continue
            if node.name == "PropertyGroup":
                for item in node.children:
                    self._set(item.name.lower(), item.text.strip(), both(here, self.test(item.get("Condition"))))
            elif node.name == "ItemDefinitionGroup":
                for kind in node.children:
                    inside = both(here, self.test(kind.get("Condition")))
                    for item in kind.children:
                        self._set(f"{kind.name}.{item.name}".lower(), item.text.strip(), both(inside, self.test(item.get("Condition"))))
            elif node.name == "ImportGroup":
                self._read(node.children, here)
            elif node.name == "Import":
                self._import(node, here)
            elif node.name == "Choose":
                self._choose(node.children, here)
            elif node.name == "Target":
                # Runs during the build, if at all.
                self._read([item for item in node.children if item.name == "PropertyGroup"], None)
                for item in node.iter():
                    if item.name == "Output" and item.get("PropertyName"):
                        self._set(item.get("PropertyName").lower(), "$(unknown)", None)

    def _import(self, node, here):
        text = self._expand(node.get("Project")).replace("\\", "/")
        path = imported_file(self.source, self.files, text, self.reading[-1], self.path, guess=False)
        if path:
            self._file(path, here)
        elif re.search(r"(^|/)Microsoft\.(\w+|Cpp)\.targets$", text, re.I) and self.reading == [self.path]:
            # The standard build rules read this file. Anything after them in the project comes later.
            self._finish()
        elif not node.get("Sdk") and not STANDARD_IMPORT.search(text) and not self._optional(text, node.get("Condition")):
            self._unknown(node.get("Project"))

    def _optional(self, text, condition):
        """An import that only happens if its file is there, when the repository has no file of that name."""
        above = re.match(r"\$\(\[MSBuild\]::GetPathOfFileAbove\(\W*(Directory\.Build\.\w+)", text, re.I)
        if above:
            # The usual way to continue with a parent folder. No parent has one.
            return above[1].lower() not in self.source.outside
        name = text.rsplit("/", 1)[-1].casefold()
        return "exists(" in condition.lower() and "*" not in name and not any(path.casefold().rsplit("/", 1)[-1] == name for path in self.source.files)

    def _choose(self, branches, applies):
        for branch in branches:
            chosen = self.test(branch.get("Condition")) if branch.name == "When" else True
            self._read(branch.children, both(applies, chosen))
            if chosen:
                return
            if chosen is None:
                applies = both(applies, None)

    def _set(self, name, text, applies):
        if applies is False or name in self.fixed:
            return
        folder = posixpath.dirname(self.reading[-1])
        value = self._expand(re.sub(r"\$\(MSBuildThisFileDirectory\)[\\/]?", lambda _: REPOSITORY + (folder and folder + "/"), text, flags=re.I))
        if len(value) > MAX_VALUE:
            applies, value = None, ""
        if applies or value == self.values.get(name, ""):
            self.values[name] = value
        else:
            self.values[name] = None

    def _expand(self, text):
        """Text with the known references replaced. The others stay as they are."""
        return REFERENCE.sub(lambda match: match[0] if self.values.get(match[1].lower()) is None else self.values[match[1].lower()], text)

    def _known(self, text):
        """Text with every reference replaced, or None when one of them has no known value."""
        missing = False

        def replace(match):
            nonlocal missing
            name = match[1].lower()
            value = self.values.get(name, self.unset if name in EMPTY_UNTIL_SET else None)
            missing = missing or value is None
            return value or ""

        text = REFERENCE.sub(replace, text)
        return None if missing or "$(" in text or "@(" in text or "%(" in text else text

    def test(self, condition):
        """True, False, or None when the condition depends on something unknown."""
        if not condition.strip():
            return True
        if len(condition) > MAX_CONDITION:
            return None
        tokens, end = [], 0
        while condition[end:].strip():
            match = TOKEN.match(condition, end)
            if not match:
                return None
            tokens.append(match[0].strip())
            end = match.end()
        try:
            result = self._either(tokens)
        except (IndexError, RecursionError):
            return None
        return None if tokens else result

    def _either(self, tokens):
        result = self._every(tokens)
        while tokens and tokens[0].lower() == "or":
            tokens.pop(0)
            other = self._every(tokens)
            result = True if result or other else None if result is None or other is None else False
        return result

    def _every(self, tokens):
        result = self._term(tokens)
        while tokens and tokens[0].lower() == "and":
            tokens.pop(0)
            result = both(result, self._term(tokens))
        return result

    def _term(self, tokens):
        token = tokens.pop(0)
        if token == "!":
            result = self._term(tokens)
            return None if result is None else not result
        if token == "(":
            result = self._either(tokens)
            return result if tokens.pop(0) == ")" else None
        if tokens and tokens[0] == "(":
            # A function such as Exists('file').
            while tokens.pop(0) != ")":
                pass
            return None
        left = self._known(token.strip("'"))
        if tokens and tokens[0] in ("==", "!="):
            equal = tokens.pop(0) == "=="
            right = self._known(tokens.pop(0).strip("'"))
            return None if left is None or right is None else same(left.lower(), right.lower()) == equal
        return {"true": True, "false": False}.get((left or "").lower())


def same(left, right):
    """MSBuild compares numbers and words such as "on" by what they mean."""
    if all(re.fullmatch(r"[-+]?\d+(\.\d*)?|[-+]?\.\d+", item) for item in (left, right)):
        return float(left) == float(right)
    return (left in TRUE) == (right in TRUE) if {left, right} <= TRUE | FALSE else left == right


def both(first, second):
    """Three-valued "and"."""
    return False if first is False or second is False else None if first is None or second is None else True
