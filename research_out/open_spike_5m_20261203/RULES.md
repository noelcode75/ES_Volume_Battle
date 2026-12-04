# Opening-Bell First-Second Spike & Pre-Open ES -> 9:30 ET 5-Minute Study — RULES (Locked Before Any Run)

Date: 2026-12-03 (after-hours compute window, post-20:00 ET)
Scope: Test the owner's hypothesis that ES futures volume and directional strength in the final minute (`09:29:00..09:29:59 ET`) or final seconds (`09:29:50..09:29:59 ET`) before the 09:30:00 ET US cash equity open predicts the opening direction of SPY / SPX / ES over a `<= 5-minute` hold (`09:30:00 .. 09:35:00 ET`), and tune the optimal profit-capture ("catch"), stop-loss, and hold horizon strictly out-of-sample.

Constraint & Standing-Rule Compliance (`CLAUDE.md` & `LESSONS_FROM_G6B_MISS.md`):
- **Rules before results:** Locked and SHA-256 hashed (`RULES.sha256`) before any diagnostic, baseline, or strategy script is written or executed.
- **Read-only isolation:** Zero edits to `bot/*`, `ops/*`, `live_out/*`, or any source file in `/srv/` or `data/`. All new code isolated in `open_spike/` and all outputs/caches in `research_out/open_spike_5m_20261203/`.
- **Compute isolation:** Heavy jobs run via `sudo systemd-run --slice=compute.slice --uid=noel --pipe taskset -c 2-55,58-111` (never touching trading CPUs `0,1,56,57`; run outside `08:00–16:20 ET`).
- **Risk-first reporting:** Every table reports Max Drawdown ($), Worst Single Day ($), and Years Positive first, checked against the owner's `-$2,000` daily loss limit.

---

## 1. Datasets & Exact Clock Resolution Around `09:30:00 ET`

1. **Databento Owned ES 1-Minute Bars (`2010-06-07 .. 2026-11-10`, `08:00–14:59 ET`):**
   - Path: `/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars/ES/` (+ `ZN, CL, GC`).
   - Coverage: ~4,110 full NYSE sessions. Bar `09:29` (`[09:29:00, 09:30:00)`) is strictly complete at `09:30:00.000 ET` and gives 16.4 years of pre-open 1-minute `open, high, low, close, volume`.
2. **Databento Owned ES 1-Second Bars (`2020-01-03 .. 2026-11-11`) + Forward ES 1s (`2026-11-12 .. 2026-12-02`):**
   - Path: `/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_1s/` + `data/ES_1s_forward/`.
   - Coverage: ~1,740 NYSE sessions, **`09:30:00 .. 11:09:59 ET`** (note: Databento `ES_1s` begins at `09:30:00`, so it does NOT contain `09:29:59`, **but** it gives exact 1-second execution fills at `09:30:00`, `09:30:01`, `[09:30:01..09:30:03]`, and exact 1-second target/stop path across all 300 seconds of `09:30:00..09:35:00`!).
   - Ground-truth aggressor check: `ticks/ES_trades` (29 sessions, `2020–2024`, nanosecond CME trade prints with true exchange aggressor `side` starting `09:30:00.000`).
3. **IBKR 24-Hour ES 1-Minute Bars (`2024-09-09 .. 2026-12-03`):**
   - Path: `data/ES_1m_ibkr/` + `data/ES_1m_ibkr_forward/` (~527 sessions).
   - Adds `wap` (exact volume-weighted average price inside `09:29:00..09:29:59`) and `count` (trade count inside `09:29`), capturing intra-minute volume skew toward `09:29:59`.
4. **IBKR Recent Pre-Open 1-Second ES Sample (`ESZ6`, `2026-09-14 .. 2026-12-03`, ~55 NYSE sessions):**
   - Cached read-only (`clientId 64`, port `7497`, `<= 55` paced requests outside `08:00–16:20 ET`) in `research_out/open_spike_5m_20261203/cache/ibkr_es_1s_open/`.
   - Window: `09:26:00 .. 09:35:59 ET` (600 1-second bars/day). Directly closes the pre-`09:30:00` 1-second gap to test literal **last-10s (`09:29:50..59`), last-5s (`09:29:55..59`), and last-1s (`09:29:59`)** volume/strength vs `09:29` 1-minute signals.
5. **SPY Cash ETF Execution Datasets:**
   - `iex_1min/SPY` (`/srv/SND500/Tiingo_extra/iex_1min/SPY`, `2016-10-03 .. 2026-11-10`, ~2,540 sessions, `09:30..15:59 ET`).
   - `recordings/tape/SPY` (`/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/tape/SPY`, `2026-07 .. 2026-12-03`, ~94 sessions of millisecond NBBO `quotes.jsonl.gz` + `trades.jsonl.gz` from `09:30:00 ET`) to audit exact SPY opening bid-ask spreads and `09:30:00..09:30:05` fill slippage!
6. **SPXW 0DTE Options Execution Dataset (`2020-06-01 .. 2026-11-11`, ~1,620 sessions):**
   - `tickfeat/v1/{spot, book1s, ofi}` (`/srv/ticks2tb/tickfeat/v1/`). Grid `s = 0..300` (`09:30:00 .. 09:35:00 ET`) provides exact 1-second parity forward `spot[s]` and actual ATM Call/Put `bid[s], ask[s]` to test executing the signal via SPXW 0DTE ATM options (`buy ask` at `09:30:02` or `09:30:05`, `sell bid` at exit!).

---

## 2. Pre-Run Sample Power & Maximum Reachable `t`-Statistics

Per `CLAUDE.md`, outcomes are **GO**, **NO-GO**, or **FORWARD-TEST LEAD**, evaluated against the sample's theoretical power (`E[t] ≈ Sharpe * sqrt(Years)`):
- **Full ES 1m (`2010–2026`, `~16.3 yrs`, `~4,110` sessions):** At annualized Sharpe `1.0` (`1.5`), expected daily `t ≈ 4.04` (`6.06`). Full `t >= 3.0` GO gate is reachable if true Sharpe `>= 0.75` across the full history.
- **Modern / 1-Second Era (`2020–2026`, `~6.9 yrs`, `~1,740` sessions):** At Sharpe `1.0` (`1.5`), expected `t ≈ 2.63` (`3.94`). A post-2020 structural effect with Sharpe `0.8–1.1` cannot exceed `t = 3.0` in 6.9 years and qualifies at best as **FORWARD-TEST LEAD** if OOS positive, cost-resilient, and both-legs / drift-adjusted positive.
- **Out-of-Sample Holdout (`2023–2026`, `~3.9 yrs`, `~980` sessions):** At Sharpe `1.0`, expected `t ≈ 1.97`.
- **IBKR Pre-Open 1s Diagnostic Sample (`~55` sessions, `~0.22 yrs`):** At Sharpe `1.0`, expected `t ≈ 0.47`. Used strictly for mechanism & proxy validation (`09:29:55..59` vs `09:29:00..59`), never to claim standalone edge.

---

## 3. Forensic & Microstructure Diagnostics (`D1–D4`, Run First)

1. **D1 — Anatomy of the `09:30:00 ET` Opening Spike:**
   - On `ES_1s` (`1,740` days, `09:30:00..09:35:00`) and IBKR `1s` (`~55` days, `09:28:00..09:35:59`), measure second-by-second median/90th-pct volume, absolute 1s return, high-low range, and CME net aggressor imbalance (`ES_trades`, 29 days). Confirm whether `09:30:00` is a massive volume/range spike relative to `09:29:xx` and `09:30:05..59`.
2. **D2 — Lead-Lag & Cross-Market Arbitrage Check (`ES` vs `SPY` vs `SPXW`):**
   - Measure correlation and beta of `ES_ret(09:29:00 -> 09:30:00)` against:
     (a) `SPY(Close_prev -> Open_0930)` (is the ES move ALREADY priced into SPY's 09:30 opening print?),
     (b) `ES(09:30:00 -> 09:30:01, 09:30:05, 09:31:00, 09:35:00)` (post-open continuation vs mean-reversion!),
     (c) `SPY(Open_0930 -> 09:31, 09:35)` (tradable SPY post-open move!).
3. **D3 — Real Execution Friction at `09:30:00..09:30:05 ET`:**
   - Measure realistic latency slippage (`09:30:00` open vs `09:30:01` close vs `[09:30:01..09:30:03]` VWAP on `ES_1s`), actual SPY NBBO bid-ask spread at `09:30:00..09:30:05` (`tape/SPY`), and actual SPXW 0DTE ATM Call/Put bid-ask spread (`book1s` at `s=1, 2, 5, 10, 60, 300s`).
4. **D4 — Proxy Validation Where the Signal Fires:**
   - On the IBKR 1s sample, check how well 1-minute `09:29` features (`Close - Open`, `CLV`, `Close - WAP`) agree with literal last-5-second (`09:29:55..09:29:59`) directional flow specifically on flagged high-volume pre-open sessions.

---

## 4. Execution, Cost, and Volatility-Normalized Sizing Conventions

- **Strict Causality:**
  - Any pre-open signal (`09:29` 1-min bar or `09:29:55..59` 1-sec bars) uses ONLY data strictly `< 09:30:00.000 ET`.
  - **1-Minute Baseline Entry:** `Open_0930` (`o[90]` on ES, `open` of `09:30` bar on SPY), plus round-trip transaction cost.
  - **1-Second Realistic Entry (`ES_1s`, `2020–2026`):** Signal decided by `09:30:00.000` -> order routed at `09:30:00` -> filled at **`09:30:01` VWAP over `[09:30:01, 09:30:02]`** (1–2s realistic gateway+exchange latency; also reported at `09:30:00` open and `[09:30:02..09:30:05]` stress latency!). For first-second spike signals (`S4`, observing `09:30:00` itself), entry is strictly `[09:30:01..09:30:02]` or `[09:30:02..09:30:03]`.
- **Transaction Costs (Round-Trip, Deducted on Top of Latency-Shifted Fill):**
  - **ES (`$50/pt`):** `0.35 pt` ($17.50, 1.4 ticks) base cost; **`0.60 pt` ($30.00)** and **`0.85 pt` ($42.50)** opening-bell slippage stress tests (crucial for a 5-minute scalp where gross moves are small!).
  - **Volatility-Targeted MES (`$5/pt`, `$1,000` Risk Budget, cap `15 MES`):** `0.50 pt`/MES base cost (`0.75 pt` stress).
  - **SPY Shares (`$10,000` notional & ES-equivalent `$50 * ES_px` notional):** `2.0 bps` round-trip base (`4.0 bps` opening-auction/spread stress, cross-checked against measured `tape/SPY` NBBO half-spreads).
  - **SPXW 0DTE ATM Option (`1 contract`, `$100` multiplier):** Exact `ask` on entry (`s=2` or `s=5`) and exact `bid` on exit (`book1s`), plus `$1.30` round-trip IBKR/exchange commission (`0.013` index pts).
- **Volatility Normalization (`sigma_5m` and `ATR20`):**
  - `sigma_5m(d)`: Causal trailing 20-session median of ES `09:30:00..09:34:59` 5-minute high-low range (strictly `< d`). Normalizes all 5-minute profit targets ("catch") and stops across ES 1,050 (2010) to ES 6,800 (2026).
  - `sigma_0929(d)`: Causal trailing 20-session median of `|Close_0929 - Open_0929|` (strictly `< d`).
  - `vol_med_0929(d)`: Causal trailing 20-session median of `Vol_0929` (strictly `< d`).
  - Hard risk cap on 1 ES: any stop is capped at `min(stop_pts, 25.0)` pts (`<= $1,250`, strictly inside `-$2,000` daily limit).

---

## 5. Zero-Tuning Canonical Opening-Bell Baseline Sweep (`B0–B7`, Reported by Year)

All evaluated over the `09:30 -> 09:35 ET` 5-minute window with protective disaster stop `1.5 * sigma_5m` (capped `25 pt`) and no profit target (pure 5-minute horizon):
- **`B0_always_long_5m`:** Long every session `09:30 -> 09:35` (passive opening 5m drift benchmark).
- **`B1_gap_follow_5m`:** Follow overnight gap `(Open_0930 - Close_prev)` when `|gap| >= 0.15 * ATR20`.
- **`B2_gap_fade_5m`:** Fade overnight gap `(Open_0930 - Close_prev)` when `|gap| >= 0.15 * ATR20`.
- **`B3_preopen_30m_mom`:** Follow `09:00..09:29` 30-min pre-open move when `|C_0929 - O_0900| >= 1.0 * sigma_5m`.
- **`B4_preopen_5m_mom` / `B4r_preopen_5m_fade`:** Follow / Fade `09:25..09:29` 5-min pre-open impulse when `|C_0929 - O_0925| >= 0.5 * sigma_5m`.
- **`B5_last1m_mom` (Owner's Zero-Tuning Idea) / `B5r_last1m_fade`:** Follow / Fade `09:29` last-minute ES bar when `Vol_0929 >= 1.5 * vol_med_0929` and `|C_0929 - O_0929| >= 1.5 * sigma_0929`.
- **`B6_first1s_mom` / `B6r_first1s_fade` (`2020–2026 ES_1s`):** Observe `09:30:00` first-second spike (`|C_093000 - O_093000| >= 0.15 * sigma_5m` and `Vol_093000 >= 1.5 * Med20(Vol_093000)`), enter at `[09:30:01..02]`, exit `09:35:00`.
- **`B7_first1m_mom` / `B7r_first1m_fade`:** Observe `09:30` first 1-minute bar (`|C_0930 - O_0930| >= 0.5 * sigma_5m`), enter `09:31:00`, exit `09:35:00`.

---

## 6. Signal Families & Pre-Registered "Amount of Catch" Tuning Grid (`72 Cells`)

### Signal Definitions
- **Family `S1` (Last-1m `09:29` Volume + Strength + CLV, `2010–2026` 1m & `2020–2026` 1s exact path):**
  - Requires `Vol_0929 / vol_med_0929 >= v_thr`, `|C_0929 - O_0929| / sigma_0929 >= s_thr`, and close in top/bottom 30% of `09:29` range (`|CLV| >= 0.20` with same sign as `C_0929 - O_0929`).
- **Family `S2` (IBKR Intra-Minute `WAP` Late-Push `09:29`, `2024–2026`):**
  - Adds `(C_0929 - WAP_0929) * sign(C_0929 - O_0929) > 0` (confirming volume-weighted acceleration into the final seconds of `09:29`).
- **Family `S3` (IBKR Pre-Open Last-5-Seconds `09:29:55..09:29:59`, `2026` 55-day diagnostic):**
  - Tests literal last-5s and last-10s ES impulse + volume surge into `09:30:00`.
- **Family `S4` (Combined `09:29` + First-Second `09:30:00` Spike, `2020–2026 ES_1s`):**
  - Tests whether requiring `09:30:00` first-second impulse to confirm (Follow) or exhaust (Fade) `09:29` improves expectancy after `[09:30:01..02]` latency fill.

### Pre-Registered "Amount of Catch" Tuning Grid (Evaluated on Exact 1-Second Path `2020–2026` & 1-Minute `2010–2026`)
- **Mode (`2`):** `{Follow (+1), Fade (-1)}`
- **Signal Selectivity (`3` tiers):**
  - `T1_broad`: `v_thr = 1.0`, `s_thr = 1.0` (~30–40% of days)
  - `T2_med`: `v_thr = 1.5`, `s_thr = 1.5` (~12–20% of days)
  - `T3_strict`: `v_thr = 2.0`, `s_thr = 2.5` (~4–8% of days)
- **Profit Target / "Amount of Catch" (`4`):** `catch_k in {0.25, 0.50, 0.80, inf (hold to time exit)} * sigma_5m`
  *(Note: at current ES ~6,800 where `sigma_5m ≈ 8–10 pts`, `{0.25, 0.50, 0.80} * sigma_5m` corresponds to roughly **2–2.5 pts ($100–$125)**, **4–5 pts ($200–$250)**, and **6.5–8 pts ($325–$400)** per 1 ES!)*
- **Protective Stop (`1` symmetric / R-scaled + `2` variants = `3`):** `stop_k in {0.50, 0.80, 1.20} * sigma_5m` (capped `25 pt`)
- **Hold Horizon (`3` check horizons reported, canonical `5 min` in main `2 x 3 x 4 x 3 = 72` cell grid; plus `1m, 2m, 3m, 5m` horizon profile on selected rule).**

### Out-of-Sample & Walk-Forward Tuning Protocol (Zero In-Sample Peeking)
1. **Fixed Split:** Tune `catch_k, stop_k, tier, mode` strictly on **Train (`<= 2022`)** (`2020–2022` on exact `ES_1s`; `2010–2022` on `bars/ES`); evaluate frozen winner once on **OOS (`2023–2026`)**.
2. **Walk-Forward:** Expanding annual OOS folds (`2021..2026` on `ES_1s`; `2014..2026` on `bars/ES`), selecting the cell with highest training daily `t` subject to `trades >= 15/yr`, `long_net > 0`, `short_net > 0`, and `worst_day >= -$2,000`.
3. **Cross-Instrument Execution Comparison:** Run the frozen rule across **ES (`ES_1s` exact fills)**, **SPY (`iex_1min` + `tape/SPY` spread check)**, and **SPXW 0DTE ATM Call/Put (`book1s` exact bid/ask)**.

---

## 7. Statistical Gates (GO / FORWARD-TEST LEAD / NO-GO)

- **GO Gate (All Required):**
  1. Walk-forward / OOS daily `t >= 3.0` AND beats 99th-percentile 2,000-trial session sign-flip permutation luck bar across all 72 grid cells (`DSR p <= 0.05`),
  2. Net positive after cost in both `<= 2022` and `2023–2026`, and in `>= 65%` of calendar years,
  3. Both Long leg and Short leg net positive (or statistically beats `B0_always_long_5m` paired difference),
  4. Remains net positive under **`0.60 pt` ($30/ES)** opening-bell slippage stress (and `4 bps` on SPY / actual `bid-ask` on SPXW),
  5. Worst single day strictly better than `-$2,000`.
- **FORWARD-TEST LEAD Gate:** OOS net positive (`OOS t >= 1.5`), positive in `>= 65%` of post-2020 years, survives `0.60 pt` stress cost, both legs positive or beats `B0`, worst day `> -$2,000`, when total sample length (`6.9 yrs` on `ES_1s`) prevents reaching `t = 3.0`.
- **NO-GO:** Fails OOS positivity, collapses under realistic `09:30:01` latency + `0.35–0.60 pt` opening friction, or fails the permutation luck bar.
