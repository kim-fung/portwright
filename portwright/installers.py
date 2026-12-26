"""List the programs inside an electron-builder installer. Nothing is run or unpacked to disk.

The installer keeps each version of the app as an uncompressed 7z archive.
Format: https://github.com/ip7z/7zip/blob/main/DOC/7zFormat.txt
"""

import lzma
import os
import zlib
from typing import NamedTuple

SIGNATURE = b"7z\xbc\xaf\x27\x1c"
NSIS = b"\xef\xbe\xad\xdeNullsoftInst"
COPY, LZMA2, LZMA1, ARM64 = b"\x00", b"\x21", b"\x03\x01\x01", b"\x0a"
MACHINES = {0x014C: "x86", 0x8664: "x64", 0xAA64: "arm64"}
MAX_HEADER = 32 << 20
MAX_ITEMS = 200_000
START = 8192


class Member(NamedTuple):
    name: str
    arch: str | None
    filters: tuple[bytes, ...]


class _Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, size):
        if size < 0 or self.at + size > len(self.data):
            raise ValueError("The archive's file list is incomplete.")
        self.at += size
        return self.data[self.at - size:self.at]

    def byte(self):
        return self.take(1)[0]

    def number(self):
        first, value = self.byte(), 0
        for index in range(8):
            if not first & (0x80 >> index):
                return value | (first & ((0x80 >> index) - 1)) << (8 * index)
            value |= self.byte() << (8 * index)
        return value

    def count(self):
        value = self.number()
        if value > MAX_ITEMS:
            raise ValueError("The archive's file list is too long.")
        return value

    def expect(self, kind):
        if self.byte() != kind:
            raise ValueError("The archive's file list has an unknown layout.")

    def bits(self, count):
        data = self.take((count + 7) // 8)
        return [bool(data[index // 8] & (0x80 >> index % 8)) for index in range(count)]

    def checksums(self, count):
        """Return which items have a checksum."""
        known = [True] * count if self.byte() else self.bits(count)
        self.take(4 * sum(known))
        return known


def _folder(reader):
    coders, inputs, outputs = [], 0, 0
    for _ in range(reader.count()):
        flags = reader.byte()
        kind = bytes(reader.take(flags & 15))
        own_inputs, own_outputs = (reader.count(), reader.count()) if flags & 16 else (1, 1)
        coders.append((kind, bytes(reader.take(reader.count())) if flags & 32 else b"", inputs))
        inputs, outputs = inputs + own_inputs, outputs + own_outputs
    if not outputs or max(inputs, outputs) > 32:
        raise ValueError("The archive's file list has an unknown layout.")
    bound = {reader.count(): reader.count() for _ in range(outputs - 1)}
    count = inputs - len(bound)
    packed = [reader.count() for _ in range(count)] if count > 1 else [index for index in range(inputs) if index not in bound]
    return {"coders": coders, "bound": bound, "packed": packed, "outputs": outputs}


def _streams(reader):
    start, sizes, folders, files = 0, [], [], None
    while kind := reader.byte():
        if kind == 6:
            start, count = reader.number(), reader.count()
            while part := reader.byte():
                if part == 9:
                    sizes = [reader.number() for _ in range(count)]
                elif part == 10:
                    reader.checksums(count)
                else:
                    raise ValueError("The archive's file list has an unknown layout.")
        elif kind == 7:
            reader.expect(11)
            count = reader.count()
            reader.expect(0)
            folders = [_folder(reader) for _ in range(count)]
            reader.expect(12)
            for folder in folders:
                folder["sizes"] = [reader.number() for _ in range(folder["outputs"])]
            known = [False] * count
            while part := reader.byte():
                if part != 10:
                    raise ValueError("The archive's file list has an unknown layout.")
                known = reader.checksums(count)
            for folder, has_checksum in zip(folders, known):
                folder["checksum"] = has_checksum
        elif kind == 8:
            files = [1] * len(folders)
            part = reader.byte()
            if part == 13:
                files = [reader.count() for _ in folders]
                part = reader.byte()
            if part == 9:
                for count in files:
                    for _ in range(count - 1):
                        reader.number()
                part = reader.byte()
            if part == 10:
                reader.checksums(sum(count for count, folder in zip(files, folders) if count != 1 or not folder["checksum"]))
                part = reader.byte()
            if part:
                raise ValueError("The archive's file list has an unknown layout.")
        else:
            raise ValueError("The archive's file list has an unknown layout.")
    at, place = [], start
    for size in sizes:
        at.append((place, size))
        place += size
    for folder in folders:
        folder["at"] = [at.pop(0) for _ in folder["packed"]] if len(at) >= len(folder["packed"]) else []
    return folders, files if files is not None else [1] * len(folders)


def _unpack(kind, settings, data, size):
    if kind == COPY:
        return bytes(data[:size])
    if kind == LZMA2 and settings and settings[0] <= 40:
        bits = settings[0]
        options = {"id": lzma.FILTER_LZMA2, "dict_size": min((2 | bits & 1) << (bits // 2 + 11), 0xFFFFFFFF)}
    elif kind == LZMA1 and len(settings) == 5 and settings[0] < 225:
        value = settings[0]
        options = {"id": lzma.FILTER_LZMA1, "lc": value % 9, "lp": value // 9 % 5, "pb": value // 45,
                   "dict_size": max(4096, int.from_bytes(settings[1:], "little"))}
    else:
        return None
    # Only the start is needed, so a small dictionary is enough and saves memory.
    options["dict_size"] = min(options["dict_size"], max(4096, size))
    return lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[options]).decompress(data, size)


def _beginning(data, base, folder, size, limit=1 << 17):
    """Unpack the start of a block. A filter for programs changes only jumps, so the headers stay readable."""
    index = next((index for index in range(folder["outputs"]) if index not in folder["bound"].values()), 0)
    for _ in folder["coders"]:
        if index >= len(folder["coders"]):
            return None
        kind, settings, first = folder["coders"][index]
        if first in folder["packed"]:
            place, length = folder["at"][folder["packed"].index(first)]
            return _unpack(kind, settings, data[base + place:base + place + min(length, limit)], size)
        index = folder["bound"].get(first, -1)
        if index < 0:
            return None
    return None


def _arch(start):
    if not start or start[:2] != b"MZ" or len(start) < 64:
        return None
    place = int.from_bytes(start[60:64], "little")
    return MACHINES.get(int.from_bytes(start[place + 4:place + 6], "little")) if start[place:place + 4] == b"PE\0\0" else None


def _members(data, base):
    head = data[base:base + 32]
    if len(head) < 32 or zlib.crc32(head[12:32]) != int.from_bytes(head[8:12], "little"):
        return None
    offset, size, checksum = (int.from_bytes(head[at:at + length], "little") for at, length in ((12, 8), (20, 8), (28, 4)))
    base += 32
    if not 0 < size <= MAX_HEADER or base + offset + size > len(data):
        return None
    header = data[base + offset:base + offset + size]
    if zlib.crc32(header) != checksum:
        return None
    while header[:1] == b"\x17":
        reader = _Reader(header)
        reader.byte()
        folders, _ = _streams(reader)
        length = folders[0]["sizes"][-1] if folders else 0
        if not 0 < length <= MAX_HEADER:
            raise ValueError("The archive's file list is too long.")
        header = _beginning(data, base, folders[0], length, MAX_HEADER)
        if not header or len(header) != length:
            raise ValueError("The archive's file list could not be unpacked.")
    reader = _Reader(header)
    reader.expect(1)
    folders, counts, names, empty = [], [], [], []
    while kind := reader.byte():
        if kind == 4:
            folders, counts = _streams(reader)
        elif kind == 5:
            count = reader.count()
            empty = [False] * count
            while part := reader.byte():
                block = _Reader(reader.take(reader.number()))
                if part == 14:
                    empty = block.bits(count)
                elif part == 17:
                    block.expect(0)
                    names = bytes(block.data[1:]).decode("utf-16-le").split("\0")[:count]
        else:
            raise ValueError("The archive's file list has an unknown layout.")
    found, blocks = [], ((folder, place) for folder, count in zip(folders, counts) for place in range(count))
    for name, is_empty in zip(names, empty):
        folder, place = (None, 0) if is_empty else next(blocks, (None, 0))
        if not folder or not name.lower().endswith((".exe", ".dll", ".node")):
            continue
        arch = None
        if not place and "/" not in name.replace("\\", "/") and name.lower().endswith(".exe"):
            arch = _arch(_beginning(data, base, folder, START))
        found.append(Member(name.replace("\\", "/"), arch, tuple(coder[0] for coder in folder["coders"])))
    return found, base + offset + size


class _File:
    """Read parts of a large file as if it were bytes."""

    def __init__(self, stream):
        self.stream, self.size = stream, stream.seek(0, os.SEEK_END)

    def __len__(self):
        return self.size

    def __getitem__(self, part):
        self.stream.seek(part.start)
        return self.stream.read(max(0, part.stop - part.start))

    def find(self, value, start=0, end=None):
        end = self.size if end is None else min(end, self.size)
        while start < end:
            at = self[start:min(start + (4 << 20), end)].find(value)
            if at >= 0:
                return start + at
            start += (4 << 20) - len(value) + 1
        return -1


def read_installer(stream):
    """Return the programs in each app archive, or an empty list when this isn't such an installer."""
    data = _File(stream)
    at, archives = data.find(NSIS, 0, 4 << 20), []
    while at >= 0 and (at := data.find(SIGNATURE, at)) >= 0:
        try:
            members, end = _members(data, at) or ([], at + 1)
        except (ValueError, IndexError, OverflowError, MemoryError, lzma.LZMAError):
            members, end = [], at + 1
        if members:
            archives.append(members)
        at = end
    return archives


def apps_inside(container, key):
    """Return the app in each archive: its name, its processor, and how many program files the installer can't unpack.

    Up to 26.15.5, electron-builder packs Arm64 programs with a filter that the installer doesn't know, so it skips them.
    An x64 app can come with Arm64 addons that it never loads. Losing those does no harm.
    """
    try:
        with container.open(key) as stream:
            archives = read_installer(stream)
    except OSError:
        return []
    apps = []
    for members in archives:
        app = next((item for item in members if "/" not in item.name and item.name.lower().endswith(".exe")), None)
        if app:
            lost = sum(ARM64 in item.filters for item in members) if ARM64 in app.filters else 0
            apps.append({"name": app.name, "arch": app.arch or ("arm64" if lost else None), "lost": lost})
    return apps
