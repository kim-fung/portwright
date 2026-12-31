"""Build the website: the static files plus the browser version of the checker.

Python runs in the browser through Pyodide. The release is pinned by hash and served from the site itself.
"""

import argparse
import functools
import hashlib
import http.server
import io
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

import app_page
import site_pages

ROOT = Path(__file__).resolve().parents[1]
VERSION = '314.0.8'
URL = f'https://github.com/pyodide/pyodide/releases/download/{VERSION}/pyodide-core-{VERSION}.tar.bz2'
SHA256 = 'ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37'
FILES = ('pyodide.mjs', 'pyodide.asm.mjs', 'pyodide.asm.wasm', 'python_stdlib.zip', 'pyodide-lock.json')
NOTICE = f'''Pyodide {VERSION} is licensed under the Mozilla Public License 2.0.
Source: https://github.com/pyodide/pyodide/tree/{VERSION}
It includes CPython, under the PSF License: https://docs.python.org/3/license.html
These files are unmodified copies from {URL}
'''


def runtime(cache):
    if not cache.is_file():
        cache.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL, timeout=120) as response:
            cache.write_bytes(response.read())
    data = cache.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit(f'{cache} does not match the pinned hash.')
    return data


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, '.js': 'text/javascript', '.mjs': 'text/javascript', '.wasm': 'application/wasm'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--cache', type=Path, default=ROOT / 'build' / f'pyodide-core-{VERSION}.tar.bz2')
    parser.add_argument('--serve', type=int, metavar='PORT', help='preview the result on this computer')
    args = parser.parse_args()
    if args.output.exists():
        shutil.rmtree(args.output)
    shutil.copytree(ROOT / 'site', args.output)
    app_page.write(args.output)
    site_pages.write(args.output)
    target = args.output / 'engine' / 'pyodide'
    target.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(runtime(args.cache)), mode='r:bz2') as archive:
        for name in FILES:
            (target / name).write_bytes(archive.extractfile(f'pyodide/{name}').read())
    (target / 'NOTICE.txt').write_text(NOTICE, encoding='utf-8')
    with zipfile.ZipFile(args.output / 'engine' / 'portwright.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted((ROOT / 'portwright').rglob('*.py')):
            archive.writestr(zipfile.ZipInfo(path.relative_to(ROOT).as_posix()), path.read_bytes(), zipfile.ZIP_DEFLATED)
    print(f'Built {args.output}')
    if args.serve:
        print(f'Open http://127.0.0.1:{args.serve}/', flush=True)
        http.server.ThreadingHTTPServer(('127.0.0.1', args.serve), functools.partial(Handler, directory=args.output)).serve_forever()


if __name__ == '__main__':
    main()
