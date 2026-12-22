// The network guard of capture.mjs: a loopback HTTP proxy that every Chrome request goes through. For each request,
// redirect and WebSocket it resolves the host itself, refuses anything that is not a public address on port 80 or 443,
// and connects to the very address it checked, so a name that changes its answer cannot slip past.
import http from 'node:http';
import net from 'node:net';
import { lookup as dnsLookup } from 'node:dns/promises';
import { networkInterfaces } from 'node:os';

export class Refused extends Error {}

const special4 = new net.BlockList();
for (const [a, n] of [['0.0.0.0', 8], ['10.0.0.0', 8], ['100.64.0.0', 10], ['127.0.0.0', 8], ['169.254.0.0', 16],
  ['172.16.0.0', 12], ['192.0.0.0', 24], ['192.0.2.0', 24], ['192.88.99.0', 24], ['192.168.0.0', 16], ['198.18.0.0', 15],
  ['198.51.100.0', 24], ['203.0.113.0', 24], ['224.0.0.0', 4], ['240.0.0.0', 4]]) special4.addSubnet(a, n, 'ipv4');
const global6 = new net.BlockList();
global6.addSubnet('2000::', 3, 'ipv6');
const special6 = new net.BlockList();
for (const [a, n] of [['2001::', 23], ['2001:db8::', 32], ['2002::', 16], ['3fff::', 20]]) special6.addSubnet(a, n, 'ipv6');
for (const { address, family } of Object.values(networkInterfaces()).flat()) {
  if (family === 'IPv4') special4.addAddress(address, 'ipv4');
  else if (global6.check(address, 'ipv6')) special6.addSubnet(address, 64, 'ipv6');
}

export function isPublic(address) {
  if (net.isIPv4(address)) return !special4.check(address, 'ipv4');
  return net.isIPv6(address) && global6.check(address, 'ipv6') && !special6.check(address, 'ipv6');
}

// Where a request to host:port may connect; throws Refused.
export async function publicRoute(host, port, lookup = h => dnsLookup(h, { all: true })) {
  if (port !== 80 && port !== 443) throw new Refused(`refused: port ${port} (only 80 and 443)`);
  const found = net.isIP(host) ? [host] : (await lookup(host)).map(a => a.address);
  if (!found.length || !found.every(isPublic)) throw new Refused('refused: not a public address');
  return { address: found.find(a => net.isIPv4(a)) ?? found[0], port };
}

export const hostPort = u => ({ host: u.hostname.replace(/^\[|\]$/g, ''), port: Number(u.port || (u.protocol === 'https:' ? 443 : 80)) });

const HOP = ['proxy-connection', 'proxy-authorization', 'connection', 'keep-alive', 'upgrade', 'te', 'trailer', 'transfer-encoding'];

// Starts the proxy. refused: the hosts it turned away. onLimit is called once when more than maxBytes came in.
export async function startGuard({ route, maxBytes, onLimit }) {
  const sockets = new Set(), refused = new Set();
  let bytes = 0;
  const track = s => {
    sockets.add(s);
    s.on('error', () => s.destroy());
    s.on('close', () => sockets.delete(s));
    return s;
  };
  const count = chunk => {
    if (bytes <= maxBytes && (bytes += chunk.length) > maxBytes) { for (const s of sockets) s.destroy(); onLimit(); }
  };
  const allowed = async (url, client) => {
    const { host, port } = hostPort(url);
    try { return await route(host, port); } catch (e) {
      if (e instanceof Refused) refused.add(host);
      client.destroy();
      return null;
    }
  };
  const server = http.createServer(async (req, res) => {
    let url;
    try { url = new URL(req.url); } catch { return req.socket.destroy(); }
    const to = url.protocol === 'http:' && await allowed(url, req.socket);
    if (!to) return req.socket.destroy();
    const headers = { ...req.headers, host: url.host };
    for (const h of HOP) delete headers[h];
    const up = http.request({ host: to.address, port: to.port, method: req.method, path: url.pathname + url.search, headers, agent: false }, r => {
      const back = { ...r.headers };
      for (const h of HOP) delete back[h];
      try { res.writeHead(r.statusCode, back); } catch { return res.destroy(); }
      r.on('data', count);
      r.on('error', () => res.destroy());
      r.pipe(res);
    });
    up.on('socket', track);
    up.on('error', () => res.destroy());
    res.on('close', () => up.destroy());
    req.pipe(up);
  });
  server.on('connection', track);
  server.on('connect', async (req, client, head) => {
    let url;
    try { url = new URL(`http://${req.url}`); } catch { return client.destroy(); }
    const to = await allowed(url, client);
    if (!to || client.destroyed) return;
    const up = track(net.connect(to.port, to.address, () => {
      client.write('HTTP/1.1 200 Connection established\r\n\r\n');
      up.write(head);
      up.pipe(client);
      client.pipe(up);
    }));
    up.on('data', count);
    up.on('close', () => client.destroy());
    client.on('close', () => up.destroy());
  });
  await new Promise((ok, no) => { server.once('error', no); server.listen(0, '127.0.0.1', ok); });
  const close = () => { server.close(); for (const s of sockets) s.destroy(); };
  return { port: server.address().port, refused, close };
}
