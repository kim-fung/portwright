"""Score the fourth test: v0.5.1, the new version and the rule of thumb. Usage: score.py key.json"""
import collections, json, math, pathlib, re, sys
root = pathlib.Path(__file__).parent
key = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
def report(run, repo): return json.loads((root / run / (repo.replace('/', '__') + '.json')).read_text(encoding='utf-8'))
def mcnemar(a, b):
    """One-sided: how likely is a lead like this of a over b by chance."""
    more, less = sum(x and not y for x, y in zip(a, b)), sum(y and not x for x, y in zip(a, b))
    n = more + less
    return more, less, sum(math.comb(n, k) for k in range(more, n + 1)) / 2 ** n
rows = []
for item in key:
    if item['class'] == 'undecided': print('undecided', item['repo']); continue
    old, new = report('run-v0.5.1', item['repo']), report('run-new', item['repo'])
    rule = 'already-shipping' if item['arm64_file'] else 'add-target'
    rows.append((item, {'v0.5.1': old['route'], 'new': new['route'], 'rule': rule}, (new.get('app') or {}).get('app'), (old.get('app') or {}).get('app')))
    print(f"{item['repo'][:42]:43}{item['class']:17}", *(f"{who}={'ok' if answer == item['class'] else answer}" for who, answer in rows[-1][1].items()))
who = ('v0.5.1', 'new', 'rule')
right = {w: [r[1][w] == r[0]['class'] for r in rows] for w in who}
print('\nSCORE of', len(rows), {w: sum(right[w]) for w in who})
print('without an arm64 file', sum(not r[0]['arm64_file'] for r in rows), {w: sum(ok for ok, r in zip(right[w], rows) if not r[0]['arm64_file']) for w in who})
print('defendable answers count', {w: sum(r[1][w] == r[0]['class'] or r[1][w] in r[0].get('also_acceptable', []) for r in rows) for w in who})
for a, b in (('new', 'v0.5.1'), ('new', 'rule'), ('v0.5.1', 'rule')): print(a, 'against', b, '(more, less, p)', mcnemar(right[a], right[b]))
for field in ('class', 'group'):
    for value in sorted({r[0][field] for r in rows}): print(field, value, sum(r[0][field] == value for r in rows), {w: sum(ok for ok, r in zip(right[w], rows) if r[0][field] == value) for w in who})
folder = lambda path: (path or '').rpartition('/')[0].lower()
known = [r for r in rows if r[0].get('main_project')]
print('right app of', len(known), {'new': sum(bool(r[2]) and folder(r[2]) in map(folder, r[0]['main_project']) for r in known), 'v0.5.1': sum(bool(r[3]) and folder(r[3]) in map(folder, r[0]['main_project']) for r in known)})
