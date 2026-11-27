"""Compare the local archive with the reference in Chromium."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit
import json
import os

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from probe import CHROMIUM, ORIGIN, ROOT


LOCAL = os.getenv('WWS_PREVIEW_URL', 'http://127.0.0.1:4174')
OUTPUT = ROOT / 'verification'
CASES = [
    ('home-desktop', '/', 1440, 900, [0, 1260, 2870]),
    ('home-mobile', '/', 390, 844, [0, 1450]),
    ('country-desktop', '/countries/poland', 1440, 900, [0]),
    ('contact-mobile', '/contact', 390, 844, [0]),
    ('blog-desktop', '/blog/work-permit-poland-2026-guide', 1440, 900, [0]),
    ('blog-matched-source', '/blog/work-permit-poland-2026-guide', 1440, 900, [0]),
    ('arabic-mobile', '/ar', 390, 844, [0]),
]


def capture(browser, origin, name, route, viewport, offsets):
    context = browser.new_context(viewport=viewport, device_scale_factor=1, reduced_motion='reduce')
    page = context.new_page()
    http_errors = {}
    js_errors = []

    def inspect(response):
        if response.status >= 400 and urlsplit(response.url).netloc == urlsplit(origin).netloc:
            http_errors[response.url.removeprefix(origin)] = response.status

    page.on('response', inspect)
    page.on('pageerror', lambda error: js_errors.append(str(error)))
    page.goto(origin + route, wait_until='domcontentloaded', timeout=30_000)
    page.locator('h1').first.wait_for(timeout=15_000)
    page.evaluate('document.fonts.ready')
    page.wait_for_timeout(1400)
    if name.startswith('blog-matched-source'):
        # Chromium can reuse a cached 1920w source for this lazy 1080w image.
        # Compare the identical 1080w candidate in an additional controlled frame.
        page.locator('main img').nth(1).evaluate("""async (image) => {
          const candidate = image.srcset.split(',').map(value => value.trim().split(' '))
            .find(([, width]) => width === '1080w');
          image.removeAttribute('srcset');
          image.src = candidate[0];
          await image.decode();
        }""")
    if route in {'/', '/ar'}:
        page.locator('video').first.evaluate("""async (video) => {
          video.pause();
          if (video.readyState >= 2) await Promise.race([
            new Promise(resolve => { video.addEventListener('seeked', resolve, {once: true}); video.currentTime = 0.75; }),
            new Promise(resolve => setTimeout(resolve, 1000)),
          ]);
        }""")
    files = []
    geometry = []
    for y in offsets:
        page.evaluate('(y) => window.scrollTo(0, y)', y)
        page.wait_for_timeout(660)
        file = OUTPUT / f'{name}-{y}.png'
        page.screenshot(path=file, animations='disabled', timeout=18_000)
        files.append(file)
        geometry.append(page.locator('body').bounding_box())
    details = {'title': page.title(), 'dir': page.locator('html').get_attribute('dir'),
               'h1': page.locator('h1').first.inner_text(), 'body': geometry,
               'errors': js_errors, 'httpErrors': http_errors}
    context.close()
    return files, details


def compare(case):
    label, route, width, height, offsets = case
    viewport = {'width': width, 'height': height}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(CHROMIUM))
        reference, reference_details = capture(browser, ORIGIN, f'{label}-live', route, viewport, offsets)
        archive, archive_details = capture(browser, LOCAL, f'{label}-local', route, viewport, offsets)
        browser.close()
    frames = []
    for offset, a, b in zip(offsets, reference, archive):
        with Image.open(a) as live, Image.open(b) as local:
            diff = ImageChops.difference(live.convert('RGB'), local.convert('RGB'))
            channels = diff.split()
            largest = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2]).histogram()
            frames.append({'scrollY': offset,
                           'exactPercent': round(largest[0] * 100 / sum(largest), 3),
                           'within10Percent': round(sum(largest[:11]) * 100 / sum(largest), 3),
                           'live': a.name, 'local': b.name})
    return label, {'route': route, 'viewport': viewport, 'live': reference_details, 'local': archive_details, 'frames': frames}


if __name__ == '__main__':
    OUTPUT.mkdir(exist_ok=True)
    results = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for name, result in pool.map(compare, CASES):
            results[name] = result
            print(name, [(frame['scrollY'], frame['exactPercent'], frame['within10Percent']) for frame in result['frames']],
                  'local errors:', result['local']['errors'], result['local']['httpErrors'], flush=True)
            (OUTPUT / 'visual-checks.json').write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding='utf-8')
