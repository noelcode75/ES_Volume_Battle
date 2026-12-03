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
