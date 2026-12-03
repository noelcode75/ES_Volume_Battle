# VPB — volume-profile "battle at a level" — VERDICT: NO-GO (development; sealed block NOT opened)

Rules: `RULES.md` (commit `b994bfb`, written before any run). Code `vpb/extract.py`, `vpb/analyze.py`.
Numbers: `results.json`, `exploratory.txt`. Development = sessions before 2025-01-01.

## What was tested
At every 5-minute decision, find the price level where BOTH buyers and sellers arrived in
concentrated size over the last 15 minutes (each side at least 2x the average level), then read
who is winning from how that level's volume is changing, and call (O1) which way price breaks
10 points, (O2) direction to the close, (O3) which side of the contested level the close lands.
- **Options arm:** strikes as levels, delta-weighted buyer/seller-signed SPXW 0DTE prints,
  1,169 development sessions 2020-06..2024-12, 09:45..14:30. A battle was found at 88% of decisions.
- **ES arm (found in the Dataset_Library catalogue):** ES futures 1-second volume spread over
  1-point price levels, side by the tick rule, 1,256 development sessions 2020-01..2024-12, 09:45..11:10.
  Check against 29 ES days with recorded aggressor side: per-second correlation 0.67, sign
  agreement 72% (approximate, as expected).

## Result: no cell passes any combination of the bars
Deciding test = does the predictor add to plain momentum (price direction over the same 15
minutes), session-clustered. Luck bar (95th pct of max |t| over 18 cells) = 3.10.

| predictor | best incremental t (6 cells: 2 arms x 3 outcomes) | worst |
|---|---|---|
| P1 escalation (which side is ADDING volume at the level faster) | +0.54 | -1.70 |
| P2 net (which side traded more at the level) | +0.78 | -1.12 |
| P3 absorption (as written) | +0.68 | -2.63 |

Raw hit rates of P1 and P2 sit at 49-52% (drift-matched 50%). Momentum alone hits 51-55%.
Early decisions only (to 11:00): same picture, |t| <= 1.7.
Detectable at the bar: about 2 points of hit rate (options) and 3.5 points (ES), so a real
effect of a few points is ruled out; smaller effects would be too small to pay for a trade anyway.

## Flaw in my rules, disclosed
P3 as written ("aggressors pushed, price moved the other way, so the resting side wins") always
calls the direction price already moved, so it is momentum in disguise (correlation 1.00). Its
3.7 / 5.1-point "edges" on O3 are momentum's own. Exploratory replacement (not pre-registered,
decides nothing): does momentum work better when the 15-minute move went AGAINST the net aggressor
at the battle level (absorption, one third of events) than when price followed the aggressor?
Differences -0.8 to +1.2 points, |t| <= 1.05 in all six arm/outcome pairs. No.

## Reading
Where buyers and sellers fight over a level, neither who traded more there, nor who is
escalating, nor whether price "absorbed" the aggression tells you who wins, beyond what the
15-minute price move already says. This matches R03/R04/R12/R16/R20: on SPX the flow and the
positioning are already in the price at the decision.

## Not covered (so not closed)
Resting orders below the best price (book depth: not owned); ES after 11:10 (not owned);
single-print aggressor side for ES (only 29 days); the SPY tape (about 95 sessions: too short
to beat these sample sizes, not run). Other thresholds or windows were NOT tried: a search over
them would only find luck at these sample sizes.

## Amendment A1 result — trading ES itself on ES's own levels: NO-GO (all 48 cells lose)
`vpb/es_trade.py`, `results_es_trade.json`. 14,512 development trades (1,256 sessions), entry at the
battle, stop 2/4/6 pts, target 1x/2x/3x/5x the stop, out by 11:10, cost 0.35 pt round trip.
- Every cell loses after cost: -0.14 to -0.51 pt a trade (-$7 to -$25 per ES contract); no year
  positive in more than 2 of 5 years for any cell.
- Before cost the signals earn about 0 to +0.2 pt a trade, the same as momentum on the same events
  (P2 minus momentum: -0.07 to +0.02 pt, |t| <= 0.9; P1 is WORSE than momentum, down to -0.24 pt, t -2.3).
- Low-win-rate shapes (target 5x the stop, win 20-38%) lose too: the winners are not bigger than
  the stop structure pays for, because the entries carry no information about how far price runs.
- Random-direction entries at the same moments, same shapes: 95th pct of the best cell's t = -1.35
  (random trades lose the cost, as they must). No signal cell is above it except momentum's widest shapes,
  which are still negative.
- P4 (momentum on absorbed events) cannot be compared with momentum on its own events (identical by
  construction); against random direction it also loses.
Reading: a stop/target can only multiply an edge, never create one. These entries are random-direction
entries in disguise, so every shape pays the cost and nothing more.

## Amendment A2/A2b result — SPY tape (read SPY, trade SPY): NO-GO
`vpb/spy.py`, `results_spy.json`. 86 sessions 2026-07-21..2026-12-02, 5,013 battle events, prints
signed by the prevailing quote. First run DISCARDED (bad prints in the price path, see A2b); the
fixed run (quote mid) was run once.
- Hit-rate cells (6): best = P2 net side on the 10-point break, 52.1% vs 50.0% drift-matched,
  incremental t +1.70 (bar 3.0, luck 2.66). Both halves positive, but not significant.
- Trading cells (48, cost $0.02/share): best = P2, stop $0.40 / target $2.00, +$0.051/share
  (~$5 per 100 shares), win 23%, t 1.94, both halves positive, beats momentum by $0.031 (t 1.66).
  Below the random-direction luck bar (2.06) and t 3.0. P1 (escalation) and P4 (absorption) lose
  or are flat; P1 is no better than momentum on any shape.
- Context: the same P2 rule on 1,256 ES development sessions (2020-24) added nothing over
  momentum (-0.07 to +0.02 pt, |t| <= 0.9). The SPY lean is about what 48 shapes on 86 sessions
  produce by chance.
- Detectable here: roughly 4-5 points of hit rate, so only a large effect could have shown.

## Amendment A3 result — tune on past years, apply to later years (ES): PASSES THE BAR, FAILS THE CHECKS
`vpb/tune.py`, `results_tune.json`; checks `vpb/tune_checks.py`, `tune_checks.txt` (post-hoc, decide nothing).
ES 2025-26 sessions are now OPENED (spent).
- **Walk-forward (deciding, as registered):** every year the tuner picked the same family: strong battle
  (k=3, both sides >= 3x the average level) within +-8 pts, 30-min window, and price moved AGAINST the
  heavier aggressor (absorption) -> follow price, stop 6, target 6 or 12. Out-of-sample 2023-26:
  +0.50 pt/trade after 0.35 pt cost (+$25/ES contract), t 2.44, 1,435 trades, 4/4 years positive
  (2023 +0.37, 2024 +0.16, 2025 +0.55, 2026 +1.30). Benchmark tuner (momentum only, no volume):
  -0.18 pt/trade. **PASS as written.**
- **Checks (post-hoc):**
  1. Isolated ridge: of 24 neighbours (width, window, range, k), only the chosen cell and its 0.5-pt
     twin are positive out of sample; every k=2 and every 15-min variant loses.
  2. Cost-fragile: the fixed cell (6/12) is +0.42 pt OOS (t 1.77); +0.15 pt more cost -> t 1.13;
     +0.35 pt -> zero. A 6-pt stop in a fast market can easily slip more than one tick.
  3. Absorption is NOT the mechanism: on the same strong-battle decisions, momentum where price
     FOLLOWED the aggressor did better out of sample (+0.74, t 4.08) than where it absorbed it (+0.42).
     Momentum on all strong-battle decisions: +0.64 OOS (t 4.01), positive in all 7 years 2020-26,
     while momentum on all decisions loses (-0.21). That is a different, simpler hypothesis found
     after looking at 2023-26: it cannot be claimed from these data, only tested on new data.
  4. One trade a day (first signal): +0.50 OOS, t 1.70, 2021 and 2024 negative.
  5. The gain sits in the early decisions; 10:45-11:05 decisions lose out of sample.
- **Verdict:** the registered test passed narrowly, but the result is an isolated, cost-sensitive cell
  and its story (absorption) is contradicted by the decomposition. NOT CONFIRMED; not a trading rule.
  Lead for a forward test only: "follow the 30-min move when a level within +-8 pts carries a strong
  two-sided battle (k=3)".
