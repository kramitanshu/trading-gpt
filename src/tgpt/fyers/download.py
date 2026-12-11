"""Download many symbols in parallel. The shared rate limiter is the real speed cap;
worker threads just overlap network waiting time."""
from __future__ import annotations

from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from tgpt.fyers.history import AuthError, HistoryClient, RateLimited, candles_to_frame, date_chunks, max_days_for
from tgpt.fyers.ratelimit import DailyLimitReached
from tgpt.fyers.store import CandleStore


@dataclass
class DownloadSummary:
    planned: int = 0
    skipped: int = 0
    fetched: int = 0
    candles: int = 0
    errors: list[str] = field(default_factory=list)
    stopped_early: str | None = None


def download_history(
    client: HistoryClient,
    store: CandleStore,
    symbols: list[str],
    resolution: str,
    start: date,
    end: date,
    today: date,
    workers: int = 4,
    with_oi: bool = False,
    progress: Callable[[str], None] = print,
) -> DownloadSummary:
    summary = DownloadSummary()
    jobs = []
    for sym in symbols:
        for frm, to in date_chunks(start, end, max_days_for(resolution)):
            summary.planned += 1
            if store.has_chunk(sym, resolution, frm, to, today):
                summary.skipped += 1
            else:
                jobs.append((sym, frm, to))

    progress(f"{summary.planned} chunks planned, {summary.skipped} already on disk, {len(jobs)} to fetch")
    if not jobs:
        return summary

    def run(sym: str, frm: date, to: date) -> int:
        candles = client.fetch_chunk(sym, resolution, frm, to, with_oi=with_oi)
        store.write_chunk(candles_to_frame(candles, with_oi), sym, resolution, frm, to)
        return len(candles)

    fatal = (RateLimited, AuthError, DailyLimitReached)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run, *job): job for job in jobs}
        pending = set(futures)
        while pending:
            done, pending = wait(pending, return_when=FIRST_EXCEPTION)
            for fut in done:
                sym, frm, to = futures[fut]
                exc = fut.exception()
                if exc is None:
                    n = fut.result()
                    summary.fetched += 1
                    summary.candles += n
                    progress(f"  {sym} {frm}..{to}: {n} candles  [{summary.fetched}/{len(jobs)}]")
                elif isinstance(exc, fatal):
                    summary.stopped_early = str(exc)
                    for p in pending:
                        p.cancel()
                    pool.shutdown(wait=True, cancel_futures=True)
                    progress(f"Stopped early: {exc}")
                    return summary
                else:
                    summary.errors.append(f"{sym} {frm}..{to}: {exc}")
                    progress(f"  ERROR {sym} {frm}..{to}: {exc}")
    return summary
