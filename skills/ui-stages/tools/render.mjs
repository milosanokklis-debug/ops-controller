#!/usr/bin/env node
// render.mjs: rasterise a local generator scene (HTML with canvas/SVG/WebGL you wrote) to PNG/JPEG/WebP: Tier 0.
// Usage: node render.mjs <scene.html> <out.(png|jpg|webp)> [--size 1600x1000] [--wait 1200] [--quality 86]
//        [--transparent] [--param k=v ...] [--supersample 2] [--timeout <seconds>]
// The scene may set window.__ready = false first and true when drawn; render waits for it (max 20 s).
// The whole run ends after --timeout seconds (default: 120 plus twice the planned waiting), a single browser call after 60.
// Exit 0 done, 3 the scene made external requests, 2 usage (a remote scene is refused), 1 tool failure (a time limit too).
import { writeFileSync, mkdirSync } from 'node:fs';
import { resolve, dirname, extname } from 'node:path';
import { pathToFileURL } from 'node:url';
import { launch, sleep, timeLimit, isLocal, blockExternal } from './lib/cdp.mjs';
const args = process.argv.slice(2);
if (args.length < 2) { console.error('usage: render.mjs <scene.html> <out.png|jpg|webp> [--size 1600x1000] [--wait 1200] [--quality 86] [--transparent] [--timeout <seconds>]'); process.exit(2); }
if (!isLocal(args[0])) { console.error(`REFUSED: ${args[0]} is not a local scene`); process.exit(2); }
const opt = (n, d) => { const i = args.indexOf('--' + n); return i > -1 ? args[i + 1] : d; };
const [w, h] = opt('size', '1600x1000').split('x').map(Number);
const out = resolve(args[1]); const ext = extname(out).slice(1).toLowerCase();
const format = ext === 'jpg' ? 'jpeg' : ext; if (!['png', 'jpeg', 'webp'].includes(format)) { console.error('output must be .png, .jpg or .webp'); process.exit(2); }
const scene = /^(https?|file):/.test(args[0]) ? args[0] : pathToFileURL(resolve(args[0])).href;
// planned waiting: --wait and up to 20 s for window.__ready. process.exit kills Chrome (launch's exit hook).
const limit = timeLimit(args, Number(opt('wait', 1200)) + 20000, over => { console.error(over); process.exit(1); });
const c = await launch(); const external = [];
try {
  await blockExternal(c, u => external.push(u));
  await c.send('Page.enable'); await c.send('Runtime.enable'); await c.send('Network.enable');
  const ss = Number(opt('supersample', 1));
  await c.send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: ss, mobile: false });
  if (args.includes('--transparent')) await c.send('Emulation.setDefaultBackgroundColorOverride', { color: { r: 0, g: 0, b: 0, a: 0 } });
  const params = args.flatMap((v, i) => v === '--param' ? [args[i + 1]] : []).map(kv => kv.split('=').map(encodeURIComponent).join('=')).join('&');
  await c.send('Page.navigate', { url: scene + (params ? '?' + params : '') });
  await sleep(Number(opt('wait', 1200)));
  for (let i = 0; i < 100; i++) { if ((await c.evaluate('window.__ready')) !== false) break; await sleep(200); }
  const here = await c.evaluate('location.href');
  if (decodeURI(here.split(/[?#]/)[0]) !== decodeURI(scene.split(/[?#]/)[0])) throw new Error(`scene navigated away to ${here}`);
  const shot = await c.send('Page.captureScreenshot', { format, ...(ss > 1 ? { clip: { x: 0, y: 0, width: w, height: h, scale: 1 / ss } } : {}), ...(format === 'png' ? {} : { quality: Number(opt('quality', 86)) }) });
  mkdirSync(dirname(out), { recursive: true });
  const buf = Buffer.from(shot.data, 'base64'); writeFileSync(out, buf);
  if (external.length) { console.error('REFUSED: scene made external requests:', [...new Set(external)].join(', ')); process.exitCode = 3; }
  console.log(`rendered ${out} ${w}x${h} ${(buf.length / 1024).toFixed(0)}kB`);
} catch (e) { console.error(String(e)); process.exitCode = 1; }
await c.close();
clearTimeout(limit);
