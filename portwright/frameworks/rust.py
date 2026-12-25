"""Rust programs built with Cargo, including Tauri apps."""

import re
import tomllib

from .common import HELPER, NOT_AN_APP, THIRD_PARTY, arm_runner_jobs, at, build_lines, choose, finding, script_lines, simple, technology

ARM = re.compile(r"aarch64-pc-windows-(msvc|gnullvm)", re.I)
INTEL = re.compile(r"x86_64-pc-windows-(msvc|gnu)", re.I)


def _toml(text):
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}


def _table(value, *names):
    for name in names:
        value = value.get(name) if isinstance(value, dict) else None
    return value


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
        for member in _table(manifest, "workspace", "default-members") or []:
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
        binaries = {simple(str(item.get("name", ""))) for item in parsed[path].get("bin") or [] if isinstance(item, dict)}
        return (folder in windows, path in defaults, bool(wanted) and wanted in {simple(name), simple(folder.rpartition("/")[2]), *binaries},
                not HELPER.search(name), -path.count("/"))

    main = choose(source, programs, lambda path: path, score)
    tauri = main.rpartition("/")[0] in windows
    targets, intel = build_lines(source, files, ARM), script_lines(source, files, INTEL)
    targets = targets or arm_runner_jobs(source, files, re.compile(r"\b(cargo|tauri|rustup)\b|\brust-\w+@", re.I))
    # A Tauri program that is not packaged by itself is often one part of a larger app.
    part = tauri and any(re.search(r'"active"\s*:\s*false', source.read(path)) for path in files if re.search(r"(^|/)tauri\.conf\.json5?$", path) and path.rpartition("/")[0] == main.rpartition("/")[0])
    for path in [*manifests, *(path for path in files if re.search(r"(^|/)(dist-workspace|dist)\.toml$", path))]:
        manifest = parsed.get(path) or _toml(source.read(path))
        # Other target lists, such as the one for docs.rs, do not produce a release.
        listed = [str(item) for scope in (("dist",), ("workspace", "metadata", "dist"), ("package", "metadata", "dist"))
                  for item in _table(manifest, *scope, "targets") or []]
        for pattern, output in ((ARM, targets), (INTEL, intel)):
            output += [at(path, source.read(path), item) for item in listed if pattern.search(item)]
    findings = []
    if not targets:
        findings.append(finding("add-rust-target", "action", "No aarch64-pc-windows-msvc build was found",
                                "Add the aarch64-pc-windows-msvc target to the release build. GitHub's x64 Windows runners can cross-compile it.",
                                intel[:4] or [at(main, source.read(main), "[package]")], "target"))
    for path in (path for path in files if path.rsplit("/", 1)[-1] == "Cargo.lock" and not THIRD_PARTY.search(path)):
        text = source.read(path)
        for match in re.finditer(r'name = "(ring|openssl-sys)"\r?\nversion = "([^"]+)"', text):
            where = [at(path, text, match[0].splitlines()[0])]
            if match[1] == "ring" and match[2].startswith(("0.16", "0.15", "0.14")):
                findings.append(finding("package-too-old", "review" if targets else "blocker", f"ring {match[2]} does not build for Windows Arm64", "Update the crates that use it so they need ring 0.17 or later.", where, "dependency"))
            elif match[1] == "openssl-sys":
                findings.append(finding("native-crate", "review", "openssl-sys may need an Arm64 OpenSSL", "Check whether Windows builds use it. If so, use its vendored feature or an Arm64 OpenSSL.", where, "dependency"))
    result = technology("rust", "Tauri (Rust)" if tauri else "Rust", "preview", [main, *(path for path in programs if path != main)],
                        targets, findings, app=main, desktop=tauri, program=True, shell=tauri and not part)
    result["limits"].append("Crates with C or C++ code were not checked one by one. The first Arm64 build will show them.")
    return result
