"""Rust programs built with Cargo, including Tauri apps."""

import re
import tomllib

from .common import THIRD_PARTY, at, finding, script_lines, technology

ARM = re.compile(r"aarch64-pc-windows-(msvc|gnullvm)", re.I)
INTEL = re.compile(r"x86_64-pc-windows-(msvc|gnu)", re.I)


def _toml(text):
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}


def assess(source, files, repository_name=""):
    manifests = sorted((path for path in files if path.rsplit("/", 1)[-1] == "Cargo.toml" and not THIRD_PARTY.search(path)), key=lambda path: (path.count("/"), path))[:60]
    if not manifests:
        return None
    source.prefetch(manifests)
    names = set(files)
    programs = []
    for path in manifests:
        manifest = _toml(source.read(path))
        folder = path[:-len("Cargo.toml")]
        if "package" in manifest and (manifest.get("bin") or f"{folder}src/main.rs" in names):
            programs.append(path)
    if not programs:
        return technology("rust", "Rust", "preview", manifests, app=None)
    windows = {path.rpartition("/")[0] for path in files if re.search(r"(^|/)tauri(\.\w+)?\.conf\.json5?$|(^|/)Tauri\.toml$", path)}
    tauri = any(path.rpartition("/")[0] in windows for path in programs)

    def order(path):
        folder = path.rpartition("/")[0]
        return (folder not in windows, folder.rpartition("/")[2].lower() != repository_name.lower(), path.count("/"), path)

    programs.sort(key=order)
    release = [path for path in files if re.search(r"(^|/)(dist-workspace|dist|Cross|release|\.cargo/config)(\.toml)?$", path)]
    targets, intel = script_lines(source, files, ARM), script_lines(source, files, INTEL)
    for path in [*manifests, *release]:
        text = source.read(path)
        for pattern, output in ((ARM, targets), (INTEL, intel)):
            match = pattern.search(text)
            if match and re.search(r"targets?\s*=", text):
                output.append(at(path, text, match[0]))
    findings = []
    if not targets:
        findings.append(finding("add-rust-target", "action", "No aarch64-pc-windows-msvc build was found",
                                "Add the aarch64-pc-windows-msvc target to the release build. GitHub's x64 Windows runners can cross-compile it.",
                                intel[:4] or [at(programs[0], source.read(programs[0]), "[package]")], "target"))
    for path in (path for path in files if path.rsplit("/", 1)[-1] == "Cargo.lock" and not THIRD_PARTY.search(path)):
        text = source.read(path)
        for match in re.finditer(r'name = "(ring|openssl-sys)"\r?\nversion = "([^"]+)"', text):
            where = [at(path, text, match[0].splitlines()[0])]
            if match[1] == "ring" and match[2].startswith(("0.16", "0.15", "0.14")):
                findings.append(finding("package-too-old", "blocker", f"ring {match[2]} does not build for Windows Arm64", "Update the crates that use it so they need ring 0.17 or later.", where, "dependency"))
            elif match[1] == "openssl-sys":
                findings.append(finding("native-crate", "review", "openssl-sys may need an Arm64 OpenSSL", "Check whether Windows builds use it. If so, use its vendored feature or an Arm64 OpenSSL.", where, "dependency"))
    result = technology("rust", "Tauri (Rust)" if tauri else "Rust", "preview", programs, targets, findings, app=programs[0], desktop=tauri)
    result["limits"].append("Crates with C or C++ code were not checked one by one. The first Arm64 build will show them.")
    return result
