from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class BookRecord:
    source: str            # arxiv | gutenberg | oapen | doab | local
    source_id: str
    title: str
    authors: list[str] = field(default_factory=list)
    year: str | None = None
    license: str = ""      # why we're allowed to download it
    landing_url: str = ""  # human-readable page
    file_url: str = ""     # direct download (empty = metadata only)
    fmt: str = "pdf"       # pdf | epub | txt
    subjects: list[str] = field(default_factory=list)
    abstract: str = ""
    score: float = 0.0
