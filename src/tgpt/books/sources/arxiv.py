"""arXiv quantitative finance papers via the public API (https://info.arxiv.org/help/api/).

arXiv papers are free to read and download for personal use. Redistribution depends on each
paper's own license, so the files stay in your local research library.
"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET

import requests

from tgpt.books.http import TIMEOUT, check, make_session
from tgpt.books.models import BookRecord

API = "https://export.arxiv.org/api/query"
NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

# q-fin.TR trading & microstructure, q-fin.PM portfolio mgmt, q-fin.ST statistical finance,
# q-fin.RM risk mgmt, q-fin.CP computational finance, q-fin.PR pricing of securities
CATEGORIES = ["q-fin.TR", "q-fin.PM", "q-fin.ST", "q-fin.RM", "q-fin.CP", "q-fin.PR"]


def build_query(terms: list[str], categories: list[str] = CATEGORIES) -> str:
    cats = " OR ".join(f"cat:{c}" for c in categories)
    words = " OR ".join(f'all:"{t}"' if " " in t else f"all:{t}" for t in terms)
    return f"({cats}) AND ({words})"


def polite_pdf_url(url: str) -> str:
    """arXiv asks automated clients to use export.arxiv.org rather than the main site."""
    return re.sub(r"^https?://(www\.)?arxiv\.org/", "https://export.arxiv.org/", url)


def parse_feed(xml_text: str) -> list[BookRecord]:
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall("a:entry", NS):
        abs_url = (e.findtext("a:id", default="", namespaces=NS) or "").strip()
        arxiv_id = abs_url.rsplit("/abs/", 1)[-1]
        pdf = ""
        for link in e.findall("a:link", NS):
            if link.get("title") == "pdf" or link.get("type") == "application/pdf":
                pdf = link.get("href", "")
        if pdf and not pdf.endswith(".pdf"):
            pdf += ".pdf"
        out.append(
            BookRecord(
                source="arxiv",
                source_id=arxiv_id,
                title=" ".join((e.findtext("a:title", default="", namespaces=NS) or "").split()),
                authors=[a.findtext("a:name", default="", namespaces=NS) for a in e.findall("a:author", NS)],
                year=(e.findtext("a:published", default="", namespaces=NS) or "")[:4] or None,
                license="arXiv: free to read/download; check the paper's license before sharing",
                landing_url=abs_url,
                file_url=polite_pdf_url(pdf),
                fmt="pdf",
                subjects=[c.get("term", "") for c in e.findall("a:category", NS)],
                abstract=" ".join((e.findtext("a:summary", default="", namespaces=NS) or "").split()),
            )
        )
    return out


def search(terms: list[str], max_results: int = 100, session: requests.Session | None = None,
           page_size: int = 50, delay: float = 3.0) -> list[BookRecord]:
    """arXiv asks clients to wait ~3 seconds between API calls."""
    session = session or make_session()
    results: list[BookRecord] = []
    start = 0
    while start < max_results:
        params = {
            "search_query": build_query(terms),
            "start": start,
            "max_results": min(page_size, max_results - start),
            "sortBy": "relevance",
        }
        resp = check(session.get(API, params=params, timeout=TIMEOUT), "arxiv")
        batch = parse_feed(resp.text)
        results.extend(batch)
        if len(batch) < params["max_results"]:
            break
        start += len(batch)
        time.sleep(delay)
    return results
