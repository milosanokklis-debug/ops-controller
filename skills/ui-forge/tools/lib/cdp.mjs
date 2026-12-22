// Minimal zero-dependency Chrome DevTools Protocol client (Node 22+: built-in fetch and WebSocket).
// Flags: --use-angle=swiftshader and --enable-unsafe-swiftshader give headless Chromium software WebGL, which the
// pages' live effects need to show in screenshots; the tools only ever load local pages (see isLocal).
import { spawn } from 'node:child_process';
import { existsSync, readdirSync, mkdtempSync, rmSync, readFileSync } from 'node:fs';
import { tmpdir, homedir, constants } from 'node:os';
import { join } from 'node:path';

export const sleep = ms => new Promise(r => setTimeout(r, ms));

export function findChrome() {
  if (process.env.CHROME_BIN && existsSync(process.env.CHROME_BIN)) return process.env.CHROME_BIN;
  const base = join(homedir(), '.cache', 'ms-playwright');
  if (existsSync(base)) {
    for (const d of readdirSync(base).filter(n => /^chromium-\d+$/.test(n)).sort().reverse()) {
      for (const sub of ['chrome-linux64', 'chrome-linux']) { const p = join(base, d, sub, 'chrome'); if (existsSync(p)) return p; }
    }
  }
  for (const p of ['/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/google-chrome']) if (existsSync(p)) return p;
  throw new Error('No Chromium found. Set CHROME_BIN to a Chrome/Chromium binary.');
}

// Outlives a tool that is killed: its stdin closes without "done", so it ends Chrome's group and removes the profile.
const REAPER = `read -r line; [ "$line" = done ] && exit 0
kill -9 "-$1" 2>/dev/null
for _ in 1 2 3 4 5 6 7 8 9 10; do rm -rf "$2" && break; sleep 0.2; done`;

export async function launch() {
  // port 0: Chromium picks a free port and writes it to DevToolsActivePort, so parallel runs never share a browser
  const profile = mkdtempSync(join(tmpdir(), 'uiforge-'));
  const proc = spawn(findChrome(), [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
    '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--mute-audio',
    '--use-angle=swiftshader', '--enable-unsafe-swiftshader',
    '--password-store=basic',  // else Chrome holds every web request while the desktop keyring is locked
    'about:blank',
  ], { stdio: 'ignore', detached: true });  // own process group: close() ends its helpers too
  const reaper = spawn('/bin/sh', ['-c', REAPER, 'sh', String(proc.pid), profile],
    { stdio: ['pipe', 'ignore', 'ignore'], detached: true });
  reaper.unref(); reaper.stdin.unref();
  const disarm = () => reaper.stdin.end('done\n');  // only after our own cleanup: pid may be reused later
  const drop = () => {
    try { process.kill(-proc.pid, 'SIGKILL'); } catch (e) { if (e.code !== 'ESRCH') throw e; }
    finally { rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }); }
    disarm();
  };
  const onSignal = sig => process.exit(128 + constants.signals[sig]);
  const release = () => { process.off('exit', drop); process.off('SIGINT', onSignal); process.off('SIGTERM', onSignal); process.off('SIGHUP', onSignal); };
  process.once('exit', drop); process.once('SIGINT', onSignal); process.once('SIGTERM', onSignal); process.once('SIGHUP', onSignal);
  let wsUrl;
  for (let i = 0; i < 100 && !wsUrl; i++) {
    try {
      const [port] = readFileSync(join(profile, 'DevToolsActivePort'), 'utf8').split('\n');
      const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      wsUrl = list.find(t => t.type === 'page')?.webSocketDebuggerUrl;
    } catch { /* not up yet: retry */ }
    if (!wsUrl) await sleep(150);
  }
  if (!wsUrl) { release(); drop(); throw new Error('Chromium did not start'); }
  const ws = new WebSocket(wsUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0; const pending = new Map(); const listeners = [];
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); return; }
    for (const l of listeners) l(m);
  };
  const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pending.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
  const evaluate = async expression => {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const exited = new Promise(r => proc.once('exit', r));
  const close = async () => {
    ws.close();
    try { process.kill(-proc.pid); } catch (e) { if (e.code !== 'ESRCH') throw e; }
    await Promise.race([exited, sleep(5000)]);
    await sleep(200);
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
    disarm();
    release();
  };
  return { send, evaluate, close, on: fn => listeners.push(fn) };
}

// Stop every request that would leave this machine; report each one (blocked) to onBlocked.
export async function blockExternal(c, onBlocked) {
  c.on(m => {
    if (m.method !== 'Fetch.requestPaused') return;
    const { requestId, request } = m.params;
    if (isExternal(request.url)) { onBlocked(request.url); c.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }); }
    else c.send('Fetch.continueRequest', { requestId });
  });
  await c.send('Fetch.enable', { patterns: [{ urlPattern: 'http*' }] });
}

const LOCAL = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/;
export const isExternal = u => /^https?:/.test(u) && !LOCAL.test(u);
// a target the tools may open: a file path, a file: URL, or a page on this machine
export const isLocal = t => !/^[a-z][a-z0-9+.-]*:/i.test(t) || /^file:/i.test(t) || LOCAL.test(t);
