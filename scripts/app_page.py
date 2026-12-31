"""Write the page that shows which popular Windows apps have an Arm64 version."""

import datetime
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KINDS = {'native': 'Arm64', 'none': 'No Arm64 download', 'problem': 'Problem reported', 'unclear': 'Not sure'}


def day(date):
    value = datetime.date.fromisoformat(date)
    return f'{value.day} {value:%B %Y}'


def row(app):
    text = {key: html.escape(str(value)) for key, value in app.items()}
    more = f' <a href="{text["report"]}">Read the report</a>' if app['status'] == 'problem' and app.get('report') else ''
    if started := app.get('started'):
        more += f' <a href="{html.escape(started["run"])}">Version {html.escape(started["version"])} started on an Arm64 machine</a>.'
    return (f'<tr data-status="{app["status"]}" data-group="{text["group"]}"><th scope="row"><a href="https://github.com/{text["repo"]}">{text["name"]}</a><span>{text["about"]}</span></th>'
            f'<td><span class="status {app["status"]}">{KINDS[app["status"]]}</span></td>'
            f'<td class="why">{text["reason"]}{more}<span><a href="{text["link"]}">{text["version"]}</a>, checked {day(app["checked"])}</span></td></tr>')


def render(data, template):
    apps = sorted(data['apps'], key=lambda app: (-app['stars'], app['name'].casefold()))
    groups = sorted({app['group'] for app in apps})
    count = {kind: sum(app['status'] == kind for app in apps) for kind in KINDS}
    values = {'TOTAL': len(apps), 'NATIVE': count['native'], 'DATE': day(data['checked']), 'GROUPS': ''.join(f'<option>{html.escape(group)}</option>' for group in groups), 'ROWS': '\n'.join(map(row, apps)),
              'FILTERS': ''.join(f'<button type="button" data-show="{kind}" aria-pressed="false">{KINDS[kind]} <span>{count[kind]}</span></button>' for kind in KINDS if count[kind])}
    for name, value in values.items():
        template = template.replace('{{' + name + '}}', str(value))
    return template


def answer(app, listed):
    """What a person found out wins over the automatic answer, but only for the version it was about."""
    given = listed.get('answer', {})
    return given if given.get('version', app['version']) == app['version'] else {}


def write(output, folder=ROOT / 'apps'):
    page = output / 'apps' / 'index.html'
    data, listed = (json.loads((folder / name).read_text(encoding='utf-8')) for name in ('status.json', 'list.json'))
    # The list can be newer. An app that was taken off it goes away at once.
    listed = {app['repo']: app for app in listed}
    data['apps'] = [{**app, **listed[app['repo']], **answer(app, listed[app['repo']])} for app in data['apps'] if app['repo'] in listed]
    page.write_text(render(data, page.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')