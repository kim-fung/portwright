"""Render excerpts from the offline CLI demo. Maintainers only: Pillow + Consolas."""
import subprocess
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

root = Path(__file__).resolve().parents[1]
font = ImageFont.truetype('consola.ttf', 23)
bold = ImageFont.truetype('consolab.ttf', 23)
command = 'python -m portwright suggest examples/desktop'
output = subprocess.check_output([sys.executable, *command.split()[1:]], cwd=root, text=True)
report, patch = output.split('PORTWRIGHT SUGGESTION ')
frames = []


def page(number, title, lines):
    frame = Image.new('RGB', (1160, 610), '#101825')
    draw = ImageDraw.Draw(frame)
    draw.text((38, 26), f'PORTWRIGHT    /    {number} of 3    /    {title}', font=bold, fill='#75daf0')
    draw.text((38, 81), '> ' + command, font=bold, fill='#fafbff')
    y = 140
    for line in lines:
        color = '#84e3b8' if line.startswith('+') else '#ffb599' if line.startswith('-') else '#d9e1ef'
        for part in textwrap.wrap(line, 83, replace_whitespace=False) or ['']:
            draw.text((38, y), part, font=font, fill=color)
            y += 30
    assert y <= 560, (title, y)
    draw.text((38, 558), 'Offline example   /   Output shortened   /   No files changed', font=font, fill='#98b0c8')
    frames.append(frame)


page(1, 'Check runtime dependencies', report.splitlines()[1:8])
page(2, 'Review the proposed change', patch.splitlines()[0:2] + [''] + [
    line for line in patch.split('Before merging:')[0].splitlines() if line.startswith(('+', '-')) and not line.startswith(('+++', '---'))
    and any(key in line for key in ('nsis', 'arch', 'x64', 'arm64', 'buildUniversalInstaller'))])
page(3, 'Test on hardware', patch.split('Before merging:')[1].strip().splitlines() + [''] + report.splitlines()[-5:-1])
frames[0].save(root / 'docs/demo.gif', save_all=True, append_images=frames[1:], duration=[6500, 6500, 8000], loop=0)
