import { createServer } from 'node:http';
import { createReadStream, readFileSync } from 'node:fs';
import { extname } from 'node:path';
import { createGunzip } from 'node:zlib';

const original = 'https://worldwideservice.eu';
const localFile = (path) => new URL(path, import.meta.url);
const readJson = (path) => JSON.parse(readFileSync(localFile(path), 'utf8'));
const routes = readJson('./assets/routes.json');
const inventory = readJson('./assets/inventory.json');
const locales = new Set(['en', 'fr', 'uk', 'ar', 'tl']);
const host = '127.0.0.1';
const port = Number(process.env.PORT || 4174);
const streams = 'customer-e9jk1s2zclj8jphi.cloudflarestream.com';
const localAdapter = '<script src="/_local/preview.js"></script>';
const documentCache = new Map();
const mirrorPaths = new Map();
const csp = [
  "default-src 'self' data: blob:",
  "script-src 'self' 'unsafe-inline' blob:",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self' blob:",
  "media-src 'self' blob: data:",
  "worker-src 'self' blob:",
  'frame-src https://www.google.com https://maps.google.com https://www.youtube.com https://www.youtube-nocookie.com',
  "form-action 'none'",
  "base-uri 'self'",
  "object-src 'none'",
].join('; ');

for (const [url, item] of Object.entries(inventory)) {
  if (!item.file || url.startsWith(`${original}/`)) continue;
  const remote = new URL(url);
  if (remote.hostname === streams || !remote.search) {
    mirrorPaths.set(`${remote.origin}${remote.pathname}`, item);
  }
}

function send(request, response, status, headers, body) {
  response.writeHead(status, headers);
  response.end(request.method === 'HEAD' ? undefined : body);
}

function pipeFile(file, response, options, transform) {
  const stream = createReadStream(file, options);
  stream.on('error', (error) => response.destroy(error));
  if (transform) {
    transform.on('error', (error) => response.destroy(error));
    stream.pipe(transform).pipe(response);
  } else {
    stream.pipe(response);
  }
}

function sendFile(request, response, item, headers = {}) {
  const length = item.size;
  const type = item.type || 'application/octet-stream';
  const file = localFile(item.file);
  const standard = {
    'Content-Type': type,
    'Accept-Ranges': 'bytes',
    'Cache-Control': 'public, max-age=3600',
    ...headers,
  };
  const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.range || '');
  if (range && length && (range[1] || range[2])) {
    const start = range[1] ? Number(range[1]) : Math.max(0, length - Number(range[2]));
    const end = range[1] && range[2] ? Math.min(length - 1, Number(range[2])) : length - 1;
    if (start >= length || start > end) {
      send(request, response, 416, { 'Content-Range': `bytes */${length}` });
      return;
    }
    response.writeHead(206, {
      ...standard,
      'Content-Range': `bytes ${start}-${end}/${length}`,
      'Content-Length': end - start + 1,
    });
    if (request.method === 'HEAD') response.end();
    else pipeFile(file, response, { start, end });
    return;
  }
  if (length) standard['Content-Length'] = length;
  response.writeHead(200, standard);
  if (request.method === 'HEAD') response.end();
  else pipeFile(file, response);
}

function assetKey(url) {
  if (url.pathname !== '/_next/image') return `${original}${url.pathname}`;
  const parameters = ['url', 'w', 'q'].map((key) => `${key}=${encodeURIComponent(url.searchParams.get(key) || '')}`);
  return `${original}/_next/image?${parameters.join('&')}`;
}

function respondWithAsset(request, response, url) {
  if (url.pathname.startsWith('/_mirror/')) {
    const remote = `https://${url.pathname.slice('/_mirror/'.length)}${url.search}`;
    const key = new URL(remote);
    const item = inventory[remote] || mirrorPaths.get(`${key.origin}${key.pathname}`);
    if (!item?.file) return false;
    if (/\.(css|html|json|m3u8)$/.test(extname(item.file)) && key.hostname !== 'fonts.gstatic.com') {
      let body = readFileSync(localFile(item.file), 'utf8');
      body = body.replaceAll(`https://${key.hostname}/`, `/_mirror/${key.hostname}/`);
      if (key.hostname === 'fonts.googleapis.com') {
        body = body.replaceAll('https://fonts.gstatic.com/', '/_mirror/fonts.gstatic.com/');
      }
      send(request, response, 200, { 'Content-Type': item.type }, body);
      return true;
    }
    sendFile(request, response, item);
    return true;
  }
  let item = inventory[assetKey(url)];
  if (!item?.file && url.pathname === '/_next/image') {
    const input = url.searchParams.get('url');
    if (input?.startsWith('/') && !input.startsWith('//')) item = inventory[`${original}${input}`];
    else if (input?.startsWith('https://')) item = inventory[input];
  }
  if (!item?.file) return false;
  sendFile(request, response, item);
  return true;
}

function documentFor(path) {
  if (!documentCache.has(path)) {
    const html = readFileSync(localFile(path), 'utf8');
    documentCache.set(path, html.replace(/<head>/i, `<head>${localAdapter}`));
    if (documentCache.size > 25) documentCache.delete(documentCache.keys().next().value);
  }
  return documentCache.get(path);
}

function showRoute(request, response, pathname, item) {
  const headers = {
    'Cache-Control': 'no-store',
    'Vary': 'rsc, next-router-state-tree, next-router-prefetch, next-router-segment-prefetch',
  };
  if (item.redirect) {
    const target = new URL(item.redirect, original);
    const location = target.origin === original ? `${target.pathname}${target.search}${target.hash}` : target.href;
    send(request, response, item.status, { Location: location });
    return;
  }
  const firstSegment = pathname.split('/')[1];
  const locale = locales.has(firstSegment) ? firstSegment : 'en';
  headers['Set-Cookie'] = `NEXT_LOCALE=${locale}; Path=/; SameSite=Lax`;
  if (item.rsc && request.headers.rsc === '1') {
    // Segment prefetch expects a different Flight envelope. Use the original
    // document and full-route payload for visits and client navigation.
    if (request.headers['next-router-segment-prefetch']) {
      send(request, response, 204, headers);
      return;
    }
    const compressed = /\bgzip\b/.test(request.headers['accept-encoding'] || '');
    headers['Content-Type'] = 'text/x-component; charset=utf-8';
    if (compressed) headers['Content-Encoding'] = 'gzip';
    response.writeHead(200, headers);
    if (request.method === 'HEAD') response.end();
    else pipeFile(localFile(item.rsc), response, undefined, compressed ? undefined : createGunzip());
    return;
  }
  const file = item.html || routes['/404']?.html;
  headers['Content-Type'] = 'text/html; charset=utf-8';
  headers['Content-Security-Policy'] = csp;
  headers['Referrer-Policy'] = 'no-referrer';
  if (!file) {
    send(request, response, 404, headers, 'Page not found');
    return;
  }
  send(request, response, item.status, headers, documentFor(file));
}

const server = createServer((request, response) => {
  let url;
  try {
    url = new URL(request.url, `http://${host}:${port}`);
  } catch {
    send(request, response, 400, {}, 'Invalid URL');
    return;
  }
  if (!['GET', 'HEAD'].includes(request.method)) {
    request.resume();
    send(request, response, 405, { 'Content-Type': 'application/json', Allow: 'GET, HEAD' },
      JSON.stringify({ error: 'Submissions are disabled in the local preview.' }));
    return;
  }
  if (url.pathname === '/_local/preview.js') {
    sendFile(request, response, { file: 'javascript/local-preview.js', type: 'text/javascript; charset=utf-8' });
    return;
  }
  if (url.pathname === '/preview.html') {
    sendFile(request, response, { file: 'preview.html', type: 'text/html; charset=utf-8' });
    return;
  }
  const path = url.pathname.replace(/\/+$/, '') || '/';
  const route = path === '/index.html' || path === '/en' ? '/' : path.replace(/^\/en(?=\/)/, '');
  try {
    if (routes[route]) showRoute(request, response, route, routes[route]);
    else if (!respondWithAsset(request, response, url)) showRoute(request, response, route, { status: 404 });
  } catch (error) {
    console.error(`Could not serve ${url.pathname}: ${error.message}`);
    if (!response.headersSent) send(request, response, 500, {}, 'Archive entry unavailable');
    else response.end();
  }
});

server.listen(port, host, () => console.log(`World Wide Services archive · http://${host}:${port}`));
