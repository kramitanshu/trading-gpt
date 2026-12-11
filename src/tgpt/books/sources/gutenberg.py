"""Public-domain books from Project Gutenberg, searched in its official offline CSV catalog.

The catalog (https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz, ~14 MB unzipped) is
downloaded once and cached for 7 days, then searched locally. This avoids slow third-party APIs.
Books are fetched as plain UTF-8 text, the easiest format for RAG.
"""
from __future__ import annotations

import csv
import gzip
import io
import re
import time
from pathlib import Path

import requests

from tgpt.books.http import TIMEOUT, check, make_session
from tgpt.books.models import BookRecord

CATALOG_URL = "https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz"
CACHE_DAYS = 7


def load_catalog(cache_dir: Path, session: requests.Session | None = None) -> str:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / "pg_catalog.csv.gz"
    fresh = path.exists() and (time.time() - path.stat().st_mtime) < CACHE_DAYS * 86400
    if not fresh:
        session = session or make_session()
        resp = check(session.get(CATALOG_URL, timeout=TIMEOUT), "gutenberg")
        data = resp.content
        if data[:2] != b"\x1f\x8b":  # requests may have un-gzipped it already
            data = gzip.compress(data)
        path.write_bytes(data)
    return gzip.decompress(path.read_bytes()).decode("utf-8")


def _matches(text: str, terms: list[str]) -> bool:
    text = text.lower()
    return any(re.search(r"\b" + re.escape(t.lower()) + r"\b", text) for t in terms)


def parse_catalog(csv_text: str, terms: list[str], language: str = "en") -> list[BookRecord]:
    out = []
    for row in csv.DictReader(io.StringIO(csv_text)):
        if row.get("Type") != "Text":
            continue
        if language and language not in (row.get("Language") or "").split("; "):
            continue
        title = (row.get("Title") or "").replace("\n", " ").strip()
        subjects = [s.strip() for s in (row.get("Subjects") or "").split(";") if s.strip()]
        shelves = [s.strip() for s in (row.get("Bookshelves") or "").split(";") if s.strip()]
        if not _matches(" ".join([title, *subjects, *shelves]), terms):
            continue
        book_id = row["Text#"].strip()
        out.append(
            BookRecord(
                source="gutenberg",
                source_id=book_id,
                title=title,
                authors=[a.strip() for a in (row.get("Authors") or "").split(";") if a.strip()],
                year=(row.get("Issued") or "")[:4] or None,
                license="Public domain in the USA (Project Gutenberg); check the book page and your local law",
                landing_url=f"https://www.gutenberg.org/ebooks/{book_id}",
                file_url=f"https://www.gutenberg.org/ebooks/{book_id}.txt.utf-8",
                fmt="txt",
                subjects=subjects + shelves,
            )
        )
    return out


def search(terms: list[str], cache_dir: Path, max_results: int = 100,
           session: requests.Session | None = None) -> list[BookRecord]:
    return parse_catalog(load_catalog(cache_dir, session), terms)[:max_results]
