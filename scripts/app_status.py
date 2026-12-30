"""Which popular Windows apps have an Arm64 version? Reads their latest releases and writes the answers to a file.

    python scripts/app_status.py apps/status.json --before apps/status.json
"""

import argparse
import concurrent.futures
import datetime
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from portwright.check import check_source, choice
from portwright.downloads import FAILURES, PACKAGE, X86, RangeFile, look_inside, read_installers
from portwright.frameworks.common import X64_WORD
from portwright.sources import ARM64, OTHER_SYSTEM, open_source, release_state

LIST = ROOT / 'apps' / 'list.json'
# Any name that hints at Arm. Such a file is opened, and never decides anything by its name alone.
ARM = re.compile(r'(?<![a-z])(arm|aarch)(?![a-z])', re.I)
# Python's packaging tools carry small launchers for every processor.
LAUNCHERS = re.compile(r'(^|/)(distlib|setuptools|_vendor)/', re.I)
NATIVE = ('arm64', 'arm64x', 'arm64ec')
KINDS = {'native': 'Arm64', 'none': 'No Arm64 download', 'problem': 'Problem reported', 'unclear': 'Not sure'}


def arm_files(source, name):
    """Programs for Arm in a ZIP, which can sit next to a main program for x64."""
    asset = next(item for item in source.release['assets'] if item['name'] == name)
    with zipfile.ZipFile(RangeFile(asset['browser_download_url'], asset['size'])) as archive:
        return [path for path in archive.namelist() if path.lower().endswith('.exe') and ARM.search(path.rsplit('/', 1)[-1]) and not LAUNCHERS.search(path)]


def judge(source, report):
    """(status, reason) for one project. Anything that could be unfair to it ends as unclear."""
    release = report['release']
    inside, installers = release['inside'], release['installers'] or []
    if any(item['state'] == 'leaves-out-app' for item in installers):
        return 'problem', 'The Arm64 installer finishes without installing the app.'
    if inside and inside['certain'] and inside['arch'] in NATIVE:
        return 'native', f'We opened {inside["file"]}. The program in it is Arm64.'
    if release['arm64'] and inside and inside['certain']:
        return 'unclear', f'{inside["file"]} is labelled Arm64, but we found an {inside["arch"]} app in it.'
    names = [item['name'] for item in (source.release or {}).get('assets', [])]
    # These names are not enough for `check`: one can be a Mac download, and another a 32-bit one.
    hints = [name for name in names if ARM.search(name) and not OTHER_SYSTEM.search(name) and re.search(r'\.(exe|msi|msix|appx|zip|7z)$', name, re.I)]
    for name in hints:
        found = look_inside(source, {**release, 'arm64': [name], 'windows': [name]})
        if found and found['arch'] in NATIVE and (found['certain'] or found['main']):
            return 'native', f'We opened {name}. The program in it is Arm64.'
    named = [name for name in release['arm64'] if re.search(r'\.(exe|msi|msix|appx)(bundle)?$', name, re.I) or re.search(r'win', name, re.I)]
    if named:
        return 'native', f'{named[0]} is labelled Arm64. We could not look inside it.'
    if release['store'] and release['store']['arm64']:
        return 'native', 'Its Microsoft Store version has an Arm64 package.'
    if hints:
        return 'unclear', f'{hints[0]} could be for Arm64, but we could not confirm it.'
    if release['preview']:
        return 'none', f'The latest release has none, but the preview {release["preview"]["tag"]} does.'
    if not release['windows']:
        return 'unclear', 'We found no Windows download in its latest release.'
    packages = [name for name in release['windows'] if PACKAGE.search(name)]
    for name in packages[:3]:
        try:
            if found := arm_files(source, name):
                return 'unclear', f'{name} also has a program that is named for Arm: {found[0].rsplit("/", 1)[-1]}.'
        except FAILURES:
            continue
    unnamed = [name for name in release['windows'] if not (re.search(X64_WORD, name, re.I) or X86.search(name))]
    if not unnamed:
        return 'none', 'Every Windows download in the latest release is labelled x64 or x86.'
    if inside and inside['certain'] and inside['arch'] in ('x64', 'x86'):
        return 'none', f'No download is labelled Arm64. We opened {inside["file"]}, and the program in it is {inside["arch"]}.'
    return 'unclear', f'{unnamed[0]} does not say which processors it is for, and we could not look inside it.'


def look(app):
    source = open_source(app['repo'])
    source.chosen = choice(source, None)
    state = release_state(source.release)
    source.inside, source.installers = look_inside(source, state), read_installers(source, state)
    native = next((item for item in source.installers if item['arch'] == 'arm64'), None)
    if native and not (source.inside and source.inside['arch'] in NATIVE):
        source.inside = {'file': native['file'], 'program': native['program'], 'arch': 'arm64', 'certain': True, 'made_with': 'electron', 'main': True}
    if not source.release or any('rate limit' in note for note in source.notes):
        raise ValueError('no release was read')
    status, reason = judge(source, check_source(source))
    return {'status': status, 'reason': reason, 'version': source.release['tag_name'], 'link': source.release['html_url'],
            'date': source.release['published_at'][:10]}


def settle(app, found, before):
    """Never accuse a project on the strength of one automatic result."""
    if found['status'] == 'problem' and not app.get('report'):
        print(f'::warning::{app["repo"]}: the installer leaves out the app. Tell the project before listing it.')
        return {**found, 'status': 'unclear', 'reason': 'We could not confirm that the Arm64 installer works.'}
    if found['status'] == 'none' and before and before['status'] == 'native':
        return {**found, 'status': 'unclear', 'reason': 'An earlier version had an Arm64 download, and we did not find one in this version.'}
    return found


def update(apps, before, today):
    known = {item['repo']: item for item in before.get('apps', [])}

    def one(app):
        try:
            found = {**settle(app, look(app), known.get(app['repo'])), 'checked': today}
        except (*FAILURES, KeyError, TypeError) as error:
            print(f'::warning::{app["repo"]}: {error}')
            old = known.get(app['repo'])
            found = {key: old[key] for key in ('status', 'reason', 'version', 'link', 'date', 'checked')} if old else None
            return app, found, False
        return app, found, True

    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        results = list(pool.map(one, apps))
    failed = sum(not fine for _, _, fine in results)
    if failed > len(apps) // 10:
        raise SystemExit(f'{failed} of {len(apps)} apps could not be checked. Nothing was written.')
    return {'checked': today, 'apps': [{**app, **found} for app, found, _ in results if found]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--before', type=Path, help='the last answers, used when a project cannot be read')
    parser.add_argument('--only', nargs='*', help='check only these projects')
    args = parser.parse_args()
    apps = json.loads(LIST.read_text(encoding='utf-8'))
    if args.only:
        apps = [app for app in apps if app['repo'] in args.only]
    before = json.loads(args.before.read_text(encoding='utf-8')) if args.before and args.before.is_file() else {}
    data = update(apps, before, datetime.datetime.now(datetime.timezone.utc).date().isoformat())
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')
    print({kind: sum(app['status'] == kind for app in data['apps']) for kind in KINDS})


if __name__ == '__main__':
    main()
