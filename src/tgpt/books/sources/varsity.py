"""Zerodha Varsity: free, India-focused trading modules (https://zerodha.com/varsity/).

Instead of the image-heavy PDFs, we fetch each chapter page and keep only the article text
(no images, menus or reader comments). One clean .txt file per module.

Politeness: one request every 2 seconds, and every page is cached on disk so re-runs don't
fetch it again. Content is © Zerodha; it's for your personal research library, not for
republishing.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import requests

from tgpt.books.http import TIMEOUT, check, make_session

BASE = "https://zerodha.com/varsity"
# English modules useful for a trading model, in reading order.
MODULES = [
    "introduction-to-stock-markets",
    "technical-analysis",
    "futures-trading",
    "option-theory",
    "option-strategies",
    "risk-management",
    "trading-systems",
    "commodities-currency-government-securities",
]

# Accept absolute or relative links, single or double quotes.
CHAPTER_RE = re.compile(r"""href=["'](?:https?://(?:www\.)?zerodha\.com)?(/varsity/chapter/[a-z0-9%\-]+)/?["']""", re.I)
PAGE_RE_T = r"""href=["'](?:https?://(?:www\.)?zerodha\.com)?(/varsity/module/{slug}/page/\d+)/?["']"""


def chapter_links(html: str) -> list[str]:
    """Chapter URLs in page order, without duplicates."""
    out: list[str] = []
    for path in CHAPTER_RE.findall(html):
        url = f"https://zerodha.com{path}/"
        if url not in out:
            out.append(url)
    return out


def page_links(html: str, slug: str) -> list[str]:
    paths = set(re.findall(PAGE_RE_T.format(slug=re.escape(slug)), html, re.I))
    urls = [f"https://zerodha.com{p}/" for p in paths]
    return sorted(urls, key=lambda u: int(re.search(r"/page/(\d+)", u).group(1)))


def extract_text(html: str) -> tuple[str, str]:
    """Return (title, main article text) with menus, images and comments removed."""
    import trafilatura

    meta = trafilatura.extract_metadata(html)
    title = (meta.title if meta and meta.title else "").strip()
    text = trafilatura.extract(html, include_comments=False, include_tables=True,
                               include_images=False, favor_precision=True) or ""
    return title, text.strip()


@dataclass
class Fetcher:
    """Polite cached GET: each URL is fetched at most once, at most one request per `delay` seconds."""
    cache_dir: Path
    session: requests.Session = field(default_factory=make_session)
    delay: float = 2.0
    sleep: Callable[[float], None] = time.sleep
    fetched: int = 0
    _last: float = 0.0

    def get(self, url: str) -> str:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".html")
        if path.exists():
            return path.read_text(encoding="utf-8")
        wait = self.delay - (time.monotonic() - self._last)
        if self._last and wait > 0:
            self.sleep(wait)
        html = check(self.session.get(url, timeout=TIMEOUT), "zerodha varsity").text
        self._last = time.monotonic()
        self.fetched += 1
        path.write_text(html, encoding="utf-8")
        return html


@dataclass
class ModuleResult:
    slug: str
    chapters: int
    chars: int
    path: Path | None
    empty_chapters: list[str] = field(default_factory=list)


def fetch_module(slug: str, fetcher: Fetcher, out_dir: Path,
                 progress: Callable[[str], None] = print) -> ModuleResult:
    first = fetcher.get(f"{BASE}/module/{slug}/")
    chapters = chapter_links(first)
    for page_url in page_links(first, slug):  # older layouts paginate the chapter list
        for url in chapter_links(fetcher.get(page_url)):
            if url not in chapters:
                chapters.append(url)

    parts, empty = [], []
    for i, url in enumerate(chapters, 1):
        title, text = extract_text(fetcher.get(url))
        if len(text) < 200:
            empty.append(url)
            continue
        parts.append(f"## {title or url}\n\nSource: {url}\n\n{text}\n")
        progress(f"    [{i}/{len(chapters)}] {title[:70]}")

    if not parts:
        return ModuleResult(slug, 0, 0, None, empty)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"varsity-{slug}.txt"
    body = f"# Zerodha Varsity: {slug.replace('-', ' ').title()}\n\nSource: {BASE}/module/{slug}/\n\n" + "\n".join(parts)
    path.write_text(body, encoding="utf-8")
    return ModuleResult(slug, len(parts), len(body), path, empty)
