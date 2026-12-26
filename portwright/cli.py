import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from . import __version__
from .approval import approve, render_approval
from .check import check, render_check
from .explain import MAX_SIZE, explain, render_explanation
from .inspection import ARCHES, inspect_package, render_inspection
from .migration import migrate, render_migration
from .planning import plan, render_plan
from .staging import render_stage, stage_run
from .suggest import render_suggestion, suggest
from .verification import render_verification, verify
from .workflow import analyze, init_workspace, read_json, render, run_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="portwright", description='Find the smallest change that gives a Windows app a native Arm64 build.',
                                     epilog='Start with check. The analyze, plan, approve, migrate, stage, verify and status commands belong to the experimental agent workflow.')
    parser.add_argument('--version', action='version', version=f'portwright {__version__}')
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check", help="Find what a project needs for Windows on Arm.")
    checking.add_argument("target", help="Local directory, owner/repository, or GitHub URL.")
    checking.add_argument("--app", metavar="PROJECT", help="Project file to check when a repository holds several apps.")
    checking.add_argument("--json", action="store_true", help="Print the full report as JSON.")
    inspect = commands.add_parser('inspect', help='Check whether a built Windows app and its DLLs are native Arm64.')
    inspect.add_argument('target', type=Path, help='App folder, ZIP, or one EXE or DLL. Nothing is run.')
    inspect.add_argument('--main', help='App EXE inside the target. Needed only when there are several.')
    inspect.add_argument('--expect', choices=ARCHES, default='arm64')
    inspect.add_argument('--require', action='append', default=[], metavar='MODULE', help='A DLL, .node or .pyd the app loads itself. Repeatable.')
    inspect.add_argument('--allow', action='append', default=[], metavar='PATTERN', help='A DLL or addon for another processor that you ship on purpose. Repeatable.')
    inspect.add_argument('--strict', action='store_true', help='Exit 3 if the app, or a DLL or addon shipped with it, has the wrong architecture or cannot be read.')
    formats = inspect.add_mutually_exclusive_group()
    formats.add_argument('--json', action='store_true')
    formats.add_argument('--markdown', action='store_true')
    suggestion = commands.add_parser("suggest", help="Print a project change that adds or turns on Windows Arm64.")
    suggestion.add_argument("target", help="Local directory. It is never modified.")
    suggestion.add_argument('--app', metavar='PROJECT', help='Project file to change when a repository holds several apps.')
    suggestion.add_argument('--ci', action='store_true', help='Change the GitHub Actions job that builds the app, instead of the project.')
    suggestion.add_argument('--format', choices=('text', 'patch'), default='text', help='In patch mode, diagnostics go to stderr.')
    explaining = commands.add_parser('explain', help='Say in plain words why an Arm64 build failed.')
    explaining.add_argument('log', help='Log file of the failed job, or - to read it from another command, for example: gh run view RUN_ID --log-failed | portwright explain -')
    explaining.add_argument('--json', action='store_true')
    initialize = commands.add_parser('init', help='Create an experimental workflow workspace.')
    initialize.add_argument('destination', type=Path)
    analysis = commands.add_parser("analyze", help="Inspect source and emit an agent-guided task.")
    analysis.add_argument("repository", type=Path)
    analysis.add_argument("--run-id")
    planning = commands.add_parser("plan", help="Create a source-bound migration brief.")
    planning.add_argument("run_id")
    migration = commands.add_parser("migrate", help="Prepare or import an approved Engineer task.")
    migration.add_argument("run_id")
    approval = commands.add_parser("approve", help="Approve migration execution or staging.")
    approval.add_argument("run_id")
    approval.add_argument("scope", choices=("migration", "staging"))
    staging = commands.add_parser("stage", help="Stage an application from an approved recipe.")
    staging.add_argument("run_id")
    staging.add_argument("recipe", type=Path)
    verification = commands.add_parser("verify", help="Check staged artifacts and import Examiner results.")
    verification.add_argument("run_id")
    status = commands.add_parser("status", help="Read saved state and handoff results offline.")
    status.add_argument("run_id")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # Redirected output on Windows may not be able to encode every file name.
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    try:
        workspace = args.workspace.resolve(strict=True)
        if args.command == 'inspect':
            report = inspect_package(args.target, args.main, args.expect, args.require, args.allow)
            print(json.dumps(report, indent=2) if args.json else render_inspection(report, args.markdown).rstrip())
            if args.strict and report['candidates']:
                raise ValueError('Strict mode needs one app to check. ' + report['next'])
            if args.strict and (report['required_mismatches'] or report['unexplained'] or report['unreadable']):
                return 3
            if args.strict and not any(item['role'] in ('main', 'required') for item in report['files']):
                raise ValueError('Strict mode needs one app to check. ' + report['next'])
            return 0
        elif args.command == 'explain':
            if args.log == '-':
                data = sys.stdin.buffer.read(MAX_SIZE + 1)
            else:
                with open(args.log, 'rb') as stream:
                    data = stream.read(MAX_SIZE + 1)
            if len(data) > MAX_SIZE:
                raise ValueError('The log is too large to read. Use the log of the failed job only.')
            # PowerShell 5 saves redirected text as UTF-16.
            result = explain(data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig', errors='replace'))
            output = json.dumps(result, indent=2) + '\n' if args.json else render_explanation(result)
        elif args.command == 'init':
            output = init_workspace(args.destination)
        elif args.command == "check":
            report = check(args.target, args.app)
            output = json.dumps(report, indent=2) + "\n" if args.json else render_check(report)
        elif args.command == "suggest":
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
        elif args.command == "analyze":
            record = analyze(workspace, args.repository, args.run_id)
            path = run_path(workspace, record["run_id"])
            output = render(record, path.parent, True)
        elif args.command == "plan":
            record = plan(workspace, args.run_id)
            path = run_path(workspace, record["run_id"])
            output = render_plan(record, path.parent)
        elif args.command == "migrate":
            record = migrate(workspace, args.run_id)
            path = run_path(workspace, record["run_id"])
            output = render_migration(record, path.parent)
        elif args.command == "approve":
            record = approve(workspace, args.run_id, args.scope)
            output = render_approval(record, args.scope)
        elif args.command == "stage":
            record, manifest = stage_run(workspace, args.run_id, args.recipe)
            output = render_stage(record, manifest)
        elif args.command == "verify":
            record = verify(workspace, args.run_id)
            path = run_path(workspace, record["run_id"])
            output = render_verification(record, workspace)
        else:
            path = run_path(workspace, args.run_id)
            record = read_json(path)
            if record.get("run_id") != args.run_id:
                raise ValueError("The saved run ID does not match its directory.")
            output = (
                render_verification(record, workspace)
                if record.get("verification")
                else render_migration(record, path.parent)
                if record.get("migration")
                else render_plan(record, path.parent)
                if record.get("plan")
                else render(record, path.parent, False)
            )
        print(output, end="")
        return 0
    except RecursionError:
        print("portwright: a project file is nested too deeply to read.", file=sys.stderr)
        return 1
    except (OSError, ValueError, LookupError, TypeError, ET.ParseError, subprocess.SubprocessError) as error:
        print(f"portwright: {error}", file=sys.stderr)
        return 1
