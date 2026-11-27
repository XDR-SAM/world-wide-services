"""Capture the publicly served World Wide Services frontend into local buckets."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from collections import Counter
import gzip
import json
import re
import subprocess
import threading
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://worldwideservice.eu'
CACHE = ROOT / '.source'
LOCALES = {'fr', 'uk', 'ar', 'tl'}
PUBLIC_PORTAL = {'login', 'register', 'forgot-password'}
ASSET_EXT = re.compile(r'\.(?:avif|bmp|css|gif|ico|jpe?g|js|json|mjs|mp3|mp4|m3u8|ogg|otf|pdf|png|svg|ttf|vtt|wav|webm|webmanifest|webp|woff2?|zip)(?:$|[?#])', re.I)
REDIRECT_CODES = {301, 302, 303, 307, 308}
log_lock = threading.Lock()


def say(*items):
    with log_lock:
        print(*items, flush=True)


def write_json(file, value):
    file.write_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + '\n', encoding='utf-8')


def fetch(url, body, *headers, follow=False, save_statuses=(200,)):
    body.parent.mkdir(parents=True, exist_ok=True)
    partial = body.with_name(body.name + '.part')
    args = ['curl.exe', '-sS', '--compressed', '--connect-timeout', '14', '--max-time', '75',
            '-o', str(partial), '-w', '%{http_code}\n%{content_type}\n%{url_effective}\n%{redirect_url}']
    if follow:
        args += ['-L', '--max-redirs', '5']
    for header in headers:
        args += ['-H', header]
    result = subprocess.run([*args, '--', url], capture_output=True, text=True, encoding='utf-8', errors='replace')
    lines = result.stdout.split('\n')
    status = int(lines[0]) if len(lines) == 4 and lines[0].isdigit() else 0
    content_type, final, redirect = lines[1:] if len(lines) == 4 else ('', '', '')
    if not result.returncode and status in save_statuses and partial.exists():
        partial.replace(body)
    else:
        partial.unlink(missing_ok=True)
    return status, content_type, final, redirect, result.stderr.strip()


def route_path(url):
    return urlsplit(url).path.rstrip('/') or '/'


def is_internal(url):
    return urlsplit(url).hostname in {'worldwideservice.eu', 'www.worldwideservice.eu'}


def file_for_route(route, bucket, filename):
    parts = [part for part in route.split('/') if part]
    return ROOT / bucket / Path(*parts) / filename


def get_routes():
    sitemap = CACHE / 'sitemap.xml'
    if not sitemap.exists():
        result = fetch(ORIGIN + '/sitemap.xml', sitemap)
        if result[0] != 200:
            raise RuntimeError(result)
    root = ET.fromstring(sitemap.read_bytes())
    return {route_path(url) for item in root for url in [item.find('{*}loc').text, *(
        link.get('href') for link in item.findall('{*}link'))] if is_internal(url)}


def capture_page(route):
    html = file_for_route(route, 'html', 'index.html')
    flight = file_for_route(route, 'assets/next-data', 'route.rsc.gz')
    url = ORIGIN + route
    if not html.exists():
        status, kind, _, redirect, error = fetch(url, html, save_statuses=(200, 404))
        if status != 200:
            if status not in REDIRECT_CODES:
                say('Page unavailable', status, route, error)
            if status == 404 and html.exists() and 'text/html' in kind:
                return route, {'status': status, 'html': html.relative_to(ROOT).as_posix()}
            return route, {'status': status, 'redirect': redirect} if redirect else {'status': status}
        if 'text/html' not in kind:
            html.unlink()
            return route, {'status': status, 'type': kind}
    item = {'html': html.relative_to(ROOT).as_posix(), 'status': 200}
    if not flight.exists():
        raw_flight = flight.with_suffix('')
        status, kind, _, _, error = fetch(url, raw_flight, 'RSC: 1')
        if status == 200 and 'text/x-component' in kind:
            flight.write_bytes(gzip.compress(raw_flight.read_bytes(), compresslevel=6, mtime=0))
        elif status != 200:
            say('Flight unavailable', status, route, error)
        raw_flight.unlink(missing_ok=True)
    if flight.exists():
        item['rsc'] = flight.relative_to(ROOT).as_posix()
    return route, item


def linked_routes(path, route):
    soup = BeautifulSoup(path.read_bytes(), 'lxml', from_encoding='utf-8', parse_only=None)
    for tag in soup.find_all(['a', 'link'], href=True):
        if tag.name == 'link' and not tag.get('hreflang'):
            continue
        href = tag['href']
        if not href or href.startswith(('#', 'mailto:', 'tel:')):
            continue
        url = urljoin(ORIGIN + route, href)
        target = route_path(url)
        if not is_internal(url) or ASSET_EXT.search(target):
            continue
        parts = target.strip('/').split('/')
        if parts[0] in LOCALES or parts[0] == 'en':
            parts = parts[1:]
        if parts and (parts[0] in {'api', '_next', 'cdn-cgi'} or
                      (parts[0] == 'portal' and (len(parts) != 2 or parts[1] not in PUBLIC_PORTAL))):
            continue
        if urlsplit(url).query and target == route:
            continue
        yield target


def capture_pages():
    routes = get_routes()
    inventory = ROOT / 'assets' / 'routes.json'
    inventory.parent.mkdir(exist_ok=True)
    pages = json.loads(inventory.read_text(encoding='utf-8')) if inventory.exists() else {}
    public_entries = {'/404', *(f'/portal/{page}' for page in PUBLIC_PORTAL)}
    pending = (routes | public_entries | pages.keys()) - {route for route, meta in pages.items()
                                                   if meta['status'] not in {0, 404} or meta.get('html')}
    with ThreadPoolExecutor(max_workers=12) as pool:
        while pending:
            say('Capturing', len(pending), 'pages and Next.js payloads')
            for number, (route, meta) in enumerate(pool.map(capture_page, sorted(pending)), 1):
                pages[route] = meta
                if number % 25 == 0:
                    write_json(inventory, pages)
                    say('Saved', number, 'of', len(pending), '| totals', dict(Counter(v['status'] for v in pages.values())))
            write_json(inventory, pages)
            discovered = set()
            for route in pending:
                if pages[route].get('html'):
                    discovered.update(linked_routes(ROOT / pages[route]['html'], route))
            pending = discovered - pages.keys()
    say('Route status totals:', dict(Counter(item['status'] for item in pages.values())))


if __name__ == '__main__':
    capture_pages()
