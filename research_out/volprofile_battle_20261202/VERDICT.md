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

## Correction (2026-12-02, post-hoc, found while building the paper bot): A3 and version B are LOOK-AHEAD — NO-GO
The ES level grid in `vpb/tune.py` (and `vpb/extract.py`) starts at floor(session low) - 2 and ends at the session
high, so the candidate levels within +-8 pts of price are TRIMMED by the 09:30-11:10 range, including the part
that has not happened yet at the decision. Zero-volume levels the day reaches later stay in the average, so the
battle score (and k = 3) is more often met on days that go on to trend away: the score knows the future.
`bot/rule.py` reproduces the test exactly with whole-day edges (1,507/1,507 sessions, `bot/backtest.py`), then
removes the look-ahead (`vpb/lookahead_check.py`, `lookahead_check.txt`), 2020-26, one trade a day, after 0.35 pt:
| rule | trades | pt/trade | t |
|---|---|---|---|
| as tested (whole-day edges) | 1,403 | +0.652 | +3.16 |
| ... trades where the future range changed the candidate levels | 888 | +1.598 | +6.03 |
| ... trades where it did not | 515 | -0.979 | -3.09 |
| causal, edges = range so far | 1,219 | -0.005 | -0.02 |
| causal, fixed +-8 window | 1,441 | -0.001 | -0.00 |
The A3 walk-forward "pass", version A, version B and the "momentum on strong battles" observation all rest on
this leak. **Version B is not a lead.** The earlier NO-GO verdicts stand (a leak can only flatter a result).

## Amendment A5 result — whole day, tighter thresholds, owned 1-minute bars: NO-GO (development); 2026 NOT opened
`vpb/a5_fullday.py --phase dev`, `results_a5_dev.json`, `a5_dev.txt`. 3,878 NYSE sessions 2010-06..2025-12,
decisions every 5 min 10:00-14:50 ET, one trade a day, stop 6 / target 12 / out 14:59, 0.35 pt cost, no look-ahead.
| k | trades/yr | max DD $ | years + | win % | pt/trade | t | $/yr (1 ES) |
|---|---|---|---|---|---|---|---|
| 3 | 251 | -60,755 | 4/16 | 39.4 | -0.260 | -2.20 | -3,257 |
| 4 | 225 | -34,863 | 7/16 | 42.9 | -0.105 | -0.90 | -1,188 |
| 5 | 193 | -56,013 | 3/16 | 42.7 | -0.360 | -3.18 | -3,465 |
| 6 | 163 | -26,355 | 5/16 | 46.3 | -0.178 | -1.65 | -1,447 |
| 8 | 106 | -43,338 | 1/16 | 43.2 | -0.507 | -5.10 | -2,696 |
- Deciding condition (1) fails: k* = 4 (best dev t, -0.90) is below the random-direction luck bar (t -0.57; random
  directions at the same moments lose the cost). Conditions (2)-(3) cannot rescue it, so the verdict is NO-GO
  without the hold-out; 2026 stays unopened for a future idea unless the owner asks to run it.
- Momentum at a random time of day (one trade a day) makes -0.28 pt/trade (5-95%: -0.44 .. -0.12). k = 4 is barely
  above that band; no threshold makes money. A tighter battle does not select better trades: k = 8 is the worst.
- Measurement check (2020-25, 10:00-11:05, 17,906 decisions): 1-minute vs 1-second score correlation 0.90,
  momentum sign identical; the 1-minute score is lower (k >= 3 flagged on 15% vs 25% of decisions) and the two agree on
  57% of the k >= 3 flags (45% at k >= 5). So the 1-minute version is a coarser but related measure; a 1-second
  whole-day test would need bought data (~$119 RTH).

## Amendment A6 result — deep whole-day funnel: NO-GO (Gate A fails); 2026 stays SEALED
`vpb/a6_funnel.py build|develop`, `results_a6_dev.json`, `a6_dev.txt`. **Correction to the A6 text: the registered grid
has 23,328 cells (6x3x3x3x4x4x3x3), not 46,656 (arithmetic slip in the rules; the dimensions are as registered).**
Benchmark grid 216 cells. 3,878 development days (40 short sessions skipped). A5's five cells reproduced exactly inside
the matrix. 7,558 cells pass the hard constraints on all development.
**Walk-forward of the procedure, 24 half-year folds 2014H1-2025H2 (2,986 days), 1 ES, after 0.35 pt cost:**
| | max DD $ | worst day $ | folds + | trades | win % | R:R | pt/trade | daily t | $/yr |
|---|---|---|---|---|---|---|---|---|---|
| battle procedure | -29,420 | -418 | 41.7% | 2,238 | 40.2 | 1.47 | -0.048 | -0.29 | -456 |
| benchmark (momentum, no volume) | -48,828 | -418 | – | 2,986 | 37.8 | 1.51 | -0.301 | -1.82 | -3,795 |
- **Gate A FAILS:** permutation z 1.39 (p 0.079, 1,000 runs of the whole walk-forward with random direction flips);
  deflated-Sharpe p 1.00 (final cell's daily Sharpe 0.020 vs the grid's luck bar 0.055 mean / 0.066 p95); folds positive
  41.7% (< 70%). Passes: PBO 0.135, worst day -$418, R:R 1.47.
- Gate B passes (drawdown shallower than the benchmark's). Gate C passes: battle - benchmark +$13.25/day, P 0.913. The
  battle filter loses LESS than plain momentum at the same times, but it does not make money: it is a better loser.
- By year (battle / benchmark $): 2014 -4,280/-6,740; 2015 +515/+2,375; 2016 +5,070/-4,080; 2017 -2,912/-2,032;
  2018 -1,720/-3,928; 2019 -6,655/-9,545; 2020 -2,442/-2,305; 2021 -4,295/-9,930; 2022 -5,110/-2,875;
  2023 +4,135/-8,178; 2024 +5,695/+13,367; 2025 +6,597/-11,098. Volatility terciles ($/day): low -6.93, mid -3.45,
  high +4.94 (benchmark -16.31 / -5.55 / -23.31).
- The procedure settled on follow-momentum all-day cells (k 5-6). The full-development pick: k 5, W 30, R +-12, width 0.5,
  follow momentum, all day, stop 8 / target 24: raw daily t 1.23, +$2,133/yr, smoothed 0.33 (a spike: its neighbours are
  worse). The 2023H2-2025H2 folds were all positive with it; a 2.5-year run inside 12 years is what the permutation null
  produces (z 1.39).
- Marginals (best smoothed t): follow momentum 0.33 > follow aggressor -0.39 > fade aggressor -1.16 > fade momentum -1.84;
  tighter k does not help monotonically (k 5 best, k 8 worst); wider stops and 3x targets do best (fewer cost-eaten exits).
- Per the A6 rule the hold-out (Gate D) is opened only if Gates A-C pass: **2026 remains sealed.**

## Amendment A7 result — risk-management funnel: NO-GO (Gate A fails, worse than A6); 2026 stays SEALED
`vpb/a7_funnel.py build|develop`, `results_a7_dev.json`, `a7_dev.txt`. 419,904 cells (A6 x fixed/vol-scaled exits x
none/breakeven/trailing x all/mid+high/high regime gate), benchmark 3,888. 3,858 days (first 20 lack ATR20). All 23,328 A6
cells reproduced exactly inside A7 (max difference 0.0). 204,637 cells feasible on all development. Run 43 min, 108 threads.
**Walk-forward of the procedure, 24 half-year folds 2014H1-2025H2, 1 ES, after 0.35 pt cost:**
| | max DD $ | worst day $ | folds + | trades | win % | R:R | pt/trade | daily t | $/yr |
|---|---|---|---|---|---|---|---|---|---|
| battle + risk management | -17,188 | -705 | 16.7% | 819 | 42.5 | 1.16 | -0.403 | -1.75 | -1,391 |
| benchmark (momentum + same RM grid) | -48,648 | -780 | – | 1,143 | 32.2 | 1.75 | -0.795 | -2.54 | -3,833 |
| (A6, no RM, for reference) | -29,420 | -418 | 41.7% | 2,238 | 40.2 | 1.47 | -0.048 | -0.29 | -456 |
- **Gate A FAILS:** permutation z **-0.75** (p 0.78): the procedure did WORSE than the same risk management applied to random-
  direction entries (random-entry control: mean -$747/yr, 5-95% -$2,304 .. +$522); deflated-Sharpe p 1.00 (final cell 0.018
  vs luck bar 0.067 / p95 0.075); folds positive 16.7%. Passes: PBO 0.054, worst day, R:R. Gates B and C pass (shallower than
  and +$9.69/day better than the momentum benchmark): again a better loser, not a winner.
- The regime gate did not carry out of sample: the procedure mostly chose "high-volatility only" (15 of 24 folds), and lost on
  high-volatility days too (-$5.79/day; low -$3.48, mid -$7.29). A6's report-only "+$4.94/day in the high tercile" was noise.
- Risk management lowered the drawdown (-$17k vs -$29k) by trading less (819 vs 2,238 trades) and raised the loss per trade.
  Trailing stops were the worst management (best smoothed t 0.39 vs 0.82 none / breakeven); vol-scaled exits no better
  than fixed. Best hindsight cell (k 4, W 30, R 12, width 2, follow momentum, vol stop 0.18 x ATR, target 3x, mid+high gate):
  raw daily t 2.41, +$3,755/yr, smoothed 0.35 (isolated); below the grid's luck bar (t ~4.7 at daily Sharpe 0.075).
