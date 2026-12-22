// robots.txt rules (RFC 9309): the group for our browser's name, else the * group; the longest matching rule wins.
// Claude agents run this tool, so a group that names Claude or Anthropic must allow the page as well.
import http from 'node:http';
import https from 'node:https';
import { hostPort } from './guard-proxy.mjs';

const AGENT = 'headlesschrome';
const MAX_BYTES = 512 * 1024, MAX_HOPS = 5;

export function robotsAllow(text, path) {
  const groups = new Map();
  let names = new Set(), open = false;
  for (const line of text.split(/\r\n?|\n/)) {
    const m = /^\s*(user-agent|allow|disallow)\s*:\s*([^#]*)/i.exec(line);
    if (!m) continue;
    const key = m[1].toLowerCase(), value = m[2].trim();
    if (key === 'user-agent') {
      if (!open) names = new Set();
      open = true;
      names.add(value.toLowerCase());
      if (!groups.has(value.toLowerCase())) groups.set(value.toLowerCase(), []);
    } else {
      open = false;
      if (value) for (const n of names) groups.get(n).push({ allow: key === 'allow', value: encoded(value) });
    }
  }
  const ours = [...groups.keys()].filter(name => /claude|anthropic/.test(name)).map(name => groups.get(name));
  return [groups.get(AGENT) ?? groups.get('*') ?? [], ...ours].every(rules => rulesAllow(rules, path));
}

function rulesAllow(rules, path) {
  const hits = rules.filter(r => matches(r.value, path));
  hits.sort((a, b) => b.value.length - a.value.length || b.allow - a.allow);
  return hits[0]?.allow ?? true;
}

const encoded = rule => rule.replace(/[^\x21-\x7e]+/g, s => encodeURIComponent(s.toWellFormed()));

// '*' is any run of characters and a final '$' the end; matched by hand, since a page's pattern in a RegExp could hang.
function matches(rule, path) {
  const toEnd = rule.endsWith('$');
  const parts = (toEnd ? rule.slice(0, -1) : rule).split('*');
  if (!path.startsWith(parts[0])) return false;
  let at = parts[0].length;
  for (const part of parts.slice(1, toEnd ? -1 : undefined)) {
    const i = path.indexOf(part, at);
    if (i < 0) return false;
    at = i + part.length;
  }
  if (!toEnd) return true;
  const last = parts.at(-1);
  return parts.length === 1 ? path.length === at : path.length - last.length >= at && path.endsWith(last);
}

function get(url, to) {
  const { host } = hostPort(url), secure = url.protocol === 'https:';
  return new Promise((ok, no) => {
    const req = (secure ? https : http).request({
      host: to.address, port: to.port, path: url.pathname + url.search, agent: false, timeout: 15000,
      ...(secure && { servername: host }), headers: { host: url.host, 'user-agent': 'HeadlessChrome (opsctl ui-lib)' },
    }, res => {
      let text = '';
      res.setEncoding('utf8');
      res.on('data', d => { text += d; if (text.length > MAX_BYTES) { res.destroy(); done(); } });
      res.on('end', () => done());
      res.on('error', no);
      const done = () => ok({ status: res.statusCode, location: res.headers.location, text: text.slice(0, MAX_BYTES) });
    });
    req.on('timeout', () => req.destroy(new Error('robots.txt timed out')));
    req.on('error', no);
    req.end();
  });
}

// May this page be read? No robots.txt (4xx) allows it; a server error or no answer does not.
export async function robotsPermit(page, route) {
  let url = new URL('/robots.txt', page);
  for (let hop = 0; hop <= MAX_HOPS; hop++) {
    const { host, port } = hostPort(url);
    let r;
    try { r = await get(url, await route(host, port)); } catch { return false; }
    if (r.status >= 300 && r.status < 400 && r.location) {
      try { url = new URL(r.location, url); } catch { return false; }
      if (!/^https?:$/.test(url.protocol)) return false;
      continue;
    }
    if (r.status >= 200 && r.status < 300) return robotsAllow(r.text, page.pathname + page.search);
    return r.status < 500;
  }
  return true;
}
