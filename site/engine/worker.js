// Runs the Python checker away from the page, so the page stays responsive.
import { loadPyodide } from './pyodide/pyodide.mjs';

const say = (text) => postMessage({ progress: text });
let engine;

async function start() {
  say('Loading the checker. This happens once.');
  const python = await loadPyodide({ indexURL: new URL('./pyodide/', import.meta.url).href });
  const response = await fetch(new URL('portwright.zip', import.meta.url));
  if (!response.ok) throw new Error('The checker could not be loaded.');
  python.unpackArchive(await response.arrayBuffer(), 'zip', { extractDir: '/checker' });
  python.runPython("import sys; sys.path.insert(0, '/checker')");
  return { python, web: python.pyimport('portwright.web') };
}

// GitHub sometimes fails for a moment. The browser hides the status of some of its error pages, so those look like a lost connection.
async function get(url, optional) {
  const ask = async (address, headers) => {
    try {
      const response = await fetch(address, { credentials: 'omit', referrerPolicy: 'no-referrer', headers });
      return { status: response.status, data: new Uint8Array(await response.arrayBuffer()) };
    } catch {
      return null;
    }
  };
  let answered = false;
  for (let attempt = 0; attempt < (optional ? 3 : 4); attempt++) {
    // Uneven pauses, so that the files that failed together aren't all asked for again at the same moment.
    if (attempt) await new Promise((resume) => setTimeout(resume, Math.min(4000, 300 * 2 ** attempt) * (0.5 + Math.random())));
    const response = await ask(url);
    if (response && response.status < 500) return response;
    answered ||= Boolean(response);
  }
  if (optional) return null;
  // GitHub's API has the same files. It allows few requests an hour, so it only helps with files that keep failing.
  const file = url.match(/^https:\/\/raw\.githubusercontent\.com\/([^/]+\/[^/]+)\/([^/]+)\/(.+)$/);
  if (file) {
    const address = `https://api.github.com/repos/${file[1]}/contents/${file[3]}?ref=${file[2]}`;
    const response = await ask(address, { Accept: 'application/vnd.github.raw' });
    if (response?.status === 200) return response;
  }
  throw new Error(answered ? 'GitHub is too busy to send the project files right now. Try again in a few minutes, or use the command line.' : 'GitHub did not answer. Check your connection, or try again in a few minutes.');
}

async function download({ need: urls, optional }, check) {
  let next = 0;
  let done = 0;
  const worker = async () => {
    while (next < urls.length) {
      const url = urls[next++];
      const response = await get(url, optional);
      check.add(url, response?.status ?? 0, response?.data ?? new Uint8Array(0));
      done++;
      if (urls.length > 20 && done % 10 === 0) say(`Read ${done} of ${urls.length} files from GitHub`);
    }
  };
  await Promise.all(Array.from({ length: Math.min(10, urls.length) }, worker));
}

async function check(repository, app) {
  const { web } = await engine;
  const run = web.Check(repository, app);
  try {
    for (let step = 0; step < 200; step++) {
      const reply = JSON.parse(run.step());
      if (!reply.need) return reply;
      say(reply.optional ? 'Looking up the packages it uses' : 'Reading project files from GitHub');
      await download(reply, run);
    }
    return { error: 'This project needed too many steps. Use the command line instead.' };
  } finally {
    run.destroy();
  }
}

async function inspect(file) {
  const { python, web } = await engine;
  say(`Reading ${file.name}`);
  const { FS } = python;
  FS.mkdirTree('/build');
  // The file is read from disk as needed. It is never uploaded.
  FS.mount(FS.filesystems.WORKERFS, { files: [file] }, '/build');
  try {
    return JSON.parse(web.inspect(`/build/${file.name}`));
  } finally {
    FS.unmount('/build');
  }
}

onmessage = async ({ data }) => {
  try {
    engine ??= start();
    await engine;
    postMessage(data.file ? await inspect(data.file) : await check(data.repository, data.app));
  } catch (error) {
    engine = undefined;
    postMessage({
      error: error instanceof TypeError ? 'This site could not be reached.' : String(error.message ?? error).trim().split('\n').at(-1) || 'Something went wrong.',
    });
  }
};
