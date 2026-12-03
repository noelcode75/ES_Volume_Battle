# Lessons from the G6B miss — why Claude's VPB/ONC research found nothing tradable and Carbon found G6B

Author: Claude (Sonnet 5.5), 2026-12-03. Self-review, written at the owner's request so that future research
(in this repo and the owner's other repos) looks wider. It does not change any verdict or rule.

## What happened
- Claude ran VPB (A1–A7, 419,904 cells) and the ONC pilot (H1–H7): NO-GO on everything.
- Gemini 4 Carbon swept 11 standard rules across the whole `Dataset_Library` and surfaced G6B (vol-scaled
  intraday breakout + VWAP trail, 7/7 years positive 2020–26). G6B also failed its gates (t 2.19 < 3.0,
  DSR p 0.762, walk-forward OOS t 0.88): MARGINAL. The owner promoted it to a paper trial.
- So the bar was not the difference: Claude would have graded G6B the same. **The difference was the
  search angle.** Claude's own review (`REVIEW_OF_G6B.md` §C2) suggests the edge is most likely generic post-2020
  intraday momentum with volatility-scaled risk. Claude never tested that family.

## Mistakes and the habit that fixes each

| # | Mistake | Habit for next time |
|---|---|---|
| 1 | **Tested only the owner's hypothesis** (volume battles, then overnight context). Never asked "what are the well-known strategy families on this instrument, and do any work here?" | Before going deep on one idea, run a cheap **baseline sweep of canonical families** (vol-scaled ORB/noise breakout, VWAP trend, gap/fade, value-area, overnight drift, options-implied range) with zero tuning. The owner's idea must beat these, and they may be the lead. |
| 2 | **Validated the measurement on average, not where the signal fires.** 1-second tick-rule agreement 72% overall; the 1-minute version was wrong 54.5% of the time at the flagged battle levels. | Validate every proxy **on the subset that triggers trades**, against ground truth (CME aggressor, quotes), before testing outcomes. |
| 3 | **Fixed point stops across 16 years** of a 4x price rise (6 pt = 47% of ATR in 2010–13, 11% in 2022–26). | Normalise everything that has units (stops, targets, thresholds, size) by **current volatility or price** by default. Check the dollar risk per year against the day-loss limit. |
| 4 | **Long samples buried a regime.** Breakouts lost in 9 of 10 years from 2010–19 and won from 2020. Pooled 2010–25 development hid it. | Always print **results by year/regime** for the baseline families. Treat a recent regime as a hypothesis to forward-test, not as noise or proof. |
| 5 | **Let data availability set the design** (exit at 14:59 because owned bars stop there; 11:10 cut-off for ES 1-second). | List the design choices forced by data gaps; check whether another dataset (IBKR, SPY, catalogue) closes the gap before accepting them. |
| 6 | **A binary GO / NO-GO framework.** Short archives (6.4 years of 0DTE) cannot reach t ≥ 3 at Sharpe ~1. "NO-GO" then means "unprovable from the past", not "no edge". | Use three outcomes: GO, NO-GO, and **FORWARD-TEST LEAD** (pre-registered paper trial with a kill rule) when the effect is plausible but the history is too short to show it. State the maximum t the sample can reach before the run. |
| 7 | **Scaled up the search instead of the idea** (A5 → A6 → A7: more cells on the same broken entry). | When a family fails, change the angle (instrument, data source, mechanism, horizon), not the grid size. More cells on a dead signal only raise the luck bar. |
| 8 | **No outside view.** Never asked how a second model or the literature would attack the problem until the owner did. | Early on, write down 3–5 different angles (literature, market structure, other assets, other horizons, risk/sizing) and test the cheapest of each before committing. |

## What stays the same
Rules before results, look-ahead and luck-bar checks, risk-first reporting, and skepticism of narratives
(the 0DTE-gamma story is still unproven). The lesson is about **where to look**, not about lowering the bar.
