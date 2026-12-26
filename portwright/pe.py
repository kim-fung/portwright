"""Classify Windows binaries from their headers. Nothing is loaded or run."""

import struct
import xml.etree.ElementTree as ET
from typing import NamedTuple

MACHINES = {0xAA64: 'arm64', 0x8664: 'x64', 0x14C: 'x86'}
IMPORTS, RESOURCES, LOAD_CONFIG, CLR = 1, 2, 10, 14
IL_ONLY, REQUIRES_32BIT = 0x1, 0x2
RT_MANIFEST = 24
MAX_SECTIONS = 96
MAX_IMPORTS = 4096
MAX_MANIFEST = 1_000_000
SUPPORTED = '{http://schemas.microsoft.com/SMI/2024/WindowsSettings}supportedArchitectures'
SETTINGS = {'{urn:schemas-microsoft-com:asm.v1}windowsSettings', '{urn:schemas-microsoft-com:asm.v3}windowsSettings'}
INSTALLER_MANIFESTS = (('Nullsoft.NSIS', 'NSIS'), ('JR.Inno.Setup', 'Inno Setup'))


class Binary(NamedTuple):
    # arm64, x64, x86, arm64ec, arm64x, anycpu, or 0xNNNN for another processor.
    arch: str
    managed: bool = False
    # An AnyCPU .NET Framework app runs as emulated x64 on Arm unless its manifest opts in to arm64.
    arm64_opt_in: bool = False
    has_manifest: bool = False
    # The manifest names arm64 in a form that Windows ignores.
    opt_in_ignored: bool = False
    imports: tuple[str, ...] = ()
    installer: str | None = None


NOT_WINDOWS = 'not a Windows executable'


class _Image:
    def __init__(self, stream):
        self.stream = stream
        prefix = self._read(0, 64)
        if prefix is None or prefix[:2] != b'MZ':
            raise ValueError(NOT_WINDOWS)
        offset = struct.unpack_from('<I', prefix, 0x3C)[0]
        header = self._read(offset, 24) if offset >= 64 else None
        if header is None or header[:4] != b'PE\0\0':
            raise ValueError('missing or truncated PE header')
        self.machine, sections = struct.unpack_from('<HH', header, 4)
        size = struct.unpack_from('<H', header, 20)[0]
        optional = self._read(offset + 24, size)
        magic = struct.unpack_from('<H', optional)[0] if optional and size >= 96 else 0
        if magic not in (0x10B, 0x20B) or sections > MAX_SECTIONS:
            raise ValueError('missing or truncated PE header')
        self.wide = magic == 0x20B
        start = 112 if self.wide else 96
        count = struct.unpack_from('<I', optional, start - 4)[0] if size >= start else 0
        self.directories = [struct.unpack_from('<II', optional, start + 8 * index)
                            for index in range(min(count, 16)) if start + 8 * index + 8 <= size]
        table = self._read(offset + 24 + size, 40 * sections)
        if table is None:
            raise ValueError('missing or truncated PE header')
        self.sections = []
        for index in range(sections):
            name = table[40 * index:40 * index + 8].rstrip(b'\0')
            virtual, address, raw, pointer = struct.unpack_from('<IIII', table, 40 * index + 8)
            self.sections.append((name, address, max(virtual, raw), raw, pointer & ~0x1FF))

    def _read(self, offset, size):
        self.stream.seek(offset)
        data = self.stream.read(size)
        return data if len(data) == size else None

    def at(self, rva, size):
        for _, address, span, raw, pointer in self.sections:
            if address <= rva < address + span:
                return self._read(pointer + rva - address, size) if rva - address + size <= raw else None
        return None

    def directory(self, index):
        return self.directories[index] if index < len(self.directories) else (0, 0)

    def text(self, rva, limit=260):
        for size in (limit, 32, 1):
            data = self.at(rva, size)
            if data is not None:
                return data.split(b'\0', 1)[0].decode('ascii', 'replace')
        return ''


def _hybrid(image):
    """Arm64EC and Arm64X images carry a pointer to hybrid metadata in their load configuration."""
    rva, _ = image.directory(LOAD_CONFIG)
    if not rva or not image.wide:
        return False
    size = image.at(rva, 4)
    if size is None:
        raise ValueError('unreadable load configuration')
    if struct.unpack('<I', size)[0] < 208:
        return False
    pointer = image.at(rva + 200, 8)
    if pointer is None:
        raise ValueError('unreadable load configuration')
    return pointer != bytes(8)


def _imports(image):
    rva, _ = image.directory(IMPORTS)
    names = []
    while rva and len(names) < MAX_IMPORTS:
        entry = image.at(rva, 20)
        if entry is None or entry == bytes(20):
            break
        name = image.text(struct.unpack_from('<I', entry, 12)[0])
        if name:
            names.append(name.casefold())
        rva += 20
    return tuple(dict.fromkeys(names))


def _manifest(image):
    base, _ = image.directory(RESOURCES)
    if not base:
        return ''
    offset = 0
    for level in range(3):
        header = image.at(base + offset, 16)
        if header is None:
            return ''
        named, numbered = struct.unpack_from('<HH', header, 12)
        for index in range(min(named + numbered, 4096)):
            entry = image.at(base + offset + 16 + 8 * index, 8)
            if entry is None:
                return ''
            key, target = struct.unpack('<II', entry)
            if level or key == RT_MANIFEST:
                break
        else:
            return ''
        offset = target & 0x7FFFFFFF
        if bool(target & 0x80000000) != (level < 2):
            return ''
    entry = image.at(base + offset, 8)
    if entry is None:
        return ''
    rva, size = struct.unpack('<II', entry)
    data = image.at(rva, size) if size <= MAX_MANIFEST else None
    if not data:
        return ''
    return data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig', 'replace')


def manifest_opts_in(text):
    """Windows ignores the setting inside a windowsSettings element of another namespace, or with tabs or line breaks around a value."""
    if '<!DOCTYPE' in text or '<!ENTITY' in text:
        return False
    try:
        root = ET.fromstring(text.lstrip('\ufeff').encode() if 'encoding="utf-16' not in text.lower() else text.lstrip('\ufeff').encode('utf-16'))
    except (ET.ParseError, ValueError, LookupError):
        return False
    return any('arm64' in (item.text or '').lower().split(' ')
               for settings in root.iter() if settings.tag in SETTINGS for item in settings.findall(SUPPORTED))


def _opt_in(text):
    active = manifest_opts_in(text)
    return {'arm64_opt_in': active, 'has_manifest': bool(text),
            'opt_in_ignored': not active and 'supportedArchitectures' in text and 'arm64' in text.lower()}


def library_arch(data: bytes) -> str:
    """The processor that a static or import library was built for, from its first object file."""
    offset = 8 if data[:8] == b'!<arch>\n' else len(data)
    while offset + 68 <= len(data):
        name, size = data[offset:offset + 16], data[offset + 48:offset + 58].strip()
        # Names such as '/ ' and '//' are symbol tables. '/123' is an object file with a long name.
        if not name.startswith((b'/ ', b'//', b'/<')):
            first, second = struct.unpack_from('<HH', data, offset + 60)
            machine = struct.unpack_from('<H', data, offset + 66)[0] if (first, second) == (0, 0xFFFF) else first
            if machine:
                return MACHINES.get(machine, f'0x{machine:04X}')
        if not size.isdigit():
            break
        offset += 60 + int(size) + int(size) % 2
    raise ValueError('not a Windows library')


def read_binary(stream) -> Binary:
    """Classify an EXE, DLL or addon. Raises ValueError when the headers cannot be trusted."""
    image = _Image(stream)
    arch = MACHINES.get(image.machine, f'0x{image.machine:04X}')
    manifest = _manifest(image)
    installer = next((label for marker, label in INSTALLER_MANIFESTS if marker in manifest), None)
    if any(name == b'.wixburn' for name, *_ in image.sections):
        installer = 'WiX'
    rva, _ = image.directory(CLR)
    if rva:
        header = image.at(rva, 72)
        if header is None:
            raise ValueError('unreadable .NET header')
        flags = struct.unpack_from('<I', header, 16)[0]
        if arch == 'x86' and flags & IL_ONLY and not flags & REQUIRES_32BIT:
            arch = 'anycpu'
        return Binary(arch, True, **_opt_in(manifest), imports=_imports(image), installer=installer)
    if arch in ('arm64', 'x64') and _hybrid(image):
        arch = 'arm64x' if arch == 'arm64' else 'arm64ec'
    return Binary(arch, has_manifest=bool(manifest), imports=_imports(image), installer=installer)
