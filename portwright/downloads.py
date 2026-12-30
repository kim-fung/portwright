"""Look inside the latest release of a GitHub project. Only the parts that are needed are downloaded, and nothing is run."""

import io
import lzma
import re
import struct
import urllib.request
import zipfile
import zlib

from .frameworks.common import HELPER, INSTALLER, X64_WORD, likeness, simple
from .installers import NSIS, apps_in
from .pe import MACHINES, read_binary
from .sources import ARM64, OPENER, receive

BLOCK = 1 << 16
MAX_DOWNLOAD = 40 << 20
# A program larger than this is judged by its first header only.
MAX_PROGRAM = 25 << 20
INSTALLER_START = 3 << 20
MAX_INSTALLER = 20 << 20
MAX_UNPACKED = 400 << 20
MAX_DICTIONARY = 128 << 20
PACKAGE = re.compile(r"\.(zip|nupkg|msix|appx)$", re.I)
BUNDLE = re.compile(r"\.(msix|appx)bundle$", re.I)
X86 = re.compile(r"(?<![a-z0-9])(x86|i?[36]86|ia32|win32)(?![a-z0-9_])", re.I)
STUB = re.compile(r"_ExecutionStub$|^(createdump|squirrel|elevate|crashpad_handler|7za?|ffmpeg|ffprobe)$", re.I)
# Files that only apps made with these frameworks have.
MADE_WITH = (("electron", re.compile(r"(^|/)resources/(app\.asar|app/package\.json)$", re.I)), ("flutter", re.compile(r"(^|/)flutter_windows\.dll$", re.I)))
NATIVE = ("arm64", "arm64x", "arm64ec")
FAILURES = (OSError, ValueError, LookupError, EOFError, RuntimeError, NotImplementedError, struct.error, zipfile.BadZipFile, zlib.error, lzma.LZMAError, MemoryError)


class RangeFile(io.RawIOBase):
    """A file on a web server, read in blocks as they are needed."""

    def __init__(self, url, size):
        self.url, self.size, self.position, self.blocks, self.downloaded = url, size, 0, {}, 0

    def readable(self):
        return True

    seekable = readable

    def tell(self):
        return self.position

    def seek(self, offset, whence=io.SEEK_SET):
        self.position = max(0, offset + (0, self.position, self.size)[whence])
        return self.position

    def read(self, size=-1):
        end = self.size if size is None or size < 0 else min(self.size, self.position + size)
        if end <= self.position:
            return b""
        first, last = self.position // BLOCK, (end - 1) // BLOCK
        missing = [index for index in range(first, last + 1) if index not in self.blocks]
        if missing:
            self._fetch(missing[0], missing[-1])
        data = b"".join(self.blocks[index] for index in range(first, last + 1))
        data = data[self.position - first * BLOCK:end - first * BLOCK]
        self.position = end
        return data

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def _fetch(self, first, last):
        start, end = first * BLOCK, min(self.size, (last + 1) * BLOCK)
        self.downloaded += end - start
        if self.downloaded > MAX_DOWNLOAD:
            raise ValueError("Too much of this file would have to be downloaded.")
        request = urllib.request.Request(self.url, headers={"User-Agent": "portwright", "Range": f"bytes={start}-{end - 1}"})
        with OPENER.open(request, timeout=30) as response:
            # A server that ignores the range would send the whole file.
            if response.status != 206:
                raise ValueError("The server cannot send a part of this file.")
            data = receive(response, end - start)
        if len(data) != end - start:
            raise ValueError("The download was cut short.")
        for index in range(first, last + 1):
            self.blocks[index] = data[(index - first) * BLOCK:(index - first + 1) * BLOCK]


def _processor(open_file, size):
    """The processor of one program, from as little of the file as possible."""
    with open_file() as stream:
        start = stream.read(4096)
    offset = struct.unpack_from("<I", start, 0x3C)[0] if start[:2] == b"MZ" and len(start) >= 64 else len(start)
    if start[offset:offset + 4] != b"PE\0\0" or len(start) < offset + 6:
        raise ValueError("not a Windows program")
    arch = MACHINES.get(struct.unpack_from("<H", start, offset + 4)[0], "another processor")
    # An x86 header can belong to an AnyCPU .NET app, and an x64 one to an Arm64EC app.
    if arch in ("x86", "x64") and size <= MAX_PROGRAM:
        with open_file() as stream:
            binary = read_binary(io.BytesIO(stream.read(size)))
        if binary.installer:
            raise ValueError("an installer")
        # Windows on Arm emulates an AnyCPU .NET Framework app unless it opts in.
        return "arm64" if binary.arch == "anycpu" and binary.arm64_opt_in else binary.arch
    return arch


def _has_window(open_file):
    """Whether Windows starts this program without a console."""
    with open_file() as stream:
        start = stream.read(4096)
    offset = struct.unpack_from("<I", start, 0x3C)[0] + 24 + 68 if len(start) >= 64 else len(start)
    return len(start) >= offset + 2 and struct.unpack_from("<H", start, offset)[0] == 2


def _in_package(stream, wanted, name):
    """The main program of a ZIP, NuGet or MSIX package, chosen by name and then by size."""
    with zipfile.ZipFile(stream) as archive:
        if BUNDLE.search(name):
            package = next((item.filename for item in archive.infolist() if ARM64.search(item.filename) and re.search(r"\.(msix|appx)$", item.filename, re.I)), None)
            return (package, "arm64", True, None, True) if package else None
        programs = []
        for item in archive.infolist():
            stem, _, kind = item.filename.rsplit("/", 1)[-1].rpartition(".")
            if kind.lower() != "exe" or item.flag_bits & 1 or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or STUB.search(stem):
                continue
            like = likeness(wanted, {simple(stem)})
            if like == 1 or not (INSTALLER.search(stem) or HELPER.search(stem)):
                programs.append((like, item.file_size, item))
        paths = [item.filename for item in archive.infolist()]
        kind = next((kind for kind, sign in MADE_WITH if any(map(sign.search, paths))), None)
        programs.sort(key=lambda entry: entry[:2], reverse=True)
        found = []
        for like, _, item in programs[:4 if programs and programs[0][0] else 8]:
            if found and like < found[0][0]:
                break
            try:
                found.append((like, item.filename, _processor(lambda: archive.open(item), item.file_size), bool(like) or _has_window(lambda: archive.open(item))))
            except ValueError:
                continue
    # Without a name to go by, a command-line program is more often a helper than the app.
    found = [entry for entry in found if entry[3]] or found
    # An updater often puts a small x86 program with the same name next to the real one.
    best = next((entry for entry in found if entry[2] in NATIVE), None) or next((entry for entry in found if entry[2] != "x86"), None) or (found[0] if found else None)
    if not best:
        return None
    return best[1], best[2], bool(best[0]) or len(programs) == 1 and best[2] in NATIVE, kind, best[3]


def _in_inno_setup(stream, name):
    """The processor of the first programs in an Inno Setup installer. Its files are one long LZMA2 stream, in the order of the script."""
    start = stream.read(INSTALLER_START)
    offset = start.find(b"zlb\x1a") if b"Inno Setup Setup Data" in start else -1
    size = start[offset + 4] if 0 <= offset < len(start) - 5 else 255
    dictionary = (2 | size & 1) << (size // 2 + 11)
    if dictionary > MAX_DICTIONARY:
        return None
    stream.seek(offset + 5)
    decoder = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[{"id": lzma.FILTER_LZMA2, "dict_size": dictionary}])
    programs, tail, unpacked, seen = [], b"", 0, False
    title = re.compile(re.escape(name.encode("utf-16-le")), re.I)
    while unpacked < MAX_UNPACKED and not decoder.eof:
        data = stream.read(BLOCK * 8) if decoder.needs_input else b""
        if decoder.needs_input and not data:
            break
        try:
            output = decoder.decompress(data, 8 << 20)
        except lzma.LZMAError:
            # The end of this part. Without solid compression, that is one file.
            break
        unpacked += len(output)
        output = tail + output
        for match in re.finditer(rb"MZ(?=.{58}.[\0-\4]\0\0)", output, re.S):
            header = match.start() + int.from_bytes(output[match.start() + 60:match.start() + 64], "little")
            if header - match.start() > 1024 or output[header:header + 4] != b"PE\0\0" or len(output) < header + 24:
                continue
            machine, flags = struct.unpack_from("<H16xH", output, header + 4)
            if not flags & 0x2000:
                programs.append(MACHINES.get(machine, "another processor"))
        seen = seen or bool(title.search(output))
        if "arm64" in programs or stream.downloaded > MAX_INSTALLER:
            break
        tail = output[-1100:]
    # An x86 program can be AnyCPU .NET, so only x64 is certain.
    # An x64 helper can come before the app, so its own name has to be in the version data.
    return "arm64" if "arm64" in programs else "x64" if "x64" in programs and (seen or decoder.eof and b"zlb\x1a" not in decoder.unused_data[:64]) else None


def _in_nsis(stream):
    """The processor of the app in an NSIS installer that is one LZMA stream, as Tauri makes them. Every file in it follows its size."""
    start = stream.read(1 << 20)
    offset = start.find(NSIS) + len(NSIS) + 8
    settings = start[offset:offset + 5]
    # Other NSIS installers have the size of a separate block here.
    if offset < len(NSIS) + 8 or len(settings) < 5 or settings[0] != 0x5D or not 0 < (dictionary := int.from_bytes(settings[1:], "little")) <= MAX_DICTIONARY:
        return None
    stream.seek(offset + 5)
    decoder = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[{"id": lzma.FILTER_LZMA1, "lc": 3, "lp": 0, "pb": 2, "dict_size": dictionary}])
    pending, skip, unpacked, programs, files = b"", 0, 0, [], 0
    while unpacked < MAX_UNPACKED and stream.downloaded <= MAX_INSTALLER:
        data = stream.read(BLOCK * 8) if decoder.needs_input else b""
        if decoder.eof or decoder.needs_input and not data:
            return "x64" if "x64" in programs else None
        output = decoder.decompress(data, 8 << 20)
        unpacked += len(output)
        pending += output
        at = 0
        while True:
            passed = min(skip, len(pending) - at)
            at, skip = at + passed, skip - passed
            size = int.from_bytes(pending[at:at + 4], "little")
            if skip or len(pending) < at + 4 + min(size, 4096):
                break
            file = pending[at + 4:at + 4 + min(size, 4096)]
            files += 1
            if files > 100_000:
                return None
            header = int.from_bytes(file[60:64], "little")
            if file[:2] == b"MZ" and file[header:header + 4] == b"PE\0\0" and len(file) >= header + 24:
                machine, flags = struct.unpack_from("<H16xH", file, header + 4)
                if not flags & 0x2000:
                    programs.append(MACHINES.get(machine, "another processor"))
                    if programs[-1] == "arm64":
                        # The app comes before its helpers. After an x64 program, it is not clear which one is the app.
                        return None if "x64" in programs else "arm64"
            skip = 4 + size
        pending = pending[at:]
    return None

def _uses_electron_builder(source):
    places = sorted((path for path in source.files if path.rsplit("/", 1)[-1] == "package.json"), key=lambda path: (path.count("/"), path))[:5]
    try:
        return any("electron-builder" in source.read(path) for path in places)
    except FAILURES:
        return False


def read_installers(source, state):
    """What each installer in the release brings to an Arm PC, for installers made with electron-builder.

    state: leaves-out-app, arm64, other (only for Intel PCs), app (nothing is left out, but its processor is unknown) or unknown. A portable EXE is not an installer.
    """
    assets = {item["name"]: item for item in (source.release or {}).get("assets", [])}
    installers = [name for name in assets if name.lower().endswith(".exe") and "portable" not in name.lower()]
    names = [name for name in installers if name in state["arm64"]]
    if len(names) < len(installers) and _uses_electron_builder(source):
        # One installer can hold the app for several processors, and its name often doesn't say so.
        names += [name for name in installers if name in state["windows"] and name not in names and not (re.search(X64_WORD, name, re.I) or X86.search(name))]
    found = []
    for number, name in enumerate(names):
        url, size = assets[name].get("browser_download_url") or "", assets[name].get("size") or 0
        apps = []
        # Reading one takes a few seconds, so the ones after the third stay unknown.
        if number < 3 and url.startswith("https://github.com/") and size:
            try:
                apps = apps_in(RangeFile(url, size))
            except FAILURES:
                pass
        lost = next((app for app in apps if app["lost"]), None)
        native = next((app for app in apps if app["arch"] == "arm64"), None)
        kind = "leaves-out-app" if lost else "unknown" if not apps or any(app["name"] is None for app in apps) else "arm64" if native else "other" if all(app["arch"] for app in apps) else "app"
        app = lost or native or next((app for app in apps if app["name"]), None)
        found.append({"file": name, "state": kind, "program": app and app["name"], "arch": app and app["arch"]})
    return found


def look_inside(source, state):
    """The main program of the release as {file, program, arch, certain}, or None when no file could be read."""
    assets = {item["name"]: item for item in (source.release or {}).get("assets", [])}
    names = state["arm64"] or state["windows"]
    wanted = simple(source.repository.rsplit("/", 1)[-1])

    def order(name):
        # A release can also hold a command-line tool of the same project.
        side = not likeness(wanted, {simple(name)}), bool(re.search(r"(?<![a-z])(cli|console|headless|server|sdk|tools?)(?![a-z])", name, re.I))
        return (*side, not (PACKAGE.search(name) or BUNDLE.search(name)), "portable" not in name.lower(), bool(X86.search(name)), names.index(name))

    for name in sorted(names, key=order)[:3]:
        url, size = assets[name].get("browser_download_url") or "", assets[name].get("size") or 0
        if not url.startswith("https://github.com/") or not size:
            continue
        stream = RangeFile(url, size)
        found = None
        try:
            if PACKAGE.search(name) or BUNDLE.search(name):
                found = _in_package(stream, wanted, name)
            elif name.lower().endswith(".exe"):
                binary = read_binary(io.BufferedReader(RangeFile(url, size), BLOCK))
                # Windows on Arm emulates an AnyCPU .NET Framework app unless it opts in.
                arch = "arm64" if binary.arch == "anycpu" and binary.arm64_opt_in else binary.arch
                if arch != "x86" and not re.search(r"set-?up|install", name, re.I) and not binary.installer:
                    found = name, arch, True, None, True
                # Unpacking takes a few seconds, so only do it to check a label.
                elif state["arm64"] and (arch := _in_inno_setup(stream, source.repository.rsplit("/", 1)[-1]) or _in_nsis(RangeFile(url, size))):
                    found = "", arch, True, None, False
        except FAILURES:
            continue
        if found:
            return {"file": name, "program": found[0], "arch": found[1], "certain": found[2], "made_with": found[3], "main": found[4]}
    return None
