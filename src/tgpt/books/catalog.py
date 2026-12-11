"""SQLite catalog of every book/paper found, downloaded or indexed."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from tgpt.books.models import BookRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    title TEXT,
    authors TEXT,
    year TEXT,
    license TEXT,
    landing_url TEXT,
    file_url TEXT,
    fmt TEXT,
    subjects TEXT,
    score REAL,
    status TEXT DEFAULT 'found',   -- found | downloaded | duplicate | failed | no_file | indexed
    error TEXT,
    sha256 TEXT,
    path TEXT,
    pages INTEGER,
    has_text INTEGER,              -- 0 = probably scanned, needs OCR
    added_at TEXT,
    UNIQUE(source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_books_sha ON books(sha256);
"""


class Catalog:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def upsert(self, rec: BookRecord) -> bool:
        """Insert a new record. Returns False if it was already known (status is preserved)."""
        cur = self.db.execute(
            """INSERT OR IGNORE INTO books
               (source, source_id, title, authors, year, license, landing_url, file_url, fmt, subjects, score,
                status, added_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rec.source, rec.source_id, rec.title, json.dumps(rec.authors), rec.year, rec.license,
             rec.landing_url, rec.file_url, rec.fmt, json.dumps(rec.subjects), rec.score,
             "found" if rec.file_url else "no_file", datetime.now(timezone.utc).isoformat()),
        )
        self.db.commit()
        return cur.rowcount == 1

    def pending(self, min_score: float = 0, limit: int | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM books WHERE status='found' AND score >= ? ORDER BY score DESC"
        args: list = [min_score]
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        return list(self.db.execute(sql, args))

    def find_sha(self, sha: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT * FROM books WHERE sha256=? AND status IN ('downloaded','indexed')", (sha,)
        ).fetchone()

    def update(self, row_id: int, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE books SET {cols} WHERE id=?", (*fields.values(), row_id))
        self.db.commit()

    def rows(self, status: str | None = None) -> list[sqlite3.Row]:
        if status:
            return list(self.db.execute("SELECT * FROM books WHERE status=? ORDER BY score DESC", (status,)))
        return list(self.db.execute("SELECT * FROM books ORDER BY status, score DESC"))

    def counts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self.db.execute("SELECT status, COUNT(*) FROM books GROUP BY status")}
