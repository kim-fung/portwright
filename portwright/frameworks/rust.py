"""Rust programs built with Cargo, including Tauri apps."""

import re
import tomllib

from .common import HELPER, NOT_AN_APP, THIRD_PARTY, arm_runner_jobs, at, build_lines, choose, evidence, finding, script_lines, shipped, simple, technology

ARM = re.compile(r"aarch64-pc-windows-(msvc|gnullvm)", re.I)
INTEL = re.compile(r"x86_64-pc-windows-(msvc|gnu)", re.I)
CHECKED = "25 December 2026"
CHECKS = re.compile(r"\bcargo (\+\S+ )?(check|clippy|doc)\b")
BUILDS = re.compile(r"\b(build|rustc|tauri|bundle|package|wix|dist|publish|xwin|zigbuild|cross|make|just|xtask|run)\b(?!s?[-_]?\w*:)", re.I)
# The first version that works for Windows Arm64. Read from the crates themselves.
CRATES = {"ring": ("0.17", "does not build for Windows Arm64"), "v8": ("145", "has no ready-made library for Windows Arm64"), "winapi": ("0.3.7", "does not compile for Windows Arm64"),
          "generator": ("0.8.9", "has no code for Windows Arm64"), "sherpa-onnx-sys": ("1.13.6", "can't download its library for Windows Arm64")}


def _only_checks(source, where):
    """Whether a workflow names the target in a job that checks the code but never builds it."""
    if not where["path"].startswith(".github/"):
        return bool(CHECKS.search(where["excerpt"]))
    lines, number = source.read(where["path"]).splitlines(), where["line"] - 1
    starts = [index for index, line in enumerate(lines) if re.match(r" {1,4}[\w-]+:\s*(#.*)?$", line)]
    depth = min((len(lines[index]) - len(lines[index].lstrip()) for index in starts), default=0)
    starts = [index for index in starts if len(lines[index]) - len(lines[index].lstrip()) == depth]
    first = max((index for index in starts if index <= number), default=0)
    job = [line for line in lines[first + 1:min((index for index in starts if index > number), default=len(lines))]
           if not re.match(r"\s*(#|(-\s*)?(name|key|shared-key):)", line)]
    return any(CHECKS.search(line) for line in job) and not any(BUILDS.search(CHECKS.sub("", line)) for line in job)


def _toml(text):
    try:
        return tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError):
        return {}


def _table(value, *names):
    for name in names:
        value = value.get(name) if isinstance(value, dict) else None
    return value


def _list(value, *names):
    value = _table(value, *names)
    return value if isinstance(value, list) else []


def _brought_by(text, name, version) -> list[str]:
    """The packages in a Cargo.lock that use this version of a crate."""
    blocks = [block for block in re.split(r"^\[\[package\]\]\s*$", text, flags=re.M) if re.search(rf'^ "{re.escape(name)}( {re.escape(version)}[^"]*)?",?\s*$', block, re.M)]
    return [match[1] for block in blocks if (match := re.search(r'^name = "([^"]+)"', block, re.M))]


def _only_x64_flags(source, files, main):
    """The Cargo settings that build the C++ runtime into the x64 app but not into an Arm64 one, as (path, first line, line after the last), counted from 0."""
    folder = f"{main.rpartition('/')[0]}/"
    for path in files:
        above = re.fullmatch(r"(.*/)?\.cargo/config(\.toml)?", path)
        if not above or not folder.startswith(above[1] or ""):
            continue
        text = source.read(path)
        # A section for every Windows counts for Arm64 too.
        if "aarch64-pc-windows-msvc" in text or re.search(r"^\s*\[target\.[^\]\n]*(windows|cfg\()(?!-)", text, re.M):
            continue
        lines = text.splitlines()
        first = next((number for number, line in enumerate(lines) if re.match(r"\s*\[target\.[\"']?x86_64-pc-windows-msvc[\"']?\]\s*(#.*)?$", line)), None)
        if first is None:
            continue
        last = next((number for number in range(first + 1, len(lines)) if lines[number].lstrip().startswith("[")), len(lines))
        kept = [number for number in range(first + 1, last) if lines[number].strip() and not lines[number].lstrip().startswith("#")]
        flags = lines[kept[0]] if len(kept) == 1 else ""
        if re.match(r"\s*rustflags\s*=\s*\[.*\]\s*(#.*)?$", flags) and "+crt-static" in flags and not re.search(r"target-cpu|sse|avx|x86", flags):
            return path, first, kept[0] + 1
    return None


def with_flags(source, files, main):
    """The change that gives Arm64 the Cargo settings of x64, as (path, before, after). None when nothing is missing."""
    found = _only_x64_flags(source, files, main)
    if not found:
        return None
    path, first, last = found
    before = source.read_bytes(path).decode("utf-8")
    lines = before.splitlines(keepends=True)
    newline = "\r\n" if lines[first].endswith("\r\n") else "\n"
    head, tail = "".join(lines[:last]), "".join(lines[last:])
    section = [line.rstrip("\r\n").replace("x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc") for line in lines[first:last] if not line.lstrip().startswith("#")]
    return path, before, head + ("" if head.endswith("\n") else newline) + newline + newline.join(section) + newline + tail


def assess(source, files, repository_name=""):
    wanted = simple(repository_name)
    manifests = [path for path in files if path.rsplit("/", 1)[-1] == "Cargo.toml" and not THIRD_PARTY.search(path)]
    # Large workspaces have hundreds of crates. Read the ones most likely to be the app first.
    manifests = sorted(manifests, key=lambda path: (path.count("/") > 0, simple(path.split("/")[-2] if "/" in path else "") != wanted, path.count("/"), path))[:80]
    if not manifests:
        return None
    source.prefetch(manifests)
    parsed = {path: _toml(source.read(path)) for path in manifests}
    defaults = set()
    for path, manifest in parsed.items():
        for member in _list(manifest, "workspace", "default-members"):
            defaults.add(f"{path[:-len('Cargo.toml')]}{member}/Cargo.toml".replace("/./", "/"))
    programs = []
    for path, manifest in parsed.items():
        folder = path[:-len("Cargo.toml")]
        if "package" in manifest and not NOT_AN_APP.search(path) and (manifest.get("bin") or any(
                name == f"{folder}src/main.rs" or name.startswith(f"{folder}src/bin/") for name in files)):
            programs.append(path)
    if not programs:
        return technology("rust", "Rust", "preview", manifests, app=None)
    windows = {path.rpartition("/")[0] for path in files if re.search(r"(^|/)tauri(\.\w+)?\.conf\.json5?$|(^|/)Tauri\.toml$", path)}

    def score(path):
        folder, name = path.rpartition("/")[0], str(_table(parsed[path], "package", "name") or "")
        binaries = {simple(str(item.get("name", ""))) for item in _list(parsed[path], "bin") if isinstance(item, dict)}
        return (shipped(source, {simple(name), *binaries}), folder in windows, path in defaults, bool(wanted) and wanted in {simple(name), simple(folder.rpartition("/")[2]), *binaries},
                not HELPER.search(name), -path.count("/"))

    main = choose(source, programs, lambda path: path, score)
    tauri = main.rpartition("/")[0] in windows
    targets, intel = [item for item in build_lines(source, files, ARM) if not _only_checks(source, item)], script_lines(source, files, INTEL)
    targets = targets or arm_runner_jobs(source, files, re.compile(r"\b(cargo|tauri|rustup)\b|\brust-\w+@", re.I))
    # A Tauri program that is not packaged by itself is often one part of a larger app.
    part = tauri and any(re.search(r'"active"\s*:\s*false', source.read(path)) for path in files if re.search(r"(^|/)tauri\.conf\.json5?$", path) and path.rpartition("/")[0] == main.rpartition("/")[0])
    for path in [*manifests, *(path for path in files if re.search(r"(^|/)(dist-workspace|dist)\.toml$", path))]:
        manifest = parsed.get(path) or _toml(source.read(path))
        # Other target lists, such as the one for docs.rs, do not produce a release.
        listed = [str(item) for scope in (("dist",), ("workspace", "metadata", "dist"), ("package", "metadata", "dist"))
                  for item in _list(manifest, *scope, "targets")]
        for pattern, output in ((ARM, targets), (INTEL, intel)):
            output += [at(path, source.read(path), item) for item in listed if pattern.search(item)]
    findings = []
    if not targets:
        findings.append(finding("add-rust-target", "action", "No aarch64-pc-windows-msvc build was found",
                                "Add the aarch64-pc-windows-msvc target to the release build. GitHub's x64 Windows runners can cross-compile it.",
                                intel[:4] or [at(main, source.read(main), "[package]")], "target"))
    for path in (path for path in files if path.rsplit("/", 1)[-1] == "Cargo.lock" and not THIRD_PARTY.search(path)):
        text = source.read(path)
        for match in re.finditer(r'name = "(ring|v8|winapi|generator|sherpa-onnx-sys|glslopt|openssl-sys)"\r?\nversion = "([^"]+)"', text):
            where = [at(path, text, match[0].splitlines()[0])]
            first, problem = CRATES.get(match[1], ("0", ""))
            if match[1] == "glslopt":
                # Only build scripts use it, so it is compiled for the PC that runs the build.
                findings.append(finding("build-on-x64", "review", f"glslopt {match[2]} does not compile on Windows Arm64",
                                        f"Checked {CHECKED}, when 0.1.14 was the newest version. It only runs during the build, so build the Arm64 app on an x64 PC with --target aarch64-pc-windows-msvc.", where, "dependency"))
            elif [int(part) for part in re.findall(r"\d+", match[2])[:max(2, first.count(".") + 1)]] < [int(part) for part in first.split(".")]:
                users = _brought_by(text, match[1], match[2])
                if users == ["loom"]:
                    # Cargo lists it for tests of other crates, and doesn't build it for the app.
                    continue
                if match[1] == "sherpa-onnx-sys" and any("SHERPA_ONNX_LIB_DIR" in source.read(name) for name in files if name.startswith(".github/") or re.search(r"(^|/)\.cargo/config(\.toml)?$", name)):
                    # The build gets the library from a folder instead.
                    continue
                least = first.split(".")
                close = match[2].split(".")[:2 if least[0] == "0" else 1] == least[:2 if least[0] == "0" else 1]
                fix = (f"Run `cargo update -p {match[1]}@{match[2]}`. It needs {first} or later." if close
                       else f"Update {', '.join(users[:3]) or 'the crates that use it'} so that {match[1]} {first} or later is used"
                       + (", or remove it if the app doesn't need it." if match[1] == "winapi" else "."))
                findings.append(finding("package-too-old", "review" if targets else "action", f"{match[1]} {match[2]} {problem}", fix, where, "dependency"))
            elif match[1] == "openssl-sys":
                findings.append(finding("native-crate", "review", "openssl-sys may need an Arm64 OpenSSL", "Check whether Windows builds use it. If so, use its vendored feature or an Arm64 OpenSSL.", where, "dependency"))
    flags = _only_x64_flags(source, files, main)
    if flags:
        findings.append(finding("x64-cargo-flags", "action", "Cargo builds the C++ runtime into the x64 app, but not into an Arm64 app",
                                "Copy the setting to [target.aarch64-pc-windows-msvc]. Otherwise the Arm64 app doesn't start on PCs without the Visual C++ runtime.",
                                [evidence(flags[0], flags[2], source.read(flags[0]).splitlines()[flags[2] - 1])], "setting"))
    result = technology("rust", "Tauri (Rust)" if tauri else "Rust", "preview", [main, *(path for path in programs if path != main)],
                        targets, findings, app=main, desktop=tauri, program=True, shell=tauri and not part, shipped=score(main)[0])
    result["limits"].append("Crates with C or C++ code were not checked one by one. The first Arm64 build will show them.")
    return result
