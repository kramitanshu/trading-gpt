# Trading GPT — Project Plan

A from-scratch, trading-focused model that learns from candle data and trading-book rules, gets tested in a no-lookahead replay simulator, and later grows a pre-market news-sentiment module running alongside it.

---

## 1. Core idea

- A beginner learns from books and tutorials, then practises. The AI does the same:
  - **Books** → rules (setups, risk management)
  - **Candles** → experience (pattern recognition)
  - **Simulator** → practice with dummy money on unseen data
- Built **from scratch** (nanoGPT-style, inspired by Andrej Karpathy's "GPT from scratch").
  - Benefit: no hindsight. The model has never "read" about past crashes or events.

### Why not train only on book text?
A text-only model learns to *write* like a trading book ("wait for a higher high with volume"), but it never sees a candle, so it can't link words to price data. Therefore:
- The model is trained on **tokenized candles**.
- Book knowledge is injected as **coded rules and features**.

---

## 2. Data

| Source | Use | Notes |
|---|---|---|
| Fyers API — 5 years of historical candles | Training + simulation | Use 1-min candles (check how far back second-level data goes) |
| Trading books (PDF, legitimately owned) | Setups + risk rules → code | Not used as raw training text |
| Own setups | Extra features | Must pass the same held-out test |
| Indian finance news (from go-live) | Sentiment module | See section 6 |

**Size check:** 5 yrs × 250 days × 375 min ≈ 470k candles per stock → ~23M samples across 50 stocks. That's enough for a small model.

### Split
- **Train:** first ~50%
- **Validation:** next ~30% (tuning, setup checks)
- **Final test:** last ~20%. Touch it **once**, at the end.
- Walk-forward testing is preferred over a single split.

---

## 3. Model

1. **Candle tokenizer:** convert each candle → (return, range, volume) normalized → binned into a vocabulary of "pattern tokens" (e.g. token 47 = small up, high volume).
2. **Transformer (modified nanoGPT):** predicts the next candle-token or return distribution from the candle sequence.
3. **Book/own-setup features:** flags such as `setup_breakout = 1`, `setup_pullback = 1` added as inputs.
4. **Optional: reinforcement learning** (e.g. PPO) in the simulator on the training half, rewarding profit and penalizing drawdown, so it learns *when* to act on setups.

**Expectation:** ~51–54% directional accuracy is normal. Judge by **profit after costs** and **drawdown**, not accuracy.

---

## 4. Replay simulator (no lookahead)

| Component | Role |
|---|---|
| Replayer | Feeds data one candle at a time; the future is hidden |
| Setup scanner | Code checks book/own rules every candle |
| Model | Decides enter / skip / stop / target when relevant |
| Risk manager (hard-coded) | 1% risk per trade, stop-loss, max daily loss; model can't override |
| Paper broker | Dummy coins, realistic fills, Indian charges (brokerage, STT, GST, stamp duty), slippage |
| Journal | Every trade + reasoning/inputs |
| Metrics | Win rate, expectancy, max drawdown, Sharpe, profit after costs |

Optional **reflection loop:** after each batch, review the journal for losing patterns and feed the lessons back into the next training/tuning round.

---

## 5. Live architecture (microservices, from go-live Monday)

**Champion / challenger:** the mature candle model trades (paper first); the news system grows in **shadow mode** beside it.

| # | Service | Job |
|---|---|---|
| 1 | Market data | Live candles from Fyers WebSocket → DB |
| 2 | Champion model | Frozen candle + book model, generates signals |
| 3 | Risk manager | Gatekeeper for every order |
| 4 | Paper broker | Simulated execution + charges |
| 5 | News collector | ~8:30 AM IST, scrapes publisher RSS, keeps only articles timestamped before 9:00 |
| 6 | Sentiment | Scores articles → one morning record per day |
| 7 | Journal & evaluation | Logs trades + sentiment, compares daily |

- Communication: shared **Postgres** and/or **Redis** queue.
- Each service can be updated or restarted independently.
- Scheduler (cron) for pre-market jobs.

---

## 6. News sentiment module (the "growing" system)

### Sources: Indian finance publishers only
No influencers, YouTube, Twitter/X or Reddit.
- **News:** Economic Times Markets, Moneycontrol, Business Standard, Mint, Financial Express, BusinessLine, CNBC-TV18 (web)
- **Magazines:** Business Today, Fortune India, Outlook Business, Dalal Street Investment Journal
- Use headlines + first paragraph. Respect each site's terms/robots.txt and paywalls.

### Rules
- Run **once, pre-market** (not continuously).
- Only articles published **before ~9:00 AM IST**. Use the original publish time, not "updated at".

### Scoring (keeps the from-scratch spirit)
- Start: **Loughran-McDonald** finance word list (transparent, no outside market knowledge).
- Later: own classifier trained on headlines labelled by **tone**, never by next-day price (that leaks the answer).

### Daily "morning token" features
- **Mood:** overall market sentiment, -1 to +1
- **Surprise:** today vs 20-day average (often more useful than level)
- **Volume:** number of articles (crowded narrative)
- **Per-stock** sentiment where available

### Goal
Learn whether retail-facing media sentiment works **with** the market or **against** it (e.g. extreme euphoria reverses, mild optimism follows through), and use that as a morning bias.

### Growth phases
1. **Months 0–6 (shadow):** record only; compare sentiment with the day's move and the champion's results. ~20 data points/month, so 6 months ≈ 120 days minimum.
2. **Challenger account:** second paper account where sentiment adjusts the champion's trades (e.g. halve size when sentiment opposes the trade, skip extreme mornings). The champion stays unchanged.
3. **Promotion:** if the challenger beats the champion on profit after costs **and** drawdown over enough days, it becomes the new champion.

---

## 7. Parallel processing

The replay of **one timeline** stays sequential (that's what keeps the future hidden). Almost everything else can run in parallel.

| Part | How | Tool |
|---|---|---|
| Fyers history download | Many stocks/date ranges at once, within the rate limit | `asyncio` / thread pool |
| Tokenizing + features | One process per stock | `multiprocessing`, `joblib` |
| Setup scanning | Vectorize rules over all candles | `numpy`, `pandas`, `numba` |
| Model training | GPU; multi-GPU if available | PyTorch (DDP) |
| Backtests | Each stock × params × walk-forward window is an independent job | `multiprocessing`, Ray |
| News scraping | All publishers concurrently | `asyncio` + `aiohttp` |
| Live services | Independent microservices | Docker |

**Portfolio simulation with shared capital:** (1) compute signals for every stock in parallel → (2) merge in time order through one risk manager + paper broker.

**Priorities:** vectorize first (often 10–100×) → parallel backtests (e.g. 50 stocks × 10 params × 5 windows = 2,500 jobs) → GPU training.
**Cautions:** fix random seeds; each worker writes its own output file, then merge.

---

## 8. Language choice (hybrid)

| Part | Language | Why |
|---|---|---|
| Training (tokenizer, nanoGPT, RL), research | **Python + PyTorch** | GPU code is C++/CUDA underneath; best ecosystem |
| Replay simulator / backtest engine | **Rust** (or C++) | Hot loop over millions of candles |
| Live microservices (data feed, news, journal) | **Go** | Easy concurrency, simple deployment |
| Live risk manager + paper broker | **Rust or Go** | Reliability, predictable latency |

**Path:** build everything in Python → profile → rewrite only the bottleneck in Rust, called from Python via **PyO3** → build live services in Go once the strategy is proven.
The Fyers API is mainly used via its Python SDK; from Go/Rust, call its REST/WebSocket endpoints directly (check their docs for other official SDKs).

---

## 9. AI analyst layer (LLM / RAG / agents)

**Design rule:** the LLM layer **explains, researches and reports. It never places trades.** The from-scratch candle model stays the only trader, so no outside knowledge or hindsight leaks in.
Use a local model (Qwen/Llama via **Ollama**) to keep it free and private, or an API.

### 9.1 RAG over books
- **Structure-aware chunking:** by chapter/section, tagged with book, chapter, page, setup name.
- **Hybrid retrieval:** BM25 (exact jargon such as "VWAP", "pin bar") + embeddings → reranker.
- **Setup cards:** LLM extracts each setup into JSON (conditions, entry, stop, target, page ref) → reviewed by you → coded into the setup scanner.
- **Trade explainer:** when a trade fires, retrieve the matching card + passages → "Took this because… (Book X, p. 142)".
- **Conflict finder:** flags books that disagree (trade breakouts vs fade them) → backtest both.
- **Eval:** 50 questions with known page answers; measure retrieval accuracy.

### 9.2 LLM trade-journal assistant
- **Inputs per trade:** setup, entry/exit, P&L, time of day, morning sentiment, risk-rule hits.
- **Math via SQL/pandas:** the LLM writes queries and explains the results (avoids LLM arithmetic errors).
- **Daily/weekly reports**, e.g. "Breakouts lost 6/8 after 2 PM; pullbacks best on neutral-news days".
- **Mistake tagging:** bad setup / bad timing / stop too tight / market noise.
- **Lessons queue:** LLM proposes changes → you approve → tested on the **challenger** account only, never the champion.

### 9.3 LLM news pipeline
1. **Fetch:** publisher RSS at 8:30, keep only articles before 9:00 IST.
2. **Dedupe:** merge the same story across publishers (embedding similarity).
3. **Extract:** stocks, sectors, event type (results, RBI policy, FII flows, govt policy).
4. **Score:** structured JSON sentiment + short reason, stored **alongside** the Loughran-McDonald score. Compare both in shadow mode.
5. **Morning brief:** pre-market mood + key stories, one record per day.

### 9.4 Agentic orchestration (LangGraph)
- **Tools:** `search_books()`, `query_journal()`, `get_sentiment()`, `get_candles()`, `run_backtest()` (calls the Rust engine).
- **Morning agent (8:45 AM, scheduled):** brief + today's watch setups + sentiment risk note.
- **Research agent (on demand):** e.g. "Do breakouts work on very bearish mornings?" → plans → runs backtest → table + conclusion.
- **Guardrails:** read-only access to trading, no order placement, human approval for any change, every run traced (Langfuse / LangSmith).

---

## 10. Portfolio value & reporting

- **Core:** quant ML + systems. That covers a from-scratch transformer on non-text data, leak-free walk-forward backtesting, RL, microservices, Rust/Go performance work, and champion/challenger MLOps.
- **With section 9:** a hybrid quant + LLM project (RAG, agents, LLM pipelines). Fits ML engineer, quant developer, data scientist and backend/systems roles.
- **Report:** out-of-sample profit after costs, max drawdown, Sharpe, number of trades, not just accuracy (a 40% win rate can profit; 60% can lose).
- A rigorous, honest backtest that shows *why* something doesn't work is still a strong project.
- Before real money, check SEBI's current retail algo-trading rules and Fyers' requirements for automated orders.

---

## 11. Prior work & benchmarks

Most individual pieces have been tried. The combination (Indian intraday, from-scratch candle model + structured book rules + live clean news archive + "LLM explains, never trades") is uncommon.

| Work | What it does | How we use it |
|---|---|---|
| **Kronos** (Tsinghua; NeurIPS 2025 workshop / AAAI 2026), [arXiv 2508.02739](https://arxiv.org/abs/2508.02739), [GitHub](https://github.com/shiyu-coder/Kronos) | Open-source decoder-only foundation model on K-lines; tokenizer quantizes OHLCV into hierarchical discrete tokens; pre-trained on 12B+ K-line records from 45 exchanges; sizes from 4.1M params | Read its tokenizer before writing ours; **Kronos-mini/small = baseline our model must beat** |
| **TradingAgents** (UCLA/MIT), [arXiv 2412.20138](https://arxiv.org/abs/2412.20138) | Multi-agent LLM "trading firm": fundamental/sentiment/technical analysts, bull/bear researchers, traders, risk team, reflective agent | Design reference for the LangGraph agents |
| **FinMem** ([arXiv 2311.13743](https://arxiv.org/abs/2311.13743)) | LLM trading agent with layered memory + character design | Reference for the journal "lessons" memory |
| **FinAgent** | Multimodal LLM + tool retrieval + self-reflection | Reference for the reflection loop |
| **Nifty 50 news study** ([arXiv 2412.06794](https://arxiv.org/abs/2412.06794)) | News sentiment across topics significantly linked to Nifty 50 moves | Supports the sentiment module |
| **SENTInews** ([arXiv 2312.14978](https://arxiv.org/abs/2312.14978)) | Financial news sentiment analyzer for the Indian context | Possible comparison for our scorer |
| **GDELT sentiment + Nifty 50 LSTM study** (Pandey) | Leak-free test, 2018–2026; findings point to semi-strong efficiency of Indian equities | Reality check: edges are small; validate rigorously |

### Why many LLM agents skip structured book knowledge
They rely instead on:
1. **Pretraining:** the base LLM already absorbed trading concepts from the internet (Investopedia, forums, book summaries).
2. **Role prompts:** "You are a technical analyst…".
3. **Live inputs via tools:** prices, indicators, news, fundamentals.
4. **Reflection memory:** lessons from their own past trades.

Reasons: book copyright; pretraining "seems enough"; books are vague and contradictory, so they're hard to formalize; papers focus on agent architecture.
**Downside:** their knowledge is implicit, untraceable and can contain **hindsight** (the LLM may have read about the test period).
**Our differentiator:** explicit, cited, testable **setup cards** from books, plus a from-scratch model with no hindsight.

---

## 12. Pitfalls checklist

- [ ] No lookahead anywhere (timestamps, indicators, fills)
- [ ] Costs and slippage included
- [ ] Final test set touched only once
- [ ] Own "gut feel" setups tested on held-out data
- [ ] Don't trust patterns from a few weeks of news data
- [ ] Paper trade before any real money; treat output as research, not signals
- [ ] LLM layer is read-only, never places trades or edits the champion
- [ ] Fixed seeds + separate output files for parallel jobs

---

## 13. Build order

1. Fyers historical data loader + storage (parallel downloads)
2. Replay simulator + paper broker (Indian charges) + metrics, in Python
3. RAG over books → setup cards → code book setups + own setups + risk manager; baseline backtest
4. Candle tokenizer (study Kronos first) + nanoGPT model; train on first half; benchmark against Kronos-mini/small
5. Parallel backtests on validation, then final test
6. Profile → port the simulator hot loop to Rust (PyO3)
7. Live services (Go): market data, champion, risk, paper broker, journal
8. News collector + LLM news pipeline + sentiment in shadow mode (from Monday)
9. LLM trade-journal assistant + daily/weekly reports
10. LangGraph agents: morning agent + research agent, with tracing
11. Evaluate → challenger account → promotion decision

---

## 14. Week-by-week roadmap

Assumes solo, part-time (~15–20 hrs/week), comfortable with Python. Week 1 starts **Mon 23 Nov 2026**. Each week ends with a concrete **"Done when"**. If a week slips, push the rest back; don't skip the tests.

### Phase 0: Setup + start the news clock (Week 1)
| Wk | Build | Done when |
|---|---|---|
| 1 | Repo, Python env, Docker + Postgres; Fyers API app + login; **simple news collector** (publisher RSS → keep pre-9:00 IST articles → Loughran-McDonald score → DB), cron at 8:30 AM | Collector runs on its own every weekday morning |

### Phase 1: Data + simulator (Weeks 2–6)
| Wk | Build | Done when |
|---|---|---|
| 2 | Fyers historical loader (1-min, 5 yrs), parallel downloads, Parquet storage, data checks (gaps, holidays, splits) | 5 yrs of clean candles for your stock list on disk |
| 3 | Replayer (candle-by-candle, no lookahead) + dummy strategy (MA crossover) | Dummy strategy runs end-to-end; lookahead test passes |
| 4 | Paper broker: orders, fills, slippage, Indian charges (brokerage, STT, exchange fees, GST, SEBI fee, stamp duty) | Charges match a Fyers contract note for sample trades |
| 5 | Metrics + journal: win rate, expectancy, drawdown, Sharpe, equity curve report | One-command backtest report |
| 6 | Portfolio mode (shared capital, two-stage merge), parallel backtests, fixed seeds; buffer | 50 stocks backtest in parallel, reproducibly |

### Phase 2: Books → rules (Weeks 7–10)
| Wk | Build | Done when |
|---|---|---|
| 7 | PDF ingestion, structure-aware chunking, BM25 + embeddings, 50-question retrieval eval | Retrieval finds the right page for most eval questions |
| 8 | LLM setup-card extraction (JSON) + your review | Reviewed card library with page refs |
| 9 | Code setups (vectorized) + your own setups + hard-coded risk manager | All setups fire correctly on test charts |
| 10 | Baseline backtest on train + validation; first findings report | **Milestone 1:** do the book setups have an edge after costs? |

### Phase 3: From-scratch model (Weeks 11–18)
| Wk | Build | Done when |
|---|---|---|
| 11 | Study Kronos code; design candle tokenizer + vocabulary | Tokenizer encodes/decodes candles sensibly |
| 12 | Dataset pipeline (parallel tokenization), 50/30/20 split, setup + risk features | Train/val/test token files ready |
| 13 | Adapt nanoGPT; first training run (Colab/GPU) | Loss falls on train and val |
| 14 | Evaluate: direction accuracy, calibration vs random, simple rules, Kronos-mini | Benchmark table |
| 15 | Plug model into simulator (signals → risk → broker) | Model trades on validation in the simulator |
| 16–17 | Iterate tokenizer / features / size; walk-forward tests | Best config chosen on validation only |
| 18 | Optional RL (PPO) or buffer; **final test, once** | **Milestone 2:** out-of-sample results vs baseline + Kronos |

### Phase 4: Performance (Weeks 19–21)
| Wk | Build | Done when |
|---|---|---|
| 19 | Profile; pick hot loop; learn PyO3 basics | Bottleneck identified |
| 20–21 | Port replay/broker loop to Rust, call from Python | Identical results to Python version, much faster |

### Phase 5: Live services in Go (Weeks 22–27)
| Wk | Build | Done when |
|---|---|---|
| 22 | Infra: Docker Compose, Postgres, Redis, logging | Services start with one command |
| 23 | Market data service (Fyers WebSocket → DB) | Live candles stored during market hours |
| 24 | Champion model service (frozen model inference) | Live signals generated |
| 25 | Live risk manager + paper broker | Paper orders filled with charges |
| 26 | Journal service + monitoring/alerts | Daily trade log + health alerts |
| 27 | End-to-end live paper trading | **Milestone 3:** a full week of unattended paper trading |

### Phase 6: AI analyst layer (Weeks 28–33)
| Wk | Build | Done when |
|---|---|---|
| 28 | LLM news pipeline: dedupe, entity/event extraction, JSON sentiment (beside LM score) | Both scores stored daily |
| 29 | Morning brief generation | Brief saved every morning |
| 30 | Journal assistant: text-to-SQL, mistake tagging, weekly report | Weekly report auto-generated |
| 31 | Trade explainer (RAG → setup card + page citation) | Each trade has a cited explanation |
| 32 | LangGraph agents: tools, morning agent, research agent | Agent answers "do breakouts work on bearish mornings?" with a backtest |
| 33 | Guardrails (read-only, approvals) + tracing (Langfuse/LangSmith) | Every agent run traced; no order access |

### Phase 7: Evaluate + ship (Weeks 34–36)
| Wk | Build | Done when |
|---|---|---|
| 34 | Challenger account (sentiment adjusts size/skips); ~8 months of news data by now | Champion vs challenger running in parallel |
| 35 | Evaluation dashboard: profit after costs, drawdown, Sharpe, trades | Side-by-side comparison |
| 36 | README, architecture diagram, write-up of findings, demo video | **Milestone 4:** portfolio-ready project |

**Total:** ~36 weeks (~8–9 months part-time). Expect Phase 3 to stretch; Weeks 6 and 18 are buffers.

### Phase 8: F&O extension (Weeks 37–46, only after the spot model proves itself)
| Wk | Build | Done when |
|---|---|---|
| 37 | Check current SEBI F&O rules (expiries, lot sizes) + Fyers Prime expired-F&O history; download Nifty/BankNifty futures + option chains (`--oi`) | Chain data for ATM ±10 strikes, nearest 1–2 expiries, on disk |
| 38 | Chain alignment: one synchronized snapshot per minute (spot + futures + options), forward-fill stale strikes with a flag | Snapshot table with no lookahead |
| 39 | Features: moneyness (ATM±k), days to expiry, own Black-Scholes IV + Greeks, OI change, PCR, IV skew | Feature table validated against a broker's chain |
| 40 | Simulator upgrade: lot sizes, expiry settlement, F&O charges, bid-ask slippage estimate, freeze limits (buying only) | Options paper trades with correct costs |
| 41–42 | Two-stage decision: spot model = when + direction; strike/expiry chooser = book rules (e.g. ~0.5–0.6 delta, avoid high IV) | Rule-based options backtest |
| 43–44 | Triple-barrier labels → supervised timing; then RL (hold / buy CE at ATM+k / buy PE at ATM−k / exit), reward = P&L after costs − drawdown | Learned chooser beats rule chooser on validation |
| 45 | Parallel processing: vectorize per-minute chain features; parallel backtests across expiries/params | Full F&O backtest in reasonable time |
| 46 | Final test once; live shadow mode for F&O (paper only) | **Milestone 5:** F&O results vs spot-only |

**Data notes**
- **Snapshot, not separate streams:** at each minute, process all contracts together (parallel within the minute, sequential across time).
- **Represent options by position** (ATM+2 CE, 3 days to expiry), not by symbol, so the model generalizes across expiries.
- **About 40–80 contracts per minute** is about 30k candles a day, which is manageable.
- **Buying only at first** (capped risk). Selling needs margin modelling.

**Warnings**
- SEBI studies found ~9 in 10 individual F&O traders lose money.
- F&O amplifies both edge and mistakes.
- Paper trade first, then check SEBI's retail algo rules before going live.
