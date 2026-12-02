#!/usr/bin/env python3
"""Check hosted documentation and exercise the CLI guide as a reader would."""

import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids = set()
        self.meta = {}
        self.details = []
        self.links = []
        self.feed(path.read_text(encoding="utf8"))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "meta":
            self.meta[attrs.get("name") or attrs.get("property")] = attrs.get("content")
        elif tag == "a":
            self.links.append(attrs.get("href"))
        elif tag == "details":
            self.details.append(attrs)


def check_site(root):
    pages = {}

    def open_page(path):
        if path not in pages:
            pages[path] = Page(path)
        return pages[path]

    index = json.loads((root / "search-index.json").read_text(encoding="utf8"))
    for entry in index["guides"] + index["development"] + index["stable"]:
        url = urlsplit(entry["url"])
        path = root / unquote(url.path).lstrip("/")
        if path.is_dir():
            path /= "index.html"
        page = open_page(path)
        assert not url.fragment or unquote(url.fragment) in page.ids, entry["url"]

    home = open_page(root / "index.html")
    install = open_page(root / "install/index.html")
    assert "/json-cli/" in home.links
    assert home.meta["description"] != install.meta["description"]
    assert urlsplit(home.meta["og:image"]).path == "/plum-share.png"
    assert (root / "plum-share.png").is_file()
    dev = open_page(root / "api/index.html")
    assert "#main" in dev.links and "main" in dev.ids
    assert any(d.get("class") == "api-browse" and "open" not in d for d in dev.details)

    sitemap = ET.parse(root / "sitemap.xml")
    urls = {urlsplit(node.text).path for node in sitemap.findall(".//{*}loc")}
    assert "/api/index.html" in urls and "/api/Os.html" in urls
    assert "/json-cli/" in urls and "/search/" not in urls
    if index["stable"]:
        stable = open_page(root / "api/stable/index.html")
        assert "/api/stable/index.html" in dev.links
        assert "/api/index.html" in stable.links
        assert "/api/stable/Os.html" in urls
    else:
        assert not (root / "api/stable/index.html").exists()
    print(f"site: verified search links and anchors across {len(pages)} pages, edition links, and metadata")


def check_cli(plum):
    guide = Path(__file__).resolve().parents[1] / "JSON_CLI.md"
    source = re.search(r"```plum\n(.*?)```", guide.read_text(encoding="utf8"), re.S).group(1)

    with tempfile.TemporaryDirectory(prefix="plum-json-cli-") as dirname:
        work = Path(dirname)
        subprocess.run([plum, "new", "json-count"], cwd=work, check=True, capture_output=True)
        project = work / "json-count"
        (project / "main.plum").write_text(source, encoding="utf8")
        (project / "fruit.json").write_text('["apple", "pear", "plum"]', encoding="utf8")
        (project / "object.json").write_text('{"fruit": "plum"}', encoding="utf8")
        (project / "malformed.json").write_text("[", encoding="utf8")
        ran = subprocess.run(
            [plum, "run", ".", "--", "fruit.json"], cwd=project, capture_output=True, text=True
        )
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, "3\n", ""), ran
        built = subprocess.run(
            [plum, "build", ".", "--release", "-o", "json-count"], cwd=project, capture_output=True
        )
        assert built.returncode == 0, built
        for file, code, message in [
            ("fruit.json", 0, "3"),
            ("object.json", 1, "json-count: expected a JSON array"),
            ("malformed.json", 1, "json-count: invalid JSON:"),
            ("missing.json", 1, "json-count: could not read missing.json:"),
        ]:
            ran = subprocess.run(
                ["./json-count", file], cwd=project, capture_output=True, text=True
            )
            assert ran.returncode == code, ran
            if code:
                assert ran.stderr.startswith(message) and not ran.stdout, ran
            else:
                assert ran.stdout.strip() == message and not ran.stderr, ran
    print("JSON CLI guide: ran and built the program, tested valid JSON and three error cases")


if __name__ == "__main__":
    check_site(Path(sys.argv[1]))
    check_cli(str(Path(sys.argv[2]).resolve()))
