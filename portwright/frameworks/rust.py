"""Rust programs built with Cargo, including Tauri apps."""

import re
import tomllib

from .common import HELPER, NOT_AN_APP, THIRD_PARTY, arm_runner_jobs, at, build_lines, choose, finding, script_lines, shipped, simple, technology

ARM = re.compile(r"aarch64-pc-windows-(msvc|gnullvm)", re.I)
INTEL = re.compile(r"x86_64-pc-windows-(msvc|gnu)", re.I)
CHECKED = "25 December 2026"
CHECKS = re.compile(r"\bcargo (\+\S+ )?(check|clippy|doc)\b")
BUILDS = re.compile(r"\b(build|rustc|tauri|bundle|package|wix|dist|publish|xwin|zigbuild|cross|make|just|xtask|run)\b(?!s?[-_]?\w*:)", re.I)
# The first version with a ready-made library for Windows Arm64. Read from their releases on the date above.
CRATES = {"ring": ("0.17", "does not build for Windows Arm64"), "v8": ("145", "has no ready-made library for Windows Arm64")}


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
        for match in re.finditer(r'name = "(ring|v8|glslopt|openssl-sys)"\r?\nversion = "([^"]+)"', text):
            where = [at(path, text, match[0].splitlines()[0])]
            first, problem = CRATES.get(match[1], ("0", ""))
            if match[1] == "glslopt":
                # Only build scripts use it, so it is compiled for the PC that runs the build.
                findings.append(finding("build-on-x64", "review", f"glslopt {match[2]} does not compile on Windows Arm64",
                                        f"Checked {CHECKED}, when 0.1.14 was the newest version. It only runs during the build, so build the Arm64 app on an x64 PC with --target aarch64-pc-windows-msvc.", where, "dependency"))
            elif [int(part) for part in re.findall(r"\d+", match[2])[:2]] < [int(part) for part in first.split(".")]:
                findings.append(finding("package-too-old", "review" if targets else "action", f"{match[1]} {match[2]} {problem}",
                                        f"Update the crates that use it so they need {match[1]} {first} or later.", where, "dependency"))
            elif match[1] == "openssl-sys":
                findings.append(finding("native-crate", "review", "openssl-sys may need an Arm64 OpenSSL", "Check whether Windows builds use it. If so, use its vendored feature or an Arm64 OpenSSL.", where, "dependency"))
    result = technology("rust", "Tauri (Rust)" if tauri else "Rust", "preview", [main, *(path for path in programs if path != main)],
                        targets, findings, app=main, desktop=tauri, program=True, shell=tauri and not part, shipped=score(main)[0])
    result["limits"].append("Crates with C or C++ code were not checked one by one. The first Arm64 build will show them.")
    return result
