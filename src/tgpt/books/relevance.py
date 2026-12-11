"""Keyword relevance scoring, so 'trading' means markets, not trade policy or card games."""
from __future__ import annotations

import re

from tgpt.books.models import BookRecord

POSITIVE = [
    "trading", "trader", "technical analysis", "candlestick", "price action", "stock market", "stocks",
    "equity", "equities", "options", "derivatives", "futures", "volatility", "hedging", "portfolio",
    "risk management", "market microstructure", "algorithmic trading", "quantitative finance", "momentum",
    "backtest", "speculation", "investing", "investment", "asset pricing", "order book", "high-frequency",
    "financial markets", "securities", "market making", "mean reversion", "behavioral finance",
    "stock exchange", "stock exchanges", "wall street", "stock operator", "investor", "investors",
]
NEGATIVE = [
    "fair trade", "trade policy", "international trade", "trade agreement", "slave trade", "trade union",
    "emissions trading", "carbon trading", "card game", "trading cards", "free trade", "trade war",
    "fur trade", "trade route", "tariff",
]


def _count(terms: list[str], text: str) -> int:
    text = text.lower()
    return sum(len(re.findall(r"\b" + re.escape(t) + r"\b", text)) for t in terms)


def score(rec: BookRecord) -> float:
    title = rec.title or ""
    subjects = " ".join(rec.subjects)
    abstract = rec.abstract or ""
    pos = 3 * _count(POSITIVE, title) + 2 * _count(POSITIVE, subjects) + min(_count(POSITIVE, abstract), 5)
    neg = 3 * (_count(NEGATIVE, title) + _count(NEGATIVE, subjects)) + _count(NEGATIVE, abstract)
    return float(pos - neg)
