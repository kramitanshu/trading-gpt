"""Search legitimate open sources for trading books and papers, score them, and catalog them."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from tgpt.books.catalog import Catalog
from tgpt.books.models import BookRecord
from tgpt.books.relevance import score
from tgpt.books.sources import arxiv, dspace, gutenberg, openlibrary

# Edit freely. Each source gets the list that suits its search style.
ARXIV_TERMS = [
    "trading strategy", "technical analysis", "momentum", "mean reversion", "market microstructure",
    "order book", "options", "volatility", "risk management", "Indian stock market", "NSE",
]
BOOK_TERMS = [
    "stock market", "trading", "speculation", "technical analysis", "investment", "financial markets",
    "derivatives", "options", "portfolio", "behavioral finance",
]
GUTENBERG_TERMS = ["stock exchange", "stock exchanges", "stock market", "speculation", "wall street",
                   "investments", "securities", "commodity exchanges", "finance"]

OPENLIBRARY_TERMS = [
    "stock exchanges", "speculation", "stock market", "tape reading", "commodity exchanges",
    "investments", "wall street", "options", "futures",
]

ALL_SOURCES = ["arxiv", "gutenberg", "openlibrary"]  # oapen, doab: API restricted to approved addresses


def find(
    catalog: Catalog,
    sources: list[str] = ALL_SOURCES,
    max_per_source: int = 100,
    min_score: float = 3,
    cache_dir: Path = Path("data/books/cache"),
    searchers: dict[str, Callable[[], list[BookRecord]]] | None = None,
    progress: Callable[[str], None] = print,
) -> dict[str, dict[str, int]]:
    searchers = searchers or {
        "arxiv": lambda: arxiv.search(ARXIV_TERMS, max_results=max_per_source),
        "oapen": lambda: dspace.search("oapen", BOOK_TERMS, max_results=max_per_source),
        "doab": lambda: dspace.search("doab", BOOK_TERMS, max_results=max_per_source),
        "gutenberg": lambda: gutenberg.search(GUTENBERG_TERMS, cache_dir, max_results=max_per_source),
        "openlibrary": lambda: openlibrary.search(OPENLIBRARY_TERMS, max_results=max_per_source),
    }
    report = {}
    for name in sources:
        stats = {"found": 0, "relevant": 0, "new": 0}
        try:
            records = searchers[name]()
        except Exception as exc:
            progress(f"{name}: search failed ({exc})")
            report[name] = stats
            continue
        for rec in records:
            stats["found"] += 1
            rec.score = score(rec)
            if rec.score < min_score:
                continue
            stats["relevant"] += 1
            if catalog.upsert(rec):
                stats["new"] += 1
        progress(f"{name}: {stats['found']} results, {stats['relevant']} relevant, {stats['new']} new")
        report[name] = stats
    return report
