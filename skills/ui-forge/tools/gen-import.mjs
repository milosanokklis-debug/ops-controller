#!/usr/bin/env node
// gen-import.mjs: import one image made by the hosted generator (Figma generate_image) into a site and log it.
// Usage: node gen-import.mjs <site-dir> --id <id> --url <https image url> --model <model> --prompt-file <txt>
//        [--request <request-id>] [--out assets/gen/<id>.png]
// Refuses (exit 3, nothing written) a URL outside the generator's image hosts, a prompt that names a style source,
// artist or brand or a term in <site>/.banned-terms, and a response that is not a PNG, JPEG or WebP image up to
// MAX_BYTES. Writes the file and a tier 2 entry in assets/manifest.json. Never stores a Figma file or node id.
import { writeFileSync, readFileSync, existsSync, mkdirSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { resolve, join, dirname } from 'node:path';

// shortcut: hosts taken from Figma's image URLs, not yet seen from generate_image; widen to the first live import's host
const ALLOWED_HOSTS = ['figma-alpha-api.s3.us-west-2.amazonaws.com'];
const ALLOWED_SUFFIX = '.figma.com';
const MAX_BYTES = 25 * 1024 * 1024;
const TYPES = { 'image/png': [0x89, 0x50, 0x4e, 0x47], 'image/jpeg': [0xff, 0xd8, 0xff], 'image/webp': [0x52, 0x49, 0x46, 0x46] };
const STYLE_SOURCE = /\b(in the style of|inspired by|by [A-Z][a-z]+ [A-Z][a-z]+|awwwards|dribbble|behance|disney|pixar|marvel|ghibli)\b/i;

const a = process.argv.slice(2);
const o = n => { const i = a.indexOf('--' + n); return i > -1 ? a[i + 1] : undefined; };
const refuse = why => { console.error('REFUSED: ' + why); process.exit(3); };
if (!a[0]) { console.error('usage: gen-import.mjs <site-dir> --id <id> --url <url> --model <model> --prompt-file <txt>'); process.exit(2); }
for (const k of ['id', 'url', 'model', 'prompt-file']) if (!o(k)) { console.error('missing --' + k); process.exit(2); }
const site = resolve(a[0]);
if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(o('id'))) refuse(`bad --id ${o('id')}`);

let url;
try { url = new URL(o('url')); } catch { refuse(`not a URL: ${o('url')}`); }
const host = url.hostname.toLowerCase();
if (url.protocol !== 'https:') refuse(`${url.protocol} is not https`);
if (url.username || url.password) refuse('URL carries user info');
if (url.port) refuse(`URL names port ${url.port}`);
if (!ALLOWED_HOSTS.includes(host) && !host.endsWith(ALLOWED_SUFFIX)) refuse(`host ${host} is not one of the generator's image hosts`);

const prompt = readFileSync(resolve(o('prompt-file')), 'utf8').trim();
const style = prompt.match(STYLE_SOURCE);
if (style) refuse(`prompt names a style source, artist or brand ("${style[0]}")`);
const bf = join(site, '.banned-terms');
for (const t of existsSync(bf) ? readFileSync(bf, 'utf8').split('\n').map(s => s.trim().toLowerCase()).filter(Boolean) : [])
  if (new RegExp('(^|[^a-z0-9])' + t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '($|[^a-z0-9])', 'i').test(prompt)) refuse(`banned term "${t}" in the prompt`);

const res = await fetch(url, { redirect: 'manual' });
if (res.status !== 200) refuse(`download answered ${res.status} (redirects are not followed)`);
const type = (res.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
if (!TYPES[type]) refuse(`content-type ${type || '(none)'} is not png, jpeg or webp`);
if (Number(res.headers.get('content-length') || 0) > MAX_BYTES) refuse(`image over ${MAX_BYTES} bytes`);
const buf = Buffer.from(await res.arrayBuffer());
if (buf.length > MAX_BYTES) refuse(`image over ${MAX_BYTES} bytes`);
if (!TYPES[type].every((b, i) => buf[i] === b)) refuse(`bytes are not a ${type} file`);

const ext = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp' }[type];
const out = o('out') || `assets/gen/${o('id')}.${ext}`;
const abs = resolve(site, out);
if (!abs.startsWith(join(site, 'assets') + '/')) refuse(`--out ${out} is outside assets/`);
const mp = join(site, 'assets', 'manifest.json');
const m = existsSync(mp) ? JSON.parse(readFileSync(mp, 'utf8')) : { assets: [] };
m.assets = (m.assets || []).filter(e => e.id !== o('id'));
m.assets.push({
  id: o('id'), path: out, kind: 'image', tier: 2, created: new Date().toISOString().slice(0, 10),
  tool: { name: 'Figma generate_image (hosted)', import: 'gen-import.mjs', host },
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
