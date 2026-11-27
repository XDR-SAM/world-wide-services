"""Export a self-contained homepage design preview for direct file opening."""

from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen
import json
import os
import re

from lxml import html
from playwright.sync_api import sync_playwright

from probe import CHROMIUM, ROOT


ORIGIN = os.getenv('WWS_PREVIEW_URL', 'http://127.0.0.1:4174')
STYLE_URL = re.compile(r'''url\(\s*(['"]?)(.*?)\1\s*\)''', re.I)
IMPORT_URL = re.compile(r'''@import\s+(?:url\(\s*)?["']?((?:https?://|/)[^"'\s);]+)["']?\s*\)?\s*;''', re.I)
FLAG_RULE = re.compile(r'\.(fi-[\w-]+)(?:\.fis)?\{background-image:url\([^)]*\)\}')
MIRRORED_HOSTS = {'cdn.trustindex.io', 'fonts.googleapis.com', 'fonts.gstatic.com',
                  'customer-e9jk1s2zclj8jphi.cloudflarestream.com', 'images.unsplash.com',
                  'trustindex.s3.amazonaws.com', 'i.ytimg.com', 'img.youtube.com'}
RESOURCE_ATTRIBUTES = ('src', 'poster', 'data-src')


def local_resource(raw, base):
    resolved = urljoin(base, raw)
    target = urlsplit(resolved)
    if target.hostname in MIRRORED_HOSTS:
        query = '?' + target.query if target.query else ''
        return f'{ORIGIN}/_mirror/{target.hostname}{target.path}{query}'
    return resolved if resolved.startswith(ORIGIN + '/') else None


def download(url):
    try:
        with urlopen(url, timeout=12) as response:
            kind = response.headers.get_content_type()
            if kind == 'text/html' and not url.endswith('.html'):
                return None
            return kind, response.read()
    except (HTTPError, URLError, TimeoutError):
        return None


def data_uri(kind, data):
    return f'data:{kind};base64,{b64encode(data).decode("ascii")}'


def sample_image_candidates(srcset):
    """Keep candidates spanning the original mobile and desktop breakpoints."""
    candidates = [value.strip().split() for value in srcset.split(',') if value.strip()]
    if len(candidates) <= 4:
        return candidates
    measured = [(int(pair[1][:-1]), pair) for pair in candidates if len(pair) == 2 and pair[1][:-1].isdigit()]
    if len(measured) != len(candidates):
        return candidates
    selected = []
    for width in (384, 768, 1080, 1920):
        pair = next((pair for length, pair in measured if length >= width), measured[-1][1])
        if pair not in selected:
            selected.append(pair)
    return selected


def snapshot():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(CHROMIUM))
        page = browser.new_page(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
        page.goto(ORIGIN, wait_until='domcontentloaded', timeout=30_000)
        page.evaluate("""async () => {
            for (let y = 0; y < document.body.scrollHeight; y += 650) {
                window.scrollTo(0, y); await new Promise(resolve => setTimeout(resolve, 95));
            }
            window.scrollTo(0, 0);
        }""")
        page.wait_for_timeout(1100)
        content = page.content()
        page.set_viewport_size({'width': 390, 'height': 844})
        menu = page.get_by_role('button', name='Open menu')
        menu.click(timeout=8_000)
        page.wait_for_timeout(350)
        mobile = page.evaluate("""() => {
            const close = document.querySelector('button[aria-label="Close menu"]');
            if (!close) return '';
            const overlay = close.closest('div.fixed') || close.closest('div.absolute');
            return overlay?.outerHTML ?? '';
        }""")
        browser.close()
    return content, mobile


def assemble(content, menu_markup):
    document = html.document_fromstring(content.encode(), parser=html.HTMLParser(encoding='utf-8'))
    head = document.find('head')
    body = document.find('body')
    for node in document.xpath('//script | //noscript | //meta[@http-equiv="refresh"]'):
        node.drop_tree()
    for node in document.xpath('//next-route-announcer'):
        node.drop_tree()
    for node in document.xpath('//link[not(contains(@rel, "stylesheet")) and not(contains(@rel, "icon"))]'):
        node.drop_tree()

    if menu_markup:
        template = html.Element('template', id='preview-mobile-menu')
        template.append(html.fragment_fromstring(menu_markup))
        body.append(template)

    flags = {cls for node in document.xpath('//*[@class]') for cls in node.get('class').split() if cls.startswith('fi-')}

    sources = {}
    pending = []
    cache = {}

    def embed(raw, base=ORIGIN + '/'):
        if raw.startswith(('data:', '#')):
            return raw
        url = local_resource(raw, base)
        if not url:
            return None
        if url not in cache:
            cache[url] = download(url)
        if cache[url]:
            return data_uri(*cache[url])
        return None

    def css(raw, base):
        def imported(match):
            url = local_resource(match[1], base)
            data = download(url) if url else None
            return css(data[1].decode('utf-8', errors='replace'), url) if data else ''

        def asset(match):
            uri = embed(match[2], base)
            return f'url("{uri}")' if uri else 'url("")'

        raw = FLAG_RULE.sub(lambda match: match[0] if match[1] in flags else '', raw)
        return STYLE_URL.sub(asset, IMPORT_URL.sub(imported, raw))

    for node in document.xpath('//style'):
        if node.text:
            node.text = css(node.text, ORIGIN + '/')
    for node in document.xpath('//link[contains(@rel, "stylesheet")]'):
        url = local_resource(node.get('href', ''), ORIGIN + '/')
        original = download(url) if url else None
        if original:
            style = html.Element('style')
            style.text = css(original[1].decode('utf-8', errors='replace'), url)
            node.getparent().replace(node, style)
        else:
            node.drop_tree()
    for node in document.xpath('//link[contains(@rel, "icon")]'):
        uri = embed(node.get('href', ''))
        if uri:
            node.set('href', uri)
        else:
            node.drop_tree()

    for node in document.iter('*'):
        if node.get('style') and 'url(' in node.get('style'):
            node.set('style', css(node.get('style'), ORIGIN + '/'))
        if node.tag == 'iframe':
            if urlsplit(node.get('src', '')).hostname != 'www.google.com':
                node.attrib.pop('src', None)
            continue
        if node.tag == 'a':
            href = node.get('href', '')
            if href == '/':
                node.set('href', '#')
            elif href and not href.startswith('#'):
                node.set('data-original-href', href)
                node.set('href', '#')
            continue
        for attr in RESOURCE_ATTRIBUTES:
            raw = node.get(attr, '')
            if raw and not raw.startswith('data:'):
                url = local_resource(raw, ORIGIN + '/')
                node.attrib.pop(attr, None)
                if url:
                    pending.append((node, attr, url))
        srcset = node.attrib.pop('srcset', '')
        if srcset and not srcset.startswith('data:'):
            selected = sample_image_candidates(srcset)
            options = [(local_resource(entry[0], ORIGIN + '/'), entry[1] if len(entry) > 1 else '') for entry in selected]
            pending.append((node, 'srcset', [(url, rule) for url, rule in options if url]))

    urls = {url for _, attr, value in pending for url in ([row[0] for row in value] if attr == 'srcset' else [value])}
    with ThreadPoolExecutor(max_workers=14) as pool:
        unfilled = sorted(url for url in urls if url not in cache)
        cache.update(zip(unfilled, pool.map(download, unfilled)))

    def entry(url):
        payload = cache.get(url)
        if not payload:
            return None
        key = sha256(payload[1]).hexdigest()[:16]
        if key not in sources:
            sources[key] = data_uri(*payload)
        return key

    for node, attr, item in pending:
        if attr == 'srcset':
            values = [[entry(url), rule] for url, rule in item]
            node.set('data-preview-srcset', json.dumps([item for item in values if item[0]], separators=(',', ':')))
        else:
            if key := entry(item):
                node.set('data-preview-' + attr, key)
    for node in document.xpath('//video[starts-with(@class, "absolute inset-0")]')[:1]:
        node.set('data-preview-hero', '')
    charset = head.find('meta[@charset]')
    if charset is not None:
        head.remove(charset)
    head.insert(0, html.Element('meta', charset='utf-8'))
    head.insert(1, html.Element('meta', {'http-equiv': 'Content-Security-Policy', 'content':
        "default-src 'none'; style-src 'unsafe-inline' data:; script-src 'unsafe-inline'; "
        "img-src data: blob:; media-src data: blob:; font-src data:; frame-src https://www.google.com; form-action 'none'"}))
    storage = html.Element('script', type='application/json', id='preview-assets')
    storage.text = json.dumps(sources, separators=(',', ':'))
    body.append(storage)
    script = html.Element('script')
    script.text = (ROOT / 'tools/standalone-runtime.js').read_text(encoding='utf-8')
    body.append(script)
    return html.tostring(document, encoding='utf-8', doctype='<!doctype html>'), len(sources)


if __name__ == '__main__':
    markup, menu = snapshot()
    rendered, resources = assemble(markup, menu)
    (ROOT / 'preview.html').write_bytes(rendered)
    print(f'Saved preview.html with {resources} embedded assets and {len(rendered):,} bytes.', flush=True)
