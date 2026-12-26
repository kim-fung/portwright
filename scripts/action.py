"""Run `inspect` for action.yml. Settings come from environment variables, so file names never become part of a command."""

import glob
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from portwright.inspection import ARCHES, inspect_package, render_inspection


def setting(name):
    return os.environ.get(f'PORTWRIGHT_{name}', '').strip()


def annotate(level, text):
    text = text.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
    print(f'::{level} title=Portwright::{text}')


def append(variable, text):
    if path := os.environ.get(variable):
        with open(path, 'a', encoding='utf-8', newline='\n') as stream:
            stream.write(text)


def main():
    folder, pattern = os.environ.get('GITHUB_WORKSPACE') or os.getcwd(), setting('PATH')
    level = 'warning' if setting('FAIL').lower() == 'false' else 'error'
    whole = Path(folder, pattern)
    targets = [whole] if pattern and whole.exists() else [Path(folder, item) for item in sorted(glob.glob(pattern, root_dir=folder, recursive=True))]
    problems = []
    if not targets:
        problems.append(f'Nothing was found at {pattern!r}. Check the path, and that the build ran first.')
    if setting('EXPECT') not in ARCHES:
        problems.append(f"expect must be one of {', '.join(ARCHES)}.")
        targets = []
    for target in targets:
        try:
            report = inspect_package(target, setting('MAIN') or None, setting('EXPECT'), setting('REQUIRE').splitlines(), setting('ALLOW').splitlines())
        except (OSError, ValueError, LookupError) as error:
            problems.append(f'{target.name}: {error}')
            continue
        # GitHub also reads the old form of commands, such as ##[error], from file names.
        print(render_inspection(report).replace('##[', '## ['))
        append('GITHUB_STEP_SUMMARY', render_inspection(report, markdown=True) + '\n')
        checked = not report['candidates'] and any(item['role'] in ('main', 'required') for item in report['files'])
        if report['installer_fits']:
            annotate('notice', f"{target.name}: {report['result']}. {report['next']}")
        elif report['installer_fits'] is False or report['required_mismatches'] or report['unexplained'] or report['unreadable'] or not checked:
            problems.append(f"{target.name}: {report['result']}. {report['next']}")
        elif report['review']:
            annotate('notice', f"{target.name}: {report['result']}. {report['next']}")
    for problem in problems:
        # The advice names command-line options. Here they are inputs.
        annotate(level, re.sub(r'--(main|expect|require|allow) ', r'\1: ', problem))
    append('GITHUB_OUTPUT', f"passed={'false' if problems else 'true'}\n")
    return 1 if problems and level == 'error' else 0


if __name__ == '__main__':
    sys.exit(main())
