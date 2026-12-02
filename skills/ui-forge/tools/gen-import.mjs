#!/usr/bin/env node
// gen-import.mjs: import one image made by the hosted generator (Figma generate_image) into a site and log it.
// Usage: node gen-import.mjs <site-dir> --id <id> --url <https image url> --model <model> --prompt-file <txt>
//        [--request <request-id>] [--out assets/gen/<id>.png] [--frame <dir>]
// Refuses (exit 3, nothing written) a URL outside the generator's image hosts, a prompt that names a style source,
// artist or brand or a term in <site>/.banned-terms, and a response that is not a PNG, JPEG or WebP image up to
// MAX_BYTES. Writes the file and a tier 2 entry in assets/manifest.json. Never stores a Figma file or node id.
// --frame <dir>: a style frame, not an asset: writes <dir>/<id>.<ext> only, no manifest entry; <dir> must be outside
// the site's repo worktree (refused before any download).
import { writeFileSync, readFileSync, existsSync, mkdirSync, realpathSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { resolve, join, dirname, basename } from 'node:path';
import { checkUrl, checkPrompt, checkImage } from './lib/gen-check.mjs';

const MAX_BYTES = 25 * 1024 * 1024;
const TIMEOUT_MS = 120000;

const a = process.argv.slice(2);
const o = n => { const i = a.indexOf('--' + n); return i > -1 ? a[i + 1] : undefined; };
const refuse = why => { console.error('REFUSED: ' + why); process.exit(3); };
if (!a[0]) { console.error('usage: gen-import.mjs <site-dir> --id <id> --url <url> --model <model> --prompt-file <txt>'); process.exit(2); }
for (const k of ['id', 'url', 'model', 'prompt-file']) if (!o(k)) { console.error('missing --' + k); process.exit(2); }
const site = resolve(a[0]);
if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(o('id'))) refuse(`bad --id ${o('id')}`);

const real = p => {
  let q = resolve(p);
  const rest = [];
  while (!existsSync(q)) { rest.unshift(basename(q)); q = dirname(q); }
  return join(realpathSync(q), ...rest);
};
let frameDir;
if (a.includes('--frame')) {
  if (!o('frame') || o('frame').startsWith('--')) { console.error('--frame needs a folder'); process.exit(2); }
  const git = spawnSync('git', ['-C', site, 'rev-parse', '--show-toplevel'], { encoding: 'utf8' });
  const root = git.status === 0 ? git.stdout.trim() : site;
  frameDir = real(o('frame'));
  const bound = real(root);
  if (frameDir === bound || frameDir.startsWith(bound + '/')) refuse(`--frame ${o('frame')} must be outside the site's repo worktree ${bound}`);
}

const urlWhy = checkUrl(o('url'));
if (urlWhy) refuse(urlWhy);
const url = new URL(o('url'));

const prompt = readFileSync(resolve(o('prompt-file')), 'utf8').trim();
const bf = join(site, '.banned-terms');
const banned = existsSync(bf) ? readFileSync(bf, 'utf8').split('\n').map(t => t.trim().toLowerCase()).filter(Boolean) : [];
const promptWhy = checkPrompt(prompt, banned);
if (promptWhy) refuse(promptWhy);

const res = await fetch(url, { redirect: 'manual', signal: AbortSignal.timeout(TIMEOUT_MS) });
if (res.status !== 200) refuse(`download answered ${res.status} (redirects are not followed)`);
if (Number(res.headers.get('content-length') || 0) > MAX_BYTES) refuse(`image over ${MAX_BYTES} bytes`);
const type = (res.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
const buf = Buffer.from(await res.arrayBuffer());
const imageWhy = checkImage(type, buf, MAX_BYTES);
if (imageWhy) refuse(imageWhy);

const ext = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp' }[type];
if (frameDir) {
  const f = join(frameDir, `${o('id')}.${ext}`);
  mkdirSync(frameDir, { recursive: true });
  writeFileSync(f, buf);
  console.log(JSON.stringify({ frame: f, bytes: buf.length, type }));
  process.exit(0);
}
const out = o('out') || `assets/gen/${o('id')}.${ext}`;
const abs = resolve(site, out);
if (!abs.startsWith(join(site, 'assets') + '/')) refuse(`--out ${out} is outside assets/`);
const mp = join(site, 'assets', 'manifest.json');
const m = existsSync(mp) ? JSON.parse(readFileSync(mp, 'utf8')) : { assets: [] };
const owner = (m.assets || []).find(e => e.path === out && e.id !== o('id'));
if (owner) refuse(`${out} belongs to asset ${owner.id}`);
m.assets = (m.assets || []).filter(e => e.id !== o('id'));
m.assets.push({
  id: o('id'), path: out, kind: 'image', tier: 2, created: new Date().toISOString().slice(0, 10),
  tool: { name: 'Figma generate_image (hosted)', import: 'gen-import.mjs', host: url.hostname },
  model: { name: o('model'), licence: 'Figma AI terms and the model provider terms', source_url: 'https://www.figma.com/legal/ai-terms/' },
  generation: { prompt, request: o('request') || null, seed: null, input_images: [] },
  licence: { output: 'AI-generated (hosted); post-processing in code adds human authorship', upstream: 'Figma AI terms', indemnity: 'none (free plan)' },
  used_in: [], sha256: createHash('sha256').update(buf).digest('hex'),
  review: { status: 'candidate', by: 'ui-forge' },
});
mkdirSync(dirname(abs), { recursive: true });
writeFileSync(abs, buf);
writeFileSync(mp, JSON.stringify(m, null, 2) + '\n');
console.log(JSON.stringify({ imported: out, bytes: buf.length, type, manifestEntries: m.assets.length }));
