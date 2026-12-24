"""Install only the wheel, outside the checkout, and exercise both entry points."""
import json
import platform
import subprocess
import tempfile
import venv
from pathlib import Path

root = Path(__file__).resolve().parents[1]
wheel, = (root / 'dist').glob('*.whl')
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
    run(cli, 'init', 'workspace')
    run(cli, '--workspace', 'workspace', 'analyze', demo)
    assert list((cwd / 'workspace' / 'runs').glob('*/run.json'))
