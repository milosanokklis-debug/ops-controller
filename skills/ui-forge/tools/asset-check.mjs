#!/usr/bin/env node
// asset-check.mjs: the provenance gate. Every shipped asset is logged; nothing loads from the network.
// Usage: node asset-check.mjs <site-dir> [--write-hashes] [--banned "Name One,Name Two"] [--banned-file <path>]
// Tiers: 0 = code you wrote; 2 = hosted generation (gen-import.mjs); "third-party" = fonts with their licence file.
// There is no tier 1 (no local image model). Fails (exit 3) on: an asset file with no manifest entry, an entry with
// no file, missing fields, a tier rule broken, an account identifier in an entry, external URLs in html/css/js,
// @font-face files not in the manifest, banned words in generation text or page copy, lorem ipsum.
import { readFileSync, writeFileSync, existsSync, readdirSync, statSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { resolve, join, relative, extname } from 'node:path';
const args = process.argv.slice(2);
if (!args[0]) { console.error('usage: asset-check.mjs <site-dir> [--write-hashes] [--banned "a,b"] [--banned-file <path>]'); process.exit(2); }
const site = resolve(args[0]); const write = args.includes('--write-hashes');
const bi = args.indexOf('--banned'); const bfi = args.indexOf('--banned-file');
const bannedFiles = [join(site, '.banned-terms'), ...(bfi > -1 ? [resolve(args[bfi + 1])] : [])];
const banned = [...(bi > -1 ? args[bi + 1].split(',') : []), ...bannedFiles.filter(existsSync).flatMap(f => readFileSync(f, 'utf8').split('\n'))].map(s => s.trim().toLowerCase()).filter(Boolean);
const errors = [], warnings = [];
const hasTerm = (text, b) => new RegExp('(^|[^a-z0-9])' + b.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '($|[^a-z0-9])', 'i').test(text);
const walk = d => existsSync(d) ? readdirSync(d).flatMap(f => { const p = join(d, f); return statSync(p).isDirectory() ? walk(p) : [p]; }) : [];
const rel = p => relative(site, p).split('\\').join('/');
const get = (o, path) => path.split('.').reduce((v, k) => v?.[k], o);

const TIER_RULES = {
  0: ['licence.output'],
  2: ['model.name', 'generation.prompt', 'licence.indemnity', 'licence.upstream'],
  'third-party': ['licence.upstream', 'licence.licence_file'],
};
const ACCOUNT_KEY = /(figma_?(file|node)|file_?key|node_?id|session_?id)/i;
const ACCOUNT_VALUE = /figma\.com\/(design|file|board|proto)\/|[?&]node-id=/i;
const accountKeys = (v, path = '') => typeof v === 'string' ? (ACCOUNT_VALUE.test(v) ? [path.replace(/\.$/, '') || '(value)'] : [])
  : !v || typeof v !== 'object' ? [] : Object.entries(v).flatMap(([k, x]) =>
    [...(ACCOUNT_KEY.test(k) ? [path + k] : []), ...accountKeys(x, path + k + '.')]);
const SLOP = /\b(in the style of|inspired by|awwwards|shadertoy|codepen|getty images|shutterstock|unsplash|pexels|pinterest|dribbble|behance)\b/i;

const mPath = join(site, 'assets', 'manifest.json');
let manifest = { assets: [] };
if (!existsSync(mPath)) errors.push('assets/manifest.json is missing');
else { try { manifest = JSON.parse(readFileSync(mPath, 'utf8')); } catch (e) { errors.push('manifest.json is not valid JSON: ' + e.message); manifest = null; } }
const entries = manifest?.assets || [];
const covered = new Set(entries.flatMap(e => [e.path, ...(e.files || [])]));
const LICENCE_FILE = /^(LICEN[CS]E(\.txt|\.md)?|OFL\.txt|README\.md)$/i;
const assetFiles = walk(join(site, 'assets')).map(rel).filter(p => p !== 'assets/manifest.json' && !LICENCE_FILE.test(p.split('/').pop()));
for (const f of assetFiles) if (!covered.has(f)) errors.push(`unlogged asset: ${f}`);

for (const e of entries) {
  const tag = e.id || e.path || '(no id)';
  for (const k of ['id', 'path', 'kind', 'tier', 'tool', 'licence', 'used_in']) if (e[k] === undefined) errors.push(`${tag}: missing "${k}"`);
  if (e.tier === 1) errors.push(`${tag}: tier 1 is not used (no local image model): tier 0 or tier 2`);
  else if (!Object.hasOwn(TIER_RULES, e.tier) || typeof e.tier === 'string' && e.tier !== 'third-party') errors.push(`${tag}: unknown tier ${JSON.stringify(e.tier)} (0, 2 or "third-party")`);
  else for (const f of TIER_RULES[e.tier]) if (!get(e, f)) errors.push(`${tag}: tier ${e.tier} needs ${f}`);
  if (e.tier === 'third-party' && e.kind !== 'font') errors.push(`${tag}: third-party is for fonts only (kind ${e.kind})`);
  if (e.tier === 'third-party' && e.licence?.licence_file && !existsSync(join(site, e.licence.licence_file))) errors.push(`${tag}: licence_file not found: ${e.licence.licence_file}`);
  if (e.tier === 0 && e.tool?.script && !existsSync(join(site, e.tool.script))) errors.push(`${tag}: generator script not found: ${e.tool.script}`);
  for (const k of accountKeys(e)) errors.push(`${tag}: account identifier "${k}" must not be stored`);
  const pending = e.review?.status === 'pending-builder';
  for (const f of [e.path, ...(e.files || [])].filter(Boolean)) if (!existsSync(join(site, f))) (pending && !existsSync(join(site, 'index.html')) ? warnings : errors).push(`${tag}: file not found: ${f}${pending ? ' (pending-builder)' : ''}`);
  const text = JSON.stringify(e.generation || {});
  const m = text.match(SLOP); if (m) errors.push(`${tag}: generation text names a source, brand or style ("${m[0]}")`);
  for (const b of banned) if (hasTerm(text, b)) errors.push(`${tag}: generation text contains banned term "${b}"`);
  if (write && e.path && existsSync(join(site, e.path)) && statSync(join(site, e.path)).isFile()) e.sha256 = createHash('sha256').update(readFileSync(join(site, e.path))).digest('hex');
}

const code = walk(site).filter(p => ['.html', '.css', '.js', '.mjs', '.svg'].includes(extname(p)) && !/\/(shots|assets-src|node_modules)\//.test(p));
for (const f of code) {
  const src = readFileSync(f, 'utf8').replace(/<(pre|code)\b[\s\S]*?<\/\1>/gi, '');
  const urls = [...src.matchAll(/(?:https?:)?\/\/[a-z0-9.-]+\.[a-z]{2,}[^\s"'`)<>]*/gi)].map(m => m[0]).filter(u => !/^(https?:)?\/\/(www\.w3\.org|localhost|127\.0\.0\.1)/.test(u));
  for (const u of urls) {
    const line = src.split('\n').find(l => l.includes(u)) || '';
    const loads = /(src|href|url\(|@import|fetch\(|import\s)/.test(line) && !/<a\s/.test(line.split(u)[0].slice(-200));
    (loads ? errors : warnings).push(`${rel(f)}: ${loads ? 'external resource' : 'external link (ok if intended)'}: ${u.slice(0, 80)}`);
  }
  if (extname(f) === '.css' || extname(f) === '.html') for (const m of src.matchAll(/url\(\s*["']?([^"')]+\.(?:otf|ttf|woff2?))/gi)) { const p = rel(resolve(f, '..', m[1])); if (!covered.has(p)) errors.push(`${rel(f)}: font not in manifest: ${p}`); }
  if (extname(f) === '.html') { const body = src.replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/g, '').toLowerCase(); for (const b of banned) if (hasTerm(body, b)) errors.push(`${rel(f)}: page text contains banned term "${b}"`); if (/lorem ipsum/i.test(body)) errors.push(`${rel(f)}: lorem ipsum`); }
}
if (write && manifest && existsSync(mPath)) writeFileSync(mPath, JSON.stringify(manifest, null, 2) + '\n');
const tiers = entries.reduce((acc, e) => (acc[e.tier] = (acc[e.tier] || 0) + 1, acc), {});
console.log(JSON.stringify({ site: rel(site) || site, assetsOnDisk: assetFiles.length, manifestEntries: entries.length, byTier: tiers, bannedTerms: banned.length, errors, warnings }, null, 1));
process.exit(errors.length ? 3 : 0);
