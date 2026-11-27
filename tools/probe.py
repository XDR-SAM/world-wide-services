"""Record public browser requests that do not appear in the initial markup."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://worldwideservice.eu'
TARGETS = ['/', '/about', '/blog', '/blog/success-stories', '/contact', '/offices', '/jobs',
           '/careers', '/app', '/partners/network', '/free-assessment', '/document-checklist',
           '/portal/login', '/ar', '/fr', '/uk', '/tl', '/countries/poland']
CHROMIUM = sorted((Path.home() / 'AppData/Local/ms-playwright').glob('chromium-*/chrome-win64/chrome.exe'))[-1]


def probe(target):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(CHROMIUM))
        use_mobile = target in {'/fr', '/tl', '/contact', '/jobs'}
        context = browser.new_context(viewport={'width': 390, 'height': 844} if use_mobile else
                                      {'width': 1440, 'height': 900}, device_scale_factor=1)
        page = context.new_page()
        responses = {}
        failures = {}

        def record(response):
            if response.url.startswith(('http://', 'https://')):
                responses[response.url] = {'status': response.status, 'method': response.request.method,
                                           'kind': response.request.resource_type,
                                           'type': response.headers.get('content-type', '')}

        page.on('response', record)
        page.on('requestfailed', lambda request: failures.update({request.url: request.failure}))
        error = None
        try:
            page.goto(ORIGIN + target, wait_until='domcontentloaded', timeout=30_000)
            page.wait_for_timeout(1700)
            page.evaluate("""async () => {
                for (let y = 0; y < document.body.scrollHeight && y < 26000; y += 670) {
                    window.scrollTo(0, y); await new Promise(resolve => setTimeout(resolve, 95));
                }
                window.scrollTo(0, 0);
            }""")
            page.wait_for_timeout(1700)
        except Exception as exc:
            error = str(exc)
        browser.close()
        return target, {'responses': responses, 'failures': failures, 'error': error}


if __name__ == '__main__':
    results = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for route, data in pool.map(probe, TARGETS):
            results[route] = data
            print(route, Counter(i['kind'] for i in data['responses'].values()), data['error'], flush=True)
            (ROOT / '.source/browser-requests.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
