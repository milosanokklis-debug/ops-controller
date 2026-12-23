// The functions capture.mjs runs inside a captured page, in an isolated world so the page's own scripts cannot replace
// what they call. They are sent as source text: each stands alone and uses nothing from this module.

// Is this a bot check, or a page with nothing on it?
export function pageState() {
  const text = document.body?.innerText.trim() ?? '';
  const challenge = document.querySelector('#challenge-form,#challenge-running,#cf-challenge-running,#px-captcha,#sec-if-cpt-container,script[src*="/challenge-platform/h/"][src*="orchestrate"],iframe[src*="geo.captcha-delivery.com"]');
  const title = /^(just a moment|attention required|access denied|are you (a )?(robot|human)|robot check|verify(ing)? you are|security check|one more step|pardon our interruption|vercel security checkpoint)/i.test(document.title.trim());
  return {
    bot: title || !!challenge && text.length < 1500,
    empty: text.length < 20 && !document.querySelector('img,svg,canvas,video,picture'),
  };
}

// Reject the cookie banner, else hide it. Never accepts. 'rejected', 'hidden' or 'none'.
export async function dismissBanner() {
  const REJECT = /^(reject|decline|deny|refuse|disagree|opt out|(use |allow )?(only )?(strictly )?(necessary|essential|required)|continue without|no,? thanks|(alle )?ablehnen|nur notwendige|tout refuser|refuser|continuer sans|rechazar|rifiuta|weiger|alles weigeren|avvisa|recusar)/i;
  const MIXED = /accept|allow all|marketing|analytic|\band\b|&|\+/i;
  const COOKIE = /cookie|consent|gdpr|datenschutz|privacy (choices|preferences|settings)/i;
  const KNOWN = '#onetrust-consent-sdk,#CybotCookiebotDialog,#CybotCookiebotDialogBodyUnderlay,#usercentrics-root,#usercentrics-cmp-ui,#didomi-host,#truste-consent-track,.truste_overlay,.truste_box_overlay,.fc-consent-root,.cc-window,.osano-cm-window,#cookiescript_injected,#iubenda-cs-banner,.qc-cmp2-container,[id^="sp_message_container"],#hs-eu-cookie-confirmation';
  const all = root => [...root.querySelectorAll('*')].flatMap(e => [e, ...(e.shadowRoot ? all(e.shadowRoot) : [])]);
  const inside = e => [...all(e), ...(e.shadowRoot ? all(e.shadowRoot) : [])];
  const visible = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
  const words = e => (e.innerText || e.shadowRoot?.textContent || '').slice(0, 4000);
  const label = e => (e.innerText || e.value || '').trim();
  const ACCEPT = /^(accept|allow|agree|i (accept|agree)|got it|ok(ay)?\b|understood|(alle )?akzeptieren|tout accepter|accepter|aceptar|accetta|accepteren)/i;
  const short = t => t.length < 3500 && COOKIE.test(t);
  // In the page flow: the box around an accept or reject button, up to the outermost one named for cookies, else the
  // smallest one whose own text (not its buttons and links) mentions them. Never one that could be a page wrapper.
  const inFlow = floating => all(document).flatMap(b => {
    if (!b.matches('button,[role=button],input[type=button],input[type=submit]') || !visible(b) || !(REJECT.test(label(b)) || ACCEPT.test(label(b)))) return [];
    const chain = [];
    for (let e = b.parentElement; e && e !== document.body && e !== document.documentElement; e = e.parentElement) {
      if (e.matches('main,article,header,nav,footer') || e.querySelector('main,h1,nav,footer') || words(e).length >= 3500) break;
      chain.push(e);
    }
    const named = e => /cookie|consent/i.test(`${e.id} ${e.getAttribute('class')} ${e.getAttribute('aria-label')}`);
    const prose = e => [...e.querySelectorAll('a,button,[role=button]')].reduce((t, c) => t.replace(label(c), ''), words(e));
    const box = chain.findLast(e => named(e) && short(words(e))) ?? chain.find(e => COOKIE.test(prose(e)));
    if (!box || !visible(box) || box.closest('main,article') && !named(box)) return [];
    return floating.some(f => f.contains(box) || box.contains(f)) ? [] : [box];
  });
  const banners = () => {
    const known = [...document.querySelectorAll(KNOWN)].filter(e => visible(e) || inside(e).some(visible));
    const floating = all(document).filter(e => {
      if (e === document.body || e === document.documentElement || !visible(e)) return false;
      if (!['fixed', 'sticky'].includes(getComputedStyle(e).position) && !e.matches('dialog[open],[role=dialog],[role=alertdialog]')) return false;
      return short(words(e)) && !e.querySelector('main,h1');
    });
    const over = [...new Set([...known, ...floating])];
    return { over, flow: [...new Set(inFlow(over))] };
  };
  const { over, flow } = banners();
  if (!over.length && !flow.length) return 'none';
  // A reject button in a form or a link is not clicked in the page flow: it could leave the page.
  const button = [...over, ...flow].flatMap(b => inside(b)
    .filter(e => !(flow.includes(b) && (e.form || e.closest('form,a')))))
    .find(e => e.matches('button,[role=button],input[type=button]') && visible(e) && REJECT.test(label(e)) && !MIXED.test(label(e)));
  if (button) { button.click(); await new Promise(r => setTimeout(r, 800)); }
  const now = banners();
  const left = [...now.over, ...now.flow];
  const confirmations = flow.filter(visible); // without their buttons now, so banners() no longer finds them
  const gone = [...new Set([...left, ...confirmations])];
  for (const e of gone) e.style.setProperty('display', 'none', 'important');
  for (const e of [document.documentElement, document.body]) if (gone.length && getComputedStyle(e).overflowY === 'hidden') e.style.setProperty('overflow', 'visible', 'important');
  return button && !left.length ? 'rejected' : 'hidden';
}

// Scroll down once so lazy images load, then back to the top.
export async function scrollOnce(maxHeight) {
  const pause = ms => new Promise(r => setTimeout(r, ms));
  for (let y = 0; y < Math.min(document.documentElement.scrollHeight, maxHeight); y += Math.round(innerHeight * 0.8)) {
    window.scrollTo({ top: y, behavior: 'instant' });
    await pause(150);
  }
  const near = [...document.images].filter(i => i.getBoundingClientRect().top + scrollY < maxHeight && !i.complete);
  await Promise.race([Promise.all(near.map(i => new Promise(r => { i.onload = i.onerror = r; }))), pause(4000)]);
  window.scrollTo({ top: 0, behavior: 'instant' });
  await pause(600);
  return document.documentElement.scrollHeight;
}

// Measurements only: tags, sizes, counts and computed styles. capture.mjs filters every value again.
export function measure() {
  const TAGS = 'header,nav,main,section,article,aside,footer,h1,h2,h3,form,table,figure,video,canvas,dialog,[role]';
  const ctx = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const hexes = new Map();
  const hex = css => {
    if (!hexes.has(css)) {
      ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = '#000'; ctx.fillStyle = css; ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
      hexes.set(css, a < 128 ? null : '#' + [r, g, b].map(n => n.toString(16).padStart(2, '0')).join(''));
    }
    return hexes.get(css);
  };
  const tally = () => new Map();
  const add = (m, k, n = 1) => { if (k !== null && k !== '' && k !== 0) m.set(k, (m.get(k) ?? 0) + n); };
  const top = (m, n) => [...m].sort((a, b) => b[1] - a[1]).slice(0, n);
  const text = tally(), background = tally(), border = tally(), fonts = tally(), sizes = tally(), weights = tally(), spacing = tally(), radius = tally();
  const px = v => Math.round(parseFloat(v) || 0);
  const blocks = [];
  const wide = r => r.width >= innerWidth * 0.9 && r.height >= 160 && r.height < document.documentElement.scrollHeight * 0.8;
  const visit = (e, depth) => {
    if (blocks.length >= 150 || depth > 60) return;
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    if (s.display === 'none' || s.visibility === 'hidden') return;
    const area = Math.round(r.width * r.height / 1000);
    const own = [...e.childNodes].filter(n => n.nodeType === 3).reduce((n, t) => n + t.data.trim().length, 0);
    if (own) { add(text, hex(s.color), own); add(fonts, s.fontFamily.split(',')[0], own); add(sizes, px(s.fontSize), own); add(weights, px(s.fontWeight), own); }
    if (area > 0) add(background, hex(s.backgroundColor), area);
    if (px(s.borderTopWidth) || px(s.borderBottomWidth)) add(border, hex(px(s.borderTopWidth) ? s.borderTopColor : s.borderBottomColor));
    for (const v of [s.paddingTop, s.paddingLeft, s.marginTop, s.marginBottom, s.rowGap, s.columnGap]) add(spacing, Math.max(0, px(v)));
    if (own || area) add(radius, px(s.borderTopLeftRadius));
    if (area > 0 && (e.matches(TAGS) || e.tagName === 'DIV' && wide(r))) {
      blocks.push({ tag: e.tagName.toLowerCase(), role: e.getAttribute('role'), depth, x: r.x, y: r.y + scrollY, w: r.width, h: r.height,
        children: e.children.length, columns: s.display === 'grid' ? s.gridTemplateColumns.split(' ').length : 0,
        text_length: (e.textContent || '').trim().length, font_size: px(s.fontSize), background: hex(s.backgroundColor) });
    }
    for (const c of e.children) visit(c, depth + 1);
  };
  visit(document.body, 0);
  const images = [...document.images];
  return { height: document.documentElement.scrollHeight, blocks, colors: { text: top(text, 10), background: top(background, 10), border: top(border, 6) },
    fonts: top(fonts, 6), font_sizes: top(sizes, 12), font_weights: top(weights, 6), spacing: top(spacing, 14), radius: top(radius, 6),
    images: { total: images.length, loaded: images.filter(i => i.complete && i.naturalWidth > 0).length },
    links: document.querySelectorAll('a').length, buttons: document.querySelectorAll('button,[role=button]').length };
}
