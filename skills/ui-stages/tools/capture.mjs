#!/usr/bin/env node
// capture.mjs: screenshots and a measured outline of one public page, for the UI reference library.
// Usage: node capture.mjs <https-url> <out-dir>      (agents use `opsctl ui-lib capture <id>`)
// Writes desktop.webp (1440x900), phone.webp (390x844), desktop-full.webp, phone-full.webp (at most 8000 px high) and
// outline.json, together at most 1.5 MB, or nothing. Prints {"status": "ok"|"failed"|"blocked", "reason"}.
// Exit 0 captured, 2 usage or a local, private or odd address (REFUSED), 3 failed or blocked, 1 tool failure.
// The page is hostile until proven otherwise: all traffic goes through lib/guard-proxy.mjs, Chrome keeps its sandbox,
// and nothing the page wrote (text, attributes, URLs) is saved or printed.
import { mkdirSync, realpathSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { CallTimeout, launch, newestChrome, sleep } from './lib/cdp.mjs';
import { Refused, hostPort, publicRoute, startGuard } from './lib/guard-proxy.mjs';
import { robotsPermit } from './lib/robots.mjs';
import { dismissBanner, measure, pageState, scrollOnce } from './lib/page.mjs';

const VIEWS = [{ name: 'desktop', width: 1440, height: 900, mobile: false, budget: 300, fullBudget: 700 },
  { name: 'phone', width: 390, height: 844, mobile: true, budget: 130, fullBudget: 320 }];
const FULL_HEIGHT = 8000, KB = 1024;
const TAGS = ['header', 'nav', 'main', 'section', 'article', 'aside', 'footer', 'h1', 'h2', 'h3', 'form', 'table', 'figure', 'video', 'canvas', 'dialog', 'div', 'ul', 'ol'];
const ROLES = ['banner', 'navigation', 'main', 'contentinfo', 'complementary', 'search', 'dialog', 'menu', 'menubar', 'tablist', 'tabpanel', 'list', 'grid', 'table', 'toolbar', 'region', 'form'];
const LOGIN = /(^|[/._-])(log-?in|sign-?in|sso|auth|authorize)([/._-]|$)/i;
const BLOCKED_STATUS = [401, 403, 407, 429, 451];
const DIALOG_GONE = ['No dialog is showing', 'Not attached to an active page'];

class Stop extends Error {
  constructor(status, reason) { super(reason); this.status = status; }
}

function parseTarget(text) {
  let url;
  try { url = new URL(text); } catch { throw new Refused('refused: not a URL'); }
  if (!/^https?:$/.test(url.protocol) || url.username || url.password) throw new Refused('refused: only plain http(s) URLs');
  return url;
}

const num = v => Number.isFinite(v) ? Math.round(v) : 0;
const list = v => Array.isArray(v) ? v : [];
const color = v => /^#[0-9a-f]{6}$/.test(v) ? v : null;
const font = v => String(v).replace(/[^A-Za-z0-9 -]/g, '').trim().slice(0, 40) || null;
const tallied = (v, clean) => list(v).map(p => [clean(p?.[0]), num(p?.[1])]).filter(p => p[0] !== null);

function cleanOutline(m, view, banner) {
  return {
    width: view.width, height: num(m.height), banner,
    images: { total: num(m.images?.total), loaded: num(m.images?.loaded) }, links: num(m.links), buttons: num(m.buttons),
    colors: { text: tallied(m.colors?.text, color), background: tallied(m.colors?.background, color), border: tallied(m.colors?.border, color) },
    fonts: tallied(m.fonts, font), font_sizes: tallied(m.font_sizes, num), font_weights: tallied(m.font_weights, num),
    spacing: tallied(m.spacing, num), radius: tallied(m.radius, num),
    blocks: list(m.blocks).slice(0, 150).filter(b => TAGS.includes(b.tag) || ROLES.includes(b.role)).map(b => ({
      tag: TAGS.includes(b.tag) ? b.tag : 'other', ...(ROLES.includes(b.role) && { role: b.role }), depth: num(b.depth), x: num(b.x), y: num(b.y), w: num(b.w),
      h: num(b.h), children: num(b.children), ...(num(b.columns) && { columns: num(b.columns) }), text_length: num(b.text_length),
      font_size: num(b.font_size), ...(color(b.background) && { background: b.background }),
    })),
  };
}

async function shot(c, clip, maxKb) {
  for (const [quality, scale] of [[82, 1], [65, 1], [45, 1], [25, 1], [45, 0.5], [15, 0.5]]) {
    const { data } = await c.send('Page.captureScreenshot', { format: 'webp', quality, captureBeyondViewport: clip.height > 900, clip: { ...clip, scale } });
    const image = Buffer.from(data, 'base64');
    if (image.length <= maxKb * KB) return image;
  }
  throw new Stop('failed', 'the images are over the size limit');
}

async function open(c, seen, url, route, guard) {
  seen.status = null;
  let loaded;
  const load = new Promise(r => { loaded = r; });
  seen.onLoad = loaded;
  const nav = await c.send('Page.navigate', { url: url.href });
  if (nav.errorText) throw new Stop('failed', guard.refused.size ? 'refused: it leads to an address that is not public' : 'the page did not load');
  await Promise.race([load, sleep(20000)]);
  await sleep(1500);
  const here = await frameUrl(c);
  if (LOGIN.test(here.hostname + here.pathname) && !LOGIN.test(url.hostname + url.pathname)) throw new Stop('blocked', 'it redirects to a login page');
  if (here.href.split('#')[0] !== url.href.split('#')[0] && !await robotsPermit(here, route)) throw new Stop('blocked', 'robots.txt disallows it');
}

async function frameUrl(c) {
  const { frameTree } = await c.send('Page.getFrameTree');
  const url = URL.canParse(frameTree.frame.url) ? new URL(frameTree.frame.url) : null;
  if (!url || !/^https?:$/.test(url.protocol)) throw new Stop('failed', 'the page went somewhere that is not a web page');
  return url;
}

async function inPage(c, fn, ...args) {
  const { frameTree } = await c.send('Page.getFrameTree');
  const { executionContextId } = await c.send('Page.createIsolatedWorld', { frameId: frameTree.frame.id, worldName: 'capture' });
  const r = await c.send('Runtime.evaluate', { expression: `(${fn})(...${JSON.stringify(args)})`, contextId: executionContextId, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Stop('failed', 'the page could not be measured');
  return r.result.value;
}

async function captureViews(c, url, route, guard) {
  const seen = {};
  c.on(m => {
    if (m.method === 'Page.javascriptDialogOpening') {
      c.send('Page.handleJavaScriptDialog', { accept: m.params.type === 'beforeunload' }).catch(e => { if (!DIALOG_GONE.includes(e.message) && !(e instanceof CallTimeout)) throw e; });
    }
    if (m.method === 'Page.loadEventFired') seen.onLoad?.();
    if (m.method === 'Network.responseReceived' && m.params.type === 'Document' && m.params.frameId === seen.frame) {
      seen.status = m.params.response.status;
      seen.challenge = Object.entries(m.params.response.headers).some(([k, v]) => k.toLowerCase() === 'cf-mitigated' && v === 'challenge');
    }
  });
  await c.send('Page.enable'); await c.send('Network.enable');
  await c.send('Browser.setDownloadBehavior', { behavior: 'deny' });
  seen.frame = (await c.send('Page.getFrameTree')).frameTree.frame.id;
  const files = {}, outline = {};
  for (const view of VIEWS) {
    const { name, width, height, mobile } = view;
    await c.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile });
    await c.send('Network.clearBrowserCookies'); // each view meets the cookie banner again
    await open(c, seen, url, route, guard);
    const state = await inPage(c, pageState);
    if (state.bot || seen.challenge) throw new Stop('blocked', 'bot check');
    if (seen.status >= 400) throw new Stop(BLOCKED_STATUS.includes(seen.status) ? 'blocked' : 'failed', `HTTP ${num(seen.status)}`);
    if (state.empty) throw new Stop('failed', 'the page is empty');
    const before = await frameUrl(c);
    const early = await inPage(c, dismissBanner);
    const full = Math.min(FULL_HEIGHT, Math.max(height, num(await inPage(c, scrollOnce, FULL_HEIGHT))));
    const late = await inPage(c, dismissBanner);
    files[`${name}.webp`] = await shot(c, { x: 0, y: 0, width, height }, view.budget);
    files[`${name}-full.webp`] = await shot(c, { x: 0, y: 0, width, height: full }, view.fullBudget);
    const banner = [late, early].find(b => ['rejected', 'hidden'].includes(b)) ?? 'none';
    outline[name] = cleanOutline(await inPage(c, measure), view, banner);
    if ((await frameUrl(c)).host !== before.host) throw new Stop('failed', 'the page changed during the capture');
  }
  files['outline.json'] = JSON.stringify(outline);
  return files;
}

// route, maxMs, maxBytes and callMs exist for the tests' fixture sites; the command line takes none of them.
export async function capture(target, outDir, { route = publicRoute, maxMs = 90000, maxBytes = 60 * KB * KB, callMs } = {}) {
  const url = parseTarget(target);
  const { host, port } = hostPort(url);
  try { await route(host, port); } catch (e) {
    if (e instanceof Refused) throw e;
    return { status: 'failed', reason: 'the host was not found' };
  }
  let c, guard, stop, over = false;
  const stopped = new Promise((_, no) => { stop = no; });
  const timer = setTimeout(() => stop(new Stop('failed', `over the time limit of ${num(maxMs / 1000)} s`)), maxMs);
  const work = async () => {
    if (!await robotsPermit(url, route)) throw new Stop('blocked', 'robots.txt disallows it');
    if (over) return null;
    guard = await startGuard({ route, maxBytes, onLimit: () => stop(new Stop('failed', `over the download limit of ${num(maxBytes / KB / KB)} MB`)) });
    c = await launch({
      chrome: newestChrome(),
      isolated: true,
      callMs,
      flags: [`--proxy-server=http://127.0.0.1:${guard.port}`, '--proxy-bypass-list=<-loopback>', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
        '--disable-quic', '--webrtc-ip-handling-policy=disable_non_proxied_udp', '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
        '--block-new-web-contents', '--deny-permission-prompts', '--disable-extensions', '--disable-background-networking', '--disable-component-update',
        '--disable-sync', '--no-pings', '--lang=en-US'],
    });
    if (over) { guard.close(); return c.close(); }
    c.on(m => { if (m.method === 'Inspector.targetCrashed') stop(new Stop('failed', 'the page crashed')); });
    await c.send('Inspector.enable');
    return captureViews(c, url, route, guard);
  };
  try {
    const files = await Promise.race([work(), stopped]);
    mkdirSync(outDir, { recursive: true });
    for (const [name, data] of Object.entries(files)) writeFileSync(join(outDir, name), data);
    return { status: 'ok' };
  } catch (e) {
    if (e instanceof Stop) return { status: e.status, reason: e.message };
    if (e instanceof CallTimeout) return { status: 'failed', reason: e.message };
    throw e;
  } finally {
    over = true;
    clearTimeout(timer);
    await c?.close();
    guard?.close();
  }
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  if (args.length !== 2 || args.some(a => a.startsWith('--'))) { console.error('REFUSED: usage: capture.mjs <https-url> <out-dir>'); process.exit(2); }
  let code = 1;
  try {
    const result = await capture(args[0], resolve(args[1]));
    console.log(JSON.stringify(result));
    code = result.status === 'ok' ? 0 : 3;
  } catch (e) {
    code = e instanceof Refused ? 2 : 1;
    console.error(e instanceof Refused ? `REFUSED: ${e.message}` : `capture failed: ${e.message}`);
  }
  process.exit(code);
}
