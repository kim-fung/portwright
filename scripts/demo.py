"""Generate a rounded, animated walkthrough from the offline fixture (Windows + Pillow)."""
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.pe_files import OPT_IN, make_pe  # noqa: E402

INK, TEXT, MINT, MUTED = '#0b1526', '#f6faff', '#73efd1', '#a6bbd5'
SIZE = (1200, 540)


def run(*args):
    return subprocess.check_output([sys.executable, '-B', '-m', 'portwright', *args], cwd=ROOT, text=True).splitlines()


check = run('check', 'examples/dotnet')
patch = run('suggest', 'examples/dotnet')
start = next(i for i, line in enumerate(patch) if line.startswith('@@'))
with tempfile.TemporaryDirectory() as folder:
    # A header-only stand-in for the rebuilt app.
    (Path(folder) / 'MyApp.exe').write_bytes(make_pe('x86', clr=1, manifest=OPT_IN))
    built = run('inspect', folder)
answer = next(line for line in check if line.startswith('Smallest'))
problem = next(line for line in check if line.startswith('- Windows on Arm'))[2:].split(' (')[0]
scenes = [
    ('What does it need?', 'portwright check .',
     [(answer.split(': ')[0] + ':', MUTED), (answer.split(': ')[1], MINT), ('', TEXT), (problem.replace(' through', '\nthrough').split('\n')[0], TEXT),
      ('through' + problem.split(' through')[1], TEXT)]),
    ('Write the change', 'portwright suggest .',
     [(line[:62], MINT if line.startswith('+') else MUTED) for line in patch[start + 1:start + 8] if 'Condition=' not in line]),
    ('Check the build', 'portwright inspect bin\\Release', [(built[1], MINT), ('', TEXT), (built[3].split('. ')[0].split(' and try')[0] + '.', TEXT)]),
]
logo = Image.open(ROOT / 'site/brand/icon.png').convert('RGBA').resize((60, 60), Image.Resampling.LANCZOS)
mono = ImageFont.truetype('CascadiaMono.ttf', 27)
label = ImageFont.truetype('segoeui.ttf', 23)
bold = ImageFont.truetype('segoeuib.ttf', 26)
mask = Image.new('1', SIZE)
ImageDraw.Draw(mask).rounded_rectangle((0, 0, 1199, 539), 36, fill=1)


def render(index, typed, count):
    title, command, rows = scenes[index]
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
    draw.text((85, 134), command[:typed], TEXT, mono)
    if not count:
        x = 88 + mono.getlength(command[:typed])
        draw.rectangle((x, 135, x+12, 165), MINT)
    for j, (line, color) in enumerate(rows[:count]):
        assert mono.getlength(line) < 1104, line
        draw.text((48, 202 + j*40), line, color, mono)
    draw.text((48, 466), 'Example app   /   Shortened output', MUTED, label)
    draw.text((1152, 466), 'Your files are not changed', MINT, label, anchor='ra')
    return frame


if __name__ == '__main__':
    # A common palette avoids flickering or repainting unchanged text between frames.
    stills = [render(i, len(command), len(rows)) for i, (_, command, rows) in enumerate(scenes)]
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

    for i, (_, command, rows) in enumerate(scenes):
        for length in range(0, len(command), 3):
            add(render(i, length, 0), 70)
        add(render(i, len(command), 0), 300)
        add(stills[i], 3800)
    frames[0].save(ROOT / 'site/brand/walkthrough.gif', save_all=True, append_images=frames[1:], duration=delays,
                   loop=0, transparency=255, optimize=False, disposal=1)
