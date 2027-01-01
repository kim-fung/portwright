const report = document.querySelector('#report');
const form = document.querySelector('#checker');
const field = document.querySelector('#repository');
const build = document.querySelector('#build');
const command = document.querySelector('#check');
let worker;

// The only addresses that Portwright's own advice links to.
const known = ['https://devblogs.microsoft.com/', 'https://github.com/dotnet/msbuild/issues/', 'https://github.com/sindresorhus/ps-list/issues/', 'https://github.com/electron/', 'https://github.com/electron-userland/electron-builder/issues/'];

// Results contain text from other people's projects. It is only ever added as text, never as HTML.
function element(tag, text, properties = {}) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  return Object.assign(node, properties);
}

function link(text, href) {
  return element('a', text, { href, rel: 'noreferrer' });
}

function prose(text) {
  const node = element('p');
  for (const part of text.split(/(https:\/\/\S+|`[^`]+`)/)) {
    if (known.some((address) => part.startsWith(address))) node.append(link(new URL(part).hostname.replace('www.', ''), part));
    else if (part.startsWith('`')) node.append(element('code', part.slice(1, -1)));
    else node.append(part);
  }
  return node;
}

function place(result, item) {
  const name = item.path + (item.line ? `:${item.line}` : '');
  const path = item.path.split('/').map(encodeURIComponent).join('/');
  return link(name, `${result.target}/blob/${result.revision}/${path}${item.line ? `#L${item.line}` : ''}`);
}

function findings(result, title, level) {
  const items = result.findings.filter((item) => item.level === level);
  if (!items.length) return [];
  const list = element('ul', '', { className: level });
  for (const item of items.slice(0, 8)) {
    const entry = element('li');
    entry.append(element('strong', item.title));
    if (item.evidence.length) {
      const where = element('div', '', { className: 'where' });
      where.append(place(result, item.evidence[0]));
      if (item.evidence.length > 1) where.append(` and ${item.evidence.length - 1} more`);
      entry.append(where);
    }
    if (item.fix) entry.append(prose(item.fix));
    list.append(entry);
  }
  if (items.length > 8) list.append(element('li', `and ${items.length - 8} more`));
  return [element('h3', title), list];
}

function choices(result) {
  const node = element('p', 'App: ', { className: 'app' });
  node.append(place(result, { path: result.app.app }));
  if (!result.other_apps.length) return [node];
  node.append('. Not the right one? Check ');
  const name = (path, parts) => path.split('/').slice(-parts).join('/');
  const shown = result.other_apps.slice(0, 4);
  // Many CMake projects have only files called CMakeLists.txt, so add the folder.
  const parts = new Set(shown.map((path) => name(path, 1))).size < shown.length ? 2 : 1;
  for (const [index, path] of shown.entries()) {
    if (index) node.append(', ');
    const button = element('button', name(path, parts), { type: 'button', className: 'plain', title: path });
    button.addEventListener('click', () => run({ repository: result.target, app: path }, path));
    node.append(button);
  }
  return [node];
}

function limits(items) {
  const details = element('details');
  const list = element('ul');
  list.append(...items.map((item) => element('li', item)));
  details.append(element('summary', 'What this did not check'), list);
  return details;
}

function showCheck(result) {
  const name = result.target.replace('https://github.com/', '');
  const target = element('div', '', { className: 'target' });
  target.append(link(name, result.target));
  if (result.app) target.append(element('span', result.app.name));
  target.append(element('span', result.app?.support === 'recognized' ? 'Recognized only' : 'Preview'));
  const parts = [target, element('h2', result.smallest_change), ...(result.app ? choices(result) : [])];
  if (result.targets.length) {
    const list = element('ul');
    for (const item of result.targets.slice(0, 3)) {
      const entry = element('li');
      entry.append(place(result, item), element('code', item.excerpt));
      list.append(entry);
    }
    parts.push(element('h3', 'Arm64 targets in the source'), list);
  }
  parts.push(
    ...findings(result, 'Fix first', 'blocker'),
    ...findings(result, 'Change', 'action'),
    ...findings(result, 'Review', 'review'),
    prose(`Next: ${result.next_step}`),
    limits(result.limits),
  );
  report.replaceChildren(...parts);
  history.replaceState(null, '', `?repo=${encodeURIComponent(name).replace('%2F', '/')}`);
}

function showBuild(result, name) {
  const target = element('div', '', { className: 'target' });
  target.append(element('strong', name), element('span', 'Inspected here, not uploaded'));
  const table = element('table');
  for (const cells of result.rows) {
    const row = element('tr');
    row.append(...cells.map((cell) => element('td', cell)));
    table.append(row);
  }
  const parts = [target, element('h2', result.result), prose(`Next: ${result.next}`), table, element('p', result.summary.join(' '))];
  if (result.files.length > 20) parts.push(element('p', `and ${result.files.length - 20} more files`));
  report.replaceChildren(...parts, limits([result.limits]));
}

function show(message, name) {
  if (message.progress) {
    report.querySelector('.progress').textContent = message.progress;
    return;
  }
  command.disabled = false;
  build.disabled = false;
  report.removeAttribute('aria-busy');
  if (message.error) report.replaceChildren(element('h2', 'No result'), prose(message.error));
  else if (name) showBuild(message.report, name);
  else showCheck(message.report);
}

function run(request, title) {
  command.disabled = true;
  build.disabled = true;
  report.setAttribute('aria-busy', 'true');
  report.replaceChildren(
    element('div', title, { className: 'target' }),
    element('p', 'Starting', { className: 'progress' }),
  );
  if (matchMedia('(max-width: 930px)').matches) report.scrollIntoView({ behavior: 'smooth', block: 'start' });
  worker ??= new Worker('engine/worker.js', { type: 'module' });
  worker.onmessage = ({ data }) => show(data, request.file?.name);
  worker.onerror = () => {
    worker = undefined;
    show({ error: 'The checker could not start in this browser. Use the command line instead.' });
  };
  worker.postMessage(request);
}

if (window.Worker && window.WebAssembly) {
  form.hidden = false;
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    run({ repository: field.value }, field.value);
  });
  for (const button of form.querySelectorAll('[data-repository]')) {
    button.addEventListener('click', () => {
      field.value = button.dataset.repository;
      if (!command.disabled) form.requestSubmit();
    });
  }
  build.addEventListener('change', () => {
    if (build.files.length && !command.disabled) run({ file: build.files[0] }, build.files[0].name);
    build.value = '';
  });
  const shared = new URLSearchParams(location.search).get('repo');
  if (shared) {
    field.value = shared;
    form.requestSubmit();
  }
}

const copy = document.querySelector('#copy');
if (navigator.clipboard?.writeText) {
  copy.hidden = false;
  copy.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(document.querySelector('#commands').textContent);
      copy.textContent = 'Copied';
    } catch {
      copy.textContent = 'Select and copy';
    }
  });
}
