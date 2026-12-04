# Verdict: ES-Only Band (ATR20) vs G6B SPXW Straddle: **KEEP G6B**

Rules: `RULES.md` (SHA-256 `45a223f8ee27569c1c08716f8e0e7f503fec85e0dc892511709c670fbc62b81f`, locked 2026-12-04 00:26 ET before any new run). Code: `study.py`. Numbers: `results.json`. Run on CPUs 2-33, outside the trading day.

**Check that the script is sound:** S0 reproduces `live_out/backtest.json` exactly (net `+$83,242`, max DD `-$14,342`, 1,269 trades), and A1 reproduces the known benchmark (`+$77,958`, `-$24,235`).

A2 calibration: median straddle/ATR20 = `0.5384` over 468 sessions (2020-06 .. 2022-12), so `k* = 0.55 x 0.5384 = 0.30`.

## 1. Gates on P1 (2020-06-01 .. 2026-11-10, 1,609 sessions); a switch needs all three

| Arm | E1: max DD >= -$16,493 | E2: 90% CI low of daily diff > -$26 | E3: years positive >= 6/7 | Result |
|---|---|---|---|---|
| A1 `0.35 x ATR20` | **-$24,235 FAIL** | -$28.18 (mean -$3.28) **FAIL** | 5/7 **FAIL** | FAIL |
| A2 `0.30 x ATR20` | **-$26,708 FAIL** | -$45.05 (mean -$19.08) **FAIL** | 5/7 **FAIL** | FAIL |

Neither ES-only arm passes any gate. **Verdict: KEEP G6B.** The trial and the code freeze continue unchanged.

## 2. Risk and return, P1 and sub-periods

| Arm | Net | Max DD | Worst day | Trades | Win % | pt/trade | t | Years + |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| S0 G6B | +$83,242 | **-$14,342** | -$1,618 | 1,269 | 38.6 | +1.31 | 2.24 | **7/7** |
| A1 | +$77,958 | -$24,235 | -$1,618 | 1,266 | 38.2 | +1.23 | 2.02 | 5/7 |
| A2 | +$52,540 | -$26,708 | -$1,618 | 1,382 | 36.0 | +0.76 | 1.34 | 5/7 |
| P1b 2023-26: S0 / A1 / A2 | +$56.6k / +$53.5k / +$35.7k | -$14.3k / -$20.7k / -$21.4k | | | | | 1.82 / 1.75 / 1.15 | 4/4, 3/4, 3/4 |
| P2 fresh 13 sessions: S0 / A1 / A2 | +$9.4k / +$11.3k / +$2.4k | -$6.0k / -$4.9k / -$6.3k | | 12 / 10 / 10 | | | < 1 | too few to read |

By year, net (max DD):

| Year | S0 G6B | A1 | A2 |
|---|---|---|---|
| 2020 | +$10,965 (-$3,535) | +$18,198 (-$5,180) | +$13,925 (-$6,200) |
| 2021 | +$12,638 (-$4,180) | +$8,795 (-$10,175) | +$8,145 (-$9,840) |
| 2022 | +$3,025 (-$12,555) | **-$2,578** (-$17,665) | **-$5,218** (-$20,850) |
| 2023 | +$7,188 (-$9,115) | +$2,908 (-$6,415) | **-$5,160** (-$14,165) |
| 2024 | +$21,545 (-$5,622) | +$16,230 (-$7,758) | +$19,232 (-$6,438) |
| 2025 | +$20,840 (-$14,342) | +$34,735 (-$7,648) | +$20,530 (-$9,190) |
| 2026 to 11-10 | +$7,042 (-$11,098) | **-$330** (-$20,728) | +$1,085 (-$21,370) |

Same entry time and side as G6B, on days when either arm trades: A1 `37.9%`, A2 `47.7%`. The ES-only arms are mostly different trades, not the same trades under another label.

## 3. Reading
- **The straddle does matter for risk.** When the ATR band is sized to match the straddle's typical size (A2), results get worse, not the same: about `-$19/day` against G6B, with a deeper drawdown. The per-day straddle reading reacts to that morning's conditions (event days, vol shocks) in a way a 20-day average range does not. The return difference is not significant (CI `-$45 .. +$8`), but on risk G6B is clearly better (drawdown `-$14.3k` vs `-$24k` to `-$27k`, and 7/7 years vs 5/7).
- **A1 looks close on net profit only** (`-$3/day`). It gets there with a 69% deeper drawdown and two losing years (2022, 2026). On the risk-first rule it is not equivalent.

## 4. Required disclosure (P3, ES-only history 2010-07 .. 2020-05)

| | Net | Max DD | Trades | pt/trade | t | Years + |
|---|---:|---:|---:|---:|---:|---|
| A1 | **-$28,458** | -$31,622 | 1,934 | -0.29 | -1.65 | 2/11 |
| A2 | **-$44,378** | -$46,952 | 2,118 | -0.42 | -2.55 | 2/11 |

Both ES-only arms lost in 9 of 11 years before 2020 (only 2014 and 2018 for A1, 2012 and 2018 for A2 were positive). This meets the pre-registered disclosure condition: **this breakout-plus-VWAP-trail family made money only after 2020.** G6B cannot be tested before 2020 (no SPXW data), so its own pre-2020 behaviour is unknown. If the post-2020 regime ends, G6B is likely exposed too. That is what the `-$15,000` trial kill is for, and it should be honoured without excuses.
