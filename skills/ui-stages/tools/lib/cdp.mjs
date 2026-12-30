// Minimal zero-dependency Chrome DevTools Protocol client (Node 22+: built-in fetch and WebSocket).
// WEBGL gives headless Chromium software WebGL, which local pages' live effects need to show in screenshots. It is
// Chrome's "unsafe" software renderer, so capture.mjs, which opens public pages, starts without it.
import { spawn, execFileSync } from 'node:child_process';
import { existsSync, readdirSync, mkdtempSync, rmSync, readFileSync } from 'node:fs';
import { tmpdir, homedir, constants } from 'node:os';
import { join } from 'node:path';

export const sleep = ms => new Promise(r => setTimeout(r, ms));

function installedChromes() {
  if (process.env.CHROME_BIN && existsSync(process.env.CHROME_BIN)) return [process.env.CHROME_BIN];
  const base = join(homedir(), '.cache', 'ms-playwright');
  const kit = (existsSync(base) ? readdirSync(base).filter(n => /^chromium-\d+$/.test(n)).sort().reverse() : [])
    .flatMap(d => ['chrome-linux64', 'chrome-linux'].map(sub => join(base, d, sub, 'chrome')));
  const found = [...kit, '/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/google-chrome'].filter(p => existsSync(p));
  if (!found.length) throw new Error('No Chromium found. Set CHROME_BIN to a Chrome/Chromium binary.');
  return found;
}

export const findChrome = () => installedChromes()[0];

export function newestChrome() {
  const version = p => (execFileSync(p, ['--version'], { encoding: 'utf8' }).match(/\d+(\.\d+)+/)?.[0] ?? '0').split('.').map(Number);
  const newer = (a, b) => { const i = b.v.findIndex((n, k) => n !== a.v[k]); return i < 0 ? 0 : b.v[i] - (a.v[i] ?? 0); };
  return installedChromes().map(p => ({ p, v: version(p) })).sort(newer)[0].p;
}

const REAPER = `read -r line; [ "$line" = done ] && exit 0
kill -9 "-$1" 2>/dev/null
for _ in 1 2 3 4 5 6 7 8 9 10; do rm -rf "$2" && break; sleep 0.2; done`;

// The whole run's limit: --timeout <seconds>, else 120 s plus twice the run's planned waiting. Start it before launch().
export function timeLimit(args, plannedMs, onLimit) {
  const i = args.indexOf('--timeout');
  const ms = i < 0 ? 120000 + 2 * (plannedMs || 0) : Number(args[i + 1]) * 1000;
  if (!(ms > 0)) { console.error('usage: --timeout <seconds> takes a positive number'); process.exit(2); }
  return setTimeout(() => onLimit(`over the time limit of ${ms / 1000} s`), Math.min(ms, 2 ** 31 - 1));
}

const WEBGL = ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];

// A page that keeps its renderer busy never lets Chrome answer: every call has a limit.
export class CallTimeout extends Error {
  constructor(method, ms) { super(`no reply to ${method} within ${ms / 1000} s`); }
}

// isolated: for public pages, nothing of this user's environment and a home inside the throwaway profile.
export async function launch({ chrome = findChrome(), flags = WEBGL, isolated = false, callMs = 60000 } = {}) {
  // port 0: Chromium picks a free port and writes it to DevToolsActivePort, so parallel runs never share a browser
  const profile = mkdtempSync(join(tmpdir(), 'uiforge-'));
  const env = isolated ? { PATH: '/usr/bin:/bin', HOME: profile, TMPDIR: tmpdir(), LANG: 'en_US.UTF-8' } : process.env;
  const proc = spawn(chrome, [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
    '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--mute-audio',
    '--password-store=basic', '--use-mock-keychain',  // a locked desktop keyring would stall every web request, forever
    ...flags, 'about:blank',
  ], { stdio: 'ignore', detached: true, env });  // own process group: close() ends its helpers too
  const reaper = spawn('/bin/sh', ['-c', REAPER, 'sh', String(proc.pid), profile],
    { stdio: ['pipe', 'ignore', 'ignore'], detached: true });
  reaper.unref(); reaper.stdin.unref();
  const disarm = () => reaper.stdin.end('done\n');
  const kill = sig => { try { process.kill(-proc.pid, sig); } catch (e) { if (e.code !== 'ESRCH') throw e; } };
  const drop = () => {
    try { kill('SIGKILL'); }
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
  let id = 0, closed = false; const pending = new Map(); const listeners = [];
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); clearTimeout(p.timer); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); return; }
    for (const l of listeners) l(m);
  };
  const send = (method, params = {}) => new Promise((res, rej) => {
    if (closed) return;  // never settles; a timer here would keep the process alive
    const i = ++id;
    const timer = setTimeout(() => { pending.delete(i); rej(new CallTimeout(method, callMs)); }, callMs);
    pending.set(i, { res, rej, timer }); ws.send(JSON.stringify({ id: i, method, params }));
  });
  const evaluate = async expression => {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const exited = new Promise(r => proc.once('exit', r));
  const close = async () => {
    closed = true;
    for (const p of pending.values()) clearTimeout(p.timer);
    ws.close();
    kill('SIGTERM');
    await Promise.race([exited, sleep(5000)]);
    kill('SIGKILL');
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
    // nobody awaits these: a late reply must not crash the tool, the run's own next call reports the hung page
    const late = e => { if (!(e instanceof CallTimeout)) throw e; };
    if (isExternal(request.url)) { onBlocked(request.url); c.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }).catch(late); }
    else c.send('Fetch.continueRequest', { requestId }).catch(late);
  });
  await c.send('Fetch.enable', { patterns: [{ urlPattern: 'http*' }] });
}

const LOCAL = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/;
export const isExternal = u => /^https?:/.test(u) && !LOCAL.test(u);
// a target the tools may open: a file path, a file: URL, or a page on this machine
export const isLocal = t => !/^[a-z][a-z0-9+.-]*:/i.test(t) || /^file:/i.test(t) || LOCAL.test(t);
