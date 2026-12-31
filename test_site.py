"""Run from the site root with Python, Playwright and system Chromium."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from mimetypes import guess_type
from pathlib import Path
from statistics import median
from threading import Thread

from playwright.sync_api import sync_playwright

pages = ['index.html', 'privacy.html', 'en/privacy.html']
files = pages + ['site.css'] + [
    'screenshots/' + name for name in (
        'icon.png', 'icon.webp', 'captions.png', 'bubble.png',
        'dictation.png', 'summary.png')
]


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path[1:]
        if name not in files or not Path(name).is_file():
            self.send_error(404)
            return
        data = Path(name).read_bytes()
        self.server.requests.append((name, len(data)))
        self.send_response(200)
        self.send_header('Content-Type', guess_type(name)[0])
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'max-age=600')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; style-src 'self' 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def check(browser, server, name, width, height):
    mobile = width < 600
    page = browser.new_page(viewport=dict(width=width, height=height),
                            is_mobile=mobile, device_scale_factor=2 if mobile else 1)
    server.requests = []
    errors = []
    page.on('requestfailed', lambda r: errors.append(r.url))
    page.on('response', lambda r: errors.append(r.url) if not r.ok else None)
    page.goto(f'http://127.0.0.1:{server.server_port}/{name}')
    page.evaluate("""() => new Promise(resolve => new PerformanceObserver(
        () => resolve(true)).observe({type:'paint', buffered:true}))""")
    page.wait_for_timeout(350)
    initial = server.requests.copy()
    fcp = page.evaluate("performance.getEntriesByName('first-contentful-paint')[0].startTime")
    for details in page.locator('details').all():
        details.evaluate('e => e.open = true')
    for img in page.locator('img').all():
        img.scroll_into_view_if_needed()
        img.evaluate('e => e.decode()')
    overflow = page.evaluate("""() => [
        document.documentElement.scrollWidth - document.documentElement.clientWidth,
        ...[...document.querySelectorAll('h1,h2,h3,p,li,nav,summary')].map(
            e => e.scrollWidth - e.clientWidth)
    ]""")
    icon = page.locator('link[rel=icon]').get_attribute('href').split('/')[-1]
    page.close()
    assert not errors, errors
    assert any(path.endswith('/' + icon) for path, _ in initial), initial
    return (max(overflow), sum(size for _, size in initial), len(initial),
            sum(size for _, size in server.requests), fcp)


with ThreadingHTTPServer(('127.0.0.1', 0), Site) as server, sync_playwright() as pw:
    Thread(target=server.serve_forever, daemon=True).start()
    browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=[
        '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
    failures = []
    for name in pages:
        for w, h in [(320, 640), (390, 844), (1440, 900)]:
            runs = [check(browser, server, name, w, h) for _ in range(3)]
            print(name, w, 'overflow, bytes, requests, total, FCP ms:',
                  *map(median, zip(*runs)), flush=True)
            for overflow, initial, _, total, _ in runs:
                if overflow or initial > (320000 if name == 'index.html' else 20000):
                    failures.append((name, w, overflow, initial))
    browser.close()
    server.shutdown()
    assert not failures, failures
