#!/usr/bin/env python3
"""Static checks for the public site. Standard library only, fail-closed.

Self-tests run first, on in-memory fixtures. Then the same functions check
every file in the repository. The forbidden address is assembled at runtime:
it must not appear anywhere in this repository, including here.
"""
import base64
import html
import os
import posixpath
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SITE = 'https://enrzh.github.io/sAiity/'
PAGES = {'index.html': 'en', 'privacy.html': 'de', 'en/privacy.html': 'en'}
PRIVACY = ('privacy.html', 'en/privacy.html')
REQUIRED = tuple(PAGES) + ('site.css', 'appcast.xml', 'README.md',
                           'LEITPLANKEN.md', 'scripts/verify.sh',
                           'tests/static.py')
MIN_SELF_TESTS = 108

AT = chr(64)
LOCAL = 'enrico'
DOMAIN = 'aiity.de'
SUPPORT = 'support' + AT + DOMAIN

# --- Contact check ---------------------------------------------------------

GLUE = r'''[\s"'`+,]*'''
OPEN, CLOSE = r'[\[({<]\s*', r'\s*[\])}>]'
AT_TOKEN = '(?:' + AT + '|' + OPEN + '(?:at|a\u0308t|' + AT + ')' + CLOSE + ')'
DOT_TOKEN = r'(?:\.|' + OPEN + r'(?:dot|punkt|\.)' + CLOSE + ')'
AT_WORD = '(?:' + AT_TOKEN + r'|\s(?:at|a\u0308t)\s)'
DOT_WORD = '(?:' + DOT_TOKEN + r'|\s(?:dot|punkt)\s)'


def spaced(*parts):
    return GLUE.join(parts)


FORBIDDEN = re.compile(spaced(GLUE.join(LOCAL), AT_WORD, GLUE.join('aiity'),
                              DOT_WORD, GLUE.join('de')))
ANY_AIITY = re.compile(r'([a-z0-9._+-]{1,64})' + spaced(
    '', AT_TOKEN, 'aiity', DOT_TOKEN, 'de') + r'(?![a-z0-9-])')
COMMENT = re.compile(r'<!--.*?(?:--!?>|\Z)', re.S)
TAG = re.compile(r'</?[a-z!?][^<>]*>', re.I)
CDATA = re.compile(r'<!\[CDATA\[(.*?)\]\]>', re.S)
LOOKALIKES = str.maketrans('\u0430\u0435\u0456\u043e\u0440\u0441\u0443\u0501\u0442',
                           'aeiopcydt')


def unescape_hex(match):
    code = int(match.group(1), 16)
    return chr(code) if 0 < code < 0x110000 else ''


def decoded(text):
    """Undo nested entities, percent and backslash escapes; fold Unicode."""
    while True:
        new = unquote(html.unescape(text))
        new = re.sub(r'\\u([0-9a-fA-F]{4})', unescape_hex, new)
        new = re.sub(r'\\u\{([0-9a-fA-F]{1,6})\}', unescape_hex, new)
        new = re.sub(r'\\x([0-9a-fA-F]{2})', unescape_hex, new)
        new = re.sub(r'\\0{0,4}([2-7][0-9a-fA-F])(?![0-9a-fA-F])\s?', unescape_hex, new)
        new = re.sub(r'\\([@.\[\]()])', r'\1', new)
        if new == text:
            break
        text = new
    text = unicodedata.normalize('NFKD', text).lower()
    text = ''.join(c for c in text
                   if c in '\t\n\r' or unicodedata.category(c) not in ('Cf', 'Cc'))
    return text.translate(LOOKALIKES)


class Text(HTMLParser):
    """Text as a browser sees it, whatever the attributes contain."""
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.feed(text)
        self.close()

    def handle_data(self, data):
        self.parts.append(data)


def contact_errors(path, data):
    """Scan raw bytes as UTF-8 and Latin-1, with and without markup."""
    found = set()
    binary = path.lower().endswith(('.png', '.webp', '.jpg', '.jpeg', '.gif', '.ico'))
    for raw in {data.decode('utf-8', 'ignore'), data.decode('latin-1'), path}:
        full = decoded(raw)
        exact, joined = {full}, set()
        if not binary:
            clean = CDATA.sub(r'\1', raw.replace('\0', ''))
            for text in (clean, CDATA.sub(r'\1', full)):
                parts = Text(text).parts
                exact.add(decoded(' '.join(parts)))
                joined.add(decoded(''.join(parts)))
                plain = COMMENT.sub('', text)
                exact.add(decoded(TAG.sub(' ', plain)))
                joined.update(decoded(t) for t in (
                    plain, TAG.sub('', plain), TAG.sub('', text)))
        for view in exact | joined:
            if FORBIDDEN.search(view):
                found.add(path + ': forbidden contact address')
        for view in exact:
            for match in ANY_AIITY.finditer(view):
                if match.group(1) != 'support':
                    found.add(path + ': contact other than the support address')
        # Without tags, a label may touch the address, so only the end counts.
        for view in joined:
            for match in ANY_AIITY.finditer(view):
                if not match.group(1).endswith('support'):
                    found.add(path + ': contact other than the support address')
    return sorted(found)


# --- HTML ------------------------------------------------------------------

VOID = set('area base br col embed hr img input link meta source track wbr'.split())
INVISIBLE = {'head', 'style', 'script', 'template', 'noscript'}


class Page(HTMLParser):
    def __init__(self, path, data):
        super().__init__(convert_charrefs=True)
        self.errors, self.tags, self.stack = [], [], []
        self.doctype = False
        self.title, self.visible, self.h1 = '', '', ''
        try:
            text = data.decode('utf-8')
        except UnicodeDecodeError:
            self.errors.append('not valid UTF-8')
            text = data.decode('utf-8', 'replace')
        self.feed(text)
        self.close()
        for tag, _ in self.stack:
            self.errors.append('unclosed <%s>' % tag)
        self.errors = [path + ': ' + e for e in self.errors]

    def handle_decl(self, decl):
        if not self.tags and decl.lower() == 'doctype html':
            self.doctype = True

    def handle_starttag(self, tag, attrs):
        names = [name for name, _ in attrs]
        if len(names) != len(set(names)):
            self.errors.append('duplicate attribute on <%s>' % tag)
        attrs = {k: v or '' for k, v in attrs}
        parents = [t for t, _ in self.stack]
        self.tags.append((tag, attrs, parents))
        if tag not in VOID:
            style = attrs.get('style', '').replace(' ', '').lower()
            hidden = ('hidden' in attrs or tag in INVISIBLE
                      or attrs.get('aria-hidden') == 'true'
                      or 'display:none' in style or 'visibility:hidden' in style
                      or bool(self.stack and self.stack[-1][1]))
            self.stack.append((tag, hidden))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.errors.append('self-closing <%s/>' % tag)
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in VOID or not self.stack or self.stack[-1][0] != tag:
            self.errors.append('unexpected </%s>' % tag)
            # Recover at the nearest match so one slip gives few messages.
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    del self.stack[i:]
                    break
        else:
            self.stack.pop()

    def handle_data(self, data):
        tags = [t for t, _ in self.stack]
        if 'title' in tags:
            self.title += data
        if self.stack and not self.stack[-1][1]:
            self.visible += data
            if 'h1' in tags:
                self.h1 += data

    def all(self, tag):
        return [attrs for name, attrs, _ in self.tags if name == tag]

    def ids(self):
        return [attrs['id'] for _, attrs, _ in self.tags if 'id' in attrs]

    def meta(self, key, name):
        return [a.get('content', '').strip() for a in self.all('meta')
                if a.get(key, '').lower() == name]


def page_url(path):
    return SITE if path == 'index.html' else SITE + path


def html_errors(path, page):
    errors = list(page.errors)

    def need(ok, message):
        if not ok:
            errors.append(path + ': ' + message)

    need(page.doctype, 'missing <!doctype html>')
    for tag in ('html', 'head', 'title', 'body', 'main', 'h1'):
        need(len(page.all(tag)) == 1, 'needs exactly one <%s>' % tag)
    lang = (page.all('html') or [{}])[0].get('lang', '')
    need(lang and lang == PAGES.get(path, lang), 'missing or wrong <html lang>')
    need(page.title.strip(), 'empty <title>')
    need(page.h1.strip(), 'empty <h1>')
    need(any('main' in parents for tag, _, parents in page.tags if tag == 'h1'),
         '<h1> is outside <main>')
    need(any(a.get('charset', '').lower() == 'utf-8' for a in page.all('meta')),
         'missing UTF-8 charset')
    for key, name in (('name', 'description'), ('name', 'viewport'),
                      ('property', 'og:title'), ('property', 'og:description'),
                      ('property', 'og:url'), ('property', 'og:image')):
        values = page.meta(key, name)
        need(len(values) == 1 and values[0], 'needs exactly one ' + name)
    need(page.meta('property', 'og:url') == [page_url(path)], 'wrong og:url')
    canonical = [a.get('href') for a in page.all('link') if a.get('rel') == 'canonical']
    need(canonical == [page_url(path)], 'missing or wrong canonical link')
    need(all('alt' in a for a in page.all('img')), 'image without alt attribute')
    ids = page.ids()
    need(len(ids) == len(set(ids)) and '' not in ids, 'duplicate or empty id')
    main = (page.all('main') or [{}])[0].get('id')
    first = (page.all('a') or [{}])[0].get('href')
    need(main and first == '#' + main, 'first link must skip to <main>')
    return errors


# --- Links -----------------------------------------------------------------

def link_error(source, url, files, pages):
    """Resolve case-sensitively, as GitHub Pages does (macOS does not)."""
    url = url.strip()
    if url.lower().startswith('mailto:'):
        return None if unquote(url[7:].split('?')[0]) == SUPPORT else 'mailto target'
    if (url + '/').startswith(SITE):
        url = url[len(SITE):]
        source = ''
        url = url or './'
    parts = urlsplit(url)
    if parts.scheme or parts.netloc:
        return None if parts.scheme == 'https' and parts.hostname else 'not https'
    if not url:
        return 'empty link'
    target = source
    if parts.path:
        name = unquote(parts.path)
        if name.startswith('/'):
            return 'root-relative link leaves the project site'
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), name))
        if target == '.' or name.endswith(('/', '/.', '/..')) or name in ('.', '..'):
            target = posixpath.normpath(posixpath.join(target, 'index.html'))
    if target not in files:
        return 'missing target'
    if parts.fragment and target.endswith('.html'):
        if unquote(parts.fragment) not in pages[target].ids():
            return 'missing anchor'
    return None


def links_in(path, text, page):
    if page:
        for tag, attrs, _ in page.tags:
            for name in ('href', 'src', 'poster', 'data', 'action'):
                if name in attrs:
                    yield attrs[name]
            for item in attrs.get('srcset', '').split(','):
                if item.strip():
                    yield item.split()[0]
            if attrs.get('property') in ('og:image', 'og:url') or \
                    attrs.get('name') == 'twitter:image':
                yield attrs.get('content', '')
    if path.endswith('.md'):
        text = re.sub(r'^```.*?^```|`[^`\n]*`', '', text, flags=re.S | re.M)
        yield from re.findall(r'\]\(([^)\s]+)', text)
        yield from re.findall(r'(?:href|src)="([^"]*)"', text)
    if path.endswith(('.css', '.html')):
        for url in re.findall(r'url\(\s*["\']?([^"\')]+)', text):
            if not url.startswith('data:'):
                yield url


# --- Appcast ---------------------------------------------------------------

SPARKLE = '{http://www.andymatuschak.org/xml-namespaces/sparkle}'


def appcast_errors(data):
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        return ['appcast.xml: not well-formed: %s' % error]
    errors = []

    def need(ok, message):
        if not ok:
            errors.append('appcast.xml: ' + message)

    need(root.tag == 'rss' and root.get('version') == '2.0', 'root must be rss 2.0')
    channels = root.findall('channel')
    need(len(channels) == 1, 'needs exactly one channel')
    items = root.findall('channel/item')
    need(items, 'has no items')
    need((root.findtext('channel/title') or '').strip(), 'channel has no title')
    builds = []
    for item in items:
        def text(name):
            return (item.findtext(name) or '').strip()
        build, short = text(SPARKLE + 'version'), text(SPARKLE + 'shortVersionString')
        builds.append(build)
        need(text('title'), 'item has no title')
        need(re.fullmatch(r'[0-9]+(\.[0-9]+)*', build), 'bad sparkle:version')
        need(re.fullmatch(r'[0-9]+(\.[0-9]+)+', short), 'bad shortVersionString')
        need(re.fullmatch(r'[0-9]+(\.[0-9]+)*', text(SPARKLE + 'minimumSystemVersion')),
             'bad minimumSystemVersion')
        try:
            parsedate_to_datetime(text('pubDate'))
        except (TypeError, ValueError, IndexError):
            need(False, 'bad pubDate')
        enclosures = item.findall('enclosure')
        need(len(enclosures) == 1, 'item needs exactly one enclosure')
        for enclosure in enclosures:
            url = urlsplit(enclosure.get('url', ''))
            need(url.scheme == 'https' and url.hostname
                 and url.path.endswith(('.zip', '.dmg')), 'bad enclosure url')
            need(short and '/v%s/' % short in url.path
                 and '-%s.' % short in url.path, 'enclosure url and version differ')
            need(re.fullmatch(r'[1-9][0-9]*', enclosure.get('length', '')),
                 'bad enclosure length')
            need(enclosure.get('type') == 'application/octet-stream', 'bad enclosure type')
            try:
                size = len(base64.b64decode(enclosure.get(SPARKLE + 'edSignature', ''),
                                            validate=True))
            except ValueError:
                size = 0
            need(size == 64, 'bad edSignature')
    need(len(builds) == len(set(builds)), 'duplicate sparkle:version')
    return errors


# --- All checks ------------------------------------------------------------

def check(files):
    """files: {relative path: bytes}. Returns a list of errors."""
    errors = [name + ': required file is missing or empty'
              for name in REQUIRED if not files.get(name, b'').strip()]
    for path, data in sorted(files.items()):
        errors += contact_errors(path, data)
    pages = {p: Page(p, d) for p, d in files.items() if p.endswith('.html')}
    for path, page in sorted(pages.items()):
        errors += html_errors(path, page)
    for path, data in sorted(files.items()):
        if path.endswith(('.html', '.css', '.md')):
            for url in links_in(path, data.decode('utf-8', 'replace'), pages.get(path)):
                try:
                    problem = link_error(path, url, files, pages)
                except ValueError:
                    problem = 'malformed URL'
                if problem:
                    errors.append('%s: %s: %s' % (path, problem, url))
    for path in PRIVACY:
        if path in pages:
            page = pages[path]
            if SUPPORT not in page.visible:
                errors.append(path + ': support address is not visible')
            if not any(a.get('href', '').split('?')[0] == 'mailto:' + SUPPORT
                       for a in page.all('a')):
                errors.append(path + ': support address is not linked')
    if all(p in pages for p in PRIVACY):
        if len({len(pages[p].all('h2')) for p in PRIVACY}) != 1:
            errors.append('privacy pages: German and English sections differ')
    if files.get('appcast.xml'):
        errors += appcast_errors(files['appcast.xml'])
    script = files.get('scripts/verify.sh', b'').decode('utf-8', 'replace')
    if 'set -euo pipefail' not in script.splitlines():
        errors.append('scripts/verify.sh: missing strict mode')
    if re.search(r'\|\|\s*(true|:)|\brm\s+-[a-z]*[rf]', script, re.I):
        errors.append('scripts/verify.sh: forbidden command')
    return errors


# --- Self-tests ------------------------------------------------------------

def fixture():
    def page(path, lang, body):
        up = '../' * path.count('/')
        return ('<!doctype html>\n<html lang="%s"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width">'
                '<title>T</title><meta name="description" content="D">'
                '<link rel="canonical" href="%s">'
                '<meta property="og:title" content="T">'
                '<meta property="og:description" content="D">'
                '<meta property="og:url" content="%s">'
                '<meta property="og:image" content="%sa.png">'
                '<link rel="stylesheet" href="%ssite.css"></head><body>'
                '<a href="#main">Skip</a><main id="main"><h1>H</h1>%s</main>'
                '</body></html>' % (lang, page_url(path), page_url(path), SITE, up, body))
    contact = '<h2>C</h2><p>Mail: <a href="mailto:%s">%s</a></p>' % (SUPPORT, SUPPORT)
    files = {
        'index.html': page('index.html', 'en', '<img src="a.png" alt="">'
                           '<a href="en/privacy.html#main">P</a><a href="./">Home</a>'),
        'privacy.html': page('privacy.html', 'de', contact),
        'en/privacy.html': page('en/privacy.html', 'en', contact),
        'site.css': 'body { background: url("a.png"); }',
        'README.md': '[Privacy](privacy.html)',
        'LEITPLANKEN.md': 'Rules',
        'scripts/verify.sh': '#!/bin/bash\nset -euo pipefail\n',
        'tests/static.py': '# tests',
        'a.png': 'image',
        'appcast.xml': (
            '<rss version="2.0" xmlns:sparkle="%s"><channel><title>A</title><item>'
            '<title>A</title><pubDate>Tue, 20 Oct 2026 18:49:22 +0200</pubDate>'
            '<sparkle:version>2</sparkle:version>'
            '<sparkle:shortVersionString>1.0</sparkle:shortVersionString>'
            '<sparkle:minimumSystemVersion>26.0</sparkle:minimumSystemVersion>'
            '<enclosure url="https://example.com/v1.0/A-1.0.zip" length="9" '
            'type="application/octet-stream" sparkle:edSignature="%s"/>'
            '</item></channel></rss>' % (SPARKLE[1:-1], 'A' * 86 + '==')),
    }
    return {name: text.encode() for name, text in files.items()}


def self_tests():
    """Returns (number run, failures)."""
    failures, count = [], 0
    base = fixture()

    def expect(label, files, wanted):
        nonlocal count
        count += 1
        errors = check(files)
        if wanted is None and errors:
            failures.append('%s: false alarm: %s' % (label, errors[0]))
        elif wanted is not None and not any(wanted in e for e in errors):
            failures.append('%s: not detected (%s)' % (label, errors[:2]))

    def change(path, old, new):
        text = base[path].decode()
        if old not in text:
            raise AssertionError('fixture has no %r' % old)
        return dict(base, **{path: text.replace(old, new, 1).encode()})

    expect('clean site', base, None)

    L, D, full = LOCAL, DOMAIN, LOCAL + AT + DOMAIN
    bad = {
        'plain': full,
        'upper case': full.upper(),
        'inside comment': '<!-- %s -->' % full,
        'split by comment': '%s<!-- x -->%s%s' % (L, AT, D),
        'comment inside name': 'enr<!-- > -->ico%s%s' % (AT, D),
        'split by tag': '<span>%s</span>%s<b>%s</b>' % (L, AT, D),
        'tag inside name': 'enr<wbr>ico%sai<i>ity</i>.de' % AT,
        'tag split inside comment': '<!-- %s<b>%s</b>%s -->' % (L, AT, D),
        'decimal entity': L + '&#64;' + D,
        'padded entity': L + '&#0000064;' + D,
        'hex entity': L + '&#x40;' + D,
        'named entity': L + '&commat;' + D,
        'double entity': L + '&amp;#64;' + D,
        'all entities': ''.join('&#%d;' % ord(c) for c in full),
        'entity dot': L + AT + 'aiity&period;de',
        'greater-than in attribute': '%s<i title="a>b">%s</i>%s' % (L, AT, D),
        'less-than in attribute': '%s<i title="a<b">%s</i>%s' % (L, AT, D),
        'escaped tags': '%s&lt;b&gt;%s&lt;/b&gt;%s' % (L, AT, D),
        'square at': L + '[at]' + D,
        'round at': L + ' (at) ' + D,
        'square at and dot': '%s [at] %s [dot] de' % (L, 'aiity'),
        'round at and dot': '%s(AT)%s(DOT)de' % (L, 'aiity'),
        'curly': '%s{at}%s{dot}de' % (L, 'aiity'),
        'angle': '%s<at>%s<dot>de' % (L, 'aiity'),
        'words': L + ' at aiity dot de',
        'tagged brackets': '%s<b>[</b>at<b>]</b>%s' % (L, D),
        'spaces': '%s %s aiity . de' % (L, AT),
        'percent': L + '%40' + D,
        'mailto': '<a href="mailto:%s">x</a>' % full,
        'data attributes': '<i title="%s"></i>' % full,
        'script join': '"%s" + "%s" + "%s"' % (L, AT, D),
        'script escape': L + '\\u0040' + D,
        'css escape': L + '\\40 ' + D,
        'zero width': L + '\u200b' + AT + '\u00ad' + D,
        'full width': L + '\uff20' + D,
        'lookalike': '\u0435nrico' + AT + D,
    }
    for label, text in bad.items():
        expect('contact ' + label, change('index.html', '</main>', text + '</main>'),
               'index.html: forbidden contact')
    for path in ('site.css', 'README.md', 'appcast.xml', 'docs/a.md', 'a.png', '.hidden'):
        expect('contact in ' + path,
               dict(base, **{path: base.get(path, b'') + b'\n' + full.encode()}),
               path + ': forbidden contact')
    for label, data in {
            'latin-1 neighbours': b'\xfc\xe4' + full.encode() + b'\xff',
            'latin-1 soft hyphen': L.encode() + b'\xad' + (AT + D).encode(),
            'broken utf-8 split': L.encode() + b'\xc3' + (AT + D).encode(),
            'utf-16': full.encode('utf-16')}.items():
        expect('contact ' + label, dict(base, **{'notes.txt': data}),
               'notes.txt: forbidden contact')
    expect('contact in file name', dict(base, **{full + '.txt': b'x'}), 'forbidden contact')
    expect('other contact', change('index.html', '</main>', 'hi%s%s</main>' % (AT, D)),
           'other than the support')
    expect('split other contact',
           change('index.html', '</main>', 'hi<b>%s</b>%s</main>' % (AT, D)),
           'other than the support')
    expect('allowed text', dict(base, **{
        'docs/a.md': ('/Users/%s/saiity-public at %s\nMail:%s' % (L, D, SUPPORT)).encode()}),
        None)
    for path in PRIVACY:
        label = '<p>Mail: <a href="mailto:%s">%s</a></p>' % (SUPPORT, SUPPORT)
        for name, new in {'missing': '', 'only comment': '<!-- %s -->' % label,
                          'hidden': '<div hidden>%s</div>' % label}.items():
            expect('support %s in %s' % (name, path), change(path, label, new),
                   path + ': support address is not visible')

    for label, old, new, wanted in (
            ('doctype', '<!doctype html>', '', 'doctype'),
            ('lang', ' lang="en"', '', 'html lang'),
            ('wrong lang', ' lang="en"', ' lang="de"', 'html lang'),
            ('title', '<title>T</title>', '', 'one <title>'),
            ('empty title', '<title>T', '<title> ', 'empty <title>'),
            ('description', 'content="D"', 'content=""', 'one description'),
            ('commented description', '<meta name="description" content="D">',
             '<!-- <meta name="description" content="D"> -->', 'one description'),
            ('main', '<main id="main">', '<div id="main">', 'one <main>'),
            ('no h1', '<h1>H</h1>', '', 'one <h1>'),
            ('two h1', '<h1>H</h1>', '<h1>H</h1><h1>H</h1>', 'one <h1>'),
            ('alt', ' alt=""', '', 'without alt'),
            ('unclosed tag', '</h1>', '</h1><p>', 'unexpected </main>'),
            ('duplicate id', '<h1>', '<h1 id="main">', 'duplicate or empty id'),
            ('skip link', 'href="#main"', 'href="./"', 'first link must skip'),
            ('canonical', 'rel="canonical"', 'rel="x"', 'canonical'),
            ('missing page', 'en/privacy.html#main', 'gone.html', 'missing target'),
            ('wrong case', 'src="a.png"', 'src="A.png"', 'missing target'),
            ('missing anchor', 'privacy.html#main', 'privacy.html#x', 'missing anchor'),
            ('own absolute URL', 'href="./"', 'href="%sgone"' % SITE, 'missing target'),
            ('outside site', 'href="./"', 'href="../x"', 'missing target'),
            ('root link', 'href="./"', 'href="/privacy.html"', 'root-relative'),
            ('http', 'href="./"', 'href="http://example.com"', 'not https'),
            ('script URL', 'href="./"', 'href="javascript:x"', 'not https'),
            ('og image', SITE + 'a.png', SITE + 'b.png', 'missing target')):
        expect('html ' + label, change('index.html', old, new), wanted)
    expect('css link', change('site.css', 'a.png', 'b.png'), 'missing target')
    expect('markdown link', change('README.md', 'privacy', 'gone'), 'missing target')
    expect('section parity', change('privacy.html', '<h2>', '<h2>X</h2><h2>'), 'sections differ')

    for label, old, new, wanted in (
            ('syntax', '</rss>', '', 'well-formed'),
            ('items', 'item>', 'x>', 'well-formed'),
            ('enclosure', '<enclosure', '<other', 'one enclosure'),
            ('http url', 'https://example', 'http://example', 'enclosure url'),
            ('version', 'version>2<', 'version><', 'sparkle:version'),
            ('version mismatch', 'A-1.0.zip', 'A-1.1.zip', 'version differ'),
            ('length', 'length="9"', 'length="0"', 'length'),
            ('signature', 'AAAA', 'AAA', 'edSignature'),
            ('date', 'Tue, 20 Oct 2026', 'someday', 'pubDate')):
        expect('appcast ' + label, change('appcast.xml', old, new), wanted)
    expect('contact split by CDATA', change(
        'appcast.xml', '<title>A', '<title>%s<![CDATA[%s]]>%s' % (L, AT, D)),
        'appcast.xml: forbidden contact')
    expect('appcast without items', dict(base, **{'appcast.xml':
           b'<rss version="2.0"><channel><title>A</title></channel></rss>'}), 'no items')
    expect('empty repository', {}, 'required file')
    for name in REQUIRED:
        expect('missing ' + name, {k: v for k, v in base.items() if k != name},
               name + ': required file')
    for label, line in (('ignored failure', '|' + '| true'), ('deletion', 'r' + 'm -rf x')):
        expect('script ' + label, dict(base, **{'scripts/verify.sh':
               base['scripts/verify.sh'] + line.encode()}), 'forbidden command')
    expect('script strict mode', change('scripts/verify.sh', 'set -e', 'set -'), 'strict mode')
    return count, failures


def fail(error):
    raise error


def read_repository():
    files = {}
    for folder, dirs, names in os.walk(ROOT, onerror=fail):
        dirs[:] = sorted(d for d in dirs if d != '.git')
        for name in dirs + names:
            path = Path(folder, name)
            if path.is_symlink():
                raise SystemExit('FAIL symlink not allowed: %s' % path.relative_to(ROOT))
        for name in names:
            path = Path(folder, name)
            if path != ROOT / '.git':  # a file in worktrees
                files[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    return files


def main():
    count, failures = self_tests()
    if count < MIN_SELF_TESTS:
        failures.append('only %d self-tests ran' % count)
    for failure in failures:
        print('FAIL self-test', failure)
    print('Self-tests: %d/%d passed' % (count - len(failures), count))
    files = read_repository()
    errors = check(files)
    for error in errors:
        print('FAIL', error)
    print('Repository: %d files, %d HTML pages, %d errors' % (
        len(files), sum(p.endswith('.html') for p in files), len(errors)))
    return 1 if failures or errors else 0


if __name__ == '__main__':
    sys.exit(main())
