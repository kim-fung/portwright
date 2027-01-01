"""Go programs, including Wails apps."""

import re

from .common import HELPER, NOT_AN_APP, THIRD_PARTY, arm_runner_jobs, at, build_lines, choose, count, evidence, finding, first_steps, is_comment, likeness, shipped, simple, technology

ARM = re.compile(r"GOOS=[\"']?windows\b(?:(?!GO(?:OS|ARCH)=|\bgo build\b).)*GOARCH=[\"']?arm64|GOARCH=[\"']?arm64\b(?:(?!GO(?:OS|ARCH)=|\bgo build\b).)*GOOS=[\"']?windows|(?<![a-z])windows[/_-]arm64", re.I)
IGNORED_PAIR = re.compile(r"-\s*goos:\s*[\"']?windows[\"']?\s+goarch:\s*[\"']?arm64|-\s*goarch:\s*[\"']?arm64[\"']?\s+goos:\s*[\"']?windows", re.I)
CHECKED = "25 December 2026"
# Modules that link C libraries from their own repository, and the folder that holds them. The Windows ones were x64 only on the date above.
BUNDLES = {"github.com/confluentinc/confluent-kafka-go": ("confluentinc/confluent-kafka-go", "kafka/librdkafka_vendor"),
           "github.com/duckdb/duckdb-go-bindings": ("duckdb/duckdb-go-bindings", ""), "github.com/marcboeker/go-duckdb": ("duckdb/duckdb-go-bindings", ""),
           "github.com/duckdb/duckdb-go": ("duckdb/duckdb-go-bindings", ""), "github.com/bytecodealliance/wasmtime-go": ("bytecodealliance/wasmtime-go", "build")}
C_CODE = re.compile(r'^import "C"|^\t"C"$', re.M)


def _goreleaser(text):
    """Whether GoReleaser builds for Windows Arm64. It does so by default."""
    text = re.sub(r"(^|\s)#.*", "", text)
    if IGNORED_PAIR.search(text) or not re.search(r"^builds:", text, re.M) and re.search(r"skip:\s*true", text):
        return False
    if re.search(r"^includes:", text, re.M) and not re.search(r"^builds:", text, re.M):
        # The builds are in a file that could not be read.
        return False
    section = re.search(r"^builds:[^\n]*\n((?:[ \t-][^\n]*\n|\n)*)", text + "\n", re.M)
    if section:
        # Each entry of the list has its own systems and processors.
        indent = re.match(r"\s*?([ \t]*)-", section[1])
        blocks = re.split(rf"^{re.escape(indent[1])}-", section[1], flags=re.M)[1:] if indent else [section[1]]
        return any(_builds_arm64(block) for block in blocks)
    return _builds_arm64("")


def _builds_arm64(text):
    if re.search(r"\btargets:", text):
        return bool(re.search(r"windows_arm64", text))
    if re.search(r"\bskip:\s*[\"']?true", text):
        return False
    systems, processors = re.search(r"\bgoos:", text), re.search(r"\bgoarch:", text)
    return (not systems or bool(re.search(r"\bwindows\b", text))) and (not processors or bool(re.search(r"\barm64\b", text)))


def _only_x64_files(source, files) -> list[dict]:
    """Go files that are only built for x64 Windows, in folders without one for Arm64."""
    found = {}
    for path in files:
        if not path.endswith(".go") or path.endswith("_test.go"):
            continue
        folder, _, name = path.rpartition("/")
        tag = re.search(r"^//go:build\s+([^\n\r]+)", source.read(path), re.M)
        words = set(re.findall(r"!?\w+", tag[1])) if tag else set()
        # With other operators, a condition can mean anything.
        plain = bool(tag) and not re.search(r"\|\||\(", tag[1])
        arm = name.endswith("_windows_arm64.go") or "arm64" in words and not words & {"linux", "darwin"}
        intel = name.endswith("_windows_amd64.go") or plain and "amd64" in words and ("windows" in words or name.endswith("_windows.go"))
        if arm or intel:
            found.setdefault(folder, {}).setdefault("arm64" if arm else "x64", []).append(at(path, source.read(path), tag[0].strip()) if tag else evidence(path, 1, name))
    return [where for folder in found.values() if "arm64" not in folder for where in folder["x64"]]


def _leaves_out_windows(text) -> bool:
    """Whether the build condition at the top of a Go file is only for other systems."""
    tag = re.search(r"^//go:build\s+([^\n\r]+)", text, re.M)
    words = set(re.findall(r"!?\w+", tag[1])) if tag else set()
    return "!windows" in words or bool(words & {"darwin", "linux", "freebsd", "android", "ios", "unix"}) and "windows" not in words


def _releaser(source, files):
    """The settings of GoReleaser that leave out Windows Arm64."""
    return next((path for path in files if re.search(r"(^|/)\.?goreleaser[^/]*\.ya?ml$", path) and not THIRD_PARTY.search(path)
                 and "from_file:" not in source.read(path) and re.search(r"\bwindows\b", source.read(path)) and not _goreleaser(source.read(path))), None)


def suggest(source, files, report):
    """Let GoReleaser build for Windows Arm64, when one of its rules leaves that out. None when it isn't used."""
    path = _releaser(source, files)
    if not path or report["targets"]:
        return None
    before = source.read_bytes(path).decode("utf-8")
    lines = before.splitlines(keepends=True)
    pairs = [number for number in range(len(lines) - 1) if IGNORED_PAIR.fullmatch("".join(lines[number:number + 2]).strip())]
    if len(pairs) != 1:
        raise ValueError(f"GoReleaser builds every version in one job, so no workflow needs a copy. Let {path} build arm64 for Windows: see `goos`, `goarch` and `ignore` there.")
    first, last = pairs[0], pairs[0] + 2
    depth = len(lines[first]) - len(lines[first].lstrip())
    beside = [line for line in (lines[first - 1], lines[last] if last < len(lines) else "") if line.lstrip().startswith("-") and len(line) - len(line.lstrip()) == depth or len(line) - len(line.lstrip()) > depth]
    if not beside and re.match(r"\s*ignore:\s*$", lines[first - 1]):
        first -= 1
    after = "".join(lines[:first] + lines[last:])
    if not _goreleaser(after):
        raise ValueError(f"GoReleaser builds every version in one job, so no workflow needs a copy. Let {path} build arm64 for Windows: see `goos`, `goarch` and `ignore` there.")
    return {"path": path, "edits": [(path, before, after)], "effect": "GoReleaser builds every version in one job. This removes the rule that leaves out Windows Arm64. The other builds are not changed.",
            "steps": [*first_steps(report["findings"], "Otherwise the build stops on them."), "Run `goreleaser release --snapshot --clean`. It builds everything and publishes nothing.",
                      "Run `portwright inspect` on the new file, then try it on a Windows on Arm PC."]}


def _bundled(source, modules, main) -> list[dict]:
    """Modules of the app that link an x64 library on Windows. The newest version is looked up for a public repository."""
    folder = main.rpartition("/")[0]
    path = max((path for path in modules if f"{folder}/".startswith(path[:-len("go.mod")])), key=len, default=None)
    text, wanted = source.read(path) if path else "", {}
    for line in text.splitlines():
        name = re.match(r"\s*(?:require\s+)?(\S+?)(/v\d+)?\s+v\d", line)
        if name and name[1] in BUNDLES and "// indirect" not in line:
            wanted.setdefault(BUNDLES[name[1]], (name[1], at(path, text, line.strip())))
    urls = {f"https://api.github.com/repos/{name}/contents/{inside}": (name, inside) for name, inside in wanted}
    ready = {urls[url] for url, listed in source.look_up(list(urls)).items() if isinstance(listed, list)
             and any(re.search(r"(?<!dar)win.*(arm64|aarch64)", str(item.get("name")), re.I) for item in listed if isinstance(item, dict))}
    return [finding("module-without-arm64", "blocker", f"{name.rsplit('/', 1)[-1]} brings a Windows library for x64 only",
                    f"Checked {CHECKED}. Build its C library for Arm64 yourself and link that one, or build without the feature that uses it.", [where], "dependency")
            for key, (name, where) in sorted(wanted.items()) if key not in ready]


def assess(source, files, repository_name=""):
    modules = [path for path in files if path.rsplit("/", 1)[-1] == "go.mod" and not THIRD_PARTY.search(path)]
    if not modules:
        return None
    folders, wanted = {}, simple(repository_name)
    for path in files:
        if (re.search(r"(^|/)(main|cmd/[^/]+/[^/]+)\.go$", path) or path.endswith(".go") and simple(path[:-3]) == wanted) and not path.endswith("_test.go") and not THIRD_PARTY.search(path) and not NOT_AN_APP.search(path):
            folder, _, name = path.rpartition("/")
            if folder not in folders or name in ("main.go", folder.rpartition("/")[2] + ".go"):
                folders[folder] = path
    mains = sorted(folders.values(), key=lambda path: (simple(path.split("/")[-2] if "/" in path else "") not in ("", wanted), path.count("/"), path))[:40]
    source.prefetch([*modules[:20], *mains])
    programs = [path for path in mains if (first := re.search(r"^package (\w+)", source.read(path), re.M)) and first[1] == "main"]
    if not programs:
        return technology("go", "Go", "preview", modules, app=None)
    shells = {path.rpartition("/")[0] for path in files if path.rsplit("/", 1)[-1] == "wails.json"}

    name = re.search(r"^module\s+(\S+)", source.read("go.mod"), re.M) if "go.mod" in modules else None
    module = simple(re.sub(r"/v\d+$", "", name[1]).rpartition("/")[2]) if name else ""

    def score(path):
        folder = path.rpartition("/")[0]
        return shipped(source, {simple(folder.rpartition("/")[2]) or module}), folder in shells, likeness(wanted, {simple(folder.rpartition("/")[2])}) == 1 or not folder, not HELPER.search(folder), -path.count("/")

    main = choose(source, programs, lambda path: path, score)
    wails = main.rpartition("/")[0] in shells
    targets = build_lines(source, files, ARM) or arm_runner_jobs(source, files, re.compile(r"\bgo (build|install)\b|\bwails\b|\bmage\b|\bmake\b"))
    releasers = [path for path in files if re.search(r"(^|/)\.?goreleaser[^/]*\.ya?ml$", path)]
    makefiles = [path for path in files if re.search(r"(^|/)(GNU)?(makefile|Taskfile\.ya?ml|magefile\.go)$", path, re.I)][:10]
    source.prefetch([*releasers, *makefiles])
    for path in releasers:
        text = source.read(path)
        # A file can take its list of builds from another one. The full list decides, wherever that is.
        shared = [name for name in re.findall(r"from_file:\s*path:\s*[\"']?(?:\./)?([^\s\"']+)", text) if name in files]
        text = "\n".join([text, *map(source.read, shared[:5])])
        if _goreleaser(text):
            word = next((word for word in ("arm64", "goos:", "builds:", "version:") if word in text), text.split("\n")[0])
            targets.append(at(path, text, word))
    for path in makefiles:
        number = next((number for number, line in enumerate(source.read(path).splitlines(), 1) if ARM.search(line) and not is_comment(line)), None)
        if number:
            targets.append(evidence(path, number, source.read(path).splitlines()[number - 1]))
    findings = []
    if not targets:
        command = "wails build -platform windows/arm64" if wails else "GOOS=windows GOARCH=arm64 go build"
        findings.append(finding("add-go-target", "action", "No Windows Arm64 build was found", f"Go can build it on any PC, for example: {command}.",
                                [at(main, source.read(main), "package main")], "target"))
    native = [path for path in files if path.endswith(".go") and not path.endswith("_test.go") and not THIRD_PARTY.search(path) and not re.search(r"_(linux|darwin|freebsd|android|ios|unix)\.go$", path)]
    native = [path for path in native if not source.remote or path in getattr(source, "cache", {})][:3000]
    c_files = [at(path, text, match[0].strip()) for path in native if (match := C_CODE.search(text := source.read(path))) and not _leaves_out_windows(text)]
    module_text = {path: source.read(path) for path in modules[:20]}
    c_files += [at(path, text, "mattn/go-sqlite3 ") for path, text in module_text.items() if "mattn/go-sqlite3 " in text]
    findings += _bundled(source, modules, main)
    if c_files:
        findings.append(finding("cgo", "review", f"{count(len(c_files), 'place uses', 'places use')} C code from Go",
                                "Building it for Arm64 needs a C compiler for Windows Arm64, such as llvm-mingw, and Arm64 versions of the C libraries.", c_files, "dependency"))
    fixed = _only_x64_files(source, native)
    if fixed:
        findings.append(finding("go-x64-files", "review", f"{count(len(fixed), 'Go file is', 'Go files are')} only built for x64 Windows",
                                "Go leaves them out of an Arm64 build without a message, and what they do is then missing. Write the same for Arm64, or find out what the app does without them.", fixed, "code"))
    return technology("go", "Go (Wails)" if wails else "Go", "preview", [main, *(path for path in programs if path != main)], targets, findings,
                      app=main, desktop=wails, program=True, shell=wails, shipped=score(main)[0])
