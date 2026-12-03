# ONC pilot — overnight (Asia/Europe) context for the US session — VERDICT: NOTHING FLAGGED (2026-12-03)

Rules: `RULES.md` amendment P (commit `533dade`, before any analysis). Code `onc/ibkr_fetch.py` (download),
`onc/pilot.py` (`check`, then `run`, run once). Numbers: `pilot_results.json`, `pilot_check.json`, `pilot_run.txt`.

## Data
- IBKR ES 1-minute TRADES bars, 24 h, from the owner's live IB Gateway READ-ONLY (clientId 62), 2026-12-03 02:21-03:12 ET.
  616 contract-session files (ESZ24..ESZ26, both contracts around each roll); ESU24 past IBKR's 2-year limit (11 slots
  empty, as expected). 598 files have the full 1,380 bars (18:00-16:59 ET); 6 half days, 1 file one minute short,
  11 files carry a second (holiday) session that the session window drops.
- **Data check PASSED:** against the owned Databento bars 08:00-14:59, 451 sessions (roll weeks excluded),
  188,865 bars: 0 missing, median |close difference| 0.00 pt, 0.17% of bars differ (by one tick).
- 526 sessions analysed, 2024-10-10..2026-12-02 (after the 20-session ATR burn-in; days without a prior 15:59 close skipped).

## Result (1 ES, after 0.35 pt cost; risk first)
| rule | trades | max DD $ | worst day $ | years + | win % | R:R | pt/trade | t | $/yr | long / short pt before cost |
|---|---|---|---|---|---|---|---|---|---|---|
| H1 overnight continuation | 377 | -20,250 | -2,130 | 2/3 | 38.5 | 1.72 | +0.76 | 0.61 | +6,715 | +0.88 / +1.43 |
| H2 gap fill | 257 | -15,245 | -3,118 | 0/3 | 49.4 | 0.92 | -0.75 | -0.69 | -4,506 | -1.44 / +0.34 |
| H3 Europe leads | 376 | -37,670 | -2,192 | 2/3 | 37.5 | 1.59 | -0.53 | -0.43 | -4,620 | +0.56 / -1.13 |
| H4 overnight-range breakout | 416 | -16,325 | -2,192 | 3/3 | 41.1 | 1.57 | +0.96 | 0.80 | +9,304 | +0.86 / +1.84 |
| H5 intraday momentum (15:30) | 524 | -26,325 | -3,542 | 0/3 | 46.2 | 0.95 | -0.97 | -1.66 | -11,834 | -0.77 / -0.44 |
| H6 18-feature model (test 2025-09..2026-12) | 192 | -48,002 | -2,192 | 0/2 | 38.0 | 1.19 | -3.95 | -1.94 | -30,818 | -3.94 / -1.66 |
| H7a long overnight 18:00-09:29 | 526 | -34,405 | -7,642 | 3/3 | 54.4 | 0.98 | +2.06 | 1.26 | +25,263 | (long only) |
| H7b long 02:00-03:59 (European open) | 526 | -11,420 | -3,542 | 3/3 | 52.5 | 1.04 | +0.65 | 1.06 | +7,945 | (long only) |
| reference: long RTH 09:30-15:59 | 526 | -70,408 | -16,330 | 1/3 | 50.4 | 0.92 | -1.15 | -0.48 | -14,078 | |
- Luck bar H1-H6 (2,000 same-day direction flips): **t 1.86**. Flag needs t >= 2.0 and above it: **no rule is close**
  (best H4 t 0.80). H7: paired difference vs RTH-long H7a +3.21 pt (t 1.08), H7b +1.80 pt (t 0.75); flag needs t >= 2.
  H7b luck bar (2-hour holds at the 14 other hourly starts) t 1.06; its t 1.06 sits at that bar.
- **Flagged: none (0 of 8).** Under amendment P that means: the pilot gives no reason to buy the 16-year data.
- Worst days exceed the owner's $2,000 day limit for every rule at 1 ES (ATR-scaled stops at ES ~6,800 are 15-45 pts).

## Reading
- **Power, as warned before the run:** one trade a day over ~2 years gives a standard error of ~1.2-2 pt per trade.
  A real edge of 0.5-1 pt (large for ES) would show t ~0.5-1: exactly the range seen. So the pilot does not prove
  "no effect"; it shows **no effect big enough to see in 2 years**, and the pre-registered decision is "do not buy".
- **The "many data points" model (H6) was the worst rule** (t -1.94; loses on both legs). With 18 features and 215
  training days it fitted noise; its coefficients are small and unstable-looking (largest |w| 0.30, prior-day RTH return).
  More inputs did not find what the single rules could not.
- **Overnight context barely relates to the US session move** (report only): correlation of the 09:30-15:59 move
  (in ATR) with Asia -0.11, Europe +0.06, whole overnight -0.05, gap -0.05.
- H7 (overnight drift) and H4/H1 were positive in this sample. H7 is long-only in a period when ES rose overnight
  and fell in RTH (the RTH-long reference lost), which is a well-documented pattern but here is not significant
  (t 1.26), and H7a's worst day is -$7,642. These are descriptive; the pilot rules say they decide nothing.
- Post-hoc remarks above decide nothing.

## Status of the sealed data
This pilot opened 2024-09..2026-12 ES (overnight, RTH and 15:00-16:59). The A5-A7 sealed 2026 1-minute block and the
ONC Databento 2026 hold-out are therefore no longer unseen. Untouched by anything so far: overnight 2010-06..2024-08.
