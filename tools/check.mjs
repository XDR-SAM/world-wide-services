import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { spawnSync } from 'node:child_process';

const root = new URL('../', import.meta.url);
const pathFor = (relative) => new URL(relative, root);
const read = (path) => readFileSync(pathFor(path), 'utf8');
const routes = JSON.parse(read('assets/routes.json'));
const assets = JSON.parse(read('assets/inventory.json'));
const artwork = JSON.parse(read('verification/visual-checks.json'));
const deployedOrigin = 'https://worldwideservice.eu';

for (const script of ['server.mjs', 'javascript/local-preview.js', 'tools/standalone-runtime.js']) {
  const syntax = spawnSync(process.execPath, ['--check', script], { cwd: root, encoding: 'utf8' });
  assert.equal(syntax.status, 0, `${script}\n${syntax.stderr}`);
}

let totalBytes = 0;
let assetsStored = 0;
const missingAssets = [];

for (const [url, item] of Object.entries(assets)) {
  if (!item.file) {
    missingAssets.push([url, item.status]);
    continue;
  }
  assert.equal(statSync(pathFor(item.file)).size, item.size, url);
  assetsStored += 1;
  totalBytes += item.size;
}

const sitemap = read(assets[`${deployedOrigin}/sitemap.xml`].file);
const listed = new Set();
for (const match of sitemap.matchAll(/<loc>(.*?)<\/loc>|href="(https:[^"]+)"/g)) {
  const route = new URL(match[1] || match[2]).pathname.replace(/\/+$/, '') || '/';
  listed.add(route);
  assert.ok(routes[route], `Missing sitemap route ${route}`);
}

let publicPages = 0;
let notFoundPages = 0;
for (const [route, item] of Object.entries(routes)) {
  assert.ok([200, 301, 302, 307, 308, 404].includes(item.status), `Unexpected ${item.status} for ${route}`);
  if (item.status === 200) {
    const markup = read(item.html);
    assert.match(markup, /<!DOCTYPE html>|<!doctype html>/, route);
    assert.match(markup, /<title>[^<]+<\/title>/, route);
    for (const [, asset] of markup.matchAll(/(?:href|src)="(\/_next\/static\/[^"?]+\.(?:css|js|woff2))/g)) {
      assert.ok(assets[`${deployedOrigin}${asset}`]?.file, `${route} missing ${asset}`);
    }
    assert.match(gunzipSync(readFileSync(pathFor(item.rsc))).subarray(0, 180).toString('utf8'), /^\d+:/, route);
    publicPages += 1;
  } else if (item.status === 404) {
    assert.match(read(item.html), /<!DOCTYPE html>|<!doctype html>/, route);
    notFoundPages += 1;
  }
}

assert.equal(read('index.html'), read('html/index.html'));
assert.match(read('preview.html'), /id="preview-assets"/);
for (const [, report] of Object.entries(artwork)) {
  assert.deepEqual(report.local.errors, []);
  assert.deepEqual(report.local.httpErrors, {});
  for (const frame of report.frames) {
    assert.ok(statSync(pathFor(`verification/${frame.live}`)).size);
    assert.ok(statSync(pathFor(`verification/${frame.local}`)).size);
  }
}

console.log(`${publicPages} public pages, ${notFoundPages} original 404 pages, ${listed.size} sitemap URLs checked.`);
console.log(`${assetsStored} assets checked (${Math.round(totalBytes / 1024 ** 2)} MiB).`);
console.log(`${missingAssets.length} source asset references did not return usable files.`);
