# ONC — overnight (Asia/Europe) context for the US session — RULES (2026-12-03, committed before any analysis)

Owner (2026-12-03): "volume profile alone is insufficient ... look at the market based on the entire day, Europe and
Asia, before we make a decision in US market timing; various data points (tick, 5-10 min, greeks)". VPB is closed
(VERDICT.md). This is a NEW study, not a VPB amendment. Status: waits for (1) owner approval of the $21.05 data
purchase and (2) this file committed ALONE before any download is analysed.

## What is already known (so not re-tested here)
- Greeks / dealer positioning: Vertical_3Bag R03 (gamma, vanna, charm, zero-gamma, pin strike, 8,718 cells), R05
  (option surface, 280 cells), R16 (expiry flows), R22 (67-feature meta-labeling): all NO-GO; R03's only real effect
  (reversion when customers buy options) is worth 0.3-0.8 bp, below cost. Greeks enter ONLY as daily VIX-family
  context in H6, not as a new hypothesis family.
- Volume-profile levels, momentum, risk-management grids on 08:00-14:59 ES (VPB A1-A7): NO-GO.
- Never tested anywhere in the owner's repos: the ES overnight session (18:00-09:29 ET). Not owned until now.

## Data
- **To buy (owner approval needed):** Databento GLBX.MDP3 `ES.v.0` ohlcv-1m, 24 hours, quoted $21.05 for
  2010-06-06..2026-12-03 (quote taken 2026-12-03, nothing bought). Saved as TWO files: development
  `data/ES_1m_24h/dev_2010_2025.parquet` and hold-out `data/ES_1m_24h/SEALED_2026.parquet`. Development code refuses
  any path containing `SEALED`. Download check: the 08:00-14:59 overlap must equal the owned bars
  (`/srv/ticks2tb/databento/.../bars/ES`) bar for bar; any mismatch is reported before anything else.
- Owned, free: Cboe daily VIX, VIX9D (from 2011), VIX3M, VVIX, SKEW (`/srv/ticks2tb/external_free/cboe/indices`),
  ZN and CL 1-minute 08:00-14:59 bars (same Databento folder). Only PREVIOUS-day closes of the Cboe series are used.
- Sessions: NYSE trading days (XNYS); half days skipped; days where the ES.v.0 instrument_id changes between the
  prior 16:00 and today's 09:30 (roll) are skipped and counted.

## Definitions (all ET, all causal: only bars closed before the decision)
- C0 = close of the prior session's 15:59 bar. Asia = 18:00-02:59, Europe = 03:00-09:29, overnight (ON) = 18:00-09:29.
- ATR = mean RTH (09:30-15:59) high-low of the previous 20 sessions. All thresholds and exits are in ATR units
  (prices went from ~1,100 to ~6,800 over the sample), rounded to 0.25 pt, minimum 1 pt.
- ON return = (close 09:29 - C0) / ATR; Asia = (close 02:59 - C0) / ATR; Europe = (close 09:29 - close 02:59) / ATR.
  ONH / ONL = high / low of 18:00-09:29. Gap = (open 09:30 - C0) / ATR.
- Trade: 1 ES, at most one trade a day per hypothesis, entry at the close of the decision bar, exit at stop /
  target (a bar touching both = stop) or the 15:59 close. Cost 0.35 pt round trip; stress cost + 0.5 pt.

## Hypotheses (fixed parameters, nothing tuned; 8 rules total: H1-H6, H7a, H7b)
- **H1 overnight continuation:** if |ON| >= 0.15, at 09:35 follow sign(ON). Stop 0.25 ATR, target 0.50 ATR.
- **H2 gap fill:** if 0.05 <= |Gap| <= 0.40, at 09:30 fade the gap. Target = C0, stop = entry +- |gap| (1:1).
- **H3 Europe leads:** if |Europe| >= 0.10, at 09:35 follow sign(Europe). Stop 0.25 ATR, target 0.50 ATR.
- **H4 overnight-range breakout:** only if the 09:30 open is inside [ONL, ONH]; the first 1-minute close above ONH
  (below ONL) between 09:31 and 11:30 -> long (short). Stop 0.25 ATR, target 0.50 ATR.
- **H5 intraday momentum** (Gao, Han, Li & Zhou 2018, published before this test): sign of (close 09:59 - C0);
  at 15:30 follow it, exit 15:59 close, no stop/target. Requires the 15:00-15:59 bars (bought).
- **H6 multi-source model (the "many data points" test, ONE fixed specification):** L2 logistic regression (C = 1,
  standardized on the training years, missing values = training median), target = sign(close 15:59 - close 09:59).
  Features at 10:00: ON, Asia, Europe, ON range / ATR, ON volume / its 20-day mean, Gap, open position in the prior RTH
  range, open position in [ONL, ONH], 09:30-09:59 return / ATR, its range / ATR, its volume / 20-day mean, prior RTH
  return / ATR, log VIX, VIX9D / VIX, VIX3M / VIX, 1-day VIX change, ZN 08:00-09:59 return, CL 08:00-09:59 return
  (18 features, all previous-close or pre-10:00). Refit every January on all earlier development years (from
  2010-06); test years 2014-2025. Trade when |p - 0.5| >= 0.05: at 10:00 in the predicted direction, stop 0.35 ATR,
  target 0.70 ATR.

- **H7 overnight drift** (Boyarchenko, Larsen & Whelan, NY Fed "The Overnight Drift", published before this test;
  long only by design): H7a long at the 18:00 open, exit at the 09:29 close; H7b long at the 02:00 open, exit at the
  03:59 close (the European open). No stop/target. The "long and short legs" condition does not apply to H7; instead
  its mean must beat "long the same day's RTH" (09:30 open -> 15:59 close) per day, t >= 2 on the paired difference.
  Luck bar for H7 (no direction to flip): 2,000 runs of the same holding length at a random start hour inside
  18:00-09:29, 95th percentile of the max t over H7a/H7b.

## Statistics and the deciding test (development: 2010-06..2025-12; H6: its 2014-2025 test years)
- Per rule, risk first: max drawdown $, worst day $, years positive, trades/yr, win %, R:R, pt/trade, t (one trade a
  day, so per-trade t = day t), $/yr per ES; long and short legs separately.
- **Luck bar:** 2,000 runs with each day's direction flipped at random (same entries and exits, the same flip for all
  directional rules H1-H6 that day); bar = 95th percentile of the max t over H1-H6 (H7 has its own bar, above).
- **Drift check:** each rule's long leg is compared with "always long" at the same entries and exits.
- **Development PASS (all required):** t >= max(3.0, luck bar); worst day >= -$2,000; years positive >= 10 of 16
  (H6: >= 8 of 12); mean > 0 at the stress cost; long AND short legs each > 0 before cost (direction information,
  not drift).
- **Hold-out (2026-01-02..2026-12-02, opened ONCE, only for rules that pass development, after the development
  verdict is written in VERDICT.md):** mean after cost > 0 and not below 0 by more than 1 SE. ~225 days can only
  veto, not confirm.
- **GO means "paper forward test, 1 ES" only.** Bigger size or live trading needs a new owner instruction.

## Amendment P (2026-12-03, owner chose "IBKR pilot", written before any downloaded bar was analysed)
The $21.05 Databento purchase is NOT made for now. Instead a free pilot on IBKR data.
- **Data:** ES 1-minute TRADES bars, 24 h (useRTH=False), downloaded 2026-12-03 from the owner's LIVE IB Gateway
  READ-ONLY (owner instruction "Live. Proceed"; clientId 62, `onc/ibkr_fetch.py`), quarterly contracts ESZ24..ESZ26,
  sessions 2024-09-09..2026-12-02 (ESU24 is past IBKR's 2-year limit). Saved in `data/ES_1m_ibkr/` (gitignored).
  Front contract per session = first contract whose roll (3rd Friday - 8 days) is after the session; C0 and ATR on a
  roll day come from the NEW contract (both contracts are fetched for 5 sessions around each roll). First 20 sessions
  = ATR burn-in.
- **Data check first (before any rule is computed):** on the overlap with the owned Databento bars (08:00-14:59,
  to 2026-11-10; Databento ES.v.0 is the same front contract except near rolls), per-bar close difference: median
  |diff| must be <= 0.25 pt and missing bars <= 1%; otherwise stop and report. Overnight bars cannot be checked
  (nothing else owned covers them).
- **What the pilot can decide:** ONLY whether the 16-year Databento purchase and the full test are worth doing.
  It can never give a GO. A rule is "flagged" when its pilot t >= 2.0, it beats the luck bar (computed on the pilot
  sessions, all 7 hypotheses / 8 rules in one family), and its long and short legs each make money before cost (H7: its
  paired difference vs RTH-long has t >= 2). Everything else in the reporting list is reported for every rule.
- **H6 in the pilot:** one split: train on sessions before 2025-09-01, test 2025-09-01..2026-12-02. Features whose
  source ends earlier (ZN/CL owned to 2026-11-10) are set to the training median after their end.
- **Consequence for the seal, disclosed:** the pilot opens 2026 (overnight, RTH and 15:00-15:59). The Databento
  2026 hold-out above is therefore NO LONGER unseen for ONC: if the full test is run later, development stays
  2010-06..2024-08 (never opened by the pilot) and the hold-out becomes the 2024-09..2026 pilot period itself
  (seen, so weak) plus a forward paper record. The A5-A7 sealed 2026 block is also opened by this pilot.

## Reported, decides nothing
Volatility terciles (ATR20 vs the previous 252 sessions); by year; Asia vs Europe correlation with the RTH move;
H6 coefficients per refit (do the same features stay important?).

## What this cannot see
Order book, true aggressor side, single prints overnight (1-second 24h would be $291.71 and is not needed for these
rules); news / economic releases (08:30 data lands inside Europe); options flow overnight (SPXW does not trade then).

## Disclosed
08:00-14:59 ES 2010-2025 was opened by VPB A5-A7 (RTH-only features in H5/H6 are not unseen). The 18:00-07:59 and
15:00-15:59 bars have never been opened in any of the owner's repos. H2 and H5 are textbook / published effects
chosen before looking; published effects often shrink after publication.
