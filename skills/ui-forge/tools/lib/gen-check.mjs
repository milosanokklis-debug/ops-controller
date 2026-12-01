// The rules gen-import.mjs applies before and after a download. Each returns null when the input passes, else the
// reason it is refused.

// shortcut: hosts taken from Figma's image URLs, not yet seen from generate_image; widen to the first live import's host
const ALLOWED_HOSTS = ['figma-alpha-api.s3.us-west-2.amazonaws.com'];
const ALLOWED_SUFFIX = '.figma.com';
export const TYPES = { 'image/png': [0x89, 0x50, 0x4e, 0x47], 'image/jpeg': [0xff, 0xd8, 0xff], 'image/webp': [0x52, 0x49, 0x46, 0x46] };
const STYLE_PHRASE = /\b(in the style of|inspired by|awwwards|dribbble|behance|disney|pixar|marvel|ghibli)\b/i;
const STYLE_BYLINE = /\b(by|By) [A-Z][a-z]+ [A-Z][a-z]+\b/;

export function checkUrl(raw) {
  let url;
  try { url = new URL(raw); } catch { return `not a URL: ${raw}`; }
  const host = url.hostname.toLowerCase();
  if (url.protocol !== 'https:') return `${url.protocol} is not https`;
  if (url.username || url.password) return 'URL carries user info';
  if (url.port) return `URL names port ${url.port}`;
  if (!ALLOWED_HOSTS.includes(host) && !host.endsWith(ALLOWED_SUFFIX)) return `host ${host} is not one of the generator's image hosts`;
  return null;
}

export function checkPrompt(prompt, banned) {
  const style = prompt.match(STYLE_PHRASE) || prompt.match(STYLE_BYLINE);
  if (style) return `prompt names a style source, artist or brand ("${style[0]}")`;
  for (const t of banned)
    if (new RegExp('(^|[^a-z0-9])' + t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '($|[^a-z0-9])', 'i').test(prompt)) return `banned term "${t}" in the prompt`;
  return null;
}

export function checkImage(type, buf, maxBytes) {
  if (!TYPES[type]) return `content-type ${type || '(none)'} is not png, jpeg or webp`;
  if (buf.length > maxBytes) return `image over ${maxBytes} bytes`;
  if (!TYPES[type].every((b, i) => buf[i] === b)) return `bytes are not a ${type} file`;
  return null;
}
