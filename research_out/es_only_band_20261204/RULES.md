# Pre-Registered Rules: ES-Only Band (ATR20) vs G6B SPXW Straddle Band

Written and locked 2026-12-04 at 00:26 ET, before any new run. Owner question: "If the ES-only ATR version works the same as SPXW, we should change."

## 1. What is already known (disclosed before the run)
- `live_out/backtest.json` already contains arm **A1** (band = `0.35 x ATR20`) on 2020-06-01 .. 2026-11-10: net `+$77,958`, max DD **`-$24,235`**, 5/7 years positive. G6B on the same sessions: net `+$83,242`, max DD `-$14,342`, 7/7 years.
- `review_checks.json`: paired t between G6B and A1 = `+0.16`.
- `gemini_second_opinion_20261203/VERDICT.md`: the breakout family lost money in 9 of 10 years from 2010 to 2019 (different sizing and grid, so not this exact rule).
- The 2010-06 .. 2020-05 ES 1-minute bars have been opened before (Known traps), but **no G6B-shaped rule with the developing-VWAP trail has been run on them in this repo.**

## 2. What stays fixed (identical to `bot/rule.py`)
Entry checks every 5 minutes from 10:00 to 13:30 ET, the momentum and VWAP filters, first signal only, the hard stop `min(0.30 x ATR20, 32 pt)`, the 15-minute VWAP trail, the 15:00 time exit, 1 ES, `0.35 pt` cost. The only thing that changes is the **band**. `bot/` is not edited; the study imports `bot.rule.run_day_1m` read-only and passes `straddle = band / 0.55`.

ATR20 = mean of the 09:30-14:59 high-low range over the previous 20 sessions. This is causal, exactly as in `bot/backtest.py`.

## 3. Arms (only these; no grid)
- **S0, G6B:** band = `0.55 x` the 09:35 SPXW straddle (reference; 2020-06 onward only).
- **A1:** band = `0.35 x ATR20` (the existing benchmark; already seen).
- **A2, matched ATR:** band = `k* x ATR20`, where `k* = 0.55 x median(straddle / ATR20)` over the calibration sessions 2020-06-01 .. 2022-12-30 only, rounded to 2 decimals and then frozen. A2 makes the typical band the same size as G6B's.

## 4. Samples
- **P1 (paired):** 2020-06-01 .. 2026-11-10, the same 1,609 sessions as the G6B backtest. Also reported separately for P1b = 2023-01-03 .. 2026-11-10 (after A2's calibration window).
- **P2 (unseen fresh):** 2026-11-12 .. 2026-12-02 on IBKR bars (13 sessions). Report only; far too small to decide anything.
- **P3 (ES-only history):** 2010-07 (after the 20-session ATR burn-in) .. 2020-05-29. S0 cannot run here. Report by year, in $ and in points per ATR20 (the ES price level was 1,050-3,000).

## 5. Decision: SWITCH to an ES-only arm only if that arm passes ALL of these on P1
- **E1, risk:** max DD no worse than `1.15 x` G6B's, i.e. `>= -$16,493`; worst day `>= -$2,000`.
- **E2, return equivalence:** mean daily P&L difference (arm minus G6B), 5-day block bootstrap with 10,000 draws, seed 20261204. The 90% CI lower bound must be `> -$26/day` (half of G6B's `$51.7/day` mean).
- **E3, consistency:** at least 6 of 7 calendar years positive.

If both A1 and A2 pass, choose the one with the smaller P1 max DD. If neither passes, the verdict is **KEEP G6B**.

**P3 is a disclosure, not a gate.** If the arm loses money over 2010-2020 with 7 or more of 10 years negative, the verdict must say so plainly: it would mean the post-2020 profit is regime-dependent for the whole family, G6B included, and the trial's `-$15,000` kill matters more.

## 6. Power and limits (stated before the run)
- Neither arm can show a *significant difference* from G6B: the known paired t is `+0.16`. This study is an equivalence and risk test, not a test of which band is better.
- The largest t the P1 sample can reach for any arm on its own is about 2.2-2.5 (G6B's is `2.24` over 6.4 years). No result here clears the `t >= 3` live bar.

## 7. What a SWITCH would mean (stated before the run)
Under the 2026-12-04 code freeze, `bot/rule.py` cannot change during the G6B trial. A switch therefore **ends the G6B trial and starts a new 120-session trial** of the ES-only rule. It requires a dated amendment, an edit after 15:30 ET, and a new freeze manifest. Session 2026-12-03 stays in the G6B record only.
