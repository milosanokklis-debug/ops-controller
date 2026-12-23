#!/usr/bin/env node
// similar.mjs — perceptual similarity gate between produced assets and reference captures.
// Usage: node similar.mjs <asset-or-dir> <reference-or-dir> [--max 0.80]
// Computes a 16x16 dHash (structure) + 4x4x3 mean-colour signature per image in headless Chromium and
// prints the most similar reference for each asset. Similarity 1.0 = identical structure.
// A score of 0 is a real result, not an error: dHash agreement at or below chance (50%) maps to 0.
// Anything above --max exits 3 and must go to human review. This is a tripwire, not a legal test.
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { resolve, join, extname } from 'node:path';
import { launch } from './lib/cdp.mjs';
const args = process.argv.slice(2);
if (args.length < 2) { console.error('usage: similar.mjs <asset-or-dir> <reference-or-dir> [--max 0.80]'); process.exit(2); }
const max = Number((i => i > -1 ? args[i + 1] : 0.8)(args.indexOf('--max')));
const IMG = ['.png', '.jpg', '.jpeg', '.webp', '.svg', '.avif', '.gif'];
const walk = p => { p = resolve(p); if (!statSync(p).isDirectory()) return [p]; return readdirSync(p).flatMap(f => { const q = join(p, f); return statSync(q).isDirectory() ? walk(q) : IMG.includes(extname(q).toLowerCase()) ? [q] : []; }); };
const mime = f => ({ '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.svg': 'image/svg+xml', '.avif': 'image/avif', '.gif': 'image/gif' })[extname(f).toLowerCase()];
const assets = walk(args[0]), refs = walk(args[1]);
const c = await launch(); let worst = 0;
try {
  await c.send('Runtime.enable');
  const sig = async f => c.evaluate(`(async()=>{const im=new Image();im.src=${JSON.stringify(`data:${mime(f)};base64,` + readFileSync(f).toString('base64'))};await im.decode();
    const cv=document.createElement('canvas');cv.width=17;cv.height=16;const x=cv.getContext('2d',{willReadFrequently:true});x.fillStyle='#808080';x.fillRect(0,0,17,16);x.drawImage(im,0,0,17,16);const d=x.getImageData(0,0,17,16).data;
    let bits='';for(let r=0;r<16;r++)for(let q=0;q<16;q++){const i=(r*17+q)*4,j=i+4;bits+=(d[i]*.3+d[i+1]*.59+d[i+2]*.11)>(d[j]*.3+d[j+1]*.59+d[j+2]*.11)?1:0}
    cv.width=4;cv.height=4;x.fillStyle='#808080';x.fillRect(0,0,4,4);x.drawImage(im,0,0,4,4);const m=[...x.getImageData(0,0,4,4).data].filter((_,i)=>i%4!==3);return {bits,m};})()`);
  const rs = []; for (const r of refs) { try { rs.push([r, await sig(r)]); } catch {} }
  const rows = [];
  for (const a of assets) {
    let s; try { s = await sig(a); } catch { rows.push({ asset: a, error: 'could not decode' }); continue; }
    let best = { ref: null, structure: 0, colour: 0, score: 0 };
    for (const [r, t] of rs) {
      let same = 0; for (let i = 0; i < 256; i++) if (s.bits[i] === t.bits[i]) same++;
      const structure = Math.max(0, (same / 256 - 0.5) * 2); // 0 = unrelated, 1 = identical
      let diff = 0; for (let i = 0; i < 48; i++) diff += Math.abs(s.m[i] - t.m[i]); const colour = 1 - diff / (48 * 255);
      const score = structure * 0.75 + colour * 0.25 * structure; // colour only counts when structure also matches
      if (score > best.score) best = { ref: r, structure: +structure.toFixed(2), colour: +colour.toFixed(2), score: +score.toFixed(2) };
    }
    worst = Math.max(worst, best.score); rows.push({ asset: a.replace(process.cwd() + '/', ''), ...best, ref: best.ref?.replace(process.cwd() + '/', ''), flag: best.score > max ? 'REVIEW' : 'ok' });
  }
  console.log(JSON.stringify({ max, worst, compared: [assets.length, rs.length], rows }, null, 1));
} catch (e) { console.error(String(e)); process.exitCode = 1; }
await c.close();
if (worst > max) process.exit(3);
