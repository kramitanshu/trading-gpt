"""Download files politely, verify them, dedupe by hash, and index local PDFs you already own."""
from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests

from tgpt.books.catalog import Catalog
from tgpt.books.http import TIMEOUT, SourceRefused, make_session
from tgpt.books.sources.arxiv import polite_pdf_url
from tgpt.books.models import BookRecord

MAX_BYTES = 200 * 1024 * 1024
SIGNATURES = {"pdf": b"%PDF", "epub": b"PK"}


def slugify(text: str, max_len: int = 80) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return s[:max_len] or "untitled"


def pdf_info(path: Path) -> tuple[int | None, bool | None]:
    """Page count, and whether the first pages contain extractable text (False = probably scanned)."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = len(reader.pages)
        sample = "".join((reader.pages[i].extract_text() or "") for i in range(min(pages, 5)))
        return pages, len(sample.strip()) > 200
    except Exception:
        return None, None


def _download_one(session: requests.Session, url: str, dest: Path, fmt: str) -> str:
    """Stream to a temp file, check size and file signature, return sha256."""
    sha = hashlib.sha256()
    tmp = dest.with_suffix(dest.suffix + ".part")
    total = 0
    try:
        with session.get(url, stream=True, timeout=TIMEOUT) as resp:
            if resp.status_code == 403:
                raise SourceRefused("site refused automated download (403)")
            resp.raise_for_status()
            with open(tmp, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=1 << 16):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ValueError("file larger than 200 MB, skipped")
                    sha.update(chunk)
                    fh.write(chunk)
        sig = SIGNATURES.get(fmt)
        if sig:
            with open(tmp, "rb") as fh:
                head = fh.read(len(sig))
            # file is closed here, so deleting it works on Windows too
            if head != sig:
                raise ValueError(f"not a real {fmt} file (probably an HTML page or login wall)")
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)  # never leave half-downloaded files behind, whatever went wrong
        raise
    return sha.hexdigest()


def download_pending(
    catalog: Catalog,
    root: Path,
    min_score: float = 3,
    limit: int | None = None,
    per_host_delay: float = 2.0,
    session_factory: Callable[[], requests.Session] = make_session,
    progress: Callable[[str], None] = print,
) -> dict[str, int]:
    """Parallel across hosts, sequential (with a delay) within each host."""
    rows = catalog.pending(min_score=min_score, limit=limit)
    by_host: dict[str, list] = defaultdict(list)
    for r in rows:
        by_host[urlparse(polite_pdf_url(r["file_url"])).netloc].append(r)
    stats = defaultdict(int)
    lock = threading.Lock()

    def worker(host_rows: list) -> None:
        session = session_factory()
        for i, r in enumerate(host_rows):
            if i:
                time.sleep(per_host_delay)
            dest_dir = root / r["source"]
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"{slugify(r['title'])}-{slugify(r['source_id'], 30)}.{r['fmt']}"
            try:
                sha = _download_one(session, polite_pdf_url(r["file_url"]), dest, r["fmt"])
                with lock:
                    dup = catalog.find_sha(sha)
                    if dup is not None:
                        dest.unlink(missing_ok=True)
                        catalog.update(r["id"], status="duplicate", sha256=sha, path=dup["path"])
                        stats["duplicate"] += 1
                        progress(f"  duplicate of '{dup['title']}': {r['title']}")
                        continue
                    pages, has_text = pdf_info(dest) if r["fmt"] == "pdf" else (None, None)
                    catalog.update(r["id"], status="downloaded", sha256=sha, path=str(dest), pages=pages,
                                   has_text=None if has_text is None else int(has_text))
                    stats["downloaded"] += 1
                    progress(f"  ok [{r['source']}] {r['title'][:70]}")
            except Exception as exc:
                with lock:
                    catalog.update(r["id"], status="failed", error=str(exc)[:500])
                    stats["failed"] += 1
                    progress(f"  failed [{r['source']}] {r['title'][:60]}: {exc}")

    with ThreadPoolExecutor(max_workers=max(1, min(8, len(by_host)))) as pool:
        list(pool.map(worker, by_host.values()))
    return dict(stats)


def index_local_folder(catalog: Catalog, folder: Path, progress: Callable[[str], None] = print) -> dict[str, int]:
    """Catalog PDFs you already own (bought/licensed). Files are not copied or moved."""
    stats = defaultdict(int)
    for path in sorted(Path(folder).expanduser().rglob("*.pdf")):
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if catalog.find_sha(sha):
            stats["duplicate"] += 1
            continue
        title = path.stem
        try:
            from pypdf import PdfReader

            meta = PdfReader(str(path)).metadata
            if meta and meta.title and meta.title.strip():
                title = meta.title.strip()
        except Exception:
            pass
        rec = BookRecord(source="local", source_id=sha[:16], title=title, license="Owned by user",
                         landing_url=str(path), fmt="pdf")
        catalog.upsert(rec)
        row = catalog.db.execute("SELECT id FROM books WHERE source='local' AND source_id=?", (sha[:16],)).fetchone()
        pages, has_text = pdf_info(path)
        catalog.update(row["id"], status="indexed", sha256=sha, path=str(path), pages=pages,
                       has_text=None if has_text is None else int(has_text))
        stats["indexed"] += 1
        flag = "" if has_text else "  (no text found: probably scanned, needs OCR)"
        progress(f"  indexed {title[:70]} ({pages} pages){flag}")
    return dict(stats)
