"""Open-access academic books from OAPEN and DOAB (both DSpace REST APIs).

OAPEN:  https://library.oapen.org/rest/search?query=...&expand=metadata,bitstreams
DOAB:   https://directory.doabooks.org/rest/search?query=...&expand=metadata,bitstreams
DOAB often only lists metadata and links to the publisher; those records are kept without a file.
"""
from __future__ import annotations

import requests

from tgpt.books.http import TIMEOUT, check, make_session
from tgpt.books.models import BookRecord

SOURCES = {
    "oapen": "https://library.oapen.org",
    "doab": "https://directory.doabooks.org",
}


def _meta(item: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for m in item.get("metadata") or []:
        out.setdefault(m.get("key", ""), []).append(m.get("value", ""))
    return out


def parse_items(items: list[dict], source: str) -> list[BookRecord]:
    base = SOURCES[source]
    out = []
    for item in items:
        md = _meta(item)
        handle = item.get("handle") or ""
        file_url = ""
        for bs in item.get("bitstreams") or []:
            if bs.get("mimeType") == "application/pdf" and bs.get("bundleName", "ORIGINAL") == "ORIGINAL":
                link = bs.get("retrieveLink", "")
                file_url = link if link.startswith("http") else base + link
                break
        rights = [v for k, vs in md.items() if "rights" in k or "license" in k for v in vs]
        out.append(
            BookRecord(
                source=source,
                source_id=handle or str(item.get("uuid", "")),
                title=(md.get("dc.title") or [item.get("name", "")])[0],
                authors=md.get("dc.contributor.author", []) or md.get("dc.contributor.editor", []),
                year=(md.get("dc.date.issued") or [None])[0],
                license="; ".join(rights) or "Open access (OAPEN/DOAB); see landing page",
                landing_url=f"{base}/handle/{handle}" if handle else "",
                file_url=file_url,
                fmt="pdf",
                subjects=md.get("dc.subject.other", []) + md.get("dc.subject.classification", []),
                abstract=(md.get("dc.description.abstract") or [""])[0],
            )
        )
    return out


def search(source: str, terms: list[str], max_results: int = 100,
           session: requests.Session | None = None, page_size: int = 50) -> list[BookRecord]:
    session = session or make_session()
    base = SOURCES[source]
    query = " OR ".join(f'"{t}"' if " " in t else t for t in terms)
    out, offset = [], 0
    while offset < max_results:
        params = {"query": query, "expand": "metadata,bitstreams",
                  "limit": min(page_size, max_results - offset), "offset": offset}
        resp = check(session.get(f"{base}/rest/search", params=params, timeout=TIMEOUT,
                                 headers={"Accept": "application/json"}), source)
        items = resp.json()
        if not isinstance(items, list) or not items:
            break
        out.extend(parse_items(items, source))
        if len(items) < params["limit"]:
            break
        offset += len(items)
    return out
