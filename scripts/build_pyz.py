"""Put Portwright into one file that Python runs directly: python scripts/build_pyz.py dist/portwright.pyz"""

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    target = Path(sys.argv[1])
    target.parent.mkdir(parents=True, exist_ok=True)
    # Fixed dates and order, so that the same source always gives the same file.
    with target.open('wb') as stream:
        stream.write(b'#!/usr/bin/env python3\n')
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
            files = {'__main__.py': b'import portwright.__main__\n', 'LICENSE': (ROOT / 'LICENSE').read_bytes()}
            files |= {path.relative_to(ROOT).as_posix(): path.read_bytes() for path in (ROOT / 'portwright').rglob('*.py')}
            for name, data in sorted(files.items()):
                archive.writestr(zipfile.ZipInfo(name), data.replace(b'\r\n', b'\n'), zipfile.ZIP_DEFLATED)
    print(f'Built {target}')


if __name__ == '__main__':
    main()
