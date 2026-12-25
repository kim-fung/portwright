"""Install only the wheel, outside the checkout, and exercise both entry points."""
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

root = Path(__file__).resolve().parents[1]
wheel, = (Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'dist').glob('*.whl')
demo = root / 'examples' / 'desktop'
print(platform.machine(), wheel.name)
with tempfile.TemporaryDirectory() as folder:
    cwd = Path(folder)
    venv.create(cwd / 'env', with_pip=True)
    scripts = cwd / 'env' / 'Scripts'

    def run(*args):
        return subprocess.check_output(args, cwd=cwd, text=True)

    python = scripts / 'python.exe'
    cli = scripts / 'portwright.exe'
    run(python, '-m', 'pip', 'install', '--no-index', '--no-deps', wheel)
    version = run(cli, '--version').strip().split()[-1]
    assert wheel.name.startswith(f'portwright-{version}-')
    report = json.loads(run(python, '-I', '-m', 'portwright', 'check', demo, '--json'))
    assert report['verdict'] == 'check-native-code'
    assert 'ps-list' in run(cli, 'suggest', demo)
    # Use the actual Windows runner's Python executable as an offline PE fixture.
    package = cwd / 'sample package'
    package.mkdir()
    shutil.copyfile(sys.executable, package / 'Sample.exe')
    target = {'AMD64': 'x64', 'ARM64': 'arm64', 'X86': 'x86'}[platform.machine().upper()]
    headers = json.loads(run(cli, 'inspect', package, '--strict', '--expect', target, '--json'))
    assert headers['files'][0]['machine'] == target
    assert headers['required_mismatches'] == 0
    other = 'arm64' if target == 'x64' else 'x64'
    mismatch = subprocess.run([cli, 'inspect', package, '--strict', '--expect', other], cwd=cwd)
    assert mismatch.returncode == 3
    run(cli, 'init', 'workspace')
    run(cli, '--workspace', 'workspace', 'analyze', demo)
    assert list((cwd / 'workspace' / 'runs').glob('*/run.json'))
