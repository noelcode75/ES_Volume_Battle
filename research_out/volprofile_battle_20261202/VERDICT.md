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
