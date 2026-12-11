"""Public-domain books found through Open Library and downloaded from the Internet Archive.

Only books with ebook_access == "public" are kept. "borrowable" books are in-copyright titles
lent one reader at a time through Controlled Digital Lending; they are NOT downloaded.

Open Library rules (https://openlibrary.org/developers/api):
- identify yourself: app name + contact email in the User-Agent (set TGPT_CONTACT_EMAIL in .env)
- max 1 request/s unidentified, 3/s identified; use search for batches; cache where possible
We stay at about 1 request per second either way.
"""
from __future__ import annotations

import time

import requests

from tgpt.books.http import TIMEOUT, check, make_session
from tgpt.books.models import BookRecord

SEARCH = "https://openlibrary.org/search.json"
IA_META = "https://archive.org/metadata/{ia}"
IA_FILE = "https://archive.org/download/{ia}/{name}"
FIELDS = "key,title,author_name,first_publish_year,subject,ia,ebook_access,language"


def parse_search(payload: dict) -> list[dict]:
    """Keep only public-domain works that have an Internet Archive scan."""
    return [d for d in payload.get("docs", []) if d.get("ebook_access") == "public" and d.get("ia")]


def pick_file(meta: dict) -> tuple[str, str] | None:
    """From archive.org item metadata, choose an OCR'd PDF, else the plain-text OCR."""
    if str(meta.get("metadata", {}).get("access-restricted-item", "")).lower() == "true":
        return None  # lending-only item, not public
    files = meta.get("files", [])
    for f in files:
        if f.get("format") == "Text PDF":
            return f["name"], "pdf"
    for f in files:
        if f.get("name", "").lower().endswith(".pdf"):
            return f["name"], "pdf"
    for f in files:
        if f.get("format") == "DjVuTXT" or f.get("name", "").endswith("_djvu.txt"):
            return f["name"], "txt"
    return None


def to_record(doc: dict, ia: str, file: tuple[str, str] | None) -> BookRecord:
    name, fmt = file if file else ("", "pdf")
    return BookRecord(
        source="openlibrary",
        source_id=ia,
        title=doc.get("title", ""),
        authors=doc.get("author_name", []),
        year=str(doc.get("first_publish_year") or "") or None,
        license="Public domain scan (Open Library 'public' / Internet Archive)",
        landing_url=f"https://openlibrary.org{doc.get('key', '')}",
        file_url=IA_FILE.format(ia=ia, name=name) if name else "",
        fmt=fmt,
        subjects=doc.get("subject", [])[:30],
    )


def search(terms: list[str], max_results: int = 100, session: requests.Session | None = None,
           delay: float = 1.0, pages_per_term: int = 2) -> list[BookRecord]:
    session = session or make_session()
    seen: set[str] = set()
    docs: list[tuple[dict, str]] = []
    for term in terms:
        for page in range(1, pages_per_term + 1):
            params = {"q": f'"{term}" AND ebook_access:public', "fields": FIELDS, "limit": 100, "page": page}
            payload = check(session.get(SEARCH, params=params, timeout=TIMEOUT), "openlibrary").json()
            time.sleep(delay)
            batch = parse_search(payload)
            for d in batch:
                ia = d["ia"][0]
                if ia not in seen:
                    seen.add(ia)
                    docs.append((d, ia))
            if len(payload.get("docs", [])) < 100:
                break
        if len(docs) >= max_results:
            break

    out = []
    for d, ia in docs[:max_results]:
        try:
            meta = check(session.get(IA_META.format(ia=ia), timeout=TIMEOUT), "archive.org").json()
            file = pick_file(meta)
        except Exception:
            file = None
        time.sleep(delay)
        out.append(to_record(d, ia, file))
    return out
