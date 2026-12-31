"""Fill in the parts of the website that come from somewhere else: the toolbar, and the guide from docs/quickstart.md."""

import html
import posixpath
import re
from pathlib import Path

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
GUIDE = 'docs/quickstart.md'
SOURCE = 'https://github.com/kim-fung/portwright/blob/main/'


def anchor(title):
    """The name that GitHub gives to a heading, so that links work in both places."""
    return re.sub(r'[^\w\- ]', '', title.lower()).replace(' ', '-')


def address(link):
    """Where a link in the guide leads when it is read on the website."""
    if re.match(r'[a-z][a-z0-9+.-]*:|#', link, re.I):
        return link
    path, mark, part = link.partition('#')
    path = posixpath.normpath(posixpath.join(posixpath.dirname(GUIDE), path))
    if (path, part) == ('README.md', 'install'):
        return '../#install'
    if not (ROOT / path).exists():
        raise ValueError(f'{GUIDE} links to {path}, which does not exist')
    return SOURCE + path + mark + part


def guide(text):
    """(contents, article) as HTML."""
    parser = MarkdownIt('commonmark', {'html': False}).enable('table')
    tokens = parser.parse(text)
    names, contents, links = set(), [], []
    for token, following in zip(tokens, [*tokens[1:], None]):
        if token.type == 'heading_open':
            title = ''.join(child.content for child in following.children)
            name = base = anchor(title)
            number = 0
            while name in names:
                number += 1
                name = f'{base}-{number}'
            names.add(name)
            token.attrSet('id', name)
            if token.tag == 'h2':
                contents.append(f'<a href="#{html.escape(name)}">{html.escape(title)}</a>')
        for child in token.children or []:
            if child.type == 'link_open':
                child.attrSet('href', address(child.attrGet('href')))
                links.append(child.attrGet('href'))
    if lost := [link for link in links if link.startswith('#') and link[1:] not in names]:
        raise ValueError(f'{GUIDE} links to a heading that does not exist: {lost[0]}')
    article = parser.renderer.render(tokens, parser.options, {})
    # A wide table scrolls by itself on a phone.
    article = article.replace('<table>', '<div class="scroll" tabindex="0"><table>').replace('</table>', '</table></div>')
    return '\n'.join(contents), article


def write(output):
    header = output / 'header.html'
    toolbar = header.read_text(encoding='utf-8').rstrip('\n')
    header.unlink()
    contents, article = guide((ROOT / GUIDE).read_text(encoding='utf-8'))
    for page in output.rglob('index.html'):
        here = page.parent.relative_to(output)
        root = '../' * len(here.parts) or './'
        own = toolbar.replace('{{ROOT}}', root)
        if here.parts:
            own = own.replace(f'href="{root}{here.as_posix()}/"', f'href="{root}{here.as_posix()}/" aria-current="page"')
        text = page.read_text(encoding='utf-8')
        if '{{HEADER}}' not in text:
            raise ValueError(f'{page} has no toolbar')
        for name, value in (('HEADER', own), ('CONTENTS', contents), ('GUIDE', article)):
            text = text.replace('{{' + name + '}}', value)
        page.write_text(text, encoding='utf-8', newline='\n')
