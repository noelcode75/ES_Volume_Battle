# Gemini 4 Carbon Second-Opinion Study — VERDICT: `MARGINAL / RESEARCH-ONLY` UNDER RULES.MD §5 (LIVE CAPITAL `NO-GO`; OWNER-PROMOTED TO FIXED 120-SESSION PAPER TRIAL; SEE `RESPONSE_TO_REVIEW.md`)

Pre-registered rules: `RULES.md` (SHA-256 `d73171ad22ff5cda7bb197d43b1a31a108c816b823b2efeae2cfa611e5dea57c`, locked 2026-12-03T05:15:39-05:00 before any strategy script ran).
Code: `gemini_v2/{build_panels.py, run_diagnostics.py, run_strategies.py, audit_g6b.py, final_checks.py}`.
Outputs: `diagnostics.json`, `strategy_results.json`, `audit_g6b.json`, `final_checks.json`.
Compute compliance: 108 non-trading workers (`compute.slice`, `taskset -c 2-55,58-111`), zero touch on trading CPUs `0,1,56,57`, zero existing repo/dataset files modified.

---

## 1. Executive Second Opinion on Prior Claude Research (`VPB` & `ONC`)

**Claude's `NO-GO` verdict on `VPB` (`A1–A7`, `bot/rule.py`) and `ONC` (`H1–H7`) is 100% mathematically sound.** However, our forensic diagnostics (`D1–D4`, `diagnostics.json`) show *why* those designs failed — and why their failure does **not** imply all ES day trading is doomed:

1. **`D1` — 54.5% Aggressor Sign Error at VPB "Battle" Levels (`ES_trades` 29-day CME truth check):**
   - `VPB` (`A5–A7`) assigned 100% of every 1-minute bar's volume to bull or bear by `sign(close_t - close_{t-1})` and smeared it uniformly across `[low, high]`.
   - Against true CME exchange-stamped aggressor prints (`ticks/ES_trades`), that rule gets the net aggressor side wrong on **20.7%** of all 1-minute bars, **35.8%** of wick/reversal bars, and **54.5% of `k >= 3` flagged battle levels** (worse than a 50/50 coin toss). Entering a market order right at a local two-sided volume node enters at the mean-reverting chop equilibrium with a coin-flip direction signal.
2. **`D3` — Nominal Index-Level Scaling Distortion (`ES 1,346` -> `ES 5,312+`):**
   - Fixed `6-pt` stops (`A5–A6`) shrank from **47.4% of `ATR20`** in 2010–2013 (`4.1%` 15-min noise stop-out rate) to **11.2% of `ATR20`** in 2022–2026 (**49.5%** 15-min noise stop-out rate).
   - Conversely, fixed `1 ES ($50/pt)` ATR stops in `ONC` placed **4.2x–5.7x** larger dollar variance on 2022–2026 (`$668` per `0.25 ATR`) than 2010–2013 (`$158`), mechanically breaching the owner's `-$2,000` day limit. Sizing via **volatility-targeted MES (`$5/pt`, `$1,200` risk cap, max `15 MES`)** keeps worst single day strictly at **`-$1,238`** across all 17 years.
3. **`D2` — Missing `15:00–15:59 ET` Closing Hour in Owned Databento `bars/ES`:**
   - Owned `bars/ES` end at `14:59 ET`, omitting **20.34% of daily RTH ES volume** (`IBKR ES` check). On `SPY` 10-year 1-minute bars (`2016–2026`), holding Zarattini noise-envelope breakouts to `15:59 ET` instead of forcing exits at `14:59 ET` increases net return from `+1.87 bps/trade` (`t = 1.56`, Sharpe `0.49`) to **`+2.52 bps/trade` (`t = 1.98`, Sharpe `0.62`)**.
4. **Why "More Permutations" (`419,904` cells in `A7`) Cannot Rescue a Bad Signal:**
   - Searching 400k+ exit/regime combinations on a 54.5%-error entry only inflates the Deflated Sharpe multiple-testing hurdle while fitting training noise (`A7` walk-forward `z = -0.75`). Edge comes from structural economic mechanics, not grid size.

---

## 2. Canonical Multi-Asset Results Across `Dataset_Library` (Zero Parameter Tuning, Risk First)

Strict truncation causality audit passed **389 / 389 signals (`0` mismatches)** before evaluation.
Family-wise one-sided sign-flip Luck Bar across all 11 canonical rules (`2,000` session-level draws):
- **Risk-Targeted MES (`0.50 pt` cost):** `p95 max t = +1.67`, **`p99 max t = +2.19`**.
- **Fixed 1 ES (`0.35 pt` cost):** `p95 max t = +1.93`, `p99 max t = +2.37`.

| Canonical Rule (Zero Tuning) | Period | Trades (/yr) | MES Max DD $ | MES Worst Day $ | MES Yrs + | Win % / R:R | 1 ES pt/tr (`0.35` cost) | MES Daily `t` (Sharpe) | MES $/yr | Long / Short Net pt (1 ES) | `t` vs Always-Long |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **G6b: 0DTE Straddle + OFI Squeeze** | 2020–26 | 1,264 (198) | **-17,822** | **-1,238** | **7/7** | 38.4% / 1.90 | **+1.240** | **+2.19 (0.87)** | **+16,235** | **+1.60 / +0.87** | +1.53 |
| **G1: Zarattini Noise Breakout (`14:59`)** | 2010–26 | 2,304 (143) | -31,342 | -1,238 | 6/17 | 37.1% / 1.83 | +0.358 | +1.04 (0.26) | +2,964 | +0.97 / -0.31 | +0.62 |
| **G5a: AMT 80% Value Area Rule** | 2010–26 | 458 (28) | -16,068 | -1,238 | **12/17** | 63.1% / 0.62 | +0.182 | +0.24 (0.06) | +185 | +0.01 / +0.34 | +1.66 |
| **G3b: 08:30 Macro Trap Reversal** | 2010–26 | 561 (35) | -30,214 | -1,238 | 8/17 | 35.5% / 1.79 | -0.078 | -0.28 (-0.07) | -352 | -0.56 / +0.40 | +0.51 |
| **G3a: 08:30 Macro Continuation** | 2010–26 | 323 (20) | -21,976 | -1,238 | 6/17 | 35.6% / 1.68 | -0.386 | -0.73 (-0.18) | -728 | -0.95 / +0.14 | +0.31 |
| **G4b: Stock Breadth Divergence Fade** | 2016–26 | 280 (28) | -20,806 | -1,210 | 3/11 | 44.3% / 1.10 | -0.538 | -1.11 (-0.35) | -1,349 | +0.56 / -0.86 | -0.94 |
| **G5c: Initiative IB Vol Breakout** | 2010–26 | 2,768 (171) | -53,132 | -1,238 | 4/17 | 41.0% / 1.41 | -0.085 | -1.21 (-0.30) | -2,945 | -0.01 / -0.16 | +1.30 |
| **G4a: 1,511-Stock Breadth Thrust** | 2016–26 | 1,678 (169) | -79,786 | -1,238 | 3/11 | 38.5% / 1.50 | -0.415 | -1.25 (-0.40) | -5,512 | +0.09 / -0.82 | -0.55 |
| **G6a: 0DTE Straddle Pin Fade** | 2020–26 | 5 (1) | -2,419 | -788 | 0/7 | 0.0% / – | -6.300 | -2.12 (-0.84) | -379 | -6.35 / -6.29 | -1.56 |
| **G2: VIX Term-Structure Switch** | 2011–26 | 2,128 (136) | -123,014 | -1,238 | 2/16 | 44.0% / 1.10 | -0.644 | -3.26 (-0.83) | -7,443 | -0.51 / -0.79 | -1.12 |
| **G5b: Failed IB Excess Fade** | 2010–26 | 2,448 (151) | -106,611 | -1,238 | 1/17 | 46.6% / 1.01 | -0.401 | -3.59 (-0.89) | -6,206 | -0.22 / -0.58 | -0.97 |

*(Also notable in the 92-cell structured grid: `G5a_opp1` [AMT 80% Rule targeting opposite VA edge] achieved `+0.717 pt/trade` on 1 ES, `11/17` years positive, long net `+0.281 pt` and short net `+1.063 pt`, `t_vs_always_long = +2.48`; and `G6b_bm0.75` achieved **`+1.656 pt/trade`**, `7/7` years positive, long net **`+1.642 pt`**, short net **`+1.671 pt`**, MES `daily t = +2.53`, Sharpe **`1.00`**, `+$17,185/yr`.)*

---

## 3. Deep Audit & Ablation of `G6b` (`audit_g6b.json` & `final_checks.json`)

Because `VPB A3` previously failed due to a hidden look-ahead, we subjected `G6b` to five independent stress checks:
1. **Zero Look-Ahead Alignment Check:** `ofi_1m[k]` correlates **`+0.8850`** with contemporaneous ES bar `k`, and **`-0.0056`** with future ES bar `k+1`.
2. **Next-Bar-Open Latency & Gap-Through Stop Check (Corrected per C4 review, `review_checks.json`):** Delaying entry to the next 1-minute bar's open (`op[idx+1]`) with re-anchored stops and worst gap-through fills yields **`+1.165 pt/trade`** (`-0.075 pt` delay cost vs `+1.240 pt/trade` base; **`+0.915 pt/trade`** adding an extra 1-tick `0.25 pt` adverse penalty).
3. **Severe Cost Stress:** Remains strongly positive at `0.60 pt` (`+0.990 pt/trade`) and `0.85 pt` ($42.50/ES round-trip: **`+0.740 pt/trade`**, `+$12,897/yr` MES).
4. **Independent IBKR 24-h ES Verification (`2024-10..2026-11`, `517` days):** Makes **`+1.364 pt/trade` (`+$15,724/yr` 1 ES)** exiting at `14:59` and **`+1.297 pt/trade` (`+$14,951/yr` 1 ES)** exiting at `15:59`.
5. **Mechanism Status — UNRESOLVED (`REVIEW_OF_RESPONSE.md §2`):**
   - Although breakouts lost money in 9 of 10 years during `2010–2019` and turned positive in `2020–2026`, our follow-up checks (`review_checks.json`) show that across the `1,426` SPXW sessions, `0.55 × straddle` vs `0.35 × ATR20` has **`paired t = +0.16`**, `OFI` removes only `8/1,272` trades, monthly P&L correlates **`-0.042`** with `0DTE_vol / ES_vol`, and the post-hoc weekday DiD (`t ≈ 1.85`) is neither pre-registered nor statistically significant.
   - **The economic mechanism (`0DTE dealer gamma` vs `generic post-2020 intraday breakout momentum`) is formally marked UNRESOLVED and is NOT grounds for any future live-capital argument.** Any future mechanism test must be pre-registered and evaluated strictly on forward data.

---

## 4. Walk-Forward Meta-Procedure & Pre-Registered Gate Verdict

- **26-Fold Expanding Walk-Forward (`2014H1 .. 2026H2`, `92` cells, `3,202` OOS days):**
  - Out-of-sample MES net P&L: **`+$3,005/yr`** (`pre-2023`: `+$3,866/yr`; `post-2023`: `+$994/yr`), worst day **`-$1,238`**, Max DD `-$27,042`.
  - Permutation null (`500` full walk-forward re-runs with random day flips): `mean t = -1.18`, `p95 = +0.52`, observed `t = +0.88` -> **`perm_z = +2.07` (`p = 0.014`)**.
  - However, **`oos_daily_t = +0.88 < 3.0`** and **`deflated_sharpe_p = 0.762 > 0.05`**.
- **Why `G6b` Alone Cannot Exceed `t = 3.0` Yet:** With `6.4` years of 0DTE archive (`2020-06..2026-11`), a strategy with annualized daily Sharpe `0.87–1.00` has a mathematical ceiling of `t = Sharpe * sqrt(6.4) = 2.20 .. 2.53`. Moreover, all `2020–2026` datasets on this server were previously opened across `R01–R23` and `VPB/ONC`.

### Final Decision
- **LIVE CAPITAL:** **NO-GO** (pre-registered `t >= 3.0` & `DSR <= 0.05` bar not met; `2020–2026` archive is no longer virgin).
- **PAPER FORWARD TRIAL:** **CONDITIONAL PAPER-GO FOR `G6b_canon` (or `G6b_bm0.65`) ON VOLATILITY-TARGETED MES** — replacing `bot/rule.py` (`-0.005 pt/trade` dead rule) only if the owner wishes to collect a clean, genuinely out-of-sample 120-session forward paper record (requiring real-time 09:35 SPXW ATM straddle mid + 5s ATM quote OFI, MES sizing capped at `$1,200` risk/day, hard kill if running paper DD exceeds `-$8,000` or any day breaches `-$2,000`).
