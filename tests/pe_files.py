"""Build tiny PE files with the header fields Portwright reads."""

import struct

MACHINES = {'arm64': 0xAA64, 'x64': 0x8664, 'x86': 0x14C}
OPT_IN = ('<assembly xmlns="urn:schemas-microsoft-com:asm.v1"><application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>'
          '<supportedArchitectures xmlns="http://schemas.microsoft.com/SMI/2024/WindowsSettings">amd64 arm64</supportedArchitectures>'
          '</windowsSettings></application></assembly>')
# What Visual Studio 18.13 writes for PreferNativeArm64 when app.manifest already has windowsSettings. Windows ignores it.
MISPLACED = OPT_IN.replace('<windowsSettings>', '<windowsSettings xmlns="http://schemas.microsoft.com/SMI/2024/WindowsSettings">')


def make_pe(machine='arm64', *, clr=None, hybrid=False, imports=(), manifest=None, section=b'.rdata', window=True):
    number = MACHINES.get(machine, machine)
    wide = number != 0x14C
    base, raw = 0x1000, 0x400
    body = bytearray(0x1000)
    directories = [(0, 0)] * 16
    if clr is not None:
        struct.pack_into('<I', body, 0x10, 72)
        struct.pack_into('<I', body, 0x10 + 16, clr)
        directories[14] = (base + 0x10, 72)
    if hybrid is not None:
        struct.pack_into('<I', body, 0x80, 320)
        struct.pack_into('<Q', body, 0x80 + 200, 0x180001000 if hybrid else 0)
        directories[10] = (base + 0x80, 320)
    if imports:
        names = 0x400
        for index, name in enumerate(imports):
            struct.pack_into('<I', body, 0x200 + 20 * index + 12, base + names)
            body[names:names + len(name) + 1] = name.encode() + b'\0'
            names += len(name) + 1
        directories[1] = (base + 0x200, 20 * len(imports) + 20)
    if manifest is not None:
        data = manifest.encode()
        for offset, key, target in ((0x600, 24, 0x80000018), (0x618, 1, 0x80000030), (0x630, 1033, 0x48)):
            struct.pack_into('<HH', body, offset + 12, 0, 1)
            struct.pack_into('<II', body, offset + 16, key, target)
        struct.pack_into('<II', body, 0x648, base + 0x660, len(data))
        body[0x660:0x660 + len(data)] = data
        directories[2] = (base + 0x600, 0x60 + len(data))
    size = 240 if wide else 224
    header = bytearray(raw)
    header[:2] = b'MZ'
    struct.pack_into('<I', header, 60, 128)
    struct.pack_into('<4sHH', header, 128, b'PE\0\0', number, 1)
    struct.pack_into('<H', header, 148, size)
    start = 152
    struct.pack_into('<H', header, start, 0x20B if wide else 0x10B)
    struct.pack_into('<H', header, start + 68, 2 if window else 3)
    tables = start + (112 if wide else 96)
    struct.pack_into('<I', header, tables - 4, 16)
    for index, entry in enumerate(directories):
        struct.pack_into('<II', header, tables + 8 * index, *entry)
    struct.pack_into('<8sIIII', header, start + size, section, len(body), base, len(body), raw)
    return bytes(header + body)
