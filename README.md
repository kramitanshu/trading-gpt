# Trading GPT: data tools (Week 1–2)

Two tools from the project plan:

1. **Fyers history downloader:** resumable, rate-limited, parallel download of 1-min (or any) candles to Parquet, plus data-quality checks.
2. **Trading book finder:** searches legitimately free sources (arXiv q-fin, OAPEN, DOAB, Project Gutenberg), scores relevance, downloads politely, dedupes, and catalogs your own PDFs.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pip install -r requirements-fyers.txt                  # Fyers SDK's dependencies (newer, prebuilt versions)
pip install --no-deps fyers-apiv3                      # the SDK itself; --no-deps avoids its old aiohttp pin
cp .env.example .env                                   # fill in your Fyers app details
pytest                                                 # 20 offline tests
```

Create the Fyers app at **myapi.fyers.in** with the **Market Data** permission. The redirect URI in `.env` must exactly match the one in the app.

## 1. Fyers history

```bash
python -m tgpt fyers-login                    # once each morning (tokens last one day)
python -m tgpt fetch-history                  # symbols from config/symbols.txt, 1-min, full Prime history (5 yrs)
python -m tgpt fetch-history --resolution D   # daily candles
python -m tgpt fetch-history --symbols NSE:SBIN-EQ --start 2022-01-01 --end 2022-12-31
python -m tgpt check-data                     # quality report per symbol
```

- **Resumable:** each 100-day chunk is saved as its own file in `data/candles/res_1/<SYMBOL>/`. Re-running skips finished chunks and refetches only the chunk that includes today.
- **Rate limits:** stays below Fyers Data API limits (Prime 10/s, 500/min; Standard 5/s, 50/min). If Fyers still returns a rate-limit error twice, the tool **stops on purpose**, because breaching the per-minute limit more than 3 times a day blocks the account for the rest of the day. Run it again later and it picks up where it stopped.
- **Size:** 12 symbols × 5 years ≈ 230 requests, which takes about a minute on Prime.
- **Timestamps** are converted to IST (`Asia/Kolkata`).
- **Quality checks:**
  - Checks for duplicates, broken OHLC (high < close, etc.), zero or negative prices, candles outside 09:15–15:30, and short days.
  - It also lists weekdays with no data. Most of those are exchange holidays, so compare them with NSE's holiday list.
- `--oi` adds open interest (for F&O later).

Load the data in Python:

```python
from tgpt.fyers.store import CandleStore
df = CandleStore("data").load("NSE:SBIN-EQ", "1")
```

## 2. Trading book finder

```bash
python -m tgpt books-find                        # search all sources, keep relevant results (score >= 3)
python -m tgpt books-list --status found         # review before downloading
python -m tgpt books-download                    # polite: parallel across sites, 2 s gap per site
python -m tgpt books-varsity                     # Zerodha Varsity trading modules as clean text (~10 min first run)
python -m tgpt books-index-local ~/TradingBooks  # catalog PDFs you bought (not copied or moved)
python -m tgpt books-list
```

- Everything is stored in `data/books/catalog.sqlite` with its **license/source reason**, a SHA-256 hash for dedupe, page count, and a `has_text` flag (0 = scanned PDF, needs OCR before RAG).
- Statuses:
  - `found` (ready to download)
  - `downloaded`
  - `duplicate`
  - `failed` (e.g. the link returned an HTML page instead of a PDF)
  - `no_file` (metadata only; open the landing page)
  - `indexed` (your own files)
- Search terms are in `src/tgpt/books/finder.py`. Relevance keywords (and what counts as "trade policy, not trading") are in `src/tgpt/books/relevance.py`.

**Scope, on purpose:** this tool only pulls from sources that are free to download (public domain, open access, arXiv). Copies of commercial trading books on random sites are usually pirated, so it doesn't crawl for them. For books you own, use `books-index-local`.

## Layout

```
src/tgpt/
  config.py            paths, .env, plan limits
  __main__.py          CLI
  fyers/  auth.py ratelimit.py history.py store.py download.py checks.py
  books/  models.py relevance.py catalog.py files.py finder.py
          sources/ arxiv.py gutenberg.py dspace.py (OAPEN + DOAB)
config/symbols.txt     your universe (Fyers format, e.g. NSE:SBIN-EQ)
tests/                 offline tests with fake Fyers and fake HTTP
```

## 3. Candle model (TradingGPT)

Needs PyTorch: `pip install torch` (CPU). With an NVIDIA GPU, use the install command from pytorch.org instead.

```bash
python -m tgpt candles-build                 # 5-min bars + features + Varsity setup flags + labels
python -m tgpt dataset-build                 # tokenize, split 50/30/20 by date (stats fit on train only)
python -m tgpt setup-report                  # do the book setups have an edge? train vs validation
python -m tgpt train                         # model B: candles + book setups   -> runs/modelB_candles_books
python -m tgpt train --no-setups             # model A: candles only            -> runs/modelA_candles
python -m tgpt evaluate                      # model B on validation: metrics, confidence, backtest vs book rules
python -m tgpt evaluate --name modelA_candles
python -m tgpt evaluate --split test --final # ONCE, at the very end
```

What each step does:

- **candles-build:** resamples clean 1-min data to N-min bars (`--timeframe 5`). It computes:
  - ATR-scaled candle features
  - previous-day and opening-range levels
  - 30 setup flags from Varsity Module 2 (candlesticks, support/resistance, volume, MAs, RSI, MACD, Bollinger, confluence)
  - triple-barrier labels: entry at the next bar's open; target/stop of ±1.5 ATR; up to 12 bars; never overnight.
  Everything at bar t uses only bars ≤ t (there's a test for this).
- **dataset-build:** splits whole days in order: 50% train, 30% validation, 20% test. The tokenizer buckets and normalization come from train only.
- **setup-report:** for each book setup, how much more often its direction wins than the base rate, and its average result after costs, on train and validation. `holds_up = YES` means it held on both, with enough examples.
- **train:** a small causal transformer (about 0.8M params by default; roughly 15–25 min on a laptop CPU) learns two things together:
  - the next candle token (market "grammar")
  - the label (flat/up/down)
  It keeps the checkpoint with the best validation loss.
- **evaluate:**
  - accuracy and log loss vs naive baselines
  - a confidence-decile table
  - a cost-aware backtest at several confidence thresholds, compared with trading the book setups directly
  Costs (about 10 bps per round trip on ₹1L) are approximate; check them against a Fyers contract note in `src/tgpt/candles/backtest.py`.

Options: `--timeframe`, `--barrier`, `--horizon` (pass the same values to every step), `--context`, `--d-model`, `--layers`, `--steps`, `--device cuda`.

## 4. Market structure (PDH/PDL, level events, VIX)

```bash
python -m tgpt find-symbol VIX                       # find India VIX's exact Fyers symbol (e.g. NSE:INDIAVIX-INDEX)
python -m tgpt fetch-history --symbols NSE:INDIAVIX-INDEX
python -m tgpt clean-data --symbols NSE:INDIAVIX-INDEX
python -m tgpt candles-build && python -m tgpt dataset-build   # rebuild: adds structure features + labels
python -m tgpt structure-report                      # break rates by gap / VIX distance; continue vs reject vs chop

# two-stage training: learn the candle language, then fine-tune with structure weighted highest
python -m tgpt train --name pre --struct-weight 0 --lm-weight 1
python -m tgpt train --name structure --init-from pre          # default weights: next-candle 0.1, decision 1, structure 3, near-level x5
python -m tgpt evaluate --name structure                       # now includes a MARKET STRUCTURE section
```

- **Structure labels:**
  - **brk_hi / brk_lo:** will the rest of today break yesterday's high / low?
  - **Level events:** the first approach of PDH / PDL each day, labelled continue / reject / chop. They're measured over 2 hours from that bar's close, with a 2.5 ATR threshold, so the moves are large compared with costs.
- **VIX features:**
  - VIX level
  - the implied move for the rest of the day
  - how many implied sigmas price needs to reach PDH / PDL
- **Weights:**
  - `--struct-weight` (structure lessons)
  - `--lm-weight` (next candle)
  - `--near-weight` (bars near key levels count more)
  - `--select-by structure|decision`

## 5. F&O: expired options (Nifty / Bank Nifty)

Fyers' Expired F&O Data API gives 1-minute candles with open interest, IV and Greeks for expired contracts (NSE from Oct 2018).

```bash
python -m tgpt options-download --underlying NSE:NIFTY50-INDEX                 # last 2 years, 3 days before each expiry, ±10 strikes
python -m tgpt options-download --underlying NSE:NIFTYBANK-INDEX --start 2024-01-01
python -m tgpt strangle-report --underlying NSE:NIFTY50-INDEX --target 10 --entry-times 13:00,13:30,14:00 --lot-size 75
python -m tgpt candles-build --only-index && python -m tgpt dataset-build      # structure model on indices only
```

- **options-download:** for each expiry it takes the spot range over the last `--days-before` trading days and downloads every strike within `--strikes` steps of it, calls and puts. It's resumable, so re-running skips files already downloaded. Expect roughly 80–120 contracts per weekly expiry.
- **strangle-report** tests the "cheap strangle late in the day" idea on real premiums:
  - At each entry time, it buys the out-of-the-money CE and PE priced nearest the target. A leg is skipped if nothing is between 0.5× and 2× the target.
  - Each leg is sold at the take-profit multiple, otherwise at the exit time.
  - Charges and slippage are included.
  - Results are grouped by entry time × days to expiry, by year, and by distance to yesterday's high or low in VIX sigmas.
  - Every trade is saved to `data/reports/`.
- **Set `--lot-size` to the current lot size** and check `OptionCosts` (`src/tgpt/options/strangle.py`) against a contract note. STT rates and lot sizes have changed over time.

## 6. Your premium-chart strategy (option buying)

```bash
python -m tgpt model-predict --name structure --symbol NSE:NIFTY50-INDEX     # TGPT's break probabilities per 5-min bar
python -m tgpt premium-report --underlying NSE:NIFTY50-INDEX --model structure --lot-size 75
```

- **Strikes:** the call nearest yesterday's high and the put nearest yesterday's low, each day. `--strike-offsets 0,1` adds one step further out of the money.
- **Setups,** on 5-minute **premium** candles:
  - **False breakdown:** the premium breaks below its base (the lowest low of the last 6 candles), then closes back above it within 3 candles.
  - **Elimination:** at the base, 2+ bearish candles are wiped out by one bullish candle closing above all their opens.
- **Trade rules:**
  - Entry at the next candle's open.
  - Stop at the setup low.
  - After every completed 5-minute candle, the stop moves up to that candle's low (trailing).
  - Exit when the stop is hit (checked minute by minute), otherwise at 15:15.
  - No entries before 09:30 or after 14:45.
- **Model filter (`--model`):** trades are grouped by TGPT's probability that spot breaks that level later in the day, or "level already broken". Judge it on the **val** period. The **test** period stays hidden until `--final`.
- **Adjustable:** `--lookback`, `--max-reclaim`, `--min-red`, `--first-entry`, `--last-entry`, `--exit-time`, `--min-premium`, `--setups false_breakdown` (one setup only).
