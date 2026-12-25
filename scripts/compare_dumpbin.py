"""Compare Portwright's classifier with Microsoft's dumpbin on files already on this PC. Needs Visual Studio C++ tools."""
import argparse
import random
import re
import subprocess
from pathlib import Path

from portwright.pe import read_binary

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('dumpbin', type=Path)
parser.add_argument('folders', type=Path, nargs='+')
parser.add_argument('--sample', type=int, default=60, help='Files to compare in each folder.')
args = parser.parse_args()
random.seed(7)
agree, differ = 0, 0
for folder in args.folders:
    files = sorted(path for path in folder.rglob('*') if path.suffix.lower() in ('.dll', '.exe'))
    for path in random.sample(files, min(args.sample, len(files))):
        text = subprocess.run([args.dumpbin, '/nologo', '/headers', '/clrheader', path], capture_output=True, text=True,
                              errors='replace').stdout
        machine = re.search(r'machine \((\w+)\)(?: \((\w+)\))?', text)
        if not machine:
            continue
        # dumpbin prints "x64 (ARM64X)" for Arm64EC and "ARM64 (ARM64X)" for Arm64X.
        expected = machine[1].lower()
        if machine[2]:
            expected = 'arm64ec' if expected == 'x64' else 'arm64x'
        if expected == 'x86' and 'clr Header:' in text and 'IL Only' in text and '32-Bit Required' not in text:
            expected = 'anycpu'
        try:
            with path.open('rb') as stream:
                found = read_binary(stream).arch
        except ValueError as error:
            found = str(error)
        agree, differ = (agree + 1, differ) if found == expected else (agree, differ + 1)
        if found != expected:
            print(f'{path}: dumpbin {expected}, Portwright {found}')
print(f'{agree} agree, {differ} differ')
raise SystemExit(bool(differ))
