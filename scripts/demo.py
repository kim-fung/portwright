"""Generate a rounded, animated walkthrough from the offline fixture (Windows + Pillow)."""
from pathlib import Path
import json
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
INK, TEXT, MINT, MUTED = '#0b1526', '#f6faff', '#73efd1', '#a6bbd5'
SIZE = (1200, 540)
COMMAND = 'portwright suggest .'
output = subprocess.check_output([sys.executable, '-m', 'portwright', 'suggest', 'examples/desktop'], cwd=ROOT, text=True)
report, patch = output.split('PORTWRIGHT SUGGESTION ')
warning = next(line.split(';')[0] for line in report.splitlines() if 'ps-list' in line)
config = ['{', '  "win": {', '    "target": [{"target": "nsis", "arch": ["x64", "arm64"]}]',
          '  },', '  "nsis": {"buildUniversalInstaller": false}', '}']
json.loads(''.join(config))
assert all(s in patch for s in ('"arm64"', '"buildUniversalInstaller": false', '"target": "nsis"'))
scenes = [
    ('Read the report', [(report.splitlines()[1], TEXT), ('', TEXT), (warning.split(' throws')[0], '#ffcf91'),
                         ('  Throws' + warning.split(' throws')[1], '#ffcf91'),
                         ('No lockfile in this example. Check transitive dependencies.', MUTED)]),
    ('Proposed build settings · compact JSON', [(line, MINT if i in (2, 4) else TEXT) for i, line in enumerate(config)]),
    ('Test on hardware', [(patch.splitlines()[1], TEXT), ('', TEXT),
                          ('The packaging change leaves the ps-list issue unresolved.', '#ffcf91'),
                          ('Test the feature that lists running apps.', MUTED)]),
]
logo = Image.open(ROOT / 'site/brand/icon.png').convert('RGBA').resize((60, 60), Image.Resampling.LANCZOS)
mono = ImageFont.truetype('CascadiaMono.ttf', 27)
label = ImageFont.truetype('segoeui.ttf', 23)
bold = ImageFont.truetype('segoeuib.ttf', 26)
mask = Image.new('1', SIZE)
ImageDraw.Draw(mask).rounded_rectangle((0, 0, 1199, 539), 36, fill=1)


def render(index, typed, count):
    title, rows = scenes[index]
    frame = Image.new('RGB', SIZE, INK)
    draw = ImageDraw.Draw(frame)
    frame.paste(logo, (33, 17), logo)
    draw.text((104, 27), 'Portwright', TEXT, bold)
    draw.text((274, 30), '/   ' + title, MUTED, label)
    for i in range(3):
        x = 1000 + 53 * i
        draw.rounded_rectangle((x, 43, x + 40, 49), 3, fill=MINT if i == index else '#344761')
    draw.line((0, 94, 1200, 94), '#263951')
    draw.text((48, 134), '>', MINT, mono)
    draw.text((85, 134), COMMAND[:typed], TEXT, mono)
    if not count:
        x = 88 + mono.getlength(COMMAND[:typed])
        draw.rectangle((x, 135, x+12, 165), MINT)
    for j, (line, color) in enumerate(rows[:count]):
        assert mono.getlength(line) < 1104, line
        draw.text((48, 202 + j*40), line, color, mono)
    draw.text((48, 466), 'Offline walkthrough   /   Excerpts and annotations', MUTED, label)
    draw.text((1152, 466), 'No files changed', MINT, label, anchor='ra')
    return frame


if __name__ == '__main__':
    # A common palette avoids flickering or repainting unchanged text between frames.
    stills = [render(i, len(COMMAND), len(rows)) for i, (_, rows) in enumerate(scenes)]
    palette_image = Image.new('RGB', (1200, 1620))
    for i, image in enumerate(stills):
        palette_image.paste(image, (0, 540*i))
    palette = palette_image.quantize(colors=255)
    frames, delays = [], []

    def add(image, duration):
        frame = image.quantize(palette=palette, dither=Image.Dither.NONE)
        frame.paste(255, mask=mask.point(lambda x: 0 if x else 255))
        frames.append(frame)
        delays.append(duration)

    for length in range(0, len(COMMAND), 3):
        add(render(0, length, 0), 80)
    for i, (_, rows) in enumerate(scenes):
        for j in range(1, len(rows)):
            if rows[j-1][0]:
                add(render(i, len(COMMAND), j), 230)
        add(stills[i], 4200)
    frames[0].save(ROOT / 'site/brand/walkthrough.gif', save_all=True, append_images=frames[1:], duration=delays,
                   loop=0, transparency=255, optimize=False, disposal=1)
