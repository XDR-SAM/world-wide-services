"""Download public CSS, frontend bundles, fonts, images, documents and media."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit
import gzip
import json
import re

from lxml import html

from capture import ASSET_EXT, CACHE, ORIGIN, ROOT, fetch, is_internal, say, write_json


ASSET_STRING = re.compile(r'''["'`]((?:https?://|/|(?:\.\.?/)+)[^"'`<>\s\\]{1,1400})["'`]''', re.I)
CSS_URL = re.compile(r'''url\(\s*["']?([^"'()\s]+)["']?\s*\)''', re.I)
STATIC_CHUNK = re.compile(r'''["'](static/(?:chunks|media)/[^"'\s]+)["']''')
FEED_PATH = re.compile(r'''["'](feed/[^"'\s]+\.(?:avif|gif|jpe?g|mp4|png|svg|webm|webp))["']''', re.I)
SOCIAL = 'cdn.trustindex.io'
PUBLIC_ASSET_HOSTS = {SOCIAL, 'trustindex.s3.amazonaws.com', 'fonts.googleapis.com', 'fonts.gstatic.com',
                      'images.unsplash.com', 'i.ytimg.com', 'img.youtube.com', 'lh3.googleusercontent.com'}
PUBLIC_STREAM = 'customer-e9jk1s2zclj8jphi.cloudflarestream.com'
APP_FIRST_PATH = {'images', 'img', 'logo', 'logos', 'flags', 'videos', 'video', 'uploads', 'files', 'icons',
                  'downloads', 'fonts', 'documents', 'media', 'photos', 'assets'}
ORIGIN_HOST = urlsplit(ORIGIN).netloc
ACCEPT_IMAGE = 'Accept: image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8'
MIME_BY_FORMAT = {'image/avif': '.avif', 'image/webp': '.webp', 'image/jpeg': '.jpg', 'image/png': '.png',
                  'image/svg+xml': '.svg', 'image/gif': '.gif', 'text/css': '.css', 'text/html': '.html',
                  'application/json': '.json', 'video/mp4': '.mp4', 'video/mp2t': '.ts',
                  'application/vnd.apple.mpegurl': '.m3u8', 'application/x-mpegurl': '.m3u8'}


def normalized(url):
    parts = urlsplit(url)
    path = quote(parts.path, safe='/!$&\'()*+,;=:@%~')
    if is_internal(url):
        if parts.path == '/_next/image':
            options = dict(parse_qsl(parts.query))
            params = [(key, options[key]) for key in ('url', 'w', 'q') if key in options]
            if len(params) != 3 or not options['w'].isdigit() or not options['q'].isdigit():
                return None
            return ORIGIN + '/_next/image?' + urlencode(params, quote_via=quote)
        return ORIGIN + (path or '/')
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, ''))


def eligible(url, allow_known=False):
    parts = urlsplit(url)
    if parts.scheme not in {'http', 'https'} or not parts.hostname or '{' in url or '%7B' in url or '$' in url:
        return False
    if is_internal(url):
        if parts.path == '/_next/image':
            return bool(normalized(url))
        if parts.path.startswith(('/api/', '/cdn-cgi/', '/_vercel/')):
            return False
        return bool(ASSET_EXT.search(parts.path)) or parts.path in {'/robots.txt', '/llms.txt', '/llms-full.txt', '/sitemap.xml'}
    if parts.hostname == PUBLIC_STREAM:
        return any(section in parts.path for section in ('/thumbnails/', '/manifest/', '/video/', '/audio/', '/captions/'))
    if parts.hostname == SOCIAL:
        return not parts.path.startswith(('/api/', '/feed-proxy/')) and (
            bool(ASSET_EXT.search(parts.path)) or parts.path.endswith('.html') or
            allow_known and parts.path.startswith(('/assets/', '/feed/', '/widgets/', '/companies/')))
    return parts.hostname in PUBLIC_ASSET_HOSTS or parts.hostname.endswith(('.r2.dev', '.supabase.co')) and (
        '/storage/v1/object/public/' in parts.path or bool(ASSET_EXT.search(parts.path)))


def candidate(raw, base, result, allow_known=False):
    if raw and not raw.startswith(('data:', 'blob:', '#', 'javascript:', 'mailto:', 'tel:')):
        try:
            if re.search(r'%[a-f0-9]{2}', raw, re.I) or not raw.isascii():
                raw = quote(raw, safe=':/?#[]@!$&\'()*+,;=%~')
            url = urljoin(base, raw)
            if eligible(url, allow_known):
                normalized_url = normalized(url)
                if normalized_url:
                    result.add(normalized_url)
                parts = urlsplit(url)
                if parts.path == '/_next/image':
                    candidate(dict(parse_qsl(parts.query)).get('url'), base, result)
        except ValueError:
            pass


def scan_strings(content, base, result):
    unescaped = content.replace('\\/', '/').replace('\\u0026', '&')
    for match in ASSET_STRING.finditer(unescaped):
        raw = match[1].replace('&amp;', '&')
        if raw.startswith('/') and not raw.startswith(('//', '/_next/', '/hero-')):
            parts = raw.lstrip('/').split('/')
            if len(parts) > 1 and parts[0] not in APP_FIRST_PATH:
                continue
        candidate(raw, base, result)
    for raw in CSS_URL.findall(content):
        candidate(raw, base, result, allow_known=True)
    for rel in STATIC_CHUNK.findall(content):
        candidate('/_next/' + rel, ORIGIN, result)
    if urlsplit(base).hostname == SOCIAL:
        for rel in FEED_PATH.findall(unescaped):
            candidate('/' + rel, base, result)


def scan_html(content, base, result):
    soup = html.document_fromstring(content, parser=html.HTMLParser(encoding='utf-8'))
    for node in soup.iter('*'):
        for attr in ('src', 'poster', 'data-src', 'background', 'href', 'content', 'data'):
            raw = node.get(attr)
            if raw and (attr != 'content' or raw.startswith(('https://', '/'))):
                candidate(raw, base, result)
        for attr in ('srcset', 'imagesrcset', 'data-srcset'):
            raw = node.get(attr) or ''
            if not raw.startswith('data:'):
                for entry in raw.split(','):
                    if entry.strip():
                        candidate(entry.strip().split()[0], base, result)
        style = node.get('style') or ''
        for raw in CSS_URL.findall(style):
            candidate(raw, base, result, allow_known=True)
    scan_strings(content.decode('utf-8', errors='replace'), base, result)


def safe_part(raw):
    return re.sub(r'[^a-zA-Z0-9._~()-]', '_', raw).rstrip('.')[:124] or '_'


def storage_path(url, content_type):
    parts = urlsplit(url)
    names = [safe_part(unquote(part)) for part in parts.path.split('/') if part and part not in {'.', '..'}]
    mime = content_type.split(';')[0]
    suffix = MIME_BY_FORMAT.get(mime, '')
    if parts.path == '/_next/image':
        params = dict(parse_qsl(parts.query))
        original = params.get('url', '')
        stem = safe_part(Path(unquote(urlsplit(original).path)).stem)
        key = sha256(url.encode()).hexdigest()[:10]
        return Path('images', 'optimized', f'{stem}-{params.get("w", "")}-{key}{suffix or ".img"}')
    if not names:
        names = ['index' + suffix]
    if parts.netloc != ORIGIN_HOST:
        if parts.query:
            item = Path(names[-1])
            names[-1] = f'{item.stem}-{sha256(parts.query.encode()).hexdigest()[:10]}{item.suffix or suffix}'
        elif not Path(names[-1]).suffix and suffix:
            names[-1] += suffix
        bucket = ('videos' if parts.hostname == PUBLIC_STREAM and '/thumbnails/' not in parts.path else
                  'images' if mime.startswith('image/') else 'fonts' if mime.startswith('font/') else
                  'libraries' if parts.hostname == SOCIAL else 'assets')
        return Path(bucket, 'external', safe_part(parts.netloc), *names)
    extension = Path(names[-1]).suffix.lower()
    if extension in {'.js', '.mjs'}:
        bucket = 'javascript'
    elif extension == '.css':
        bucket = 'css'
    elif extension in {'.woff', '.woff2', '.otf', '.ttf'}:
        bucket = 'fonts'
    elif extension in {'.avif', '.bmp', '.gif', '.ico', '.jpg', '.jpeg', '.png', '.svg', '.webp'}:
        bucket = 'images'
    elif extension in {'.mp4', '.webm', '.m3u8', '.mp3', '.ogg', '.wav', '.vtt'}:
        bucket = 'videos'
    elif extension == '.pdf':
        bucket = 'documents'
    else:
        bucket = 'assets'
    if names[0] == bucket:
        names = names[1:]
    return Path(bucket, *names)


def download(url):
    temporary = CACHE / 'transfer' / sha256(url.encode()).hexdigest()
    args = [ACCEPT_IMAGE] if '/_next/image?' in url else []
    if urlsplit(url).hostname == 'fonts.googleapis.com':
        args.append('User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36')
    status, kind, _, _, error = fetch(url, temporary, *args, follow=True)
    if status != 200 or not temporary.exists():
        return url, {'status': status, **({'error': error} if error else {})}
    if 'text/html' in kind and urlsplit(url).hostname != SOCIAL:
        temporary.unlink()
        return url, {'status': status, 'type': kind}
    try:
        relative = storage_path(url, kind)
        local = ROOT / relative
        local.parent.mkdir(parents=True, exist_ok=True)
        data = temporary.read_bytes() if local.exists() else None
        if data is not None and data != local.read_bytes():
            relative = relative.with_name(f'{relative.stem}-{sha256(url.encode()).hexdigest()[:10]}{relative.suffix}')
            local = ROOT / relative
        temporary.replace(local)
        return url, {'file': relative.as_posix(), 'size': local.stat().st_size, 'status': 200, 'type': kind}
    finally:
        temporary.unlink(missing_ok=True)


def scrape_local(url, meta, result):
    if 'file' not in meta:
        return
    file = ROOT / meta['file']
    ext = file.suffix.lower()
    if ext not in {'.css', '.js', '.mjs', '.json', '.html', '.m3u8'}:
        return
    content = file.read_text(encoding='utf-8', errors='replace')
    if ext == '.html':
        scan_html(content.encode(), url, result)
    else:
        scan_strings(content, url, result)
    if ext == '.m3u8':
        for line in content.splitlines():
            if line.strip() and not line.startswith('#'):
                candidate(line.strip(), url, result, allow_known=True)
            for uri in re.findall(r'URI="([^\"]+)"', line):
                candidate(uri, url, result, allow_known=True)


def scan_page(item):
    route, meta = item
    result = set()
    if 'html' in meta:
        scan_html((ROOT / meta['html']).read_bytes(), ORIGIN + route, result)
    if 'rsc' in meta:
        scan_strings(gzip.decompress((ROOT / meta['rsc']).read_bytes()).decode('utf-8', errors='replace'), ORIGIN + route, result)
    return result


def extra_seeds(result):
    for route in ('/sitemap.xml', '/robots.txt', '/llms.txt', '/llms-full.txt'):
        candidate(route, ORIGIN, result)
    probes = CACHE / 'browser-requests.json'
    if probes.exists():
        for probe in json.loads(probes.read_text(encoding='utf-8')).values():
            for url, info in probe['responses'].items():
                if info['status'] in {200, 206, 304} and info['method'] == 'GET' and '_rsc=' not in url:
                    candidate(url, ORIGIN, result, allow_known=True)
    more = CACHE / 'asset-seeds.txt'
    if more.exists():
        for line in more.read_text(encoding='utf-8').splitlines():
            candidate(line.strip(), ORIGIN, result, allow_known=True)


def collect():
    file = ROOT / 'assets' / 'inventory.json'
    routes = json.loads((ROOT / 'assets/routes.json').read_text(encoding='utf-8'))
    records = json.loads(file.read_text(encoding='utf-8')) if file.exists() else {}
    result = set()
    extra_seeds(result)
    with ThreadPoolExecutor(max_workers=12) as pool:
        for count, urls in enumerate(pool.map(scan_page, routes.items()), 1):
            result.update(urls)
            if count % 100 == 0:
                say(f'Parsed {count} route documents; {len(result)} asset URLs')
        for url, item in records.items():
            scrape_local(url, item, result)
        records = {url: item for url, item in records.items() if item.get('file') or url in result}
        video_ids = {urlsplit(url).path.split('/')[1] for url in result if urlsplit(url).hostname == PUBLIC_STREAM
                     and '/thumbnails/' in url}
        for video_id in video_ids:
            candidate(f'https://{PUBLIC_STREAM}/{video_id}/manifest/video.m3u8', ORIGIN, result, allow_known=True)
        pending = result - {url for url, data in records.items() if data['status'] != 0}
        while pending:
            say('Downloading', len(pending), 'asset URLs')
            for count, (url, info) in enumerate(pool.map(download, sorted(pending)), 1):
                records[url] = info
                scrape_local(url, info, result)
                if count % 100 == 0:
                    write_json(file, records)
                    say(f'Saved {count} of {len(pending)}; totals:', dict(Counter(v['status'] for v in records.values())))
            write_json(file, records)
            pending = result - records.keys()
    say('Asset totals:', dict(Counter(v['status'] for v in records.values())), 'bytes:', sum(v.get('size', 0) for v in records.values()))


if __name__ == '__main__':
    collect()
