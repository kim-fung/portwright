import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from . import __version__
from .check import check, render_check
from .inspection import ARCHES, inspect_package, render_inspection
from .suggest import render_suggestion, suggest


def _target(value):
    """Windows PowerShell 5.1 leaves a quote at the end of a path such as '.\\my app\\'."""
    return value.rstrip('"')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="portwright", description='Find the smallest change that gives a Windows app a native Arm64 build.',
                                     epilog='Start with inspect if you have a build, or with check if you have the source.')
    parser.add_argument('--version', action='version', version=f'portwright {__version__}')
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check", help="Find what a project needs for Windows on Arm. In preview.")
    checking.add_argument("target", type=_target, help="Local directory, owner/repository, or GitHub URL.")
    checking.add_argument("--app", metavar="PROJECT", help="Project file to check when a repository holds several apps.")
    checking.add_argument("--json", action="store_true", help="Print the full report as JSON.")
    inspect = commands.add_parser('inspect', help='Check whether a built Windows app and its DLLs are native Arm64.')
    inspect.add_argument('target', type=lambda value: Path(_target(value)), help='App folder, ZIP, or one EXE or DLL. Nothing is run.')
    inspect.add_argument('--main', help='App EXE inside the target. Needed only when there are several.')
    inspect.add_argument('--expect', choices=ARCHES, default='arm64')
    inspect.add_argument('--require', action='append', default=[], metavar='MODULE', help='A DLL, .node or .pyd the app loads itself. Repeatable.')
    inspect.add_argument('--allow', action='append', default=[], metavar='PATTERN', help='A DLL or addon for another processor that you ship on purpose. Repeatable.')
    inspect.add_argument('--strict', action='store_true', help='Exit 3 if the app, or a DLL or addon shipped with it, has the wrong architecture or cannot be read.')
    formats = inspect.add_mutually_exclusive_group()
    formats.add_argument('--json', action='store_true')
    formats.add_argument('--markdown', action='store_true')
    suggestion = commands.add_parser("suggest", help="Print a project change that adds or turns on Windows Arm64. In preview, except for C++ projects in Visual Studio, and .NET Framework projects.")
    suggestion.add_argument("target", type=_target, help="Local directory. It is never modified.")
    suggestion.add_argument('--app', metavar='PROJECT', help='Project file to change when a repository holds several apps.')
    suggestion.add_argument('--ci', action='store_true', help='Change the GitHub Actions job that builds the app, instead of the project. In preview.')
    suggestion.add_argument('--format', choices=('text', 'patch'), default='text', help='In patch mode, diagnostics go to stderr.')
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # Redirected output on Windows may not be able to encode every file name.
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    try:
        if args.command == 'inspect':
            report = inspect_package(args.target, args.main, args.expect, args.require, args.allow)
            print(json.dumps(report, indent=2) if args.json else render_inspection(report, args.markdown).rstrip())
            if args.strict and report['installer_fits'] is False:
                return 3
            if args.strict and report['candidates']:
                raise ValueError('Strict mode needs one app to check. ' + report['next'])
            if args.strict and (report['required_mismatches'] or report['unexplained'] or report['unreadable']):
                return 3
            if args.strict and not report['installer_fits'] and not any(item['role'] in ('main', 'required') for item in report['files']):
                raise ValueError('Strict mode needs one app to check. ' + report['next'])
            return 0
        elif args.command == "check":
            report = check(args.target, args.app)
            output = json.dumps(report, indent=2) + "\n" if args.json else render_check(report)
        else:
            result = suggest(args.target, args.app, args.ci)
            output = render_suggestion(result, include_diff=args.format == 'text')
            if args.format == 'patch':
                print(output, end='', file=sys.stderr)
                if not result['diff']:
                    raise ValueError('There is no file change to write as a patch. Follow the steps above.')
                if hasattr(sys.stdout, 'buffer'):
                    sys.stdout.buffer.write(result['diff'].encode('utf-8'))
                    return 0
                output = result['diff']
        print(output, end="")
        return 0
    except RecursionError:
        print("portwright: a project file is nested too deeply to read.", file=sys.stderr)
        return 1
    except (OSError, ValueError, LookupError, TypeError, ET.ParseError, subprocess.SubprocessError) as error:
        print(f"portwright: {error}", file=sys.stderr)
        return 1
