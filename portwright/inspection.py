"""Report whether the files in a built Windows app can run natively together. Nothing is executed."""

import html
import io
import lzma
import re
import stat
import zipfile
import zlib
from fnmatch import fnmatchcase
from pathlib import Path, PureWindowsPath

from .installers import apps_inside
from .pe import MAX_MANIFEST, manifest_opts_in, read_binary

# Which modules a process can load, checked with LoadLibrary and .NET on a Windows 11 Arm64 device.
# x64 and x86 describe Intel PCs, where Arm64EC and Arm64X files do not load.
LOADS = {
    'arm64': {'arm64', 'arm64x', 'anycpu'},
    'arm64ec': {'arm64ec', 'arm64x', 'x64'},
    'x64': {'x64', 'anycpu'},
    'x86': {'x86', 'anycpu'},
}
ARCHES = tuple(LOADS)
LABELS = {'arm64': 'Arm64', 'arm64ec': 'Arm64EC', 'arm64x': 'Arm64X', 'anycpu': 'AnyCPU'}
MODULES = {'.dll', '.node', '.pyd'}
INSTALLER = re.compile(r'(^|[ ._-])(setup|install|installer|uninstall|unins\d*|update)(?=[ ._-]|$)', re.I)
ARCH_TAG = re.compile(r'(?<![a-z0-9])(x64|amd64|x86_64|win64|x86|ia32|i386|win32|arm64|aarch64|arm64ec)(?![a-z0-9])', re.I)
# Windows skips a DLL built for another processor and keeps searching. These names also exist in System32.
WINDOWS_DLL = re.compile(
    r'(api-ms-win-.*|ext-ms-.*|advapi32|bcrypt|clbcatq|combase|comctl32|comdlg32|coml2|crypt32|cryptbase|d2d1|d3d(9|10|11|12)|'
    r'd3dcompiler_47|dbgcore|dbghelp|dcomp|difxapi|dwmapi|dwrite|dxgi|gdi32|gdiplus|glu32|imagehlp|imm32|iphlpapi|kernel32|'
    r'mscoree|msctf|msimg32|msvcrt|mswsock|ncrypt|netapi32|normaliz|nsi|ntdll|ole32|oleacc|oleaut32|opengl32|powrprof|'
    r'propsys|psapi|rpcrt4|sechost|secur32|setupapi|shcore|shell32|shfolder|shlwapi|sspicli|ucrtbase|urlmon|user32|'
    r'userenv|usp10|uxtheme|version|winhttp|wininet|winmm|winspool|wintrust|wldap32|ws2_32|wtsapi32|xinput1_4)\.dll')
# Microsoft's Arm64 package of the Visual C++ runtime contains this file as Arm64EC.
EC_RUNTIME = 'vcruntime140_1.dll'
VC_RUNTIME = re.compile(r'(vcruntime|msvcp|concrt|vccorlib|vcomp|mfc)\d+\w*\.dll')
# The first bytes of a Linux file, and of the kinds of macOS files.
OTHER_SYSTEMS = (b'\x7fELF', b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xca\xfe\xba\xbe')
# The settings of an MSIX package. Windows installs the runtime for it when they ask for that.
PACKAGE = 'appxmanifest.xml'
MAX_MEMBER = 512 << 20
MAX_TOTAL = 4 << 30
NET_DOCS = 'https://devblogs.microsoft.com/visualstudio/how-to-run-net-apps-natively-on-arm64-devices/'
INSTALLER_BUG = 'https://github.com/electron-userland/electron-builder/issues/9983'
MSBUILD_BUG = 'https://github.com/dotnet/msbuild/issues/15543'
LIMITS = ('Headers and import tables only. Nothing was run. Modules loaded by name at run time, files inside '
          'installers, nested archives or ASAR files, and real features still need a test on an Arm device.')


def _relative(value: str) -> str:
    path = PureWindowsPath(value)
    if path.anchor or '..' in path.parts or ':' in value or not path.name:
        raise ValueError(f'Expected a path relative to the app folder: {value!r}')
    return path.as_posix().casefold()


class _Folder:
    def __init__(self, root: Path):
        # Never open user-supplied --main/--require paths directly. Resolve them against
        # the enumerated regular files, excluding links, junctions and reparse points.
        self.files, self.manifests, self.skipped = {}, {}, []
        pending = [root]
        while pending:
            folder = pending.pop()
            try:
                entries = list(folder.iterdir())
            except OSError:
                if folder == root:
                    raise
                self._skip(folder.relative_to(root).as_posix(), 'unreadable-directory')
                continue
            for entry in entries:
                name = entry.relative_to(root).as_posix()
                try:
                    info = entry.lstat()
                except OSError:
                    self._skip(name, 'unreadable-entry')
                    continue
                if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    self._skip(name, 'link-or-reparse-point')
                elif stat.S_ISDIR(info.st_mode):
                    pending.append(entry)
                elif stat.S_ISREG(info.st_mode):
                    self._add(name, entry)

    def _skip(self, name, reason):
        self.skipped.append({'path': name, 'reason': reason})

    def _add(self, name, entry):
        if PureWindowsPath(name).suffix.lower() in MODULES | {'.exe'}:
            if name.casefold() in self.files:
                raise ValueError(f'Ambiguous Windows path: {name!r}')
            self.files[name.casefold()] = (name, entry)
        elif name.casefold().endswith('.exe.manifest') or PureWindowsPath(name).name.casefold() == PACKAGE:
            self.manifests[name.casefold()] = entry

    def open(self, key):
        return (self.files[key][1] if key in self.files else self.manifests[key]).open('rb')


class _File(_Folder):
    def __init__(self, path: Path):
        self.files, self.manifests, self.skipped = {path.name.casefold(): (path.name, path)}, {}, []
        for manifest in (path.with_name(path.name + '.manifest'), path.with_name(PACKAGE)):
            if manifest.is_file() and not manifest.is_symlink():
                self.manifests[manifest.name.casefold()] = manifest


class _Archive(_Folder):
    """Read members in memory. Nothing is extracted to disk."""

    def __init__(self, path: Path):
        self.files, self.manifests, self.skipped = {}, {}, []
        self.archive = zipfile.ZipFile(path)
        total = 0
        for info in self.archive.infolist():
            name = info.filename.replace('\\', '/')
            if info.is_dir() or PureWindowsPath(name).suffix.lower() not in MODULES | {'.exe', '.manifest'} and PureWindowsPath(name).name.casefold() != PACKAGE:
                continue
            total += info.file_size
            if PureWindowsPath(name).anchor or '..' in name.split('/') or ':' in name:
                self._skip(name, 'unsafe-name')
            elif info.flag_bits & 1:
                self._skip(name, 'encrypted')
            elif info.file_size > MAX_MEMBER or total > MAX_TOTAL:
                self._skip(name, 'too-large')
            elif name.casefold() in self.files:
                self._skip(name, 'duplicate-name')
            else:
                self._add(name, info)

    def open(self, key):
        try:
            return io.BytesIO(self.archive.read(self.files[key][1] if key in self.files else self.manifests[key]))
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error, lzma.LZMAError) as error:
            raise OSError(str(error)) from error


def _container(target):
    path = Path(target).resolve(strict=True)
    if path.is_dir():
        return _Folder(path)
    with path.open('rb') as stream:
        magic = stream.read(2)
    if magic == b'PK' and zipfile.is_zipfile(path):
        return _Archive(path)
    if path.suffix.lower() == '.msi':
        raise ValueError(f"Portwright can't look inside an MSI file. Unpack it with `msiexec /a \"{path.name}\" TARGETDIR=\"C:\\unpacked\"`, then inspect that folder.")
    if magic != b'MZ' or path.suffix.lower() not in MODULES | {'.exe'}:
        raise ValueError('Pass an app folder, a ZIP, or one EXE, DLL, .node or .pyd file.')
    return _File(path)


def _missing_runtime(container, binaries, main, keys):
    """Files of the Visual C++ runtime that the app and its DLLs import, and that aren't where Windows looks for them."""
    home = main.rpartition('/')[0]
    for key in container.manifests:
        folder, _, name = key.rpartition('/')
        if name == PACKAGE and (not folder or f'{home}/'.startswith(f'{folder}/')):
            try:
                with container.open(key) as stream:
                    data = stream.read(MAX_MANIFEST)
            except OSError:
                continue
            text = data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig', 'replace')
            if re.search(r'<(\w+:)?PackageDependency\b[^>]*\bName\s*=\s*["\']Microsoft\.VCLibs\.', re.sub(r'<!--.*?-->', '', text, flags=re.S), re.I):
                return []
    files = set(container.files)
    if isinstance(container, _File):
        files |= {item.name.casefold() for _, path in container.files.values() for item in path.parent.glob('*.dll')}
    missing = set()
    for key in {main, *keys} & set(binaries):
        # The same folders as in `_linked`.
        folders = {home, key.rpartition('/')[0]}
        missing |= {name for name in binaries[key].imports if VC_RUNTIME.fullmatch(name) and not any((f'{folder}/{name}' if folder else name) in files for folder in folders)}
    return sorted(missing)


def _for_another_system(container, key):
    """Node addons have the same extension on macOS and Linux."""
    with container.open(key) as stream:
        return key.endswith('.node') and stream.read(4) in OTHER_SYSTEMS


def _process(binary):
    """The architecture Windows on Arm gives the process started from this executable."""
    if binary.arch == 'anycpu':
        return 'arm64' if binary.arm64_opt_in else 'x64'
    return 'arm64' if binary.arch == 'arm64x' else binary.arch


def _external_manifest(container, key, binary):
    """Windows reads App.exe.manifest only when the EXE has no manifest of its own."""
    if binary.arch != 'anycpu' or binary.has_manifest or f'{key}.manifest' not in container.manifests:
        return binary
    try:
        with container.open(f'{key}.manifest') as stream:
            data = stream.read(MAX_MANIFEST)
    except OSError:
        return binary
    text = data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig', 'replace')
    return binary._replace(arm64_opt_in=manifest_opts_in(text))


def _linked(files, binaries, loads, main=None, seeds=()):
    """Follow import tables through the files that Windows finds next to the app, or next to a module it loads by name."""
    home = [main.rpartition('/')[0]] if main else []
    found, pending = set(), [(key, [key.rpartition('/')[0], *home]) for key in seeds]
    if main:
        pending.append((main, home))
        # A modern .NET app is a native launcher, App.exe, that loads its own code from App.dll.
        program = main[:-4] + '.dll'
        if program in binaries and binaries[program].managed and not binaries[main].managed:
            found.add(program)
            pending.append((program, home))
    seen = set()
    while pending:
        current, folders = pending.pop()
        if (current, folders[0]) in seen:
            continue
        seen.add((current, folders[0]))
        for name in binaries[current].imports if current in binaries else ():
            copies = [key for key in (f'{folder}/{name}' if folder else name for folder in folders) if key in files and key != main]
            if copies:
                # Windows skips a copy for another processor and keeps searching.
                key = next((key for key in copies if key in binaries and binaries[key].arch in loads), copies[0])
                found.add(key)
                pending.append((key, folders))
    return found


def _tagged_arch(name):
    """The processor that a file's name or folder says it is for."""
    tags = [tag.lower() for tag in ARCH_TAG.findall(name)]
    tags = [tag for tag in tags if tag != 'win32'] or tags
    aliases = {'amd64': 'x64', 'x86_64': 'x64', 'win64': 'x64', 'ia32': 'x86', 'i386': 'x86', 'win32': 'x86', 'aarch64': 'arm64'}
    return aliases.get(tags[-1], tags[-1]) if tags else None


def _untagged(name):
    """The same path for every processor: lib/win-x64/a.dll and lib/win-arm64/a.dll become one."""
    return re.sub(r'(win(dows)?[-_])?\*([-_]\*)*', '*', ARCH_TAG.sub('*', name))


def inspect_package(target, main=None, expect='arm64', required=(), allowed=()):
    if expect not in ARCHES:
        raise ValueError(f"Expected one of: {', '.join(ARCHES)}.")
    container = _container(target)
    files, skipped = container.files, container.skipped
    if not files:
        raise ValueError('No EXE, DLL, .node or .pyd files were found.')
    binaries, broken = {}, {}
    for key, (name, _) in files.items():
        try:
            with container.open(key) as stream:
                binaries[key] = _external_manifest(container, key, read_binary(stream))
        except OSError:
            broken[key] = 'unreadable file'
            skipped.append({'path': name, 'reason': 'unreadable-file'})
        except ValueError as error:
            broken[key] = str(error)

    def is_installer(key):
        return key in binaries and binaries[key].installer or INSTALLER.search(PureWindowsPath(key).name)

    executables = [key for key in files if key.endswith('.exe')]
    apps = [key for key in executables if not is_installer(key)]

    def updates_another(key):
        """AppUpdater.exe beside or below App.exe."""
        folder, _, name = key.rpartition('/')
        return name.endswith('updater.exe') and any(
            name.startswith(PureWindowsPath(app).stem) and f'{folder}/'.startswith(f"{app.rpartition('/')[0]}/".lstrip('/')) for app in apps if app != key)

    apps = [key for key in apps if not updates_another(key)]
    depth = min((key.count('/') for key in apps), default=0)
    choices = sorted(key for key in apps if key.count('/') == depth)
    if len(choices) == 1 and choices[0].endswith('updater.exe'):
        # It may be the product or only a part of it, so ask when there are other programs.
        choices = sorted(apps)
    if main is not None:
        selected = _relative(main)
        if selected not in files or not selected.endswith('.exe'):
            raise ValueError(f'Main executable missing or inaccessible: {selected!r}')
    else:
        selected = choices[0] if len(choices) == 1 else None
    required = {_relative(item) for item in required}
    for name in sorted(required):
        if name not in files or PureWindowsPath(name).suffix not in MODULES:
            raise ValueError(f'Required in-process module missing or invalid: {name!r}')
    if isinstance(container, _File) and not selected and not executables:
        required = set(files)
    for key in filter(None, [selected, *sorted(required)]):
        if key in broken:
            raise ValueError(f'Cannot establish architecture of {files[key][0]!r}: {broken[key]}')
    linked = _linked(files, binaries, LOADS[expect], selected, sorted(required))
    # A separate program can load DLLs that the app itself cannot. An Intel PC only runs Intel programs.
    helped = set()
    for key in executables:
        process = _process(binaries[key]) if key in binaries and key != selected and not is_installer(key) else None
        if process in (('x64', 'x86') if expect in ('x64', 'x86') else LOADS):
            folder = key.rpartition('/')[0]
            # In a folder of its own, a helper also gets the DLLs that it loads by name. Addons belong to the app.
            own = {name for name in files if name.rpartition('/')[0] == folder} if selected and folder != selected.rpartition('/')[0] else set()
            helped |= {name for name in own | _linked(files, binaries, LOADS[process], key)
                       if name.endswith('.dll') and name in binaries and binaries[name].arch in LOADS[process]}
    patterns = [item.strip().replace('\\', '/').removeprefix('./').casefold() for item in allowed if item.strip()]

    def is_allowed(key):
        return any(key == pattern or fnmatchcase(key, pattern) for pattern in patterns)

    native = {}
    for key, item in binaries.items():
        if item.arch in LOADS[expect]:
            native.setdefault(PureWindowsPath(key).name, set()).add(key.rpartition('/')[0])
    twins = {_untagged(key) for key, item in binaries.items() if item.arch in LOADS[expect]}

    def has_copy(key):
        """Whether a copy that fits is in the matching folder for its processor, or in a folder above."""
        folder, _, name = key.rpartition('/')
        arch = binaries[key].arch
        return _tagged_arch(key) == arch and _untagged(key) in twins or any(
            (not above or f'{folder}/'.startswith(f'{above}/')) and _tagged_arch(key[len(above):]) == arch for above in native.get(name, ()))

    installers = {}
    for key in executables:
        if is_installer(key) and (found := apps_inside(container, key)):
            installers[key] = found
    entries = []
    for key, (name, _) in files.items():
        suffix = PureWindowsPath(key).suffix
        binary = binaries.get(key)
        role = ('main' if key == selected else 'required' if key in required else 'linked' if key in linked
                else 'installer' if suffix == '.exe' and is_installer(key) else 'helper' if suffix == '.exe' else 'module')
        arch = binary.arch if binary else None
        if binary is None:
            # A file the app needs at startup must not pass just because it could not be read.
            if role != 'linked' and broken[key] == 'unreadable file':
                continue
            code = 'required-mismatch' if role == 'linked' else 'allowed' if is_allowed(key) else 'invalid-pe'
        elif role == 'installer':
            lost = expect.startswith('arm64') and any(app['lost'] for app in installers.get(key, ()))
            code = ('allowed' if is_allowed(key) else 'leaves-out-app') if lost else 'not-assessed'
        elif role == 'main':
            code = 'match' if _process(binary) == expect or (arch == 'anycpu' and expect == 'x64') else 'required-mismatch'
        elif role == 'helper':
            code = 'match' if _process(binary) == expect else 'review-architecture'
        elif arch in LOADS[expect]:
            code = 'match'
        elif role == 'linked' and WINDOWS_DLL.fullmatch(PureWindowsPath(key).name):
            code = 'windows-copy'
        elif role in ('required', 'linked'):
            code = 'required-mismatch'
        elif has_copy(key):
            code = 'other-architecture'
        elif is_allowed(key):
            code = 'allowed'
        elif key in helped:
            code = 'helper-module'
        elif arch == 'arm64ec' and expect == 'arm64' and PureWindowsPath(key).name == EC_RUNTIME:
            code = 'runtime'
        else:
            code = 'review-architecture'
        entries.append({'path': name, 'role': role, 'arch': arch, 'managed': bool(binary and binary.managed), 'code': code})
    needed = {name for key in {selected, *required, *linked} if key in binaries for name in binaries[key].imports}
    unread = [item['path'] for item in skipped if PureWindowsPath(item['path']).suffix.lower() in MODULES
              and (not is_allowed(item['path'].casefold()) or PureWindowsPath(item['path']).name.casefold() in needed)]
    unread += [item['path'] for item in entries if item['code'] == 'invalid-pe' and item['role'] == 'module'
               and not _for_another_system(container, item['path'].casefold())]
    order = {'main': 0, 'required': 1, 'linked': 2}
    ranks = {'leaves-out-app': 0, 'required-mismatch': 0, 'review-architecture': 1, 'invalid-pe': 2, 'not-assessed': 3}
    entries.sort(key=lambda item: (order.get(item['role'], 3), ranks.get(item['code'], 4), item['path'].casefold()))
    report = {
        'schema_version': 2, 'expected': expect, 'main': files[selected][0] if selected else None,
        'candidates': [] if selected else [files[key][0] for key in choices], 'files': entries,
        'required_mismatches': sum(item['code'] == 'required-mismatch' for item in entries),
        'unexplained': sum(item['code'] == 'review-architecture' and item['role'] == 'module' for item in entries),
        'unreadable': sorted(unread, key=lambda path: (PureWindowsPath(path).name.casefold() not in needed, path)),
        'unreadable_needed': any(PureWindowsPath(path).name.casefold() in needed for path in unread),
        'review': sum(item['code'] in ('review-architecture', 'invalid-pe') for item in entries),
        'installers': {files[key][0]: found for key, found in installers.items()},
        'missing_runtime': _missing_runtime(container, binaries, selected, {*linked, *required}) if entries[0]['role'] == 'main' and entries[0]['code'] == 'match' else [],
        'broken_installers': sum(item['code'] == 'leaves-out-app' for item in entries),
        'skipped': sorted(skipped, key=lambda item: item['path']), 'limits': LIMITS,
    }
    # Whether an installer brings the right app. None when there is an app to check instead, or when that isn't clear.
    checked = [app for key, found in installers.items() if not (is_allowed(key) and any(app['lost'] for app in found)) for app in found]
    known = (len(installers) == sum(item['role'] == 'installer' for item in entries) and all(app['arch'] for app in checked)
             and not any(item['path'].lower().endswith('.exe') for item in skipped))
    if report['broken_installers']:
        report['installer_fits'] = False
    elif selected or choices or required or not installers:
        report['installer_fits'] = None
    else:
        report['installer_fits'] = any(app['arch'] == expect for app in checked) or (not checked if known else None)
    report['result'], report['next'] = _advice(report, binaries.get(selected), entries)
    report['summary'] = _summary(report)
    return report


def _contents(report, item):
    """What an installer brings: leaves-out-app, match, other, app (for an unknown processor) or unknown."""
    apps = report['installers'].get(item['path'], [])
    if report['expected'].startswith('arm64') and any(app['lost'] for app in apps):
        return 'leaves-out-app'
    if any(app['arch'] == report['expected'] for app in apps):
        return 'match'
    return 'unknown' if not apps or any(app['name'] is None for app in apps) else 'other' if all(app['arch'] for app in apps) else 'app'


def _summary(report):
    """What was checked and what was not. An installer is not one of the files that have to fit the app."""
    expect = label(report['expected'])
    files = [item for item in report['files'] if item['role'] != 'installer']
    matched = sum(item['code'] == 'match' for item in files)
    lines = [f"{matched} of {len(files)} file{'' if len(files) == 1 else 's'} match{'es' if len(files) == 1 else ''} {expect}."] if files else []
    found = [_contents(report, item) for item in report['files'] if item['role'] == 'installer']
    for kind, one, many in (
            ('leaves-out-app', 'leaves out the app on Arm PCs.', 'leave out the app on Arm PCs.'),
            ('match', f'contains the {expect} app. Its DLLs were not checked.', f'contain the {expect} app. Their DLLs were not checked.'),
            ('other', f'contains the app, but not for {expect}.', f'contain the app, but not for {expect}.'),
            ('app', 'contains the app, but its processor could not be read.', 'contain the app, but its processor could not be read.')):
        if number := found.count(kind):
            lines.append(f"{number} installer{'' if number == 1 else 's'} {one if number == 1 else many}")
    if number := found.count('unknown'):
        lines.append(f"The contents of {number} installer{'' if number == 1 else 's'} are unknown.")
    if missing := report['missing_runtime']:
        lines.append(f"The app needs {', '.join(missing)} from the Visual C++ runtime, and {'it is' if len(missing) == 1 else 'they are'} not in the app's folder. It won't start on a PC without that. "
                     f"Add the {expect} {'file' if len(missing) == 1 else 'files'}, or let your installer install the runtime.")
    return lines


def label(arch):
    return LABELS.get(arch, arch or 'unknown')


def _advice(report, main, entries):
    expect = label(report['expected'])
    blocked = [item for item in entries if item['code'] == 'required-mismatch' and item['role'] != 'main']
    broken = next((item['path'] for item in entries if item['code'] == 'leaves-out-app'), None)
    if broken:
        app = next(app for app in report['installers'][broken] if app['lost'])
        others = f" and {app['lost'] - 1} other program file{'s' if app['lost'] > 2 else ''}" if app['lost'] > 1 else ''
        return (f"{broken} leaves out {app['name']}{others} on Arm PCs, and reports no error",
                f'Update electron-builder to 26.15.6 or later and build the installer again. Older versions pack Arm64 files in a way that the installer cannot unpack: {INSTALLER_BUG}')
    if main is None:
        installers = [item for item in entries if item['role'] == 'installer']
        apps = [item for item in entries if item['path'] in report['candidates']]
        if apps:
            wrong = sum(item['code'] != 'match' for item in apps)
            return (f'{len(apps)} apps were found; ' + (f'{wrong} not {expect}' if wrong else f'all are {expect}'),
                    f"Check one together with its DLLs, for example --main \"{apps[0]['path']}\".")
        inside = [(path, app) for path, found in report['installers'].items() for app in found]
        fits = next(((path, app) for path, app in inside if app['arch'] == report['expected'] and not app['lost']), None)
        if fits:
            return (f"{fits[0]} contains the {expect} version of {fits[1]['name']}",
                    'Install it, then inspect the app folder to check its DLLs too.'
                    + ('' if len(report['installers']) == len(installers) and all(app['name'] for _, app in inside) else ' Another installer here could not be read.'))
        if report['installer_fits']:
            return (f'{inside[0][0]} leaves out the app on Arm PCs, which you allowed',
                    'Build it again with electron-builder 26.15.6 or later when you can.')
        if report['installer_fits'] is False:
            allowed = {item['path'] for item in installers if item['code'] == 'allowed'}
            path, app = next((path, app) for path, app in inside if path not in allowed)
            arches = {item['arch'] for where, item in inside if where == path}
            only = f"{path} contains only the {' and '.join(sorted(map(label, arches)))} version of {app['name']}"
            if report['expected'] == 'arm64' and arches <= {'x64', 'x86'}:
                return (f'{only}, so Windows on Arm runs it with emulation',
                        'If you have its source, run `portwright check` on it to see what an Arm64 build needs.')
            return only, f'Build or select the {expect} version.'
        unread = next((path for path, app in inside if app['name'] is None), None)
        if unread:
            return (f'{unread} is an installer that could not be read completely',
                    'Check that the download is complete. Then install it and inspect the app folder.')
        if inside and inside[0][1]['name']:
            return (f"{inside[0][0]} contains {inside[0][1]['name']}, but its processor could not be read",
                    'Install it, then inspect the app folder.')
        if installers:
            return (f"{installers[0]['path']} is an installer that Portwright can't look inside, so the app was not checked",
                    'Install or unpack it, then inspect the app folder.')
        if blocked:
            return (f"{blocked[0]['path']} is {label(blocked[0]['arch'])}; {expect} apps cannot load it",
                    f'Get or build a version that {expect} apps can load.')
        if all(item['code'] == 'match' for item in entries):
            return f'{expect} apps can load what was found', 'Inspect the complete app folder to check how the files fit together.'
        if report['unexplained']:
            return (f"No app was found, and {report['unexplained']} DLL(s) or addon(s) are not {expect}",
                    'Pass the folder that contains the app and its DLLs.')
        return 'No app was found', 'Pass the folder that contains the app and its DLLs.'
    name = report['main']
    if entries[0]['code'] == 'required-mismatch':
        if main.opt_in_ignored and main.arch == 'anycpu' and report['expected'] == 'arm64':
            return (f'{name} asks for Arm64 in its manifest, but Windows ignores the setting and runs it as emulated x64',
                    'Add supportedArchitectures to the app.manifest file yourself, inside its existing windowsSettings, and turn off '
                    f'PreferNativeArm64. Some Visual Studio versions write it in the wrong place: {MSBUILD_BUG}')
        if main.arch == 'anycpu' and report['expected'] == 'arm64':
            native = any(item['arch'] in ('x64', 'x86', 'arm64ec') for item in entries if item['role'] not in ('helper', 'installer'))
            return (f'{name} is a .NET Framework AnyCPU app; Windows on Arm runs it as emulated x64 by default',
                    ('Get Arm64 versions of the DLLs listed for review. Then set' if native else 'Set') +
                    f' PreferNativeArm64 to true in the project and rebuild. It takes effect on Windows 11 24H2 or later. See {NET_DOCS}')
        if main.arch == 'arm64ec' and report['expected'] == 'arm64':
            return (f'{name} is Arm64EC: its own code runs natively and it can load x64 DLLs',
                    'If that is intended, check it with --expect arm64ec.')
        if report['expected'] == 'arm64' and main.arch in ('x64', 'x86'):
            return (f'{name} is {label(main.arch)}, so Windows on Arm runs it with emulation',
                    'If you have its source, run `portwright check` on it to see what an Arm64 build needs.')
        return f'{name} is {label(main.arch)}, not {expect}', f'Build or select the {expect} version.'
    if blocked:
        runtime = all(VC_RUNTIME.fullmatch(PureWindowsPath(item['path']).name.lower()) for item in blocked)
        return (f'{name} is {expect}, but it needs {len(blocked)} file(s) it cannot load',
                f'Ship the {expect} Visual C++ runtime instead of the listed files.' if runtime else
                f'Replace the listed files with {expect} builds. The app starts only if Windows finds a matching copy elsewhere.')
    if report['unexplained']:
        first = next(item['path'] for item in entries if item['role'] == 'module' and item['code'] == 'review-architecture')
        return (f"{name} is {expect}, but {report['unexplained']} DLL(s) or addon(s) shipped with it are not",
                f'Replace them with {expect} builds. If the app never loads one, list it with --allow "{first}".')
    if report['unreadable']:
        return (f"{name} is {expect}, but {len(report['unreadable'])} DLL(s) or addon(s) could not be read",
                f'Check that they are complete. For a ZIP, unpack it and check the folder.' +
                (f' The app needs "{report["unreadable"][0]}".' if report['unreadable_needed'] else f' If one is meant to be there, list it with --allow "{report["unreadable"][0]}".'))
    if report['review']:
        return (f"{name} is {expect}; {report['review']} other file(s) need a look",
                'Check the listed files. ' + ('Windows on Arm can run separate helper programs emulated.' if expect.startswith('Arm') else 'An Intel PC cannot run Arm programs.'))
    excused = sum(item['code'] in ('allowed', 'helper-module') for item in entries)
    if excused:
        return (f'{name} is {expect}; {excused} other file(s) were allowed',
                'Launch it on a Windows on Arm device and try its main features.')
    return f'{name} and the files checked match {expect}', 'Launch it on a Windows on Arm device and try its main features.'


def _visible(value, markdown):
    text = re.sub(r'[\x00-\x1f\x7f-\x9f]', lambda m: f'\\x{ord(m[0]):02x}', value)
    if markdown:
        return re.sub(r'([`|*_\[\]~!\\])', r'\\\1', html.escape(text))
    return text


WORDS = {
    'match': 'ok', 'required-mismatch': 'cannot load', 'review-architecture': 'review', 'invalid-pe': 'not readable',
    'other-architecture': 'has another copy', 'windows-copy': 'uses Windows copy', 'allowed': 'allowed',
    'helper-module': 'for a helper', 'runtime': 'runtime file', 'leaves-out-app': 'leaves out app',
}


def describe(report, item):
    """The result for one file, in a word or two."""
    if item['role'] == 'main' and item['code'] == 'required-mismatch':
        return 'emulated' if report['expected'] == 'arm64' and item['arch'] in ('x64', 'x86', 'anycpu') else 'mismatch'
    if item['role'] == 'installer' and item['code'] == 'not-assessed':
        kind = _contents(report, item)
        return {'match': f"has {label(report['expected'])} app", 'other': 'has another version', 'app': 'processor unknown'}.get(kind, 'contents unknown')
    return WORDS[item['code']]


def render_inspection(report, markdown=False, limit=30):
    def show(value):
        return _visible(value, markdown)

    lines = [('## ' if markdown else 'PORTWRIGHT INSPECT\n') + show(report['result']), '', f"Next: {show(report['next'])}"]
    listed = [item for item in report['files'] if item['role'] == 'main' or item['code'] not in ('match', 'other-architecture', 'windows-copy')]
    if report['candidates']:
        listed = [item for item in report['files'] if item['path'] in report['candidates']] + listed
        listed = list({item['path']: item for item in listed}.values())
    if listed:
        lines.append('')
        if markdown:
            lines += ['| File | Architecture | Role | Result |', '| --- | --- | --- | --- |']
        width = max(len(label(item['arch'])) for item in listed[:limit])
        results = max(12, *(len(describe(report, item)) for item in listed[:limit]))
        for item in listed[:limit]:
            fields = [label(item['arch']), item['role'], describe(report, item)]
            lines.append(f"| {show(item['path'])} | {' | '.join(fields)} |" if markdown else
                         f"  {fields[0]:<{width}}  {fields[1]:<9} {fields[2]:<{results}} {show(item['path'])}")
        if len(listed) > limit:
            lines.append(f"{'' if markdown else '  '}{len(listed) - limit} more; use --json for the full list")
    lines += ['', *report['summary']]
    if report['skipped']:
        lines += ['', 'Skipped:', *(f"- {item['reason']}: {show(item['path'])}" for item in report['skipped'][:limit])]
    lines += ['', f"Limits: {report['limits']}"]
    return '\n'.join(lines) + '\n'
