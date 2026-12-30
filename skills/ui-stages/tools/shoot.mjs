#!/usr/bin/env node
// shoot.mjs: screenshots and a health report of a local page.
// Usage: node shoot.mjs <file-or-local-url> <out-dir> [--widths 1440,390] [--stops 6] [--wait 1500] [--reduced-motion] [--timeout <seconds>]
// Writes <out-dir>/<width>-<n>.png per scroll stop and report.json (console errors, exceptions, external requests,
// horizontal overflow, fonts declared vs loaded, h1 count, images without alt).
// The whole run ends after --timeout seconds (default: 120 plus twice the planned waiting), a single browser call after 60.
// Exit 0 clean, 3 problems found, 2 usage (a remote target is refused), 1 tool failure (a time limit too).
import { mkdirSync, writeFileSync, readdirSync, rmSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { launch, sleep, timeLimit, isExternal, isLocal, blockExternal } from './lib/cdp.mjs';

const args = process.argv.slice(2);
if (args.length < 2) { console.error('usage: shoot.mjs <file-or-local-url> <out-dir> [--widths 1440,390] [--stops 6] [--wait 1500] [--reduced-motion] [--timeout <seconds>]'); process.exit(2); }
if (!isLocal(args[0])) { console.error(`REFUSED: ${args[0]} is not a local page; capture.mjs takes public ones`); process.exit(2); }
const opt = (n, d) => { const i = args.indexOf('--' + n); return i > -1 ? args[i + 1] : d; };
const target = /^(https?|file):/.test(args[0]) ? args[0] : pathToFileURL(resolve(args[0])).href;
const outDir = resolve(args[1]);
const widths = opt('widths', '1440,390').split(',').map(Number);
const stops = Number(opt('stops', 6)), wait = Number(opt('wait', 1500));
const report = { target, consoleErrors: [], exceptions: [], externalRequests: [], blockedRequests: [], viewports: {} };
// process.exit kills Chrome (launch's exit hook); a hung page would never answer a close
const limit = timeLimit(args, widths.length * (wait + 800 + stops * 1300), over => { report.fatal = over; save(); process.exit(1); });
mkdirSync(outDir, { recursive: true });
for (const f of readdirSync(outDir)) if (/^\d+-\d+\.png$/.test(f)) rmSync(join(outDir, f));
let code = 0, c;
try {
  c = await launch();
  c.on(m => {
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') report.consoleErrors.push(m.params.args.map(a => a.value ?? a.description ?? '').join(' ').slice(0, 300));
    if (m.method === 'Runtime.exceptionThrown') report.exceptions.push((m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text || '').slice(0, 300));
    if (m.method === 'Network.requestWillBeSent' && isExternal(m.params.request.url)) report.externalRequests.push(m.params.request.url.slice(0, 200));
  });
  await blockExternal(c, u => report.blockedRequests.push(u.slice(0, 200)));
  await c.send('Page.enable'); await c.send('Runtime.enable'); await c.send('Network.enable');
  if (args.includes('--reduced-motion')) await c.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
  for (const w of widths) {
    const h = w < 700 ? 844 : w >= 2400 ? 1300 : w >= 1800 ? 1080 : 900;
    await c.send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 700 });
    await c.send('Page.navigate', { url: target });
    await sleep(wait + 800);
    const info = await c.evaluate(`(async()=>{ await document.fonts.ready; const d=document.documentElement;
      const fam=e=>getComputedStyle(e).fontFamily.split(',')[0].replace(/["']/g,'').trim();
      const fonts=[...new Set([...document.querySelectorAll('h1,h2,h3,p,a,button,li,span,label,input')].slice(0,400).map(fam))];
      const loaded=[...new Set([...document.fonts].filter(f=>f.status==='loaded').map(f=>f.family.replace(/["']/g,'')))];
      const over=d.scrollWidth>innerWidth+1;
      const wide=over?[...document.querySelectorAll('body *')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.right>innerWidth+1&&getComputedStyle(e).position!=='fixed'}).slice(0,6).map(e=>e.tagName.toLowerCase()+(typeof e.className==='string'&&e.className?'.'+e.className.split(' ')[0]:'')):[];
      return {title:document.title,height:d.scrollHeight,overflowX:over,widestOffenders:wide,fontsDeclared:fonts,fontsLoaded:loaded,fontsDeclaredNotLoaded:fonts.filter(f=>!loaded.includes(f)),h1Count:document.querySelectorAll('h1').length,imgsNoAlt:[...document.images].filter(i=>!i.hasAttribute('alt')).length,canvases:document.querySelectorAll('canvas').length}; })()`);
    report.viewports[w] = info;
    const max = Math.max(0, info.height - h), n = max === 0 ? 1 : stops;
    for (let s = 0; s < n; s++) {
      await c.evaluate(`window.scrollTo({top:${n === 1 ? 0 : Math.round((max * s) / (n - 1))},behavior:'instant'})`);
      await sleep(1300);
      const here = await c.evaluate('location.href');
      if (decodeURI(here.split(/[?#]/)[0]) !== decodeURI(target.split(/[?#]/)[0])) throw new Error(`wrong page in capture: ${here}`);
      const shot = await c.send('Page.captureScreenshot', { format: 'png' });
      writeFileSync(join(outDir, `${w}-${s + 1}.png`), Buffer.from(shot.data, 'base64'));
    }
  }
} catch (e) { report.fatal = String(e); code = 1; }
clearTimeout(limit);
await c?.close();
const bad = save();
process.exit(code || (bad ? 3 : 0));

// writes report.json and the summary line; returns how many problems the page has
function save() {
  report.externalRequests = [...new Set(report.externalRequests)];
  report.blockedRequests = [...new Set(report.blockedRequests)];
  writeFileSync(join(outDir, 'report.json'), JSON.stringify(report, null, 2));
  const vp = Object.entries(report.viewports);
  console.log(JSON.stringify({ out: outDir, consoleErrors: report.consoleErrors.length, exceptions: report.exceptions.length, externalRequests: report.externalRequests.length, overflowX: Object.fromEntries(vp.map(([k, v]) => [k, v.overflowX])), heights: Object.fromEntries(vp.map(([k, v]) => [k, v.height])), fontsNotLoaded: Object.fromEntries(vp.map(([k, v]) => [k, v.fontsDeclaredNotLoaded])), fatal: report.fatal }));
  return report.consoleErrors.length + report.exceptions.length + report.externalRequests.length + vp.filter(([, v]) => v.overflowX).length;
}
