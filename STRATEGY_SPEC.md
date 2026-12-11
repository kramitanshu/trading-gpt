# Premium Strategy: Agreed Spec (v1)

Agreed rule by rule with the trader on 27 Nov 2026. **Nothing here is an assumption unless marked.** Change this file first, then the code.

## Rule 1: Instrument, strikes, levels
1. **Index:** Nifty 50.
2. **At 09:45:** R = spot × VIX ÷ 100 ÷ √252 (the total expected day range). VIX is calculated every day and no day is skipped.
3. **Initial strikes:** CE = spot + R/2, PE = spot − R/2, rounded to the 50-point step **towards spot**: CE rounds down (26,255 → 26,250), PE rounds up (25,970 → 26,000).
4. **No VIX recalculation** after 09:45. Spot levels drive strike choice afterwards.
5. **Spot levels ("bases")**, all on the same timeframe as the premium chart:
   - Today's high and low so far.
   - Opening range: the 09:15–09:45 high and low.
   - **Yesterday's high/low:** the level is the **close of the 5-minute candle that made the high** (or low). Its wick is a zone to monitor. Yesterday's final close is not used.
   - **Pullback base:** a pullback into Fibonacci **0.5–0.618** of today's move (low→high in an uptrend, high→low in a downtrend).  Measured on **wicks** (the day's true low and high so far, completed candles only); direction = which extreme came first.
   - **Channels (replace boxes):** drawn on **candle bodies only** (open/close, wicks ignored): slope = best-fit line through all body lows and body highs; lower line pushed down to the lowest body, upper line up to the highest body (parallel). Wicks are kept for triggers (FBD, elimination) and stop-loss only. Valid with **≥ 2 touches on one line + ≥ 1 on the other** (touch = a body within **10% of the channel width** of a line, so it scales across timeframes). Fit **both** a flat box and the sloped channel; **the narrower one wins**. Flat wins = **accumulation**; sloped wins = up/down channel by the sign of the slope. Broken when a candle **closes ≥ 5 pts beyond** the line, extended to that candle (wicks ignored). A channel can only break once it is **valid and ≥ 50 pts wide** (until then candles are just added). After a break, the next channel starts at the breakout candle. Segment = consecutive overlapping candles, ended by a close outside (detection rule still to be verified).
   - **Day channel:** same method on **15-min** candles from 09:15, refitted on every completed 15-min candle (never "broken", just redrawn). **Context only:** its direction and slope are logged with every trade; its lines are **not bases** for entries.
   - **Detection starts at 09:15** (structure is observed from the open); **trading starts at 09:45** (after the VIX setup). Each break is tagged **with_trend / against_trend / from_flat** for logging only.
6. **Strike from a level:** the **nearest strike** to the level's **near edge**, rounded towards spot (CE down, PE up): the strike most likely to become ATM first and then ITM.

## Rule 2: Charts
1. Spot and premium on the **same timeframe**. No indicators.
2. **Sync:** on the setup candle, spot moves in the trade's direction **and** holds or reclaims its level (a spot FBD or pullback bounce for a CE; the mirror for a PE).
3. **Premium accumulation zone:** **≥ 4 consecutive candle bodies** inside one box (wicks ignored). Zone = their combined **body** low–high, **capped at 15% of the zone low** (= max SL; a candle whose body would widen the box past 15% does not join). No common-price requirement: candles may move freely inside the box. Minimum **4 candles on every timeframe**. **No channels on premium charts** (premium decays; channels are spot-only).
4. **Premium supply zone:** a **top rejection**: a candle makes a **new high** (above the previous 4 candles' highs), then price comes back and a later candle **closes below that top candle's low**, in one candle or several, with **no higher high in between**. Stored zone = the top candle's **whole range, low wick → high wick**; known from the closing candle onward. Old accumulation zones above the current premium also act as supply.
   - **Reaching supply** (wick touch) → move SL to **max(current SL, entry)**. A stop move, not a booking.
   - A **rejection from supply** counts only after price **breaks above the zone high (wick included)** and comes back: that's where option sellers' stops sit (the mirror of an FBD).
   - A single candle recovering **> 75%** of the move is the trade-trigger moment (exact use decided in step 4).
5. Premium zones and supply zones are remembered for **≤ 5 days** (the contract's life). Detected **per day** (no zone spans the overnight gap), from finished candles only.

## Rule 3: Setups
- **Location:** only **at a base**: an existing premium low or accumulation zone (≤ 5 days), or a new lower low. The setup low must be **inside the zone or within 5% of its edge**. **Never in the middle.**
- **No trades on premiums above ₹200.** (Observation, not a rule: accumulation usually happens under ₹100.)
- **Trigger B: red-candle elimination.** Take the last **2 consecutive red candles**. Within **1–3 consecutive green candles**, a green candle **closes above the highest wick** of those 2 reds.
- **Trigger C: false breakdown (FBD).** Price goes below the base (wick included), then a candle **closes back above it** (not just a wick) in the same candle or within the next **1–2** candles.
- A **base retest** isn't a separate trigger: price returns to a base and we wait for B or C there.

## Rule 4: Entry
- **Entry when the trigger completes** (the elimination close or the FBD reclaim close).
- The same setups run **independently on 1-, 2-, 4- and 5-minute** charts, with nothing shared. Each timeframe has **its own CSV logs**. Candle counts (4 candles, 1–3 greens, 1–2 candles to reclaim) stay **in candles** on every timeframe.
- **Next experiment, not v1:** entry methods: 1-minute refinement, a 50% pullback into the trigger candle, and the first pullback after the move.

## Rule 5: Stop
- **Stop = the setup's lowest wick − ₹0.50.**
- No "stop too wide" filter in v1. The **stop size as a % of the premium is logged** for analysis.

## Rule 6: Exits (bookings by premium % only, never by chart levels)
**4 lots per trade, whole-lot exits.**

| Entry premium | +50% | +100% | Last lot |
|---|---|---|---|
| **> ₹75** | Sell **2 lots**; stop → entry | Sell **1 lot**; stop → +50% | Step trail |
| **≤ ₹75** | No sale; stop → entry | Sell **3 lots**; stop → +50% | Step trail |

- **Step trail:** each new +50% step moves the stop to the previous step (+150% → stop +100%, +200% → stop +150%, …).
- **No candle-low trailing.**
- **A setup on the opposite side → exit 100%** and take the other side.
- **Everything closed at 15:15.**

## Rule 7: Filters
- New trades only between **09:45 and 15:15**. **Trade every day**, expiry day included.
- **No limit on trades per day.** The count is logged.
- **The model is NOT used for decisions in v1.** Its break probability is **logged with every trade** for later analysis.

## Rule 8: Risk
- No daily loss limit and no losing-streak limit.
- **One position at a time.** Re-entry allowed.
- **Logged for a later experiment:** what multiple simultaneous positions would have done.

## Logs and UI
- **Per timeframe, a daily summary:** trades, stop hits, runs (+1R / +2R / +100% reached), net ₹, average R.
- **Per trade:** times, strike, CE/PE, premium group, setup type, base, setup low, stop, stop % of premium, the spot sync result, each booking and stop move, exit reason, R, ₹, and the model probability.
- **Rejected setups log:** each setup that was seen but not taken, with the reason.
- **Viewer** (Streamlit + TradingView lightweight-charts): date and timeframe picker; spot and premium candles; entry, booking, stop-move and exit markers; shaded zones; the trade list.

## Costs
Approximate Indian option charges: ₹20 per order, STT on sells, exchange fees, SEBI fee, stamp duty, GST, and slippage ₹0.25 per side. **Check against a Fyers contract note.**

## Parked for after the raw version (logged, not built)
- **Zone merging:** merge a new zone into an overlapping older one only if the merged zone stays ≤ 15%; accumulation and supply zones never merge with each other. Zones live until the contract expires.
- **FBD approach rule:** must price sit at the base before the break (prior candle closes inside the base or within 5% above), or does falling through from above count?
- **Spot sync filter** (rule 2.2) and **trigger B (elimination)**: next after the raw trade loop.
- **75% single-candle recovery** as a trigger strength flag.
- **Entry at the retest** after the reclaim (vs the reclaim close).
- **10-day option download** so every day has 5 days of zone memory.
- **Costs and slippage** in the P&L; lot size fixed at **65** (current Nifty lot) for all years so results compare.
- **Viewer: full-contract premium chart.** Show the whole downloaded life of the contract (all ~5 days up to expiry) as one continuous chart, scrollable / pannable left-right (hide overnight and weekend gaps), not one day at a time, so premium structure across days is visible. Trades and zones drawn on it.
- **Costs model** (next): Fyers brokerage ₹20/order, STT on sell premium, exchange + SEBI fees, GST, stamp duty, plus slippage per side. First 5-min baseline (gross): 3,674 trades in ~2 years, win 24.8%, avg R 0.03, +₹3.25 lakh gross; estimated costs ~₹350–400/trade would make it net negative.

## This week's build list (logged 1 Dec 2026, not built yet)
1. **Revisit the ≤ ₹75 booking ladder.** FBD setups mostly form under ₹75 in the last 2–3 days before expiry (premium study: expiry day median ₹23, day before ~₹50; 71% of expiry-day FBDs under ₹40). The ≤ ₹75 exit rules need to fit that reality.
2. **Pre-trade target check.** Before taking an FBD, look above the entry: is there an accumulation/supply zone that price would hit before +50% / +100%? If a zone sits in the way, the target is unlikely: skip or adjust. (Very important.)
3. **Base → supply conversion.** Define when a broken base turns into supply (role reversal) and use it.
4. **Re-pick the strike when trading the reversal.** After a big move (e.g. PE gave 100%+), the opposite side should use the strike **near the current spot**, not the 09:45 strike. Monitor this especially at flip moments. (Experiment.)
5. **Zone width relative to the current premium (%),** checked against failed and successful setups on real charts in the review app.

## Pending code changes (given, not yet applied)
- `--max-premium` option, then test `--min-premium 30 --max-premium 150` on the tuning period (`tune_band`).
- Defaults block in `run_backtest.py` (₹10 lakh, max 3/day, never flip, 10% stop): verify there are no duplicate options.
- Rule question open: on expiry day / day before, use a strike closer to the money, or just skip cheap premiums?

## Results so far (tuning period Nov 2024 – Dec 2025, 5-min, ₹0.50 slippage)
- Combo (never flip + 10% stop + max 3/day): 686 trades, gross +₹2.09 lakh, costs ₹2.37 lakh, **NET −₹28k**, ₹10 lakh → ₹9.72 lakh, worst ₹9.47 lakh.
- Losing groups in the combo: premium < ₹30 (125 trades, ≈ −₹63k), premium ₹150–200 (37 trades, ≈ −₹51k).
- **Strike trail (built 2 Dec 2026, `--trail 50`, `--trail-dte`, `--dte`):** after 09:45, each further 50 pts that a 5-min spot candle closes beyond the 09:45 close moves the opposite-side strike 50 pts towards spot; ratchet only; the old strike is dropped for new setups. Regression with the trail off reproduced 686 trades / −₹28,421 exactly.
  - Trail on all days: NET −₹49k. Trailed-strike trades: 145, −₹80k (−₹552 each, counter-trend). 09:45-strike trades: 535, +₹31k.
  - dte 0,1 only: no trail −₹74k, trail +50 −₹25k (the trail helps near expiry).
  - **dte 2+ only, no trail: NET +₹45,359** (376 trades, net win 23.9%, lowest ₹9.78L). +₹39k Nov 2024–Jun 2025, +₹6k Jul–Dec 2025.
  - Mix (trail only on dte 0,1): NET +₹20,463 (686 trades), lowest ₹9.78L, peak ₹10.95L.
  - Capital needed (dte 2+, computed): max drawdown ₹89,460 + max trade ₹51,350 = ₹1,40,810 → +32% over ~13 months (≈ 29%/yr); drawdown = 64% of capital needed (gate ≤ 25–30%).
  - Premium study on the mix run (NET by dte): dte0 +₹7k, dte1 −₹32k, dte2 +₹6k, **dte3 +₹1.10L**, **dte4 −₹71k**. Under ₹30 −₹63k (mostly dte0). ₹75–150 on dte3 +₹1.31L (92 trades). ₹150–200 dte0 +₹30k = 1 trade (luck). Under ₹50 total ≈ −₹66k at 4 lots. Not yet checked for stability across halves.
  - Next (user, 2 Dec): set price rules per trading day + zone/base definitions first, then rerun.
- **Zone definition (user, 2 Dec evening):** every consolidation is a zone; longer stay = stronger accumulation. Formed at a low (after price dipped from its high) = base/support → trade FBDs there. Formed at a high = resistance → trade "with caution" (meaning still open). Role also depends on where the zone is vs current price. No fixed % thresholds: they depend on day volatility, and "one close above" must not prove a base.
  - Review findings: system bases sit too high (mid-range or opening chop); the real base is the launch pad at the bottom, often 3 candles, often from earlier days; the trigger itself is fine (2 Dec 2024 11:00 sweep + reclaim → rocket); false FBDs use up the 3/day budget (27 Nov 2024).
  - Being built to compare (`--zones box|structure|atr`, only the support/proof check changes, zone shape unchanged):
    - structure: formed at a low = came down from the last swing high without closing below the zone; proven = a later swing high ≥ one zone-width above the zone top. Swing = 2 candles each side.
    - atr: formed at a low = within 20 candles before, price was ≥ 2 avg ranges above the zone top; proven = later high ≥ 2 avg ranges above the zone top. Avg range = 14 candles.
  - Zone-rule tests on the mix (686 trades, +₹20,463 with `--zones box`): structure −₹1.58L, atr −₹1.16L, low (spring, no proof) −₹2.18L. Structure removed 390 trades (+₹13.7k, incl. the biggest winners) and added 259 retest trades (−₹1.64L): rally-first retests lose; springs make the money. Root cause: frozen 4-candle boxes chop long bases into pieces (seen in the viewer: staircase boxes on every pause).
  - Daily loss limit ₹6,000 (hard cap, checks the next trade's full stop): −₹83,740 vs +₹20,463; it blocks the winners that come after early stops. Keep ₹31,200 as a disaster brake only.
- **Basin zones (user, 4 Dec), `src/tgpt/strategy/basin.py`, separate from the box code:** built candle by candle like "trapping rain water", wicks used.
  1. Real fall (red close below the zone low): zone low = its low; zone high = the point price dropped from (previous green's high, else the red candle's open).
  2. Sweep (wick below, close back inside): only the zone low moves down.
  3. Entry: green close above the zone high; stop = zone low incl. wick. Re-armed only after a close back inside or a new fall. A pullback inside the zone changes nothing.
  4. Poke (green above the zone high without closing above, then a red): zone high extends to that green's high.
  5. Reset: highest price since the zone was built ≥ 50% above the close → rebuild from the tallest candle of the last 60 min (both numbers to test).
  6. Supply: zones above 2× the current premium are supply, not buying zones.
  - Log: FBD reclaims usually happen near the zone and go like rockets; later check FBDs only just below the zone, maybe with a candle limit.
  - Observation from a made-up test: a big breakout candle can make the entry far above the zone high, so the stop (zone low) can be very wide (e.g. entry 40, stop 17).
  - Viewer check (4 Dec): the rules track price correctly but make a zone + entry at every swing (24400 CE week: stars at nearly every bounce). User's real bands for that week: ~₹15–27 base, ~₹55–78 supply.
  - **To discuss (parked by user):** a basin counts as a base only if the same band mattered earlier in this expiry (extend it left to the contract's first day). Proposed test: an earlier swing low inside the band OR ≥ N earlier candles closed inside it. Same check with an earlier swing high = supply. History = ~5 days per contract (longer download possible).
  - 26 Nov 2024 PE 24150: one wide basin (~₹68–88) held for hours; with the stop at the zone low, the first entry would have survived the dip that stopped the box trade (10% stop), so fewer re-entries and fewer costs. Trade-off: wider stop → bigger loss per stopped trade.
  - v2 (4 Dec): reset 50% → **100%**; zones that held ≥ 30 min are **saved** when they move (fall or reset); viewer draws only saved zones (fixes the multiple drawing). **Room filter:** on dte 0/1/2 the nearest saved zone above the entry must be ≥ +100% (`--room-dte 0,1,2 --min-room 1.0`); no zone above = allowed (assumption). Basin runs with `--setup basin --stop-pct 0` (stop = zone low).
  - Test note: the rocket entry (entry 40, zone above at 79) had room +98%, just under 100% → blocked. Room is measured from the entry close; measuring from the zone high is an option.
  - Basin results on the mix settings (`--stop-pct 0`): no room −₹3.22L (651 trades, gross −₹98k, win 23.7%, avg win ₹8,457 / avg loss −₹3,268, median stop 20% below entry → needs ~28% win rate); room ≈ −₹1.07L (max 3/day) and ≈ −₹83k (no daily cap). Room rule ≈ +₹2.1L. Two room runs were corrupted by overlapping runs on the same `--out` folder → always use a fresh folder.
  - v3 (4 Dec, user review): **wicks count** — any candle that does not close above the zone high extends the zone high to its wick (replaces the poke rule); a zone **starts as the top of its first candle** (body top → high), so a big candle can't swallow the base; signals carry the zone start (in `break_at`) so the viewer draws the zone from where it began. Viewer entry marker moved to the signal candle's close.
  - v4 (4 Dec, user): after a real fall (red close below the zone low) the new zone **starts with the next candle** (its high/low incl. wicks) — the drop candle is never part of the base; a rebuild starts after the tallest candle. **Stop = lowest low of the last 3 candles** (incl. the entry candle), not the zone low. Watch: a red close just below the zone low restarts the zone, so a slowly drifting base may keep restarting.
  - v4 results: no room, max 3/day: 648 trades, gross +₹1.63L, NET −₹63,024, lowest ₹8.68L. **Room + no cap: 471 trades, gross +₹1.56L, costs ₹1.66L, NET −₹9,949**, lowest ₹8.56L; +₹24k to Jun 2025, −₹34k Jul–Dec 2025. Big days are expiry days (5 Dec 2024 +₹68,933; 28 Oct 2025 +₹30,900).
  - v4 + room premium study (NET by dte): dte0 −₹27k, dte1 −₹53k, dte2 −₹21k, **dte3 +₹1.15L**, dte4 −₹24k. Band ₹100–150 +₹2.14L (dte3 +₹1.41L on 42 trades; dte4 +₹58k); everything under ₹100 negative; under ₹50 ≈ −₹1.17L; ₹150–200 dte4 −₹95k. dte3 + ₹75–150 was also the mix's profit core → same pattern in two different setups.
  - Next (user): **fixed amount per trade instead of fixed 4 lots** (fair comparison across premium bands); basin viewer with month view + reviewed marking (`review_basin.py`).
  - **Sizing rule (user, 4 Dec):** fixed **₹50,000 per trade**; lots = floor(50,000 / (entry × 65)); fewer than **2 lots → skip**. Ladder purely in % of lots: **+50% → book 50% (round up)**, **+100% → book 40% of the original lots (round down)**, the rest (~10%) trails. Stop moves kept as before (+50% → entry, +100% → +50%, then one step behind). Note: with 3 or 5 lots the two bookings use up every lot, so nothing trails. Setting: `--amount 50000` (0 = old fixed 4 lots). User agreed (4 Dec): **at least 1 lot always trails** (KEEP_ONE_TRAILING = True), e.g. 5 lots → 3 / 1 / 1 trails, 3 lots → 2 / 0 / 1 trails. Built 4 Dec in trade_manager.py (+ logger lots column, run_backtest --amount). Regression with --amount 0 reproduced v5.1 exactly (428 / +₹34,772). ₹50k run (v5.1 zones): 383 trades, gross −₹76k, costs ₹5.93L, NET −₹6.69L; by band: ₹0–20 (expiry day) −₹5.18L, under ₹75 ≈ −₹9.8L, ₹100–150 +₹2.85L (dte3 +₹2.15L). Info runs (user ran them, 4 Dec; NOT conclusions): ₹50k + `--min-premium 75`: 192 trades, gross +₹4.24L, costs ₹1.09L, **NET +₹3,14,762**, lowest ₹9.16L (max DD ≈ ₹87k), win 35.9%, Nov 24–Jun 25 +₹99k, Jul–Dec 25 +₹2.16L. ₹50k + `--min-premium 100`: 131 trades, gross +₹3.94L, costs ₹67k, **NET +₹3,27,538**, lowest ₹9.56L (max DD ≈ ₹50k), win 39.7%, Nov 24–Jun 25 +₹1.94L, Jul–Dec 25 +₹1.34L. Caveat: cutoff picked on the same data (though ₹100–150 was the profit core in every study). Rerun both after the zone fix. **User (4 Dec): no conclusions on premium bands or a min premium yet — zone construction must be fixed first; revisit after.** Also fixed two flip-only bugs found in run_day (`type` instead of `typ` in used.append; old bars key in the flip-losing branch) — no effect on flip=never runs.
  - v5 (4 Dec, user review of Dec 2025 losers): zones were absorbing whole rallies (66→106, 60→100) because candles closing ABOVE the zone still stretched it via their wicks → **only candles that close inside the zone extend it**. **Breakout needs confirmation:** a green close above the zone high, then the next candle also closes above → entry at that close; a close at/below the high never triggers; a failed breakout does not move the zone high. **While red candles keep closing below the previous candle's low, the new zone waits** (the drop candles are never the base). Not caused by execution speed.
  - Seen: one loser (5 Dec 2025, −₹10,447) had a very wide 3-candle stop because the breakout candle had a huge lower wick.
  - **Correction (user, 4 Dec):** v5 went beyond what was asked. The user's rule was only: a green close AT or BELOW the zone-high line does not trigger (wait for a later candle); it was NOT "every breakout needs a 2nd confirming candle". v5.1 removes the 2-candle confirmation and the "zone waits while still falling" rule (my addition). **Working rule from now on: nothing is implemented unless the user asked for it; suggestions go to the list below until accepted or rejected.**
  - **Proposals awaiting accept/reject:**
    1. ✅ ACCEPTED (4 Dec): wick rule only for candles that CLOSE INSIDE the zone. v5.1 (+ room, no daily cap): 428 trades, gross +₹1.83L, costs ₹1.48L, **NET +₹34,772** (v4: −₹9,949), lowest ₹8.72L (−₹1.27L drawdown Nov 2024 → Mar 2025); Nov 2024–Jun 2025 −₹18.8k, Jul–Dec 2025 +₹53.5k. Best basin so far, beats the mix (+₹20,463).
    2. Zone waits while red candles keep closing below the previous candle's low. NOT tested alone: v5 bundled it with proposal 3, so the −₹92k can't be pinned on it. Open again (22 Nov 2024 PE 23350: the big drop candle started the zone → ₹98–139 box, −₹10,059).
    3. ❌ REJECTED by result: 2-candle breakout confirmation (v5 with proposals 2+3: −₹92,266).
    4. A failed breakout doesn't move the zone high.
    5. Pre-09:45 breakouts use up the zone's entry (side effect of re-arming) — decide: ignore pre-09:45 breakouts instead?
    6. Saved zones need ≥ 30 min (my number).
    7. Room measured from the entry close (vs from the zone high); no saved zone above = enough room.
    8. Re-arm only after a close back inside the zone or a new fall.
    9. "At the line": what counts as a close AT the zone high (exactly equal, or within a tolerance — how much?).
    10. FBD trigger on basin zones (sweep + reclaim of the basin low) as an alternative entry.
    11. Rally-base rule (rally → pause → rally zones, e.g. ₹135–165 on 17 Dec 2024).
    12. Minimum base duration before a breakout can trigger (v5.1 losers: 2–4 candle pauses inside a downtrend, e.g. 29 Nov 2024 PE 23900 ₹79–85 → −₹3,818). Number to be decided by the user.
    13b. (see 13 below)
    14. Zone ratchet in a choppy uptrend (v5.1, 2–3 Dec 2024 CE 24400: zone ₹31 → ₹145 over 2 days): after a breakout, a pullback candle that closes back inside with a wick above raises the zone high; repeated pullbacks ratchet the high up while the low stays at the original base. Options for the user: (a) freeze the zone high after the first breakout (related to proposal 4, also never tested alone), (b) zones expire (end of day / N candles), (c) rally-base rule (11).
    15. (user idea, 4 Dec, to confirm) Zone high = the opens of the 2 candles before the zone's first candle (where price dropped from), fixed at creation; the zone is NOT extended in price, only in time (it can last for days). Open question from the user: what if the previous candle's high is >10% above the zone's first candle? Options: (A) cap the zone high at first candle +10%; (B) use the first candle's own high (= earlier rule "zone starts after the big drop"); (C) skip the zone. Suggested: drop ≤ 10% → previous opens; drop > 10% → (B).
    16. (from user review, 4 Dec evening) 22 Nov 2024 PE 23350 (4 losers, −₹18.8k) and 29 Nov 2024 PE 23900 (3 losers, −₹18.9k): zones on almost every pause; only the ₹92–100 base on 22 Nov (held ~10:00–12:45, price left and came back) is a real base. After that base failed (FBD failure), price trended down all day. Its own trade (entry 3 candles after the base began, ~₹108) also lost: bounce to ~₹150 (+39%) missed the +50% booking, then stopped at the base low.
       User (4 Dec): ❌ 12 REJECTED — it would miss moves like a base at the open → rally → dip below that earlier base → rally (entry should come at the dip-and-reclaim, much earlier than the basin breakout). 16a: OK in principle but ON HOLD until base construction is right (with ratchet zones like 2–3 Dec CE 24400 ₹31–145 it would be useless). Priority: fix base construction (14/15) first; then 10 (FBD on earlier basin bases) for the dip-below-earlier-base case.
       Proposals for the user: 12 with N = 6 candles (base must be ≥ 30 min old before a breakout counts; would have blocked all 7 losers on these 2 days); 16a: after a ≥ 30-min base breaks down (red close below it), no more basin entries on that contract for the rest of the day.
    17. (user, 4 Dec evening) Next: `zone_replay.py` (candle-by-candle replay of basin zone construction for any contract/day; basin_track now also returns zone_start + an event label per candle — no behaviour change, checked identical signals/zones). User will send ≥ 20 screenshots, candle by candle, to show how zones should be built; AI part comes later as a separate section.
    13. History check (parked earlier): a zone counts only if the band mattered earlier in the expiry (29 Nov 2024 PE 23900 morning swing zone ₹115–131 → −₹5,721)., meaning of yellow lines, "caution" at resistance, min duration / growing zones, zone width.
  - Pattern: 3-trade days are mostly small losses; big winners come on 1–2 trade days (to investigate: max-per-day, re-entry after a stop).

## New rules proposed 2 Dec 2026 (to build + test; open points marked ?)
- **Premium < ₹50 → 8 lots.** At +50%: book 6 lots, stop → entry. At +100%: stop → +75%. Each further +50% step: stop → (that step − 25%) (+150% → +125%, +200% → +175%, …). The last 2 lots ride the trail.
- **Premium ₹100–150 → trade only 4–5 trading days before expiry.** (? counting: expiry day = 0 or 1)
- ? Premiums ₹50–100: keep the existing ladders (≤ ₹75 / > ₹75) with 4 lots?
- ? Premiums ₹150–200: no trades at all?
- Note: lots become a setting; ladder bookings become per-rule lot counts.

## Agreed order (2 Dec 2026)
1. ✅ Done 2 Dec 2026 (50-pt trail; see results). Fix strike selection first: monitor strikes near the current spot during the day (build-list item 4 + rule 1.6), not only the two 09:45 strikes.
2. Rerun the premium study (bands × days to expiry) on the tuning period with the new strike selection.
3. Only then decide the premium rules: 8-lot ladder under ₹50, ₹100–150 timing, premium caps. (Under-₹30 results so far are biased by drifted 09:45 strikes.)


## Zone replay cases from the user (collecting, 4 Dec 2026 →)
1. **5 Dec 2024 (expiry day), 12:45.** Code: zone ₹96–137.75 (started 10:55 after the crash to ~₹100); price chopped above (swings to ~₹195–200), came back down to ~₹105–110 around 12:10, then rocketed (12:45 candle closes ₹255). Code entered on the breakout above ₹137.75 at ~₹145 (star). User: it should have taken the **previous base** as the signal and **ignored everything above it as noise**. Open: which base exactly, which candle is the entry (FBD below the base low / turn-up at the base / break of the previous 3 candles' high), and when "noise" stops being ignored.
   - **Idea being considered (user, 4 Dec): once a base is constructed, price action ABOVE it is treated as noise** (no new zones / no trades from it); the signal is price coming back to that earlier base. Not built — details open (see case 1 questions).
2. **22 Nov 2024 PE 23350.** Base ~₹92–101 (10:00–12:45) is CORRECT (code agrees). It broke (~12:50) and was never reclaimed; price came back up into it from below and got **rejected (wick)** → the trades below it (13:55 at ~₹88, −₹2,128; 14:45 at ~₹70, −₹1,977) should NOT have been taken.
3. **26 Nov 2024 PE 24150 (−₹6,218).** Base 1 ~₹72–98 (09:30–11:45); rally to ~₹170; then a zone ~₹113–132 where price was **rejected 3 times** (supply/threshold); the code's lower zone ~₹63–85; entry ~₹88 (breakout above ₹85) ran into the rejection zone and failed, stopped ~₹66.
4. **29 Nov 2024 PE 23900 (−₹9,436 and −₹5,721).** "Random" zones in the opening chop (₹106–131, ₹115–131) — must be handled (how: open).
   - **Proposal 18 (user, 4 Dec, details open):** (a) a base that breaks (close below) and is never reclaimed → price is set to go down → no longs below it; (b) a zone where price got **rejected 2 times** becomes a **threshold** (resistance); (c) handle random opening-chop zones. Questions sent: what counts as "reclaimed", "rejected", what the threshold does (block entry / target / both), how long the down-bias lasts, what's wrong with the opening zones.
   - **User answers (4 Dec, 20:45):** case 2 confirmed (those trades should NOT have executed). Proposal 18 becomes a rule only once base construction is better; "rejected 2× = ceiling" agreed in principle (construction first); random opening zones must not be traded. **Thresholds later — bases first.**
     - **Reclaimed:** after a base breaks, price comes back from below, closes back INSIDE the broken zone and STAYS there (green closes inside; later red candles don't take it back below the zone) → reclaimed.
     - **Rejected:** price pokes up into the zone but doesn't stay — within 1–2 candles it closes back below → rejection.
     - **Case 4 (opening zones):** price at the top is costly — if price is e.g. ₹150+ with **no prior base below** (e.g. none under ₹100), it is a selling price, not a buying price → don't trade there. Open: how far above the nearest prior base is "too costly".
   - **Entry model (user, 4 Dec, 20:53) — the plan once base construction is right:**
     1. No trade while price is high. Zones are still drawn, but trades only come after price has fallen so that the top is **≥ 90–100% above the base** (e.g. top ₹150 → base around ₹70–80).
     2. At that point price sits in **zone 1** (the base) with **zone 2** above it.
     3. Entry: price breaks **zone 1's high**, moves into **zone 2** and **stays there 2–3 candles** (accepted), then breaks **zone 2's high** → execute. If it breaks zone 2's high before the 2–3 candles are done, execute anyway (it's an FBD formed across the two zones).
     4. **Reclaim** = stays inside the zone above for 2–3 candles.
     - Open: which high is "the top"; what exactly zone 2 is; the stop for this entry; 90% or 100%; 2 or 3 candles.
   - **Answers (user, 4 Dec, 21:01):**
     - "The top" is NOT today's high. A zone = swing high + swing low. Valid only if the swing high is ≥ 100% above current price; if not, wait for price to reach a lower zone and see whether it extends that zone or bounces.
     - Once price breaks below a zone, the next trade is taken only if zone A + zone B together form an FBD.
     - Stop: lowest low of the last 3 candles, counted from (and including) the entry candle.
     - Fall needed: 90–100%.
     - Acceptance = zone 1 and zone 2 are merged temporarily. Breaking below the lower zone = rejection (no trade). Breaking above the upper zone's high = execute.
   - **Case 5 (29 Nov 2024, NIFTY 23900 PE, exp 5 Dec, loss ₹1,429):** user drew an upper base ~75–83, a lower zone ~57–68, and a zone above it ~70–81. The system entered ~64 inside the lower zone and was stopped at ~60. Under the merged model: no entry unless price breaks ~81. It spiked to ~80 and was rejected, then broke the lower zone → no trade.
   - **Case 6 (2 Dec 2024, NIFTY 24050 PE, exp 5 Dec, loss ₹5,203):** system basin 86–108, entry ~112, stop ~93. User zones: lower 86–102, upper 119–131. Under the merged model: entry needs a break of 131, which never happened; price then broke 86 → rejection, no trade. Swing high ~157 is only ~55% above ~100, so the 100% check also fails.
   - **Case 7 (date/strike not given, screenshot 21:03):** user drew one box from an early base (left) to where price came back to it after a big red drop. The system instead started a new small zone after the drop (blue), entered on its break and was stopped. User asks: why wasn't the earlier zone extended, and can this box be the zone's swing high/low?
     - Why (current code): zones are built only forward in time. After a fall the next candle starts a NEW zone. Saved zones are only used for the room check; the code never goes back to an old zone at the same price.
   - ~~Proposal 19~~ replaced by the user's rule below.
   - **Case 7 numbers (user, 21:10):** high 158 (wick), low of the big red candle 61 → the high is ~159% above → valid.
   - **Zone extension rule (user, 4 Dec, 21:10) — USER RULE:** when price breaks a zone UPWARD and goes on to make higher prices, that base is confirmed valid. Keep its price range FIXED (same low/high) and extend it forward in TIME. When price comes back later, that zone acts as zone 2 (or zone 1), and combined with a new zone 1 it can form the merged-zone FBD.
     - Case 7 confirmed by user: the system should have treated the left base as the zone.
     - Lasts: extended until the contract's expiry (user, 21:14).
     - When price closes below it: the zone is KEPT. As price falls, lower zones form, and those are used to check the merged FBD structure (user, 21:14).
     - Parked (user, 21:14): broken zones may later be treated as ceilings. Revisit after bases are set up.
   - **Case 8 (9 Dec 2024, NIFTY 24550 PE, exp 12 Dec, loss ₹2,468):** user drew an old base ~109–113 (extended from the left) and a new zone ~96–113 starting where a red candle broke below it. System zone (blue) ~98–119; the high was stretched to 119 by wicks. Entry ~120, stop ~111.
   - **Zone lifecycle (user, 4 Dec, 21:20) — USER RULE:**
     - A red candle breaks a zone and closes below it → a new zone starts from there (same construction rules as now).
     - It lasts until either:
       - (a) price moves up out of it → an FBD forms; or
       - (b) a red candle breaks it again → this zone is kept (extended to expiry) and another new zone starts building from there.
     - The construction rules are unchanged. What's new is the weighting of where trades are taken: valid bases plus the trade rules, ignoring higher bases.
   - **Valid base (user, 21:20):** price has moved ≥ 80–90% from the high down to the zone. This changes the earlier 90–100%.
     - Open: which high — the highest point before the fall (~190 here, ~98% above 96) or the most recent swing high (~157, ~63%)?
   - **Valid base high (user, 21:23):** the 80–90% is measured from the MOST RECENT swing high.
     - Open: how a swing high is defined (e.g. the highest high between the previous zone and this one, or a peak with N lower candles on each side).
   - **Case 9 (13 Dec 2024, NIFTY 24300 PE, exp 19 Dec; two losses ₹2,650 + ₹1,701):** user drew zone A ~115–138 (the opening base; price then broke up to ~263) and zone B ~68–103 (formed after the big red drop). The system built small zones (~57–65, then ~37–40), entered both breaks and was stopped both times.
     - Under the user's rules: zone A is confirmed (break up) and kept to expiry. Zone B is kept after being broken. The small zone at ~57–65 merges with zone B, so the entry needs a close above ~103. That never happened → no trade. The second trade is blocked the same way.
   - **Case 10 (27 Dec 2024, NIFTY 23800 PE, exp 2 Jan 2025, loss ₹2,750):** system zone ~83.5–111.5, entry ~112, stop ~102.5.
     - User's zones: zone 1 ~91–103 (first sideways area after the drop); a red candle closed below ~91 → zone 2 ~84–103 starts.
     - Likely cause of the system's tall zone: the ratchet (proposals 14/15). After price closed above ~103, red candles closing back inside had highs that lifted the zone high to ~111.5. To be confirmed with zone_replay.
     - Under the user's rules: merged box ~84–103, entry on a close above ~103 (earlier and lower). Swing high 161 vs 84 ≈ 92% → valid (if 161 is the swing high; the ~140 bounce gives only ~67%).
   - **OPEN DECISION (user raised, 21:29):** which zone executes a trade itself, and which waits for the zone above it to break. Options put to the user, A/B/C.
   - **Swing high rule (user, 4 Dec, 21:38) — USER RULE:** a bounce during a fall is NOT a swing high unless price moves up substantially from it (user's example: from 140 up to 180). Otherwise it's noise. That bounce area can instead be kept as a zone for a future ceiling (see the parked ceiling item).
     - Case 10: the ~140 bounce is noise → the swing high is 161 → 161 vs 84 ≈ 92% → valid base.
     - Open: does "140 → 180" mean (a) a minimum bounce size (~28–30% up), or (b) the bounce must go above the previous swing high (161)?
   - **User, 4 Dec, 21:43:** swing high = (b) higher high. A bounce counts as a new swing high only if it breaks the previous high.
   - **Execution: option B chosen to test (user, 21:43).** Merge with the nearest kept zone above only if it's close (distance threshold to be set, 20–30%); otherwise the zone trades off its own high.
   - **Draft rule set v6 sent to the user for approval (21:43).** Numbers still open: the valid-base % (80 or 90), the merge distance (20 or 30%), the zone-high lock (proposal 15), and whether to measure from the zone low or the zone high.
   - **User, 4 Dec, 21:47 — answers to draft v6:**
     - Merge only if the gap between the lower zone's HIGH and the upper zone's LOW is ≤ 10–15%. Otherwise each zone trades independently.
     - Lock: once price closes above a zone, its high is locked (no more wick lifts) and the zone is extended in time. Proposal 15 is ACCEPTED in this form.
     - The swing high % is measured to the zone's LOW.
     - Valid-base threshold (80 vs 90%): explained to the user; still to be chosen.
   - **Valid-base threshold (user, 21:48): ≥ 90%.** The swing high must be ≥ 1.9 × the zone low.
   - **Rule set v6 FINAL (pending the go-ahead to code):** v5.1 construction; zones kept to expiry with a fixed range; the high is locked after a close above; swing high = higher-high rule; valid base ≥ 90% (measured to the zone low); merge if the gap between the lower zone's high and the upper zone's low is ≤ 10–15% (both to be tested), otherwise independent; stop = lowest low of the last 3 candles including the entry candle. Everything else unchanged.
   - **Failed-merge lockout (user, 4 Dec, 21:49) — USER RULE (was missing from v6, added now):** once a merged-base setup fails (price breaks below the lower zone's low), no trade until price has fallen 100% from the price at failure. Same convention as the valid base: the failure price ≥ 2 × the new zone low, e.g. a failure at ₹84 → the next trade only from a zone at ≤ ₹42.
     - Open: the "price at failure" = the merged box's low, or the close of the candle that broke it?
   - **Built 4 Dec, 21:50: `src/tgpt/strategy/basin_v6.py`** (new file; basin.py v5.1 untouched).
     - Same interface as v5.1: `basin_track` returns (track, signals, zones); the track gets an extra `target` column (the merged box top). Also `find_basin6_signals(..., base_pct, merge_gap, lockout)`.
     - Options: `--setup basin6 --merge-gap 0.10|0.15 --base-pct 0.90 --lockout low|close|off`.
     - Unchanged from v5.1: the 100% reset rebuild and the 30-minute save (proposal 6 still open).
     - Lock = range fixed (no wick lifts, no sweeps) after any close above the high.
     - Synthetic tests: case-10 shape → merged entry at the close above 102 (stop 95); case-9 shape → no trades (merged fall → lockout).
     - Random-walk check: the lockout cut trades from 24 to 0 → watch the real trade counts.
   - **Proposal 20 (OPEN, my interpretation built into v6):** a second merged failure during an active lockout does NOT move the lockout level lower; the first failure price counts.
   - **Proposal 21 (OPEN, note only):** the swing high = highest high of the whole contract history; premium decay over the week may make the 90% check pass too easily on later days.
   - **v6 results (user ran, 4 Dec 22:06; tf 5, stop-pct 0, fixed 4 lots, lockout low, to 2025-12-31):**

     | Run | Trades | Gross | Costs | NET | Lowest | Win |
     |---|---|---|---|---|---|---|
     | gap 0.10 | 178 | +₹68,260 | ₹60,404 | **+₹7,856** | ₹9.75L (DD ≈ ₹70k from the ₹10.45L peak) | 24.2% |
     | gap 0.15 | 171 | +₹24,629 | ₹58,025 | **−₹33,396** | ₹9.44L (DD ≈ ₹97k) | 22.2% |

     - Halves: g10 Nov24–Jun25 +₹20.2k, Jul–Dec25 −₹12.4k. g15 −₹25.3k / −₹8.1k.
     - Case days: 29 Nov, 2 Dec, 9 Dec, 13 Dec and 27 Dec → 0 trades (losses avoided). 22 Nov still one loss (−₹4,335). 5 Dec still +₹16,740.
     - g10 vs g15 differ on a few days only, e.g. 17 Jan (+₹8.6k vs −₹6.9k), 28 Mar (+₹8.3k vs −₹16.9k), 26 May.
     - Long 0-trade stretches (e.g. 1–9 Jul, 12–26 Dec) → possibly the lockout; check with `--lockout off`.
     - Note: the v5.1 baseline (428 / +₹34,772) command may have had other options; confirm it's like for like.
   - **v6 gap 0.10 with `--lockout off` (user ran, 22:11):** 331 trades, gross +₹35,636, costs ₹1,13,633, **NET −₹77,996**, lowest ₹8.76L, win 24.2%.
     - Against lockout ON (178 / +₹7,856 / lowest ₹9.75L): the 153 extra trades lost ≈ ₹85.9k (gross −₹32.6k, costs +₹53.2k).
     - → The lockout protects; keep it ON (the user's rule stays).
     - Case days without the lockout: 26 Nov −₹25.0k, 29 Nov −₹7.8k, 2 Dec −₹5.2k, 9 Dec −₹3.6k. But 13 Dec +₹18.4k and 7 Apr +₹32.0k were trades the lockout blocked (worth reviewing).
   - **v6 review (user screenshots, 22:24):**
     - Case 11 (25 Nov 2024, NIFTY 24400 CE, exp 28 Nov, −₹4,850): v6 zone ~52–76 after the big drop, entry ~79, stop ~61 (last-3-candle low); a dip took the stop, then price rose to ~87. The zone looks right; the loss came from the stop shake-out.
     - Case 12 (21 Jan 2025, NIFTY 23250 PE, exp 23 Jan, +₹15,898): v6 zone ~80–177. The gap-down red candle (177 → ~100) STARTED the zone, so its whole range became the zone. The user's base is ~85–105 (the earlier base, kept). The entry came late at ~190 (close above 177); it won only because price ran to ~290. With the zone built after the drop candle, it would merge with the old 85–105 base and enter on a close above ~105.
     - Supports proposal 2 (the zone waits while the fall continues / a drop candle never starts a zone). Still OPEN, not built.
   - Like-for-like note: the v5.1 +₹34,772 was run on the mix settings (trail on dte 0,1) with no daily cap. The v6 runs used the defaults (no trail, max 3/day) → not directly comparable.
   - **Like-for-like runs (user, 5 Dec 00:23; mix settings: trail 50 on dte 0,1, no daily cap, to 2025-12-31):**

     | Run | Trades | NET | Max DD | Nov–Jun | Jul–Dec | Months + |
     |---|---|---|---|---|---|---|
     | v5.1 check (reproduced 428 / +₹34,772 ✓) | 428 | +₹34,772 | ₹1.28L | −₹18.7k | +₹53.5k | 7/14 |
     | **v6 g10** | 184 | **+₹26,486** | **₹61k** | +₹40.2k | −₹13.7k | 7/14 |
     | v6 g15 | 176 | −₹9,479 | ₹86k | −₹1.5k | −₹8.0k | 6/14 |
     | v6 g10 lockout=close | 180 | +₹1,084 | ₹61k | +₹0.2k | +₹0.9k | 8/14 |
     | v6 g10 ₹50k | 160 | −₹5.61L | ₹5.74L | | | 2/14 |

     - Day-level comparison (from the printed daily lines):
       - 20 days profitable in all four 4-lot runs (+₹2.0–2.3L); 55 days lost in all (−₹1.8–2.4L). Core winners: 5 Dec 24, 2 Jun 25, 2 May 25, 12 Feb 25, 4 Sep 25, 10 Dec 25, 28 Jul 25.
       - v6 skipped 95 days that v5.1 traded: v5.1 made −₹1.07L on them (28 winners +₹2.70L, 67 losers −₹3.77L). Biggest blocked winners: 7 Apr +₹34.2k, 6 Jun +₹28.0k, 28 Oct +₹26.3k, 1 Apr +₹19.8k, 8 Apr +₹18.6k.
       - On the 111 days both traded: v5.1 +₹1.41L vs v6 +₹43.8k → v6 made ~₹97k less on the same days (later merged entries? fewer re-entries?) → check at trade level.
       - ₹50k: single days −₹63k (16 Jan; −₹542 at 4 lots) → tiny premiums give hundreds of lots; costs ₹4.5L.
     - Lockout: "low" beats "close" (+₹26.5k vs +₹1.1k) → keep low (pending user OK).
   - **Trade-level compare (compare_runs, 5 Dec 00:27):** 113 trades are identical in v5.1 and v6 g10 (+₹71,545 in both). v5.1-only: 315 trades, −₹36,773. v6-only: 71 trades, **−₹45,059**.
     - → v6's own new trades lose; the earlier "₹97k less on the same days" came from different trades, not worse execution of the same ones.
     - Biggest v5.1 winners v6 removed: all ₹89–184 premiums (7 Apr CE 22150 @183.75 +₹34.2k, 6 Jun CE 24800 @178 +₹31.2k, 8 Apr CE 22450 @155.6 +₹24.8k, 20 Jun, 1 Apr, 11 Apr, 16 Jun, 23 Jun).
     - Hypothesis (to check, not a change): the 90% valid-base check blocks high-premium entries (₹180 needs a swing high ≥ ₹342) → it removes part of the ₹100–150 profit core.
   - **Trade-level breakdown (trades.csv of v5.1 check vs v6 g10 mix, 5 Dec 00:30):**
     - Common 113 trades (+₹71.5k): ₹100–150 band +₹1.31L (16 trades, 69% win); everything under ₹100 −₹66.6k; dte3 +₹80k.
     - Removed by v6 (315, −₹36.8k): ₹100–150 +₹44.7k (76 trades) and ₹150–200 +₹10.7k → v6 cut ~₹55k of good-band trades; the under-₹100 removals (−₹92k) were right.
     - New in v6 (71, −₹45.1k): ₹50–100 −₹34.6k (31 trades, ~19% win); ₹100–150 +₹3.3k (9 trades).
     - Median stop: v5.1 16.9%, v6 21.1% (wider). Avg win/loss: v5.1 +₹8,838 / −₹2,765; v6 +₹8,217 / −₹2,393.
     - **Again: ₹100–150 is the edge in every group; under ₹100 loses in every group.**
   - **Tool `why_blocked.py` (read-only, built 5 Dec):** replays v6 on each A-only trade and prints v6's zone, its entry line and the reason (90% check / lockout / below merged line / no zone / not armed / later filter). Saves `why_blocked.csv` in run B.
   - **why_blocked, top 30 v5.1 winners removed by v6 (+₹4.77L in total), 5 Dec 00:35:**
     - Close below the v6 entry line (merged / taller box): 9 trades, +₹1.64L.
     - Lockout: 9, +₹1.33L.
     - 90% valid-base check: 8, +₹1.32L (all ₹68–178 premiums, e.g. 6 Jun @178, 20 Jun @131, 16 Jun @138, 19 Nov @124).
     - Not armed: 4, +₹48k.
     - Observation: merges can pick a TALL upper zone, e.g. 8 Apr CE 22450: zone 100.8–113.2 but entry line 199.35 → the merged line sits 76% above the zone. 7 Apr: entry 183.75 vs line 188.6 (2.6% short).
     - Winners only. Need all removed trades (winners + losers) by reason to judge each rule → run without --top.
   - **why_blocked, ALL 315 trades v6 removed (v5.1 NET of the blocked trades by rule; negative = the rule saved money), 5 Dec 00:42:**

     | Rule | Trades blocked | v5.1 NET on them | Verdict |
     |---|---|---|---|
     | Merged entry line (close below it) | 138 | −₹46,296 | saves ₹46k |
     | Lockout | 92 | −₹12,476 | saves ₹12.5k |
     | 90% valid-base check | 42 | +₹2,339 | ~neutral (blocks winners and losers alike) |
     | Not armed (re-arm logic) | 40 | +₹21,413 | costs ₹21k |
     | Later filters | 3 | −₹1,748 | — |

     - Total −₹36,768 = the v5.1-only total ✓.
     - The other half: v6's 71 NEW trades lose −₹45.1k (mostly ₹50–100). That's the bigger leak; not yet attributed to a rule.
     - Info runs suggested (no rule change): `--base-pct 0` (90% check off) and `--base-pct 0.5`.
   - **User, 5 Dec 00:46:**
     - (a) Run the valid-base check at 50% (`--base-pct 0.5`; info run, no code change).
     - (b) **Idea, replacing the lockout (NOT built, details pending):** when a merged setup fails, don't lock out. Keep tracking the two zones (zone 1 + zone 2) as a pair. If price comes back inside (re-armed) and then breaks the pair's top, take the trade. This would also help with re-armed trades ("not armed" cost ₹21k).
     - Open questions put to the user: which line counts after the failure (zone 2's high = the pair's top, or the nearest zone above the new lower zone); what "back inside" means (a close inside the pair's box, i.e. above zone 1's low); whether the lockout is removed completely; how long the pair is tracked (to expiry, like all zones).
   - **User, 5 Dec 00:50 — the lockout replacement clarified (option b):** when the merged pair (zone 1 + zone 2) fails, a new zone 3 forms below. The trade comes when zone 3 merges with the zone directly above it (within 10–15%) and price closes above that upper zone's high. No lockout: keep tracking zones; a trade always needs 2-zone confirmation, like the merged trades.
     - Open: does "always 2-zone confirmation" apply (i) only after a failed merge, or (ii) to every trade (no single-zone trades at all; no zone above within the gap = no trade)?
   - **Valid-base threshold runs (mix settings, g10, lockout low; 5 Dec 00:51):**

     | base-pct | Trades | NET | Max DD | Nov–Jun | Jul–Dec | Months + |
     |---|---|---|---|---|---|---|
     | 0.90 | 184 | +₹26,486 | ₹61k | +₹40.2k | −₹13.7k | 7/14 |
     | **0.50** | 208 | **+₹28,793** | ₹68k | **+₹11.1k** | **+₹17.7k** | 7/14 |
     | 0 (off) | 233 | +₹30,051 | ₹88k | +₹4.6k | +₹25.4k | 8/14 |

     - NET is nearly the same in all three. A lower threshold adds trades and drawdown. 50% is the only one with both halves positive.
   - **Built 5 Dec 00:55: `--lockout pair`** (user, option i). No lockout. After a merged setup fails, the next trade must be a merged (2-zone) trade; single-zone breakouts are skipped ("needs 2-zone confirmation"). Cleared by the next merged entry.
     - Regression: low / close / off give signals identical to the previous basin_v6 on random data.
     - Synthetic: after a failure, a close above the merged line → pair ENTRY (merged), low → skipped (lockout).
     - run_backtest `--lockout` choices + why_blocked reason updated.
   - Observation (existing v5.1 behaviour, NOT changed): after a huge drop candle, the 100% reset can rebuild the zone on every candle, and the zone includes the drop candle (e.g. zone 19–51 after a 50→21 candle). Same root cause as case 12 → more evidence for proposal 2 (OPEN).
   - **`--lockout pair` results (mix settings, g10; 5 Dec 01:02):**

     | Run | Trades | NET | Lowest (DD) | Nov–Jun | Jul–Dec | Win |
     |---|---|---|---|---|---|---|
     | lockout low, 90% (ref) | 184 | **+₹26,486** | ₹9.90L (₹61k) | +₹40.2k | −₹13.7k | 23.9% |
     | lockout low, 50% (ref) | 208 | +₹28,793 | ₹9.66L (₹68k) | +₹11.1k | +₹17.7k | 25.0% |
     | pair, 90% | 199 | −₹12,488 | ₹8.65L (≈₹1.35L) | −₹60.8k | +₹48.3k | 29.6% |
     | pair, 50% | 229 | −₹5,287 | ₹8.44L (≈₹1.56L) | −₹86.6k | +₹81.3k | 30.6% |

     - Pair brings back big winners (7 Apr +₹32k, 1 Apr +₹19.8k, 11 Apr +₹15.8k, 28 Aug +₹28k) but also the case-day losses (26 Nov −₹25k, 21 Jan −₹29k, 7 Jan −₹13.8k, 1 Feb −₹16.5k, 6 Feb −₹13.7k, 13 Feb −₹13.8k, 13 May −₹20k).
     - Higher win rate, but the Nov–May drawdown is 2× deeper. The lockout stays the better protection overall. User to decide.
   - **Built 5 Dec 05:45, proposal 2 as test options (user: "build both as separate first"):** `--start-rule wait` (A) and `--start-rule tall --start-max 0.30` (B; 0.30 is a placeholder the user picks). Default "off" = v6 unchanged (regression identical for low/off/pair). The track log shows "zone waits (still falling / candle too tall)". Passed through run_backtest and why_blocked; zone_replay needs a small edit.
   - **User, 5 Dec 05:41:** files and results are messy → restructure AFTER this test. Plan (not done): archive old results folders, keep one "current best" run, then the OOP restructure.
   - **Proposal 22 (user idea, 5 Dec 05:47; OPEN, not built):** an ATR-style entry. Measure the average candle range inside the zone; enter when a candle moves more than that.
     - Variants to settle: (a) a green candle whose range > k × the zone's average range, closing above the zone high; (b) price above the zone high by ≥ 1 × the average range (buffer).
     - Note: the earlier "support_atr" BASE check lost, but that was zone construction, not entry.
   - **Proposal 2 test runs (mix settings, g10, lockout low, 90%; 5 Dec 05:48):**

     | start-rule | Trades | Gross | NET | Lowest | Win |
     |---|---|---|---|---|---|
     | off (ref) | 184 | +₹88.9k | **+₹26,486** | ₹9.90L | 23.9% |
     | tall 0.30 (B) | 194 | +₹79.8k | +₹13,869 | ₹9.43L | 23.2% |
     | wait (A) | 218 | +₹0.8k | **−₹72,877** | ₹9.07L | 20.6% |

     - The user's prediction was right: one of them is terrible (A).
     - A: later, lower, smaller zones → more trades, quick stop-outs; gross edge gone (e.g. 8 Apr −₹19.3k, 1 Feb −₹13.7k, 19 Dec −₹8.1k; winners 21 Jan, 12 Feb reduced or gone).
     - B: less damage, but below the reference.
     - Neither produced the "right" 21 Jan trade (merge with the old 85–105 base, entry ~105); both took 0 trades that day.
     - Suggested status: A rejected, B no gain → keep start-rule off. Pending user OK.
   - **User, 5 Dec 05:56:** try more valid-base thresholds (100%, 40%, 30%) — info runs, no code change.
   - **Proposal 23 (user idea, OPEN):** map the valid-base threshold to the premium level. High premiums can fall a lot (150 → 75); low premiums rarely halve (70 → 35), but can base at 45–50 and still run to 180+. So lower premiums need a smaller required fall.
     - Plan: sweep base-pct (0 / 0.3 / 0.4 / 0.5 / 0.9 / 1.0), then split each run's trades by premium band to see which threshold works per band. Then the user picks the mapping.
     - Overfitting risk: ~200 trades; check the halves; 2026 stays untouched.
   - zone_replay error: line 12 still imported basin (v5.1) → must import basin_v6.
   - **Valid-base threshold sweep (mix, g10, lockout low; 5 Dec 06:02):**

     | base-pct | Trades | NET | Max DD | Nov–Jun | Jul–Dec | Months + |
     |---|---|---|---|---|---|---|
     | 0 | 233 | +₹30,053 | ₹88k | +₹4.6k | +₹25.4k | 8/14 |
     | **0.3** | 231 | **+₹57,265** | ₹80k | **+₹25.3k** | **+₹32.0k** | 8/14 |
     | 0.4 | 217 | +₹36,826 | ₹80k | +₹10.1k | +₹26.7k | 8/14 |
     | 0.5 | 208 | +₹28,794 | ₹68k | +₹11.1k | +₹17.7k | 7/14 |
     | 0.9 | 184 | +₹26,489 | ₹61k | +₹40.2k | −₹13.7k | 7/14 |
     | 1.0 | 175 | +₹26,437 | ₹50k | +₹48.6k | −₹22.2k | 6/14 |

     - 0.3 is best overall with both halves positive. But the curve isn't smooth (0 → 0.3 → 0.4: +30k → +57k → +37k) → possibly luck in a few trades. Check per premium band (proposal 23) before trusting it.
     - Higher thresholds: lower DD, but the second half turns negative.

## Proposal 23 — per-premium-band results (5 Dec)
Band = entry premium. Mix settings, 4 lots, tuning period. NET ₹ by valid-base threshold:

| Band | 0% | 30% | 40% | 50% | 90% | 100% |
|---|---|---|---|---|---|---|
| <20 (50 tr) | −27.2k | same | same | same | same | same |
| 20–50 (~43 tr) | −33.2k | −33.2k | −33.2k | −33.2k | −36.1k | −36.1k |
| 50–100 | −20.1k | −17.6k | **−9.6k** | −20.9k | −46.2k | −44.2k |
| 100–150 | +161.7k | **+181.5k** | +141.2k | +152.7k | +133.9k | +126.4k |
| 150+ | −51.1k | −46.3k | −34.4k | −42.7k | +2.1k | **+7.6k** |

- Below ₹50 the threshold changes nothing (same trades); they lose ~₹60k in every run.
- Best per band: 50–100 → 40%, 100–150 → 30%, 150+ → 90–100%. Higher premium wants a stricter check.
- Paper sum of best-per-band ≈ +₹119k (H1 +74.9k, H2 +44.3k). Cherry-picked; a real run will differ.
- Proposal 24 (new, pending): skip entries under ₹50. Awaiting user accept/reject.
- Proposal 23 accepted for TESTING (user, 5 Dec): built as `--base-map` (rule 13 in basin_v6.py).
  Mapping by breakout close: <50 → --base-pct, 50–100 → 40%, 100–150 → 30%, 150+ → 100%.
  Command: `--base-map 50:0.4,100:0.3,150:1.0 --base-pct 0.3`, out results_v6_g10_bmap. Result: 218 trades, NET +₹98,118, DD ₹79k, H1 +53.8k, H2 +44.3k, 7/14 months green (best v6 so far; paper estimate was +119k).
- Proposal 24 (skip entries < ₹50): logged, not built.

## Proposal 25 — premium-based stop (user idea, 5 Dec) — PENDING, not built
User: low-premium trades get stopped by a too-small SL. Candidates: 3-candle low, zone low, entry −10%;
take their min or max; choose by premium band.
Data (v6 30% run, stop width as % of entry):
| Band | Trades | Median stop % | Stopped % | Stopped ≤15 min % | Costs as % of a stop loss |
|---|---|---|---|---|---|
| <20 | 50 | 28 | 80 | 60 | 42 |
| 20–50 | 43 | 25 | 63 | 23 | 16 |
| 50–100 | 71 | 17 | 69 | 18 | 11 |
| 100–150 | 44 | 13 | 48 | 16 | 10 |
| 150+ | 23 | 17 | 65 | 17 | 6 |
Note: low-premium stops are small in ₹ but already the WIDEST in % — a 10% stop would make them tighter.
Waiting for user to pick the exact rule per band.

## Case 13 (user review, 5 Dec) — 24700 PE, 4 Sep 2025 big move not traded
The jump from ~45 to 110+ was on 4 Sep, when the PE strike picked for the day was 24850 (24700 was picked on 5 Sep).
The same move was traded on 24850 PE (entry 77, +₹15,336). Strike selection, not a zone rule.

## Proposal 26 — exits on low-premium runners (user, 5 Dec) — PENDING, not built
User: low-premium trades that ran far were cut early, so the band didn't turn profitable.
On dte 0/1 (`--trail-dte 0,1`) the ladder books 3 of 4 lots at +100% and trails the last lot in +50% steps;
on a ₹10 option one step is ₹5, so the last lot exits on the first pullback.
Under ₹50 (30% run): 93 trades, −₹60.3k. 11 of them doubled and made only +₹47.5k together, all exits by trail stop
or 15:15. Seen running much further after exit: 13 Mar 22450 PE (exit 28 → ~75), 31 Jul 24800 CE (exit 16 → ~178),
9 Dec 25850 CE (exit 35 → ~100).
Proposal 24 (skip < ₹50) would also drop these 11 runners. Waiting for user to pick the exit rule.

## Rule (user, 5 Dec): don't trade entries under ₹5
Already available as `--min-premium 5` in run_backtest.py (no code change). Use it on the next best-setup run.

## Case 14 (user review, 5 Dec) — 7 Aug 2025 (expiry) 24500 CE late rally (~3 → ~97) not traded
Not in winners; only the two earlier 24500 CE losers were taken. Likely causes (to confirm with why_day.py):
the strike trail moved the CE strike up as spot rose (24500 no longer the traded strike), the room check
(dte 0: zone above < +100% away drops the signal silently), or the new ₹5 rule if entry was under 5.

## Case 15 + Proposal 27 — tall zones (user, 5 Dec) — PENDING, not built
User: some zones swallow the whole move and the entry comes at the top (13 Feb 23200 CE zone 19.9–61, entry 61.1,
−₹5,568; 20 Oct 25900 CE 15.7–41.4, −₹5,613; 7 Mar 22400 PE). Cause: rule 3 — every candle that closes inside
lifts the zone high with its wick, so a slow climb keeps growing the zone instead of breaking out.
Zone height (high/low − 1) vs result, 90% run, 184 trades:
| Zone height | Trades | Wins | NET |
|---|---|---|---|
| <15% | 55 | 16 | +18.0k |
| 15–30% | 69 | 14 | +23.1k |
| 30–50% | 35 | 9 | +5.0k |
| 50–75% | 14 | 1 | −25.2k |
| 75–100% | 4 | 0 | −10.7k |
| ≥100% | 7 | 4 | +16.2k (incl. 21 Jan case +15.9k, 23 Oct +8.5k) |
50–100% tall zones: 18 trades, 1 win, −₹35.8k. A plain cap at 50% would also drop 21 Jan / 23 Oct.
Review viewer now shows "zone %" and a "Zone height at least" filter for monitoring.
Waiting for user to define the rule.
- User (5 Dec): on the tall-zone WINNERS (21 Jan, 23 Apr, 7 Oct 15:05, 23 Oct, 4 Nov) the real base is the bottom
  part only (white boxes drawn by user). A zone-height limit would give an earlier, lower entry there too.
  Approx user boxes: 21 Jan 80–117, 23 Apr 37–50, 7 Oct ~3–7, 23 Oct 54–60, 4 Nov 12.6–17.5.
  Note: in % these range ~10% to >100% (7 Oct), so a single % cap doesn't fit; may need a premium-based cap.
- Case 16: 7 Oct 2025 25150 PE (expiry), base ~3–7 then breakout to ~11 before 15:00 — not traded. To check with
  why_day.py (suspects: strike trail window, room check on dte 0, lockout from the 11:15 setup, merge line).

## Experiments approved by user (5 Dec) — built as test options, default off
- sl_study.py (read-only): per trade and stop % (5–50 + the run's candle stop): +50% first / stopped then +50%
  (shake-out) / stopped then back above entry / stopped then kept falling / neither. Per premium band.
- `--stop-map` (proposal 25): stop = entry × (1 − pct%), pct by entry premium, e.g. 0:30,20:25,50:15,100:10.
  Replaces the 3-candle-low stop (user: swings make candle stops worse).
- `--cap-map` (proposal 27, rule 14 in basin_v6): zone-height cap by zone low; a wick that would make the zone
  taller than the cap locks the zone instead -> earlier entry. Does not shrink a zone started by one tall candle
  (21 Jan type) — that is proposal 2 "tall" start rule.
Results: pending.

## Case 14 answered (why_day.py, 7 Aug 2025)
Spot fell, so the CE strike trailed 24550 → 24500 (10:30) → 24450 (13:15). The late rally was watched on 24450 CE.
v6 signalled it 3 times and the ROOM CHECK (dte 0, nearest zone above must be ≥ +100%) dropped all three:
13:40 entry 8.15 room 99%; 14:00 entry 9.45 room 71%; 14:30 entry 39.9 room 75%.
Proposal 28 (pending): test the room check for v6 — lower --min-room (e.g. 0.5) or off. Existing flags, no code.

## Stop study results (sl_study.py on results_v6_g10_bmap, 5 Dec)
"+50% first" count by stop (candle stop → best % stop): under 20: 9 → 12 (50%), still 8+ shake-outs even at 50%;
20–50: 11 → 14 (30%); 50–100: 13 → 14 (20%) … 19 (50%) but "kept falling" ~20+ until 40%;
100–150: 18 → 21–22 at 15–20% with 0–1 shake-outs (beyond 20% no more wins, only bigger losses); 150+: 6 trades only.
5–10% stops create the most shake-outs in every band. Rough ₹ score: under 20 / 20–50 / 50–100 negative at
every stop width -> stop width alone doesn't fix cheap premiums; 100–150 gains most at 15–20%.
Stop-map runs to test: A 0:30,50:20,100:15 · B 0:30,50:25,100:20 · C 0:25,20:30,50:20,100:20,150:20.

## Experiment results (5 Dec) — tuning period, all with best setup + --min-premium 5
| Run | Trades | NET | DD | Nov–Jun | Jul–Dec | Green months |
|---|---|---|---|---|---|---|
| bmap (no min5) | 218 | +98.1k | 79.0k | +53.8k | +44.3k | 7/14 |
| bmap_min5 (baseline) | 202 | +106.1k | 74.9k | +59.5k | +46.7k | 7/14 |
| cap50 | 205 | +126.9k | 66.8k | +69.6k | +57.3k | 8/14 |
| capB | 204 | +110.1k | 69.3k | +58.7k | +51.4k | 8/14 |
| capC | 204 | +107.4k | 66.8k | +56.0k | +51.4k | 8/14 |
| room50 | 273 | +146.0k | 74.5k | +80.0k | +66.0k | 10/14 |
| noroom | 386 | +99.7k | 85.2k | +100.7k | −0.9k | 6/14 |
| slA (0:30,50:20,100:15) | 189 | +178.3k | 80.7k | +109.7k | +68.5k | 10/14 |
| slB | 176 | +152.5k | 83.5k | +89.6k | +63.0k | 9/14 |
| slC | 188 | +153.1k | 87.3k | +88.7k | +64.4k | 9/14 |
Best of each: stop slA (+72k vs baseline), room 0.5 (+40k), zone cap 50% (+21k, lowest DD). Next: combine.
NET by premium band (summarize_runs): slA's gain is all in 100–150 (+248k vs +171k baseline, 15% stop) and cheap
bands (<50: −23k vs −52k); but 150+ turns −28k (vs +7.6k, ~6 trades only). 50–100 best with slB 25% (−1.4k) or cap50
(−3.3k). room50 mostly helps 20–50 (−11k vs −33k) and 100–150. Variant slD = 0:30,50:25,100:15 (best stop per band).

## Combination results (5 Dec) — tuning period, all with best setup + min5
| Run | Trades | NET | DD | Nov–Jun | Jul–Dec | Green months | Win% |
|---|---|---|---|---|---|---|---|
| baseline | 202 | +106.1k | 74.9k | +59.5k | +46.7k | 7/14 | 28.7 |
| slA | 189 | +178.3k | 80.7k | +109.7k | +68.5k | 10/14 | 33.3 |
| slD (0:30,50:25,100:15) | 178 | +179.1k | 76.0k | +112.1k | +67.0k | 10/14 | 34.3 |
| slA+room50 | 259 | +188.2k | 90.9k | +112.8k | +75.5k | 8/14 | 30.5 |
| slA+cap50 | 192 | +186.5k | 77.3k | +113.7k | +72.9k | 10/14 | 33.3 |
| room50+cap50 | 285 | +139.5k | 77.0k | +76.5k | +63.0k | 7/14 | 27.7 |
| all3 (slA) | 268 | +187.5k | 92.3k | +109.1k | +78.5k | 9/14 | 30.2 |
| all3 (slD) | 256 | +198.1k | 76.0k | +118.7k | +79.4k | 7/14 | 31.6 |
All DDs: peak 12 Feb 2025 → trough 23 May 2025. Gains don't fully add up. Untested: slD+cap50.

## 2026 test plan (proposed 5 Dec, pending user OK)
Running many setups on all of 2026 and keeping the best would turn 2026 into tuning data too.
Proposal: split 2026. Jan–Jun 2026 = validation (run all candidates, pick ONE). Jul 2026 → latest = final test,
run only the picked setup, once, and accept the result.
Candidates: slA, slD, slA+cap50, slD+cap50, all3(slD).
| slD+cap50 | 182 | +188.7k | 72.0k | +116.7k | +72.0k | 11/14 | 34.6 |
slD+cap50 = best balanced tuning result (lowest DD of the top runs, most green months). Worst month −29.7k.

## Validation Jan–Jun 2026 (5 Dec) — ALL candidates lose
| Run | Trades | NET | Win% |
|---|---|---|---|
| slA | 86 | −118.2k | 15.1 |
| slD | 84 | −125.4k | 16.7 |
| slA+cap50 | 90 | −110.8k | 15.6 |
| slD+cap50 | 88 | −118.0k | 17.0 |
| all3 slD | 128 | −134.7k | 17.2 |
2025 win rate was 31–35%; 2026 H1 halves it. Same losing days in all runs -> core setup, not the tuning layers.
Next (diagnose, no tuning on 2026): baseline/v5.1 on 2026 H1, data check (days.csv status), trades by band/exit.
Jul 2026 onward stays untouched.
2026 H1 diagnosis (val26_slD_cap50): data OK (only 28 Jan missing CE/PE; lot 65). 88 trades, 15 wins.
Every band loses (100–150: 18 trades, 3 wins, −34k). 66 stops, 36 within 30 min.
VIX: median 16.0 vs 13.4 in 2025, March–April 20–28 (2025 max 22.4). By VIX: ≤13 −55.9k (19 tr, 2 wins),
13–17 −37.9k, 17–20 −28.3k, >20 +4.1k. Nifty fell 26,300 → 22,500 (Jan–Mar), then ranged 23–24.5k.
Waiting: baseline v6 (bmap_min5) and v5.1 on 2026 H1.
Baselines on 2026 H1: v6 bmap_min5 (no stop/cap tuning) 92 trades −116.5k (win 15%); v5.1 210 trades −184.9k (win 20%).
Conclusion: the whole basin breakout approach lost in Jan–Jun 2026, tuned or not. Tuning is not the cause.
Do NOT go to paper trading. Jul 2026+ still untouched. Next direction: user to decide (rethink entry / regime filter).

## Proposal 29 (user, 5 Dec) — replace failed-merge lockout with "track down from zone2" — CLARIFYING
User: instead of lock, keep tracking next lower zones; once price breaks (falls through) a 2-zone merged setup,
track from the low of zone2 down to the new low, and trade only on a breakout of a 2-zone merged setup.
Reading B (to confirm): after failure, new zone = new low … zone2 low; it merges with zone2; entry = green close
above zone2 high. Related: lockout="pair" (tested 5 Dec: 90% −12.5k, 50% −5.3k) — differs in the zone drawn.
Proposal 29 confirmed by user as reading B; built as --lockout track (rule 10c in basin_v6.py), testing only.
Tested on synthetic candles (entry above zone2 high; shift one level down after a fixed box fails).
Runs: best setup (slD+cap50) with --lockout track on 2025, then Jan–Jun 2026. Results: pending.
Track lockout, Jan–Jun 2026 (slD+cap50+track): 92 trades, NET −65.3k (vs −118.0k with lockout low), win 27.2% (vs 17%),
gross −31.4k, costs 33.9k, lowest balance 899,973. Better but still losing. 2025 run with track: pending.
Track lockout on 2025 (slD+cap50+track): CORRECTED from full log: 216 trades, +103.1k (vs +188.7k). (summary had read a half-written file: 155 tr, +91.8k.)
Both periods together: lockout low +70.7k (188.7 − 118.0) vs track +37.8k (103.1 − 65.3) -> track not better overall.
Bands: track helps 20–50 in both periods; hurts 50–100 (2025 −53.3k vs +6.5k) and 150+ (2025 −57.1k, 2026 −64.6k).
Track 2025 by band (full file): <20 −4.8k, 20–50 −13.1k, 50–100 −35.1k, 100–150 +213.2k, 150+ −57.1k
(vs lockout low: −13.1k, −7.7k, +6.5k, +230.8k, −27.8k). Track worse in 2025 in every band except <20.

## Proposal 30 (user idea, 5 Dec 15:21) — previous-day high/low as marker and target — OPEN, not built
My take sent: worth trying; use NIFTY spot PDH/PDL (not premium); first a read-only spot study of PDH/PDL
breaks/rejections on 2025 AND Jan–Jun 2026 together; conflicts with Rule 6 (exits by premium % only) if used as
target. Waiting for user: spot vs premium, marker = entry trigger or filter, target = exit or just bias.
User (16:12): PDH/PDL for DIRECTION only; on gap days use earlier days' highs/lows — nearest level to spot.
Built read-only level_study.py: per trade spot vs PDH/PDL (with/against/between), gap up/down, nearest past-N-day
level in trade direction (points). Run on results_v6_slD_cap50 and val26_slD_cap50. Results: pending.
Level study results (5 Dec 16:20, --days 5), 2025 slD_cap50 | 2026 H1 val26_slD_cap50:
- side with: 20 tr +64.4k | 9 tr −10.7k; against: 84 tr +43.3k | 45 tr −91.6k (win 9%); between: 78 +80.9k | 34 −15.7k.
- Consistent losers in BOTH periods: PE with spot above PDH (43 tr −9.7k | 19 tr −55.5k, win 5%);
  gap-up days (41 tr −15.7k | 20 tr −64.7k), worst = gap up × against (−16.5k | −38.8k).
- Consistent winners: CE between PDL..PDH (+53.2k | +35.8k).
- Inconsistent: CE below PDL (+53.1k | −36.1k), PE between, gap-down days, distance-to-level buckets.
Proposal 30a (pending user): skip PE when spot > PDH; 30b: skip gap-up days (or gap-up × against). Test on both periods.
User (16:25): rejects 30a/30b (overfitting). Concern: a poke above a high that reverses (+ gap down next day) makes PDH a
bad direction marker. New idea — Proposal 31 (OPEN, clarifying): watch the nearest day high/low to spot and trade
where the market is trying to go. Definitions offered: A acceptance (break + hold N candles; poke-and-return = failed
break = other side), B today's running high/low (which one price made most recently), C nearest past-day level being
approached. To be fixed BEFORE any study run.
User answers (6 Dec 23:05) to Proposal 31:
- PDH/PDL = CLOSE-based (highest / lowest 5-min candle close of the day; wick pokes ignored).
- Direction = C: nearest level that spot is approaching.
- Use: if spot is heading to the nearest HIGH → focus CE; AT that high, if price tries to reverse → switch to PE
  (mirror for the nearest LOW: focus PE, at the low on reversal switch to CE).
- First live run = PAPER TRADE on cloud (live Fyers data, signals logged, no real orders).
Still to fix before build (asked 6 Dec): past-days lookback (gap days), "at the level" band, what counts as
"tried to reverse", whether today's own running high/low count as levels. Status: CLARIFYING, not built.
User answers (6 Dec 23:15): lookback = only yesterday (earlier days only if spot is outside yesterday's range);
"at the level" = an FBD/basin setup forming in the opposite-side premium (e.g. PE premium near the high);
reversal = basin breakout on the opposite side; today's running high/low = NOT levels.
Open point raised by me: if any opposite basin breakout switches sides and is taken, every basin signal is still
traded, so results would not change. Asked user what gates the switch. Status: CLARIFYING, not built.
User answer (6 Dec 23:45): switch gate = SPOT MUST REACH THE LEVEL (touch/cross); before that, opposite signals skipped.
BUILT 6 Dec as test option `--level-dir` (default off), file level_dir.py; log per day in tf_5/level_log.csv.
Choices I made where the user's rule was silent (open to change):
- spot reference = 1-min NIFTY candles; close-based level = highest/lowest 1-min close of the session;
- starting side set from spot at the first 5-min close (09:19); ties go to CE;
- gap / outside-range days: walk back up to 20 days for the nearest level on that side;
- signal time = signal candle close; touch = 1-min high >= level (CE) / low <= level (PE);
- after a switch the new target is the next level BEYOND the one just reversed at (else the same level
  re-triggers at once);
- if no level exists in the new direction, the next opposite breakout may switch straight back.
Test plan: best setup (slD+cap50) + --level-dir on 2025 and Jan–Jun 2026, once each. Results: pending.
Cloud: user has no provider preference yet; first live run will be PAPER trading only.

## Proposal 32 (user, 7 Dec 02:58) — zone width by the day's VIX — LOGGED, not built
Idea: set the zone width (base % / zone-height cap) from India VIX recorded at the start of the day (the 09:45
day_setup VIX already saved in days.csv). User: "keep that in log". To fix before any build: which width
(base-pct, cap-map, or both), the VIX bands and the % for each band.
Reason given: in Jan–Jun 2026 the viewer showed many over-extended zones.
Built 7 Dec (viewer only, changes no trades): review_basin.py "Show zone construction" — every zone the v6
rules built on the contract, live high/low line candle by candle, Z-numbers, extension markers, a per-zone table
(height %, extensions, how it ended, which zone held this trade) and a candle-by-candle event table. Also added
the missing --cap-map box to the viewer's v6 rules (defaults to 0:0.5 for *cap50* runs).

## Proposal 33 (user, 7 Dec 13:34) — profit steps measured from the ZONE LOW, not from entry — CLARIFYING
Idea: ladder targets (+50%, +100%, ...) = zone low x 1.5, x 2.0 ... instead of entry x 1.5, x 2.0.
Condition from user: only when the entry is not already past the +50% level (entry < zone low x 1.5).
Example: zone 20-26, entry 27 -> now +50% = 40.5 / +100% = 54; from base +50% = 30 / +100% = 40.
To fix before build: (a) entry already >= zone low x 1.5: skip trade / skip that step / use entry-based;
(b) do stop moves (+50% -> entry, etc.) follow the new levels too; (c) all premiums or only some bands.
User (7 Dec 13:37) on proposal 33: test STOP MOVES first; profit bookings stay entry-based (+50% of entry etc.);
the stop move uses "50% from the zone low" (exact trigger vs new stop level being clarified);
entry >= zone low x 1.5 -> SKIP the trade.
User (7 Dec 13:43) — proposal 33 rule FIXED (zone low = Z, entry = E, L1 = Z x 1.5):
- skip the trade if E >= L1;
- price reaches L1 -> stop to entry E;
- price reaches L1 + 10-20% (L1 x 1.10 .. 1.20) -> stop to L1;
- bookings unchanged (+50% from entry -> book lots per the current ladder), later entry-based stop steps continue;
  a stop never moves down.
Plan: build as option, run once with +10% and once with +20%. Waiting for the user's current trade_manager.py.
BUILT 7 Dec: option `--zone-stop X` (default off) in run_backtest.py + trade_manager.py. Zone low = the signal's
base_low. Stops never move down now (no effect on old runs: their stops only ever rose). Same-candle order kept:
stop checked first, then zone moves, then the ladder. Runs: X = 0.10 and 0.20 on 2025 and Jan–Jun 2026.

## Proposal 34 (user, 7 Dec 13:45) — stop for the day after any trade reaches +100% — STUDY ONLY
Rule: once any trade (any premium) reaches +100% profit, no new trades that day; open trades keep running.
Built read-only day_stop_study.py (works on finished runs; exact, since only later entries are removed).
Run on results_v6_slD_cap50 and val26_slD_cap50 (and any new runs). Results: pending.
Proposal 33 results (7 Dec, user ran; capital 200k, best setup slD+cap50 + --zone-stop):
| Run | 2025 trades | 2025 NET | 2025 DD | 2026 H1 trades | 2026 H1 NET | win% 26 | both |
| slD+cap50 (base) | 182 | +188.7k | 72k | 88 | −118.0k | 17.0 | +70.7k |
| zone-stop 0.10 | 169 | +68.3k | 86k | 66 | −92.4k | 16.7 | −24.1k |
| zone-stop 0.20 | 167 | +90.2k | 90k | 66 | −95.7k | 12.1 | −5.5k |
Skip rule removed ~13–15 trades in 2025 and 22 in 2026. Helps 2026 by ~22–26k but costs 2025 ~100–120k
and raises DD. Worse overall -> NOT adopted (option stays, default off). Skip vs stop effects not separated.
Proposal 34 results (7 Dec, day_stop_study.py):
| Run | as run NET | with day stop | trades dropped (their NET) | DD as run -> with | green months |
| 2025 slD+cap50 | +188.7k | +201.6k | 9 (−13.0k; 2 wins, 7 losses) | 73.7k -> 77.0k | 11/14 -> 10/14 |
| 2026 H1 slD+cap50 | −118.0k | −112.4k | 3 (−5.6k; all one day, 5 May) | 139.2k -> 133.6k | 2/6 -> 2/6 |
| zs10 2025 / 2026 | +68.3k / −92.4k | +74.1k / same | 1 / 0 | | |
| zs20 2025 / 2026 | +90.2k / −95.7k | +103.3k / same | 2 / 0 | | |
Helps in both periods (small, +13k and +5.6k) but on few trades (9 and 3). Not a fix for 2026.
Waiting for user: build as a real option (--day-stop) or not.
BUILT 7 Dec: --day-stop option (run_backtest.py + trade_manager.py), default off.
Proposal 31 results (7 Dec, --level-dir on slD+cap50, capital 200k):
| Run | 2025 | 2025 DD | green | 2026 H1 | 2026 DD | green | both |
| base slD+cap50 | 182 tr +188.7k | 72.0k | 11/14 | 88 tr −118.0k | 137.8k | 2/6 | +70.7k |
| level-dir | 155 tr +133.1k | 69.5k | 9/14 | 76 tr −114.0k | 112.6k | 0/6 | +19.1k |
| level-dir + day stop (study) | 148 tr +150.8k | 71.1k | 9/14 | 74 tr −109.3k | 109.3k | 1/6 | +41.5k |
Level rule: cuts 2025 profit by 55k (mostly 100–150 band: 230.8k -> 180.4k), barely changes 2026 (−4k better,
DD 25k lower). NOT adopted. Day stop helped again in both periods (now on 2 setups, dropped trades all losers).
Conclusion so far: zone-stop, level-dir, day stop all fail to fix Jan–Jun 2026; remaining trades still win ~16%.
2025 profit = the 100–150 band (+230.8k); in 2026 that band lost (−34.2k / −41.2k).

## Study (7 Dec, user OK) — why the Rs 100–150 band won in 2025 and lost in 2026 H1 — read-only
band_compare.py: per trade VIX, dte, CE/PE, entry hour, strike vs spot, NIFTY move today and 5-day trend vs side,
zone height, stop %, exit, time held; side by side for both periods. Results: pending.
band_compare results (7 Dec), Rs 100–150 entries, 2025 (43 tr, 56% win, +230.8k) vs 2026 H1 (18 tr, 17%, −34.2k):
- Exits: 2025 stops 19/43 (44%), 2026 stops 14/18 (78%). 2025 profit = 7 trail-stop runners (+159k) + 12 15:15
  exits (+132k). 2026 trades mostly never got going (held median 88 vs 120 min).
- PE also lost in 2026 (9 tr, 11% win) although NIFTY fell Jan–Mar -> whipsaw/noise, not just wrong direction.
- dte 3 positive in both (2025 11 tr 91% +112.6k; 2026 9 tr 33% +15.7k); dte 4+ weaker in both (41% / 0%).
- Entry 09–10h: best in 2025 (33 tr +176k), worst in 2026 (12 tr, 0 wins, −64k). 5-day trend: with-trend won
  in 2025, lost in 2026 (opposite) -> regime change, not filter material.
- VIX bands: no consistent pattern. Zone height not in trades.csv (no base_high/base_low columns).
Sample in 2026 is small (18). No clean filter. Next asked: sl_study on val26 to tell noise stop-outs vs bad entries.
sl_study results (7 Dec), slD_cap50, 2025 (182 tr) vs 2026 H1 (88 tr):
- Reached +50% before ANY stop (50% stop row): 2025 67/182 = 37%; 2026 21/88 = 24%.
  Rs 100–150: 2025 21/43 = 49%; 2026 4/18 = 22%.
- With the run's own stop: shake-outs (stopped, later +50%) 2025 13/182 = 7%; 2026 13/88 = 15%.
  kept falling after the stop: 2025 58/182 = 32%; 2026 38/88 = 43%.
Reading: 2026 has twice the shake-outs, but even with no stop only ~1 in 4 entries ever reaches +50%.
Mainly bad entries for that market, not tight stops -> wider / VIX stops cannot fix 2026 alone.

## 7 Dec 14:35 — user: re-test the early "Rs 50k per trade + min premium Rs 100" filter on the current setup,
then run a few profitable setups ONCE on the final untouched data (Jul 2026 onward).
Test: slD+cap50 + --amount 50000 --min-premium 100 on 2025 and Jan–Jun 2026 (min premium chosen after seeing
data -> overfitting risk, user aware). Final-data list to be fixed before any final run.

## Study (user, 7 Dec 14:38) — peak premium after entry, from entry and from our stop — read-only
peak_study.py: per trade peak before the stop (or 15:15) and peak of the rest of the day, in % above entry and
in R (multiples of entry − stop); by band, stopped vs not; share of stopped trades that first rose +5..+30%.
Results: pending.
Rs 50k + min Rs 100 on slD+cap50 (7 Dec): 2025 58 tr, win 51.7%, costs 30.4k, NET +337.6k, max DD ~44k;
2026 H1 32 tr, win 25%, NET −58.2k, DD ~71.7k. Both periods better than base (+188.7k / −118.0k) but 2026 still
loses. Note: sizing differs (Rs 50k per trade = ~6-7 lots at Rs 100-150 vs 4 lots), so Rs amounts not like-for-like.
Under-Rs-100 entries lost in BOTH periods on base (2025 −14.3k, 2026 −74.1k) -> the cutoff is consistent.
peak_study 2025: median peak before stop +29% (1.15 R); Rs 100–150 +41% (2.76 R, 15% stop); Rs 50–100 +22% (0.86 R).
Fixed peak_study: "stopped" counted price returning to the first stop even after bookings; loser line now uses
exit_reason == stop. 2026 output pending.
peak_study 2026 H1 vs 2025 (slD_cap50):
- median peak before stop: 2025 +29% (1.15 R) | 2026 +16% (0.73 R); Rs 100–150: +41% (2.76 R) | +15% (1.02 R).
- median peak of the whole day: +34% in BOTH -> in 2026 the move often came AFTER our stop (entered too early).
- Trades that LOST at the stop, share that first rose >= X% (2025 98 losers | 2026 66 losers):
  +5% 80|79, +10% 59|61, +15% 46|41, +20% 35|27, +25% 22|23, +30% 17|14  -> the same in both periods.
## Proposal 35 (mine, from peak_study, 7 Dec) — act at +10–15% (partial booking or stop to entry) — PENDING user
~60% of losers first rise +10% and ~45% rise +15% in both periods. Caution: zone-stop (stop to entry early) cut
2025 runners (−100k), so a breakeven move is not free; a partial booking keeps the runner. Not built.
User (7 Dec 14:48): go with A; keep fixed Rs 50k per trade, WITHOUT min premium 100 (min Rs 5 rule stays).
BUILT: --early-book X --early-share S (needs --amount). At entry x (1+X) book ceil(S x lots) (1 lot always stays),
stop unchanged; the later +50% / +100% bookings use the lots still open. Default S = 0.5 (share not specified by
user yet). Runs: amt50 baseline, +10%, +15% on 2025 and 2026 H1.
Proposal 35 A results (7 Dec), fixed Rs 50k per trade, min Rs 5 (no Rs 100 floor):
| Run | 2025 | costs 2025 | 2026 H1 (capital 20L) |
| amt50 (no early book) | 168 tr +145.5k (low 142.9k) | 273.0k | 70 tr −469.2k (at 2L: ran out of money by Feb, −166k) |
| amt50 + early book 10% | 168 tr −100.1k (low 44.8k) | 295.9k | 76 tr −329.4k |
| amt50 + early book 15% | 175 tr −76.0k (low 59.9k) | 318.2k | 74 tr −349.3k |
Early booking: cuts 2025 by ~220–245k, eases 2026 by ~120–140k -> worse overall. NOT adopted.
Rs 50k sizing WITHOUT the Rs 100 floor: huge lots on cheap premiums -> costs 273k/yr, 2026 −469k. Dangerous.

## Proposal 36 (user, 7 Dec 15:01) — daily loss stop: once the day's closed trades lose Rs 10k, no more trades
Note: existing --loss-limit (default 31,200) already blocks a trade whose stop would push the day past the limit.
Built read-only day_loss_study.py (exact on finished runs; also shows 5k/15k/20k for sensitivity). Results: pending.
Proposal 36 results (7 Dec, day_loss_study):
| Run | as run | -5k | -10k | -15k | -20k |
| 2025 slD_cap50 | +188.7k | +143.3k | +171.1k (2 winners dropped) | +172.1k | same |
| 2026 slD_cap50 | −118.0k | −120.0k | −109.3k (3 dropped, −8.6k) | −114.9k | same |
| 2025 amt50_min100 | +337.6k | +293.1k | +321.0k (1 winner dropped) | +321.0k | same |
| 2026 amt50_min100 | −58.2k | −70.8k | −58.2k (none dropped) | same | same |
At 10k it rarely triggers (worst days ~−13..−18k) and in 2025 it removed recovery winners. 5k hurts in 3 of 4.
NOT adopted as a profit rule; optional as personal risk cap (cost ~17k in 2025).
Final-data plan proposed: F1 slD+cap50, F2 slD+cap50 + Rs 50k + min Rs 100, from 2026-07-01, once;
day stop checked with day_stop_study on both. Waiting for user OK.

## FINAL untouched data (2026-07-01 .. 2026-11-23), run once, 7 Dec
| Run | trades | win% | NET | max DD | gate |
| F1 slD+cap50 (4 lots) | 79 | 29.1 | +15.7k | ~35k (peak 250.6k Sep 11 -> 215.2k Oct 19) | FAIL (~19%/yr < 50%) |
| F2 + Rs 50k + min Rs 100 | 26 | 26.9 | −32.3k | ~82k (249.6k Jul 15 -> 167.2k Oct 7, 33%) | FAIL |
F2's Rs 100 floor (chosen after seeing data) failed out of sample -> overfitting confirmed.
Best setup across all data: 2025 +188.7k | 2026 H1 −118.0k | 2026 H2 +15.7k. Not tradable as is.
Holdout is now USED. Do not go live / paper trade this version. Next: rethink the approach (user to decide).
Final data, day stop (study): F1 +15.7k -> +24.3k, DD 37.9k -> 32.0k, green months 1/5 -> 2/5 (6 dropped,
5 losers). F2 unchanged. Day stop (+100%, fixed before any data) has now helped in ALL 3 periods on the best
setup: 2025 +13.0k, 2026 H1 +5.6k, 2026 H2 +8.5k -> the only rule that held out of sample. Keep it.
Final bands F1: under 20 −12.2k, 20–50 +7.7k, 50–100 +35.9k, 100–150 −3.5k, 150+ −12.1k -> the profitable band
rotates between periods (2025: 100–150) -> band filters are not stable. Equity: +42k in July, then −26k Aug–Nov.
F1 + day stop still fails the gate (~29%/yr, 2/5 green months).

## Study (user, 7 Dec 18:55) — zone width behind each trade, winners vs losers — read-only
zone_width_study.py: joins trades with the taken signal's zone (signals.csv base_low/base_high); width % and
points, entry above zone %, by width bucket and premium band. Runs: 2025, 2026 H1, final. Results: pending.
zone_width results (slD_cap50), NET by zone width, 2025 | 2026 H1 | Jul–Nov 2026:
- 5–10%: +76.3k (52% win) | −52.3k (7%) | −35.9k (10%)  -> flips
- 10–20%: +74.8k | +2.4k | +6.6k  -> positive in all 3 (largest group; small after 2025)
- 20–35%: +15.2k | −45.5k | +48.6k -> mixed;  35–50%: +28.4k | −23.9k | −19.4k;  50%+: −6.0k | +1.4k | +6.3k
- Very wide (50%+) zones were NOT the 2026 losers; narrow 5–10% and 20–35% were.
- Median winner vs loser width: no consistent pattern (2025 losers wider, 2026 H1 winners wider, final equal).
- Entry distance above zone high, median loser vs winner: 5.8 vs 3.1% | 3.7 vs 2.1% | 4.7 vs 4.3% -> losers
  entered further above the zone in all 3 (small gap in final). Band x width cells too thin (1–13 trades).
Not a filter yet: 6 buckets tested; any rule needs fresh data (Dec 2026 onward) to confirm.

## Proposal 37 (user, 7 Dec 19:03) — zone caps by premium + narrow merges + side off after a failed merge
Rules fixed with user (19:05):
- zone cap by ZONE LOW: under Rs 50 max 20% tall, Rs 50+ max 10% (no minimum) -> --cap-map 0:0.2,50:0.1
- a merged setup (after a failed breakout) needs the LOWER zone at most 10% tall, all premiums -> --merge-max-w 0.10
  (merge gap stays 0.10; a lower zone too tall to merge is treated as a single zone, so no failed-merge lockout)
- if a merged-setup trade hits its first stop, no more trades on that side (CE or PE) that day -> --side-off
BUILT 7 Dec (basin_v6.py, trade_manager.py, run_backtest.py), all default off. Test: 2025 only first.
Proposal 37 results, 2025 (capital 200k):
| Run | trades | NET | max DD | green | 100–150 band |
| base slD+cap50 | 182 | +188.7k | 72.0k | 11/14 | +230.8k |
| cap 20%/10% only | 201 | +150.5k | 75.8k | 10/14 | +206.6k |
| cap + merge-max-w 0.10 + side-off | 266 | +48.8k | 89.7k | 7/14 | +158.4k |
Cap alone: −38k (10% cap on Rs 50+ cuts some 100–150 winners; under-50 bands worse).
Full rules: MORE trades (+65) and −102k more. Cause (my build): a zone too wide to merge is treated as single, so
the failed-merge lockout ("low") no longer fires -> re-entries in chop (same as the earlier lockout-off run).
NOT adopted. Open: test side-off alone, or merge rule that keeps the lockout (user to choose).
Proposal 37 on 2026 (7 Dec), NET 2025 | 2026 H1 | Jul–Nov 2026 | total; max DD H1 / H2:
| base slD+cap50 | +188.7k | −118.0k | +15.7k | +86.4k | 137.8k / 37.9k |
| cap 20%/10% only | +150.5k | −108.3k | +32.1k | +74.3k | 131.2k / 30.5k |
| full (cap + merge-max-w + side-off) | +48.8k | −89.6k | −0.5k | −41.3k | 126.0k / 36.6k |
Cap-only: better in both 2026 periods (+9.7k, +16.3k, lower DD) but −38k in 2025 -> about even overall (−12k).
Full: worst total. Neither passes the gate. Kept as options, not adopted.
User (7 Dec 19:19): slD+cap50 is NOT "best setup" — it failed in 2026 -> overfitted to 2025. From now on call it
the "reference setup" (comparison point only). Evidence both ways: tuned on 2025 with many variants (inflated);
but untuned v6 (−116.5k) and v5.1 (−184.9k) also lost in 2026 H1 -> the core approach failed there too.

## User idea (7 Dec 19:26): max ~3 trades a day (2 failed FBDs on one side + 1 real move); more = likely loss/bug
Read-only trade_rank_study.py: NET by trade number within the day (1st/2nd/3rd/4+) and exact caps 1/2/3 per day,
on 2025, 2026 H1, Jul–Nov 2026. (--max-per-day exists; our runs used 99.) Results: pending.
trade_rank results (reference setup), NET by trade number in the day, 2025 | 2026 H1 | Jul–Nov 2026:
- 1st: 133 tr 35% +154.3k | 54 tr 13% −110.5k | 51 tr 29% +14.7k   (the 1st trade decides every period)
- 2nd: 36 tr +24.2k | 21 tr +5.8k | 17 tr −9.7k;  3rd: 11 tr +4.3k | 8 tr −5.5k | 6 tr +21.4k
- 4th+: 2 tr +5.9k | 5 tr −7.8k | 5 tr −10.7k  -> only 12 of 349 trades (3%); lost in 2 of 3 periods.
Cap 3/day vs as run: −5.9k | +7.8k | +10.7k. Small but logical (user's number, set before data) -> candidate
for the frozen December rules together with the day stop.

## Proposal 38 (user, 7 Dec 19:36) — test the same setup on another index (higher premiums, other lot size)
Facts checked 7 Dec: Bank Nifty lot 30 (monthly expiries only, no weekly); Sensex lot 20 for Nov/Dec 2026
expiries, 25 from Jan 2027 expiries, weekly expiry on Thursday (BSE). Nifty 65.
Rupee thresholds in our rules are Nifty-sized (min premium 5, stop-map 0/50/100, base-map 50/100/150, cap-map,
strike step 50, trail 50, lot 65) -> must be scaled or made relative before testing. Waiting: which index + how
to scale.
User (7 Dec 19:46): keep rules in RUPEES (no relative/% conversion); Sensex just needs its own rupee numbers.
Plan: 1) Sensex option history download; 2) read-only study of Sensex vs Nifty premiums at our 09:45 strikes by
dte -> suggested Sensex rupee bands; 3) user approves the Sensex rupee map; 4) one Sensex run, frozen rules.
Need from user: day_setup.py, strike_trail.py, options/download.py (+ downloader script) to add Sensex.
BUILT 7 Dec (proposal 38): run_backtest --underlying / --strike-step / --lot-size / --slippage (defaults = Nifty:
NSE:NIFTY50-INDEX, 50, 65, 0.5 -> old runs unchanged); day_setup(step=...); sensex_price_study.py (read-only:
09:45-strike premiums by dte, Sensex/Nifty ratio, Nifty rupee levels mapped to Sensex by percentile).
Sensex run: --underlying BSE:SENSEX-INDEX --strike-step 100 --trail 100 --lot-size 20 + Sensex rupee bands
(after the price study). Notes: India VIX (Nifty-based) still sets the 09:45 strike distance; BSE exchange fees
assumed equal to NSE. Download commands given (fetch-history, clean-data, options-download for BSE:SENSEX-INDEX).
Sensex test plan (proposed 7 Dec 20:21, pending user OK; rules frozen before any Sensex run):
Changes: --underlying BSE:SENSEX-INDEX --strike-step 100 --trail 100 --lot-size 20 --slippage 1.5; rupee band
boundaries (min-premium, stop-map, base-map, cap-map split) from sensex_price_study; all % values unchanged.
Setups: S1 reference (slD+cap50), S2 S1 + day stop + max 3/day, S3 zone cap 20%/10% (cap-only),
S4 S3 + day stop + max 3/day. Periods: 2025, 2026 H1, Jul–Nov 2026 (all unseen Sensex data).
Excluded: Rs 50k + min Rs 100 (failed out of sample), early booking, zone-stop, level-dir, full proposal 37.
sensex_price_study (7 Dec, 484 common days 2024-11-22..2026-11-26): 09:45-strike premium median Nifty | Sensex |
ratio: dte0 24.8|78.9|3.2, dte1 56.4|192.2|3.4, dte2 87.0|284.5|3.3, dte3 110.2|350.5|3.2, dte4+ 128.9|423.4|3.3.
Spot ratio 3.26. Percentile map: Rs20->63.9, 50->171.7, 100->304.2, 150->476.9 (Rs5: no Nifty 09:45 premium below).
-> one factor ~3.3 fits every dte. PROPOSED Sensex map (pending user OK): min-premium 16; stop-map
0:30,165:25,330:15; base-map 165:0.4,330:0.3,495:1.0; cap 0:0.5 (or 0:0.2,165:0.1); slippage 1.5; loss-limit
31,200 unchanged; trail step: 100 (~30 Nifty pts) or 200 (~61) vs Nifty 50 -> user to choose.
FROZEN 7 Dec 22:48 (user OK, trail 200) — Sensex rules, not to be changed after seeing Sensex results:
common: --underlying BSE:SENSEX-INDEX --strike-step 100 --lot-size 20 --slippage 1.5 --tf 5 --setup basin6
--stop-pct 0 --trail 200 --trail-dte 0,1 --merge-gap 0.10 --base-pct 0.3 --base-map 165:0.4,330:0.3,495:1.0
--min-premium 16 --stop-map 0:30,165:25,330:15 --capital 200000
S1 --cap-map 0:0.5 --max-per-day 99 | S2 S1 + --day-stop --max-per-day 3 | S3 --cap-map 0:0.2,165:0.1
--max-per-day 99 | S4 S3 + --day-stop --max-per-day 3. Periods: ..2025-12-31, 2026-01-01..06-30, 2026-07-01..
SENSEX RESULTS (frozen rules, 7 Dec 23:00), NET 2025 | 2026 H1 | Jul–Nov 2026 | total (win%):
S1 reference      −70.2k | −36.6k | −5.7k | −112.5k (23/22/31)
S2 +daystop+max3  −72.5k | −27.8k | −5.7k | −106.0k
S3 cap 20/10      −72.4k | −41.4k | −7.1k | −120.9k
S4 S3+daystop+max3 −78.7k | −36.7k | −7.1k | −122.5k
Every setup loses in every period on Sensex, incl. 2025 (Nifty +188.7k). Green months 0–4 of 14 / 0–1 of 6.
Reading: the Nifty edge does not transfer -> Nifty 2025 profit was largely Nifty/2025-specific (overfit or luck),
not a general basin-breakout edge. Caveats: BSE option liquidity/spreads (slippage 1.5 assumed); the
summarize_runs band table is in Nifty rupees (not valid for Sensex). Logger LOT_SIZE check not confirmed.
logger.py checked 7 Dec: imported LOT_SIZE=65 only for capital_rs/return_pct columns; pnl/costs/net use trade_manager.LOT_SIZE (20) -> Sensex NET results valid. Fixed logger to read trade_manager.LOT_SIZE at call time.
7 Dec: sl_study.py / peak_study.py got --underlying and --scale (band edges x scale; Sensex 3.3). Run on sx_S1 (3 periods).
Sensex S1 stop/peak studies (7 Dec), 2025 | 2026 H1 | Jul–Nov 2026 (Nifty in brackets where known):
- reached +50% before any stop (50% row): 44/124=35% (37%) | 15/41=37% (24%) | 12/32=38%
- SHAKE-OUT with run's own stop: 22/124=18% (7%) | 12/41=29% (15%) | 3/32=9%
- kept falling after own stop: 31% (32%) | 32% (43%) | 38%
- losers first up +10%: 61% (59%) | 55% (61%) | 56%;  +15%: 47% (46%) | 34% (41%) | 50%
- median peak before stop vs peak of day: +21% vs +38% | +19% vs +57% | +34% vs +40%
Reading: Sensex entries reach +50% as often as Nifty 2025 in every period, but get shaken out 2–3x more
(cheap under-Rs-66 band worst: 2025 15 shake-outs of 58). The move often comes after our stop.
"~55–61% of losers were up +10% first" now holds in 5 of 5 index-periods.

## Proposal 39 (user, 7 Dec 23:38) — SPLIT ENTRY — built, default off
Rules (user): 2 lots at the breakout + 2 lots on a retest; retest = within the next 2 five-min candles, candle LOW
within 3% above the breakout level (zone high frozen at the breakout; merged setups: merged high) AND close above
it; fill at that candle's close; ONE shared stop and ONE ladder counted from the breakout entry.
Build notes: P&L uses the average buy price; costs count both buys; no add after any booking or a +50% step;
old 4-lot ladder now never sells the last lot (unchanged for 4 lots, needed for 2-lot trades with no retest).
Options: --split-retest 0.03 --split-wait 2 (fixed lots only). Test: S1 + split on Nifty and Sensex, 3 periods each.
Proposal 39 results (split 2+2, retest 3%, wait 2), NET reference -> split (max DD):
Nifty 2025 +188.7k -> +140.6k (72.0k -> 62.1k) | 2026 H1 −118.0k -> −89.3k (137.8k -> 103.2k) |
Jul–Nov +15.7k -> +24.4k (37.9k -> 29.9k)  | Nifty total +86.4k -> +75.6k
Sensex 2025 −70.2k -> −67.0k (84.2k -> 72.7k) | 2026 H1 −36.6k -> −23.2k (43.6k -> 31.3k) |
Jul–Nov −5.7k -> −6.1k (13.3k -> 10.4k) | Sensex total −112.5k -> −96.3k
Better NET in 4 of 6, lower DD in 6 of 6; both indices together −26.1k -> −20.7k. Partly just smaller size
(2 lots when no retest) -> needs a retest breakdown (lots 4 vs 2 trades) before reading it as an edge.

## Proposal 40 (user, 8 Dec 00:18) — enter ONLY after a retest — STUDY FIRST (read-only retest_study.py)
User rule: retest counts on the WICK: within 2 candles after the breakout, the candle low comes within 3% above
the breakout level (zone high, frozen); the close does not matter; not if the stop is hit first.
Study: per trade retested or not (and closed above vs inside), group win%/NET, how many of the top-10 winners
retested, and an estimate of retest-only NET (retested trades only, filled at zone high x 1.03 or the open if
lower, same exits). Runs: Nifty and Sensex reference, 3 periods each. Results: pending.
Proposal 40 study results (8 Dec), reference runs, NET as run -> retest-only estimate:
Nifty 2025 +188.7k -> +182.6k | 2026 H1 −118.0k -> −87.5k | Jul–Nov +15.7k -> +23.0k
Sensex 2025 −70.2k -> −37.4k | 2026 H1 −36.6k -> −16.5k | Jul–Nov −5.7k -> +7.2k
Total −26.1k -> +71.4k; better in 5 of 6 (Nifty 2025 about equal).
"Stopped before retest" (fakeouts) lost in all 6 (0% win): −33.5k, −26.7k, −7.8k | −40.7k, −11.4k, −6.9k.
"No retest" (straight runners) best avg in 4 of 6 (Nifty 2025 +78.1k) -> retest-only gives these up.
Top-10 winners that retested: 7, 6, 6 | 6, 9, 8. Estimate is approximate (same exits, cheaper fill).
Next (pending user OK): build --retest-only as a real option, run Nifty + Sensex x 3 periods.
BUILT 8 Dec (user: "build retest only first"): retest_only.py + run_backtest --retest-only 0.03 --retest-wait 2.
Rules as user set; my choices: fill = zone high x 1.03 (or the candle open if lower); stop = the breakout
signal's stop price (unchanged); ladder counts from the fill; no retest entries at/after 15:15; dropped setups
logged in signals.csv as "skipped: retest-only, ...". Runs: Nifty + Sensex reference x 3 periods.
Proposal 40 RESULTS (8 Dec, real runs rt_*), NET reference -> retest-only (max DD), trades:
Nifty 2025 +188.7k -> +203.5k (72.0k -> 45.7k), 182 -> 148 | 2026 H1 −118.0k -> −92.9k (137.8k -> 105.0k), 88 -> 62 |
Jul–Nov +15.7k -> +33.0k (37.9k -> 31.9k), 79 -> 63 | Nifty total +86.4k -> +143.7k
Sensex 2025 −70.2k -> −47.2k (84.2k -> 49.6k), 124 -> 84 | 2026 H1 −36.6k -> −21.2k (43.6k -> 28.9k), 41 -> 29 |
Jul–Nov −5.7k -> +6.0k (13.3k -> 9.9k), 32 -> 24 | Sensex total −112.5k -> −62.3k
Both indices −26.1k -> +81.3k (estimate was +71.4k). Better NET in 6 of 6, lower DD in 6 of 6, ~25% fewer trades.
Still losing: Nifty 2026 H1 (0/6 green months), Sensex 2025 and 2026 H1. Retest-only fixes fakeouts, not bad regimes.
Status: PENDING user accept/reject as the new reference (rules were set before the test, same in all 6 -> not tuned).

## Proposal 41 (user, 8 Dec 01:06) — retest-only is the new way in; stop = LOW of the retest setup (no more %)
User: "from now onward, as we are entering after retest, our sl will be low of that retest setup instead of %".
Retest-only (proposal 40) is taken as the entry from now on. Stop-map % replaced by the retest low.
Open question (asked 8 Dec): the retest candle's low is only known when that candle closes, but the current fill
happens inside that candle (at zone high x1.03) -> using its low as stop would peek ahead.
User picks (8 Dec 01:08): BUY AT THE RETEST CANDLE'S CLOSE, stop = that candle's low. If the retest candle closes
at/inside zone high -> SKIP (no trade).
BUILT: run_backtest --retest-close (with --retest-only 0.03 --retest-wait 2). My choices: the FIRST retest candle
decides (closes inside -> setup dropped, no second look); stop-map % is ignored for these trades; no "stop hit
before retest" check (no stop exists before entry); ladder/trail count from the close fill; no entry >= 15:15.
Dropped setups logged as "skipped: retest-only, retest closed inside zone". Runs: Nifty + Sensex x 3 periods.
Proposal 41 RESULTS (8 Dec, rc_* vs rt_* = proposal 40), NET (max DD), win%:
Nifty 2025 +203.5k -> −123.9k (45.7k -> 153.4k), 36% -> 12% | 2026 H1 −92.9k -> −79.6k, 16% -> 8% |
Jul–Nov +33.0k -> +32.6k, 32% -> 18%
Sensex 2025 −47.2k -> −46.3k, 24% -> 12% | 2026 H1 −21.2k -> −13.2k, 24% -> 17% | Jul–Nov +6.0k -> −6.3k, 33% -> 14%
Total +81.3k -> −236.7k. Win% roughly halves everywhere: the retest candle's low sits too close to the close,
so normal noise hits it (seen in the made-up replay too: stops 0.4–3% under entry). Less loss in 3 of 6 periods
only because of fewer/smaller wins and losses. Nifty 2025 50–100 band: +26.0k -> −97.2k.
Status: REJECTED by user 8 Dec 01:26. Proposal 40 (wick retest, fill at level, breakout % stop) stays the reference; --retest-close kept in code, not used.
Idea only, not built: a stop between the two (e.g. zone low, or retest low with a buffer) - needs user's rule.

## Proposal 42 (mine, 8 Dec 01:10, after user asked how to "go live" tomorrow) — PAPER trader first, not real money
Reason: retest-only still lost in 4 of 6 periods (Nifty 2026 H1 −92.9k, Sensex 2025/2026 H1); proposal 41 untested.
Plan: paper_trader.py on the laptop (no cloud yet). Every 5 min after a candle closes: pull today's 5-min bars of
the day's strikes from Fyers history API, run the SAME basin_v6 + retest + trade_manager code as the backtest,
log signals/fills/exits to paper/<date>/ and print them. No orders sent. Nifty only at first.
Status: ACCEPTED 8 Dec 01:16 (user: "lets build paper trading one ... i am just building it"). Paper only.
BUILT 8 Dec: paper_trader.py + run_backtest refactor (day_signals / trade_day shared, so live = backtest code).
My choices: symbols from Fyers symbol master (NSE_FO.csv col 9 = expiry epoch); nearest expiry unless --expiry;
dte = weekdays to expiry minus --holidays (or --today-dte); contract history = last --days-before 5 trading days
up to expiry (same as the download); check every 5 min, 30 s after the candle closes (--delay); only finished
candles used; an open trade blocks new trades (same as backtest); "no retest" is only reported after the retest
candles are finished; entries that later disappear are flagged "GONE" (would mean the code peeks ahead);
data saved to paper/<date>/data so the day can be replayed with --replay paper/<date>. Rules: user picks per run
(flags). Tested on made-up data only (replay): no entry withdrawn, entries announced one candle after the fill.

## Proposal 43 (user, 8 Dec 01:38) — tune Sensex for its volatility
User: Nifty retest-only works overall over 2 years (~+1 lakh run as a whole); Sensex to be tuned "because of its
volatility". Nifty sum of periods: +203.5k −92.9k +33.0k = +143.7k (one whole run not done yet; may differ a little
because balance limits). Sensex retest-only: −47.2k −21.2k +6.0k = −62.3k.
My caution (logged): fix the Sensex rule from volatility BEFORE looking at results (e.g. scale by Sensex/Nifty
move size measured on 2025 only), test on 2025 + 2026 H1, then run Jul–Nov ONCE as holdout. No tuning on Jul–Nov.
Status: waiting for user's rule.

## Proposal 44 (user, 8 Dec 01:41) — compress the stop loss
User: some trades lose Rs 4k–6k; 4 lots x 65 = 260 units -> ~20 points of stop, too big.
Math check: loss = points x 260 + costs. Entry 80 x 25% = 20 pts = Rs 5,200; entry 120 x 15% = 18 pts = Rs 4,680;
entry 45 x 30% = 13.5 pts = Rs 3,510 (+ costs/slippage ~Rs 400–700 per trade).
Caution: proposal 41 (very tight stop at retest low) halved win% -> a cap must not be too tight.
Open: rule shape — max points (e.g. 12 pts), max Rs per trade (e.g. Rs 3,000 -> 11.5 pts on 4 lots), or fewer
lots when the stop is wide (keep the % stop, size so loss <= cap). Study first (read-only on rt_* runs), then build.
Status: waiting for user's rule.
Check 8 Dec 01:43: reworked run_backtest (day_signals/trade_day shared with paper_trader) reproduces all 6
retest-only runs exactly (chk_* = rt_*: trades, NET, DD, months, bands). Paper trader runs the same code.

## GOAL (user, 8 Dec 01:46): win rate 30%+ in every period (now: Nifty 36/16/32, Sensex 24/24/33 with retest-only).
Guard: win% must rise by removing losers, not by taking profits earlier (that raises win% but cuts the big winners).
Judge each change on win% AND NET, all 3 periods, Jul–Nov as holdout.

## Proposal 45 (user, 8 Dec 12:32) — see live how the model draws zones
BUILT: live_view.py (streamlit run live_view.py). Reads paper/<date>/data + trades.csv + events.log only.
Rebuilds zones with basin_v6.basin_track and the paper command's rules, on finished candles only; draws zone
high/low step lines, Z labels, high/low extension marks, breakout stars, paper BUY/stop/EXIT; spot below;
refreshes every 60 s. Strike list = contracts the paper trader has saved (the trailed strikes).
Also: paper_trader prints stop moves as "STOP ... moved" instead of "BOOK ... 0 lots" (swap after market close).

## Observation 46 (user, 8 Dec 13:08, live paper, Nifty expiry day dte 0)
User: the strike trail moves too slowly on expiry days; from ~13:00 the watched premiums are only ~Rs 7–8
(decay on expiry afternoon). User will observe for the next week before changing anything.
Facts for later: trail step = 50 points (--trail 50, dte 0/1); min premium 5 (and the user's "no trades under Rs 5").
Status: OBSERVE ONLY, no change. Revisit after a week of paper logs (check premium of watched strikes by time on dte 0/1).

## PAPER LOG
| Day | Index | dte | Trades | Wins | Net Rs | Notes |
|---|---|---|---|---|---|---|
| 2026-12-08 | Nifty | 0 | 3 | 2 | +12,545 | Started 12:28 (morning trades = catch-up, not live). PE26000 stop −; PE26050 11:40 +200% trail; PE26050 14:55 +50% x2 then 15:15 exit @109.35. 2 "stop hit before retest" skips. Restarted 14:22. |
| 2026-12-09 | Nifty | 4 | 1 | 0 | −5,848 | Started 11:34 (10:15 trade = catch-up). CE26150 140.10 -> 15% stop 119.08 (the 4–6k loss type, proposal 44). No 2nd setup; user's own manual CE26150 ~12:00 trade was NOT a system setup. Gaps 12:45–14:00 (laptop asleep?); Fyers "Bad request" 15:05–15:15, restarted 15:17. |