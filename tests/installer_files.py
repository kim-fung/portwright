"""Build small electron-builder style installers for tests."""

import lzma
import struct
import zlib

ARM64, BCJ, BCJ2_LIKE = b'\x0a', b'\x03\x03\x01\x03', b'\x03\x03\x01\x1b'
NSIS = b'\xef\xbe\xad\xdeNullsoftInst'


def number(value):
    for extra in range(8):
        if value < 1 << (7 * (extra + 1)):
            return bytes([(0xFF00 >> extra) & 0xFF | value >> (8 * extra)]) + (value & (1 << 8 * extra) - 1).to_bytes(extra, 'little')
    return b'\xff' + value.to_bytes(8, 'little')


def pack(data):
    return lzma.compress(data, lzma.FORMAT_RAW, filters=[{'id': lzma.FILTER_LZMA2, 'dict_size': 1 << 20}])


def streams(packed, folders, sizes, start=0):
    """folders: the filter of each block, or None."""
    data = b'\x06' + number(start) + number(len(packed)) + b'\x09' + b''.join(number(len(item)) for item in packed) + b'\0'
    data += b'\x07\x0b' + number(len(folders)) + b'\0'
    for kind in folders:
        coder = b'\x21\x21\x01\x10'
        data += b'\x02' + coder + bytes([len(kind)]) + kind + b'\x01\x00' if kind else b'\x01' + coder
    data += b'\x0c' + b''.join(number(size) * (2 if kind else 1) for kind, size in zip(folders, sizes)) + b'\0'
    return data + b'\0'


def archive(files, *, small=False, damage=lambda header: header):
    """files: name -> (bytes, filter). `small` packs the file list too, as 7-Zip does."""
    packed = [pack(data) for data, _ in files.values()]
    names = b'\0' + ''.join(f'{name}\0' for name in files).encode('utf-16-le')
    header = b'\x01\x04' + streams(packed, [kind for _, kind in files.values()], [len(data) for data, _ in files.values()])
    header += b'\x05' + number(len(files)) + b'\x11' + number(len(names)) + names + b'\0\0'
    header, body = damage(header), b''.join(packed)
    if small:
        short = pack(header)
        header, body = b'\x17' + streams([short], [None], [len(header)], len(body)), body + short
    header = damage(header) if small else header
    start = struct.pack('<QQI', len(body), len(header), zlib.crc32(header))
    return b'7z\xbc\xaf\x27\x1c\0\4' + struct.pack('<I', zlib.crc32(start)) + start + body + header


def make_installer(stub, *archives):
    return stub + NSIS + b'\0' * 64 + b''.join(b'\0\0\0\0' + item for item in archives)
