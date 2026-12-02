#!/usr/bin/env python3
"""Add hosted navigation and metadata, then index the published docs."""

import json
import re
import sys
import xml.etree.ElementTree as ET
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
RELEASES = "https://github.com/bradcypert/plum/releases"
HEADINGS = {"h1", "h2", "h3", "h4"}
BREAKS = {"p", "div", "li", "pre", "td", "dd", "br", "ul", "ol"}


class Sections(HTMLParser):
    """Index main headings and their text without duplicating navigation."""

    def __init__(self, html, url):
        super().__init__()
        self.url = url
        self.page_title = ""
        self.entries = []
        self.in_main = False
        self.heading = None
        self.section_id = ""
        self.anchor = ""
        self.title = ""
        self.heading_text = []
        self.body = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "main":
            self.in_main = True
        if not self.in_main:
            return
        if tag == "section":
            self.section_id = attrs.get("id", "")
        if tag in HEADINGS:
            self.finish_section()
            self.heading = tag
            self.anchor = attrs.get("id", self.section_id) if tag != "h1" else ""
            self.heading_text = []
        if tag in BREAKS:
            self.body.append(" ")

    def handle_endtag(self, tag):
        if tag == "main":
            self.finish_section()
            self.in_main = False
        elif tag == self.heading:
            self.title = " ".join("".join(self.heading_text).split())
            if tag == "h1":
                self.page_title = self.title
            self.heading = None
        elif tag == "section":
            self.section_id = ""
        elif tag in BREAKS and self.in_main:
            self.body.append(" ")

    def handle_data(self, data):
        if self.in_main:
            (self.heading_text if self.heading else self.body).append(data)

    def finish_section(self):
        if self.title and (self.anchor or not self.entries):
            fragment = "#" + quote(self.anchor) if self.anchor else ""
            self.entries.append({
                "title": self.title,
                "page": self.page_title,
                "url": self.url + fragment,
                "text": " ".join("".join(self.body).split()),
            })
        self.title = ""
        self.body = []


def replace_once(html, pattern, replacement):
    html, count = re.subn(pattern, lambda _: replacement, html, count=1, flags=re.S)
    if count != 1:
        raise ValueError(f"Expected API template to contain {pattern}")
    return html


def api_chrome(html, canonical, module, channel, stable_version, other_page):
    stable = channel == "stable"
    label = f"Release {stable_version}" if stable else "Development docs"
    if stable:
        other = f'<a href="{other_page}">Development API</a>'
        release = f'<a href="{RELEASES}/tag/{stable_version}">Release notes</a>'
    else:
        other = f'<a href="{other_page}">Release API {stable_version}</a>' if stable_version else ""
        release = f'<a href="{RELEASES}/latest">Latest release</a>' if not stable_version else ""
    desc = f"{module} in the Plum standard library. {label}."
    title = f"{module} | Plum {label}"
    share = urljoin(canonical, "/plum-share.png")
    html = replace_once(html, r"<title>.*?</title>", f"""<title>{escape(title)}</title>
<meta name="description" content="{escape(desc, quote=True)}">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="website">
<meta property="og:title" content="{escape(title, quote=True)}">
<meta property="og:description" content="{escape(desc, quote=True)}">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{share}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Plum, a language for native programs">
<meta name="twitter:card" content="summary_large_image">
<link rel="stylesheet" href="/api-site.css">""")
    html = replace_once(html, r"<body>\s*<nav>", """<body>
<a class="api-skip" href="#main">Skip to content</a>
<nav aria-label="API navigation">""")
    html = replace_once(html, r'<form class="search".*?</form>\s*', f"""<p class="api-version">{label} {other} {release}</p>
<form class="api-site-search" action="/search/">
  <label for="q">Search guides and API</label>
  <div class="api-search-fields">
    <input id="q" name="q" type="search" placeholder="Search (/)" autocomplete="off">
    <button type="submit">Search</button>
  </div>
  <input type="hidden" name="channel" value="{channel}">
</form>
<details class="api-browse">
<summary>Browse modules</summary>
""")
    html = replace_once(html, r"</nav>\s*<main>", '</details>\n</nav>\n<main id="main" tabindex="-1">')
    return replace_once(
        html,
        r'<script src="search-index\.js"></script>\s*<script src="search\.js"></script>',
        '<script src="/api-site.js" defer></script>',
    )


def index_site(root, stable_version):
    sitemap = ET.parse(root / "sitemap.xml")
    ET.register_namespace("", SITEMAP_NS)

    def ns(tag):
        return f"{{{SITEMAP_NS}}}{tag}"

    entries = {"guides": [], "development": [], "stable": []}
    urls = sitemap.findall(f"{ns('url')}/{ns('loc')}")
    base = next(url.text for url in urls if urlsplit(url.text).path == "/")
    for location in urls:
        url = location.text.removeprefix(base)
        if url == "search/":
            continue
        page = root / url / "index.html"
        entries["guides"].extend(Sections(page.read_text(encoding="utf8"), "/" + url).entries)

    editions = {"development": root / "api", "stable": root / "api/stable"}
    for channel, directory in editions.items():
        for page in sorted(directory.glob("*.html")):
            url = "/" + quote(page.relative_to(root).as_posix())
            canonical = urljoin(base, url)
            html = page.read_text(encoding="utf8")
            parser = Sections(html, url)
            entries[channel].extend(parser.entries)
            other_dir = editions["development" if channel == "stable" else "stable"]
            other = other_dir / page.name
            if not other.is_file():
                other = other_dir / "index.html"
            other_url = "/" + quote(other.relative_to(root).as_posix())
            page.write_text(
                api_chrome(html, canonical, parser.page_title, channel, stable_version, other_url),
                encoding="utf8",
            )
            node = ET.SubElement(sitemap.getroot(), ns("url"))
            ET.SubElement(node, ns("loc")).text = canonical
        for name in ("search.js", "search-index.js"):
            (directory / name).unlink(missing_ok=True)

    sitemap.write(root / "sitemap.xml", encoding="utf-8", xml_declaration=True)
    (root / "search-index.json").write_text(
        json.dumps(entries, ensure_ascii=False, separators=(",", ":")), encoding="utf8"
    )


if __name__ == "__main__":
    index_site(Path(sys.argv[1]), sys.argv[2])
