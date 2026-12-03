# Volume-profile "battle at a level" study (VPB) — RULES (written before any result)

Date: 2026-12-02. Owner request: not the static volume profile, but how it CHANGES: buyers and
sellers both arriving in size at one price level, fighting over it; read early who is winning,
to call the direction and where price lands.

Code: `vpb/` (repo root). Outputs: this folder. No trading file, config, bot or timer is touched.

## Data
- **Options arm (A):** `/srv/ticks2tb/tickfeat/v1/trades_signed/<date>.parquet` (SPXW 0DTE,
  every print, Lee-Ready sign, mid-implied delta). Filter: `cclass == 0`, `sign != 0`, finite
  delta, `|strike - F| <= 40` at the print (strike-coverage look-ahead guard, R04).
  The "level" is the strike K (5-pt grid). Directional delta flow of a print = `sign * size * delta`
  (put delta negative, so a bought put is bearish). Bull volume at K = sum of positive flow,
  bear volume at K = sum of |negative flow|.
- **ES arm (E):** Databento ES 1-second OHLCV, 09:30-11:10 ET only
  (`.../converted_futures_bars_btc_ticks__Databento/ticks/ES_1s`). Side by the tick rule on the
  1-s close (up = buy, down = sell, unchanged = previous sign). Each second's volume is spread
  evenly over the 0.25 ticks in [low, high], then summed into 1-point levels (floor).
  The tick rule is checked against the 29 ES trade-by-trade days with recorded aggressor side
  (`ES_trades`), reported, not a gate.
- **Outcomes (both arms):** SPX parity spot `F` from `/srv/ticks2tb/tickfeat/v1/spot/<date>.npz`
  (1-s grid, to the close). ES levels are mapped to SPX by the basis at decision time
  (`ES close - F`).

## Periods
Development: sessions before 2025-01-01. Sealed: 2025-01-01 on, opened ONCE and only for cells
that pass every development bar. Not opened otherwise.

## Decisions and the event ("battle")
- Bins of 5 minutes. Decision instants t: A every 5 min 09:45..14:30 ET; E every 5 min
  09:45..11:10 ET. Window W = the 15 min before t (three bins).
- Candidate levels: A strikes with |K - F_t| <= 25; E levels within +-8 pts of the ES price.
- Let mB, mS = mean bull / bear volume over candidate levels in W. A level is a **battle** if
  bull(W) >= 2*mB AND bear(W) >= 2*mS (both sides concentrated there). At each t keep at most
  one battle: the level with the largest min(bull/mB, bear/mS). Requires mB, mS > 0.

## Predictors (fixed, nothing tuned)
- **P1 escalation (the change in the profile):** sign of
  (bull_last5 - mean(bull of the two earlier bins)) - (bear_last5 - mean(bear of the two earlier bins)).
- **P2 net:** sign(bull(W) - bear(W)).
- **P3 absorption:** aggressor = sign(bull(W) - bear(W)); price move over W = F_t - F_{t-15m}.
  If aggressor * move <= 0 (price did not follow the aggressor), predict -aggressor; else no call.
- Baselines: momentum = sign(F_t - F_{t-15m}); always up; for O3 also "side now" = sign(F_t - K).

## Outcomes
- **O1 break:** sign of the first exit of F from [F_t - 10, F_t + 10] before the close (no exit = dropped).
- **O2 direction to the close:** sign(close - F_t).
- **O3 landing vs the contested level:** sign(close - K) (K in SPX points).

## Statistics and bars (per cell = arm x predictor x outcome: 2 x 3 x 3 = 18 cells)
For each cell, per event y = outcome (+1/-1), p = prediction.
1. **Hit edge:** hit rate minus drift-matched hit (predicted-up share x P(up) + predicted-down
   share x P(down), from the same events). Must be >= 2 points.
2. **Incremental over momentum (deciding test):** OLS of y on [1, momentum, p] (O3 also on
   side-now), standard error clustered by session. t(p) >= 3.0.
3. **Years:** the incremental coefficient positive in >= 4 of 5 development years (2020-2024).
4. **Luck across the family:** session-level sign-flip permutation of p (all events of a session
   flipped together), 1,000 draws, max |t| over the 18 cells; the cell's t must exceed the 95th
   percentile.
A cell passing 1-4 on development is opened once on the sealed block and must keep t >= 2.0 with
the same sign. Otherwise the verdict is NO-GO for that cell.
Reported, not deciding: early decisions only (t <= 11:00), event counts, minimum detectable effect.

## What this cannot see
Resting orders below the best price (no book depth); ES only to 11:10 ET; option strikes as
levels are a stand-in for the underlying's own levels; tick-rule signing on 1-s bars is
approximate. A NO-GO here closes this form of the idea, not every possible form.

## Amendment A1 (2026-12-02, written after the hit-rate verdict, before any trading run)
Owner: read ES AND trade ES; a low win rate can still pay if wins are larger than losses.
- **Trades:** every ES-arm battle event (development) is a trade in ES itself. Entry = ES 1-s close
  of the second before the decision. Stop S in {2, 4, 6} pts, target = S x M, M in {1, 2, 3, 5}
  (12 shapes). Path = ES 1-s high/low from the decision; if stop and target are touched in the
  same second, the stop counts. No hit by 11:10 ET -> exit at the 11:10 close (data end).
  Cost 0.35 pt per round trip (1 tick slippage + commission). Result in ES points
  ($50/pt ES, $5/pt MES).
- **Signals:** P1 escalation, P2 net, P4 = momentum only on absorbed events (15-min move against the
  net aggressor at the level), and momentum on all events as the baseline.
- **Statistic:** mean net points per trade, standard error clustered by session.
- **Bars:** t >= 3; above the 95th pct of max t over the 48 cells (4 signals x 12 shapes) under a
  session-level random flip of direction (= random-direction entries at the same moments with the
  same stop/target); >= 4 of 5 development years positive; for P1/P2/P4 also the mean minus
  momentum's mean on the same events with t >= 2. Passing cells open the sealed block once (t >= 2).

## Amendment A2 (2026-12-02, before any SPY run): the SPY tape arm (S)
Data: `data/recordings/tape/SPY/<date>/{trades,quotes}.jsonl.gz` (read-only; 2026-07-21 on;
20260720 is empty). Every print is signed by the prevailing quote (last quote strictly before):
at/above ask = buy, at/below bid = sell, otherwise vs the mid, at the mid by the tick rule.
Levels = $0.10 price bins (about 1 SPX point). Decisions every 5 min 09:45..15:00 ET, window
15 min, candidate levels within +-$0.80 of the last price; battle rule, P1, P2, P4 (momentum on
absorbed events), momentum (15-min move of the last price) exactly as before.
Outcomes on SPY itself: O1 first exit of +-$1.00 (about 10 SPX points), O2 direction to the
close, O3 close vs the level. Trades in SPY: stop $0.20/0.40/0.60, target 1/2/3/5x, exit at the
last print before 15:59 if neither is hit, cost $0.02/share round trip.
**No development/sealed split:** none of these sessions was used to design anything, so the
whole sample is one test, run once. The "4 of 5 years" bar becomes "both chronological halves
positive". All other bars as in the rules and A1. Expect low power (about 91 sessions).

## Amendment A2b (2026-12-02): measurement fix after the first SPY run, before any fixed result
The first SPY run used trade prints as the price path. 18% of prints are >1c outside the recorded
quote (quotes are ~250 ms conflated; late/odd prints up to $4.98 away), so single bad prints
tripped stops/targets and made momentum win only 36% of symmetric trades. That run is discarded.
Fix: price, momentum, the trade path and all outcomes use the quote mid ((bid+ask)/2, quotes with
bid>0, ask>bid); volume counts only prints within $0.05 of the prevailing quote. Everything else
as A2. Run once.

## Amendment A3 (2026-12-02, before any run): tune on past years, apply to untuned years (ES)
Owner: tune on a few years, then apply to years not used for tuning.
- **Grid (7,776 cells):** window W in {10, 15, 30} min; battle multiple k in {1.5, 2, 3};
  level width in {0.5, 1, 2} pts; candidate range in {+-4, +-8} pts; minimum one-sidedness
  |B-S|/(B+S) in {0, 0.2}; signal in {P1, P2, P4} x {follow, fade}; 12 stop/target shapes of A1.
  Decisions every 5 min 09:45..11:05 ET, exit by 11:10, cost 0.35 pt, same event rule as before
  (level with the largest min(bull/mB, bear/mS), requiring it >= k). Escalation = last 5-min bin
  minus the mean of the earlier bins of the window. P4 = momentum over W on absorbed events.
- **Tuner:** pick the cell with the highest session-clustered t of mean net points per trade on
  the tuning years, among cells with >= 300 trades there.
- **Deciding test, walk-forward:** for each year Y in 2023, 2024, 2025, 2026 (to 2026-11-11), tune
  on 2020..Y-1 and trade Y with the chosen cell. Pass = pooled out-of-sample mean > 0 with
  t >= 2.0, >= 3 of 4 years positive, AND better than the benchmark tuner below on the same years.
- **Benchmark tuner (no volume information):** same procedure, cells = {momentum over W, fade
  momentum over W} x 12 shapes x W at every decision.
- **Reported:** fixed cell tuned on 2020-22 applied to 2023-24 and 2025-26; out-of-sample results
  of the top-20 tuning cells. This is the first and only opening of the ES 2025-26 sessions.

## Amendment A5 (2026-12-02, before any run): whole-day battle, tighter thresholds, 1-minute bars (ES)
Owner: drop the 09:45-11:05 restriction, monitor the whole day, keep one trade a day, report tighter battle
thresholds side by side; hold back all of 2026; free data only. (Draft A4, a forward test of version B, was never
committed or run; it is dropped after the look-ahead correction in VERDICT.md.)
- **Data (owned, free):** Databento ES.v.0 1-minute OHLCV 08:00-14:59 ET,
  `/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars/ES`, 2010-06-07 .. 2026-11-10.
  NYSE trading days only (exchange_calendars XNYS); sessions with fewer than 300 bars in 09:30-14:59 are skipped.
  **Development = 2010-06 .. 2025-12. Held back = 2026-01-01 .. 2026-11-10, run ONCE after the development result
  is written.** Caveat: the 2026 09:30-11:10 window was opened before (1-second data, A3); 10:00-11:10 decisions
  in 2026 are therefore not fully unseen. Reported, not corrected.
- **Rule (causal: only bars that have closed at the decision):** bars from 09:30. Side of a bar = sign of its close
  minus the previous bar's close (the 09:29 bar for the first), carried when unchanged. Each bar's volume spread
  evenly over its 0.25-pt ticks into 1-pt levels and 5-minute bins. Decisions every 5 min from 10:00 to 14:50 ET.
  At decision t: P = close of the last closed bar; candidate levels = centres within 8 pts of P, trimmed to the range
  seen so far (floor(low so far) - 2 .. high so far, exactly as `bot/rule.py`); over the last 30 minutes,
  score = max over candidates of min(bull / mean bull, bear / mean bear); momentum = sign(P - close of the last
  bar ending at or before t - 30 min). Signal when score >= k and momentum != 0: follow momentum.
- **Thresholds k in {3, 4, 5, 6, 8}**, each its own rule: first signal of the day only, entry at P, stop 6 /
  target 12 pts (a bar touching both: stop), else exit at the close of the 14:59 bar. Cost 0.35 pt round trip.
- **Benchmarks (development):** (a) random direction at the same entry moments, same exits, 2,000 draws ->
  luck bar = 95th percentile of the max t over the 5 thresholds; (b) momentum at a random decision time of the day
  (one trade a day), 2,000 draws -> does the battle timing add anything.
- **Measurement check (report only):** on development sessions 2020-2025, 10:00-11:05 decisions, how often the
  1-minute score agrees with the 1-second score (`bot/rule.py`) on "score >= k".
- **Deciding test:** k* = the threshold with the highest development t (per-trade mean / SE). PASS only if
  (1) development t of k* > the random-direction luck bar, AND (2) 2026 mean of k* > 0 after cost with t >= 2.0,
  AND (3) 2026 mean of k* > 0 at cost + 0.5 pt (slippage stress). Otherwise NO-GO. The other thresholds in 2026 are
  reported and decide nothing.
- **Reported per threshold and period, risk first:** max drawdown, worst day, years positive, trades/yr, win %,
  pt/trade, t, $/yr per ES contract.
- Code `vpb/a5_fullday.py --phase dev` then `--phase holdout` (refuses to run twice, reads k* from the dev result).

## Amendment A6 (2026-12-02, before any run): deep funnel on the whole day (procedure-first, as Vertical_3Bag FUNNEL_V2)
Owner: "it is a deep funneling. Pls do this properly, I want a proper comparison." A5 tested 5 fixed cells; A6 searches
a full grid and judges the SELECTION PROCEDURE by walk-forward, with the FUNNEL_V2 certification. Same data, sessions,
causal feature code, cost and sealed hold-out as A5 (development 2010-06 .. 2025-12; 2026 sealed).
Disclosed: the development sample has been seen through A5's 5 cells (all negative) and, for 09:30-11:10 2020-25, A1-A3.
- **Battle grid (46,656 cells)** = k {2.5, 3, 4, 5, 6, 8} x window W {15, 30, 60 min} x range R {+-4, +-8, +-12 pts} x
  level width {0.5, 1, 2 pts} x direction {follow momentum, fade momentum, follow net aggressor at the level (bull-bear
  over W), fade it} x time of day {10:00-14:50, 10:00-11:55, 12:00-13:25, 13:30-14:50} x stop {4, 6, 8 pts} x target
  {1, 2, 3} x stop. Decisions every 5 min; levels trimmed to the range so far (causal, as A5/bot). Signal = score >= k
  and direction != 0. **Fixed bounds: first signal of the day only, 1 ES.** Exit at stop / target (a bar touching both:
  stop) or the 14:59 close. Cost 0.35 pt round trip. Momentum = sign of the move over W.
- **Benchmark grid (216 cells, no volume information):** {follow, fade} momentum over W {15, 30, 60} at the first decision
  of the time-of-day window with momentum != 0, same 4 windows x 9 exit shapes.
- **Matrix:** P&L per (cell, development day), no-trade days = 0, plus the P&L of the opposite direction at the same
  moment (for the permutation null). Check: the A5 cells must reproduce `results_a5_dev.json` exactly.
- **Hard constraints (cell deleted inside a training window):** trades >= 0.3 x days; realized R:R (avg win / |avg loss|)
  >= 1.15; worst day >= -$2,000. (FUNNEL_V2's -8% NLV drawdown bound has no NLV here; not applied.)
- **Objective:** daily t over all days in the window including no-trade days, neighbour-smoothed (mean of the cell and its
  feasible neighbours that differ by one step in one ORDERED dimension: k, W, R, width, stop, target; direction and
  time of day are categorical and not smoothed; < 2 feasible neighbours -> raw score, flagged).
- **Procedure P(train) -> cell:** best smoothed score among feasible cells. **Walk-forward:** expanding training window
  from 2010-06; test folds = half-years 2014H1 .. 2025H2 (24 folds); the concatenated test days are the only P&L quoted.
  The same procedure is run on the benchmark grid (benchmark procedure).
- **Gate A (absolute, development walk-forward of the battle procedure):** permutation z >= 3.0 and p <= 0.05 (1,000 runs
  of the whole walk-forward with each day's direction flipped at random, the same flip for every cell that day);
  PBO (CSCV, 16 blocks, 12,870 splits) <= 0.50; deflated-Sharpe p <= 0.05 for the procedure's final cell (bar measured:
  1,000 day-resamples of the demeaned matrix, max daily Sharpe over feasible cells); folds positive >= 70%; worst day
  >= -$2,000; realized R:R >= 1.15.
- **Gate B (tail):** walk-forward max drawdown no deeper than the benchmark procedure's.
- **Gate C (beats the benchmark):** paired day bootstrap (10,000) P(battle > benchmark) >= 0.90 AND mean daily improvement
  >= max(10% of |benchmark daily mean|, $2/day).
- **Gate D (hold-out veto, opened ONLY if A-C pass, after the verdict is written in VERDICT.md):** the procedure run on all
  development picks one cell; reject if its 2026 mean per trade is below 0 by more than 1 SE.
- **Reported, decides nothing:** per fold and per year; volatility regime (tercile of the trailing 20-day mean daily
  range, causal); per-dimension marginals (best and median smoothed score for each value); the A5 k-ladder inside the
  grid; top cells by full-development score with their neighbours.
- Code `vpb/a6_funnel.py` (`build`, `develop`, `holdout`); the holdout step refuses unless `results_a6_dev.json` exists
  with all of Gates A-C passed, and refuses to run twice.

## Amendment A7 (2026-12-03, before any run): risk-management funnel (owner: "you did not have proper risk management")
Same data, sessions, causal battle features, cost, walk-forward, objective, Gates A-D and sealed 2026 hold-out as A6;
the grid gains the risk-management dimensions A6 lacked. Disclosed: A6's report-only volatility split (high tercile
positive) motivated the regime gate; A7 tests it inside the full procedure, judged by the same gates.
- **Signal cells (as A6, 2,592):** k {2.5,3,4,5,6,8} x W {15,30,60} x R {4,8,12} x width {0.5,1,2} x direction {follow/fade
  momentum, follow/fade aggressor} x time of day {all, 10:00-11:55, 12:00-13:25, 13:30-14:50}; first signal of the day,
  1 ES (fixed bounds).
- **Exit size (18):** fixed stop {4,6,8} pts OR volatility-scaled stop {0.08, 0.12, 0.18} x ATR20 (mean RTH 09:30-14:59
  range of the previous 20 sessions, rounded to 0.25, min 1 pt), each x target {1,2,3} x stop.
- **Management (3):** none; breakeven (once a bar reaches +1 stop-distance, the stop moves to entry from the NEXT bar);
  trailing (stop = best high/low of the previous bars minus/plus the stop distance, never loosened, from the next bar).
  Conservative intrabar rule kept: a bar touching stop and target counts as stop.
- **Regime gate (3):** trade all days / only mid+high / only high trailing-volatility days. Label = tercile of ATR20
  against the previous 252 sessions' ATR20 (causal; < 60 prior sessions -> "mid").
- **Cells:** 2,592 x 18 x 3 x 3 = 419,904. **Benchmark (no volume information):** momentum follow/fade x W 3 x time of day
  4 x the same 18 x 3 x 3 = 3,888 cells.
- **Hard constraints:** trades >= 0.3 x ELIGIBLE days of the regime gate (gated-out days still count as zero days in the
  daily t, so trading less is not rewarded); realized R:R >= 1.15; worst day >= -$2,000.
- **Smoothing:** ordered axes k, W, R, width, stop size, target multiple; direction, time of day, exit family (fixed / vol),
  management and regime are categorical.
- **Random-entry control:** the permutation null (1,000 runs of the whole procedure with each day's direction flipped at
  random, the same RM grid and exits) IS the "risk management on random entries" control; its OOS $/yr distribution is
  reported. Gate A requires z >= 3.0 against it.
- **Gates A-C as A6** (A: perm z >= 3, p <= 0.05, PBO <= 0.5, deflated-Sharpe p <= 0.05 with the measured bar over all
  feasible cells, folds positive >= 70%, worst day >= -$2,000, R:R >= 1.15; B: drawdown no deeper than the benchmark
  procedure's; C: P(battle > benchmark) >= 0.90 and >= max(10% |bench daily mean|, $2/day)). **Gate D (2026) only if A-C
  pass.** Code `vpb/a7_funnel.py`; runs off the trading CPUs and must finish before 08:00 ET.
