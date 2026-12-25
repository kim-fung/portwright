"""Read-only PE machine inventory for an unpacked Windows application."""

import html
import re
import stat
from pathlib import Path, PureWindowsPath

from .staging import pe_machine

ARCHES = ('arm64', 'x64', 'x86')
MODULES = {'.dll', '.node', '.pyd'}
INSTALLER = re.compile(r'(^|[ ._-])(setup|install|installer|uninstall|unins\d*)(?=[ ._-]|$)', re.I)
LIMITS = ('PE machine fields only. No execution, archive inspection or runtime loading checks. '
          'Check nested ASAR files, managed or hybrid binaries and external helpers separately.')


def _relative(value: str) -> str:
    path = PureWindowsPath(value)
    if path.anchor or '..' in path.parts or ':' in value or not path.name:
        raise ValueError(f'Expected a path relative to the unpacked directory: {value!r}')
    return path.as_posix().casefold()


def _inventory(root: Path):
    # Never open user-supplied --main/--require paths directly. Resolve them against
    # the enumerated regular files, excluding links, junctions and reparse points.
    files, skipped = {}, []
    pending = [root]
    while pending:
        folder = pending.pop()
        try:
            entries = list(folder.iterdir())
        except OSError:
            if folder == root:
                raise
            skipped.append({'path': folder.relative_to(root).as_posix(), 'reason': 'unreadable-directory'})
            continue
        for entry in entries:
            name = entry.relative_to(root).as_posix()
            try:
                info = entry.lstat()
            except OSError:
                skipped.append({'path': name, 'reason': 'unreadable-entry'})
                continue
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                skipped.append({'path': name, 'reason': 'link-or-reparse-point'})
            elif stat.S_ISDIR(info.st_mode):
                pending.append(entry)
            elif stat.S_ISREG(info.st_mode) and entry.suffix.lower() in MODULES | {'.exe'}:
                if name.casefold() in files:
                    raise ValueError(f'Ambiguous Windows path: {name!r}')
                files[name.casefold()] = entry
    return files, sorted(skipped, key=lambda item: item['path'])


def inspect_package(directory, main=None, expect='arm64', required=()):
    root = Path(directory).resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Pass the unpacked app directory, not an installer or archive.')
    if expect not in ARCHES:
        raise ValueError('Expected arm64, x64 or x86.')
    files, skipped = _inventory(root)
    if main is None:
        candidates = [name for name in files if '/' not in name and name.endswith('.exe')]
        if len(candidates) != 1 or INSTALLER.search(candidates[0]):
            raise ValueError('Cannot identify the app. Use an unpacked folder and --main relative/path/to/App.exe.')
        selected = candidates[0]
    else:
        selected = _relative(main)
    if selected not in files or not selected.endswith('.exe'):
        raise ValueError(f'Main executable missing or inaccessible: {selected!r}')
    required = {_relative(item) for item in required}
    for name in sorted(required):
        if name not in files or files[name].suffix.lower() not in MODULES:
            raise ValueError(f'Required in-process module missing or invalid: {name!r}')

    entries = []
    for name in sorted(files, key=lambda n: (n != selected, n not in required, n)):
        path = files[name]
        relative = path.relative_to(root).as_posix()
        if name == selected:
            role = 'main'
        elif name in required:
            role = 'required-module'
        elif {'prebuilds', 'prebuilt'} & set(name.split('/')[:-1]):
            role = 'prebuild'
        elif path.suffix.lower() == '.exe':
            role = 'helper'
        else:
            role = 'possible-module'
        mandatory = role in ('main', 'required-module')
        try:
            machine = pe_machine(path)
        except OSError:
            if mandatory:
                raise ValueError(f'Cannot read required file: {relative!r}') from None
            skipped.append({'path': relative, 'reason': 'unreadable-file'})
            continue
        arch = machine.lower() if machine == 'ARM64' else machine
        if arch not in ARCHES:
            if mandatory:
                raise ValueError(f'Cannot establish architecture of {relative!r}: {arch or "missing or truncated PE header"}')
            code = 'unknown-machine' if arch else 'invalid-pe'
        elif arch == expect:
            code = 'match'
        elif mandatory:
            code = 'required-mismatch'
        else:
            code = 'review-architecture'
        entries.append({'path': relative, 'role': role, 'machine': arch, 'code': code})
    mismatches = sum(item['code'] == 'required-mismatch' for item in entries)
    review = sum(item['code'] not in ('match', 'required-mismatch') for item in entries)
    return {'schema_version': 1, 'expected': expect, 'main': entries[0]['path'], 'files': entries,
            'required_mismatches': mismatches, 'review': review, 'skipped': skipped, 'limits': LIMITS}


def _visible(value, markdown):
    text = re.sub(r'[\x00-\x1f\x7f-\x9f]', lambda m: f'\\x{ord(m[0]):02x}', value)
    if markdown:
        return re.sub(r'([`|*_\[\]~!\\])', r'\\\1', html.escape(text))
    return text


def render_inspection(report, markdown=False):
    heading = '## ' if markdown else ''
    lines = [f"{heading}Windows package: expected {report['expected']}", '',
             f"{report['required_mismatches']} required mismatches, {report['review']} for review, "
             f"{len(report['skipped'])} skipped", '']
    if markdown:
        lines += ['| Finding | Machine | Role | Path |', '| --- | --- | --- | --- |']
    for item in report['files']:
        fields = [item['code'], item['machine'] or 'unknown', item['role'], _visible(item['path'], markdown)]
        lines.append('| ' + ' | '.join(fields) + ' |' if markdown else '  '.join(fields))
    if report['skipped']:
        lines.append('')
        lines.extend(f"- {s['reason']}: {_visible(s['path'], markdown)}" for s in report['skipped'])
    lines += ['', report['limits']]
    return '\n'.join(lines) + '\n'
