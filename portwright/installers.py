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
MAX_HEADER = 16 << 20
MAX_ITEMS = 100_000
# A damaged or hostile file could ask for endless work, so each step has a price.
BUDGET, ARCHIVE_PRICE, MISS_PRICE, BLOCK_PRICE = 16_000_000, 1_000_000, 40_000, 100
START = 8192


class Member(NamedTuple):
    name: str
    size: int
    arch: str | None
    filters: tuple[bytes, ...]


class _Budget:
    def __init__(self):
        self.left = BUDGET

    def pay(self, price):
        self.left -= price
        if self.left < 0:
            raise ValueError("The archive's file list is too long.")


class _Reader:
    def __init__(self, data, budget):
        self.data, self.at, self.budget = data, 0, budget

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
        self.budget.pay(count)
        data = self.take((count + 7) // 8)
        return [bool(data[index // 8] & (0x80 >> index % 8)) for index in range(count)]

    def checksums(self, count):
        """Return which items have a checksum."""
        self.budget.pay(count)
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
    start, sizes, folders, files, parts = 0, [], [], None, None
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
            reader.budget.pay(count * BLOCK_PRICE)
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
            if sum(files) > MAX_ITEMS:
                raise ValueError("The archive's file list is too long.")
            reader.budget.pay(sum(files))
            if part == 9:
                parts = [[reader.number() for _ in range(count - 1)] for count in files]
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
    for index, folder in enumerate(folders):
        known = parts[index] if parts else []
        total = folder["sizes"][_last(folder)]
        # The archive leaves out the size of the last file in each block.
        folder["files"] = [*known, total - sum(known)] if files is None or files[index] else []
    return folders


def _last(folder):
    """The step whose output is the files."""
    return next((index for index in range(folder["outputs"]) if index not in folder["bound"].values()), 0)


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
    index = _last(folder)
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


def _members(data, base, budget):
    head = data[base:base + 32]
    if len(head) < 32 or zlib.crc32(head[12:32]) != int.from_bytes(head[8:12], "little"):
        return None
    offset, size, checksum = (int.from_bytes(head[at:at + length], "little") for at, length in ((12, 8), (20, 8), (28, 4)))
    base += 32
    end = base + offset + size
    if not size:
        return None
    if size > MAX_HEADER or end > len(data):
        raise ValueError("The archive's file list is incomplete or too long.")
    header = data[base + offset:end]
    if zlib.crc32(header) != checksum:
        raise ValueError("The archive's file list is damaged.")
    budget.pay(ARCHIVE_PRICE)
    while header[:1] == b"\x17":
        budget.pay(ARCHIVE_PRICE + len(header))
        reader = _Reader(header, budget)
        reader.byte()
        folders = _streams(reader)
        length = folders[0]["sizes"][_last(folders[0])] if folders else 0
        if not 0 < length <= MAX_HEADER:
            raise ValueError("The archive's file list is too long.")
        header = _beginning(data, base, folders[0], length, MAX_HEADER)
        if not header or len(header) != length:
            raise ValueError("The archive's file list could not be unpacked.")
    budget.pay(len(header))
    reader = _Reader(header, budget)
    reader.expect(1)
    folders, names, empty = [], [], []
    while kind := reader.byte():
        if kind == 4:
            folders = _streams(reader)
        elif kind == 5:
            count = reader.count()
            budget.pay(count)
            empty = [False] * count
            while part := reader.byte():
                block = _Reader(reader.take(reader.number()), budget)
                if part == 14:
                    empty = block.bits(count)
                elif part == 17:
                    block.expect(0)
                    names = bytes(block.data[1:]).decode("utf-16-le").split("\0", count)[:count]
        else:
            raise ValueError("The archive's file list has an unknown layout.")
    found, places = [], {}
    blocks = ((folder, place, size) for folder in folders for place, size in enumerate(folder["files"]))
    for name, is_empty in zip(names, empty):
        folder, place, size = (None, 0, 0) if is_empty else next(blocks, (None, 0, 0))
        if folder and name.lower().endswith((".exe", ".dll", ".node")):
            places[len(found)] = folder, place
            found.append(Member(name.replace("\\", "/"), size, None, tuple(coder[0] for coder in folder["coders"])))
    app = main_program(found)
    if app:
        index = found.index(app)
        folder, place = places[index]
        # Reading a later file would mean unpacking everything before it.
        if not place:
            found[index] = app._replace(arch=_arch(_beginning(data, base, folder, START)))
    return found, end


def main_program(members):
    """An Electron app's own EXE contains the whole browser, so it is the largest one in the main folder."""
    return max((item for item in members if "/" not in item.name and item.name.lower().endswith(".exe")), key=lambda item: item.size, default=None)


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
    """Return the programs in each app archive, and whether every archive could be read."""
    data, budget = _File(stream), _Budget()
    at, archives, complete = data.find(NSIS, 0, 4 << 20), [], True
    while at >= 0 and (at := data.find(SIGNATURE, at)) >= 0:
        if budget.left < MISS_PRICE:
            return archives, False
        budget.left -= MISS_PRICE
        try:
            members, end = _members(data, at, budget) or ([], at + 1)
        except (ValueError, IndexError, OverflowError, MemoryError, lzma.LZMAError):
            members, end, complete = [], at + 1, False
        if members:
            archives.append(members)
        at = end
    return archives, complete


def apps_in(stream):
    """Return the app in each archive: its name, its processor, and how many program files the installer can't unpack.

    electron-builder 26.15.0 to 26.15.5 packs Arm64 programs with a filter that the installer doesn't know, so it skips them.
    An x64 app can come with Arm64 addons that it never loads. Losing those does no harm.
    """
    archives, complete = read_installer(stream)
    apps = []
    for members in archives:
        app = main_program(members)
        if app:
            lost = sum(ARM64 in item.filters for item in members) if ARM64 in app.filters else 0
            apps.append({"name": app.name, "arch": app.arch or ("arm64" if lost else None), "lost": lost})
    # An app without a name stands for a part that could not be read.
    return apps if complete else [*apps, {"name": None, "arch": None, "lost": 0}]


def apps_inside(container, key):
    try:
        with container.open(key) as stream:
            return apps_in(stream)
    except OSError:
        return []
