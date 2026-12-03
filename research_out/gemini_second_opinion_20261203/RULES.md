# Gemini 4 Carbon Second-Opinion Study — RULES (Written Before Any Run)

Date: 2026-12-03 (pre-08:00 ET compute window)
Scope: Independent second-opinion audit and multi-asset intraday ES strategy investigation across `Dataset_Library`.
Constraint compliance:
- Read-only access to all existing repo code, configs, bots, and `Dataset_Library` files.
- All new code and outputs isolated in `gemini_v2/` and `research_out/gemini_second_opinion_20261203/`.
- Heavy jobs run strictly via `sudo systemd-run --slice=compute.slice --uid=noel --pipe taskset -c 2-55,58-111` (108 non-trading threads, zero touch on trading CPUs 0,1,56,57, completed well before 08:00 ET).
- Rules locked and SHA-256 hashed before any backtest script is written or executed.

---

## 1. Forensic Hypotheses on Prior Research Limitations (Diagnostic Checks D1–D4)

Before testing new strategies, we verify four structural distortions identified in our code audit of `vpb/` and `onc/`:
- **D1 (Tick-rule bar smearing distortion):** Using the 29 days of `ticks/ES_trades` (true exchange-recorded aggressor side), measure how badly 1-minute close-to-close tick-rule assignment + uniform high-low smearing (`vpb/a5_fullday.py`, `a6_funnel.py`) misclassifies true bull/bear volume specifically on high-volume reversal/wick bars.
- **D2 (The 14:59 ET cutoff in Databento `bars/ES`):** Owned Databento `bars/ES` stop at `14:59 ET` (missing `15:00–15:59 ET`, the final hour of NYSE cash trading). Using `iex_1min/SPY` (2016–2026), `tickfeat/v1/spot` (2020–2026), and `data/ES_1m_ibkr` (2024–2026), quantify intraday return volatility, autocorrelation, and trend-day payoff share occurring in `15:00–15:59 ET` vs `09:30–14:59 ET`.
- **D3 (Nominal index-level distortion, ES 1,050 to 6,800):** Quantify how fixed-point stops (`4, 6, 8 pts` in `A5–A6`) correspond to >0.50% moves in 2010–2011 vs <0.10% 1-minute noise in 2025–2026, while unscaled `1 ES ($50/pt)` ATR stops in `ONC` put 5.7x more dollar variance on 2025–2026 than 2010–2012 and mechanically breach `-$2,000/day`.
- **D4 (Passive RTH vs Overnight equity drift decomposition):** Decompose 2010–2026 ES/SPY returns into `Close_{t-1} -> Open_0930`, `Open_0930 -> 14:59`, and `14:59 -> 15:59` so no long-biased rule can confuse passive equity drift with intraday timing skill.

---

## 2. Datasets Used (Read-Only from `Dataset_Library`)

1. **Owned Futures 1-min (2010-06-07 .. 2026-11-10, 08:00–14:59 ET):** `ES`, `ZN`, `CL`, `GC` (`/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars/`). NYSE full trading days (`>= 300` RTH bars in `09:30–14:59`).
2. **IBKR 24-h ES 1-min (2024-09-09 .. 2026-12-02, 18:00–16:59 ET):** `data/ES_1m_ibkr/` (already verified against Databento). Used to test full `15:59 ET` exits on actual ES contracts.
3. **Tiingo IEX Equities/ETFs (2016-10-03 .. 2026-11-10, 09:30–15:59 ET):**
   - `iex_1min`: `SPY, QQQ, IWM, DIA, AAPL, MSFT, NVDA, AMZN, META, GOOGL, AVGO, AMD`
   - `iex_5min`: all 1,511 US stocks on `/srv/SND500/Tiingo_extra/iex_5min` (strictly causal liquidity filter: only stocks trading on day `d` with trailing 20-day median price `>= $5` and non-zero volume; zero future survivorship look-ahead).
4. **Cboe Daily Volatility & Correlation Indices:** `VIX, VIX9D, VIX3M, VVIX, COR1M, SKEW` (`/srv/ticks2tb/external_free/cboe/indices/`). Strictly causal: **only prior trading day (`< d`) closes** are ever read.
5. **SPXW 0DTE Derived Panels (2020-06-01 .. 2026-11-11):** `/srv/ticks2tb/tickfeat/v1/{spot, chain_surface, ofi}` (`straddle`, `atm_iv`, `ofi_atm_5s`; range-leaking fields `rr25/bf25/n_two_sided` are forbidden).
6. **ES 1-second Bars (2020-01-03 .. 2026-11-11, 09:30–11:10 ET):** `ticks/ES_1s` (+ `ES_trades` for D1).

---

## 3. Execution, Cost, and Risk-Sizing Conventions (All Causal)

- **Causality:** A decision at minute `t` (e.g., `10:00 ET`) uses ONLY bars with start timestamps `<= t - 1 min` (bars closed at or before `t`). Entry price is the close of the `t - 1` bar (or exact stop/band price plus adverse slippage if stop-entry, tested conservatively on 1m OHLC with intrabar both-hit = STOP).
- **Transaction Costs:**
  - **1 ES Fixed (`$50/pt`):** `0.35 pt` ($17.50/trade) base round-trip cost (matching `VPB`/`ONC`); stress tests at **`0.60 pt` ($30.00)** and **`0.85 pt` ($42.50)**.
  - **Risk-Targeted MES (`$5/pt`):** `0.50 pt` ($2.50/MES, equivalent to $25 per 10-MES ES-equivalent) base round-trip cost to reflect higher MES per-unit exchange/broker commission + 1.5 ticks slippage; stress test at **`0.75 pt`**.
- **Position Sizing Modes (reported side by side for every rule):**
  1. **Fixed 1 ES (`$50/pt`):** Direct apples-to-apples comparison with `VPB` and `ONC`.
  2. **Volatility-Targeted MES (`$5/pt`, `$1,200` Risk Budget, cap `15 MES`):** `N_MES = clip(floor(1200 / (stop_pts * 5.0)), 1, 15)`. Ensures uniform dollar risk across ES 1,100 (2010) and ES 6,800 (2026) and structural compliance with the owner's `-$2,000` worst-day limit.
- **At most 1 trade per day per strategy** (first valid trigger in the decision window), flat by session end (`14:59` on Databento ES; `15:59` on full-RTH cross-checks).

---

## 4. Six Pre-Registered Strategy Pillars (Canonical Fixed Rules + Compact Grid)

### Pillar G1 — Zarattini-Aziz-Barbon Dynamic Intraday Noise-Envelope Breakout
- **Mechanism:** Trailing 14-session minute-of-day noise `sigma_tod(m) = mean_{d-14..d-1}(|C_{d,m} / O_{d,0930} - 1|)`. Upper/lower anchors: `UB(m) = max(O_0930, C_prev) * (1 + k * sigma_tod(m))`, `LB(m) = min(O_0930, C_prev) * (1 - k * sigma_tod(m))` (`C_prev` = prior session's last RTH close; on `bars/ES` `14:59`, on full-RTH `15:59`).
- **Canonical (`G1_canon`):** `k = 1.0`, decision checks every 30 min (`10:00, 10:30, ..., 14:00` on `bars/ES`; `10:00..15:00` on full-RTH). Long if `C_m > UB(m)`, Short if `C_m < LB(m)`. Exit on trailing stop `max(UB_entry - stop_d, VWAP_m)` for longs (`min(LB_entry + stop_d, VWAP_m)` for shorts) checked at bar closes, plus hard intrabar disaster stop `stop_d = 0.30 * ATR20`, or session close.
- **Grid (`16 cells`):** `k in {0.75, 1.0, 1.25, 1.50}` x check cadence `{15m, 30m}` x trail `{VWAP_close, fixed_0.30ATR_stop_no_target}`.
- **Full-RTH Hold Comparison (`G1_1559`):** Exact `G1_canon` run on `SPY 1m` (2016–2026, mapped in % / ES-eq points) and `IBKR ES 1m` (2024–2026) exiting at `14:59` vs `15:59` to measure the exact cost of missing the 15:00–16:00 ET closing hour.

### Pillar G2 — VIX Term-Structure / Dealer-Gamma Regime-Switching Strategy (`2011–2026`)
- **Mechanism:** Prior-day Cboe closes (`d-1`): `R_st = VIX9D / VIX`, `R_mt = VIX / VIX3M`.
  - **Calm / Long-Gamma Regime (`R_st < 0.98` and `R_mt < 0.95`):** Session RTH VWAP and causal developing volume-weighted variance `sd_vwap(m)`. Between `10:00` and `13:30` (5-min checks), if `|C_m - VWAP_m| >= 2.0 * sd_vwap(m)` and `sd_vwap >= 2.0 pts`, **fade** back to `VWAP_m` (`target = VWAP_entry`, `stop = 0.25 * ATR20`).
  - **Stress / Short-Gamma Regime (`R_st >= 1.02` or `R_mt >= 1.00`):** Trade `G1_canon` breakout (`follow` outside noise envelope, VWAP/disaster stop to close).
  - Neutral zone: no trade.
- **Canonical (`G2_canon`):** Combined regime-switching rule; sub-legs `G2a_calm_fade` and `G2b_stress_trend` also reported alongside unconditional `VWAP_fade_all` and `Trend_all` to test whether regime-switching genuinely creates positive sum over unconditional legs.
- **Grid (`18 cells`):** VWAP z-threshold `{1.75, 2.0, 2.5}` x Stress cutoff `R_mt in {0.97, 1.00, 1.03}` x Calm stop `{0.20, 0.30} * ATR20`.

### Pillar G3 — Pre-Open 08:30 Macro & Cross-Asset (`ES + ZN + CL + GC`) Shock (`2010–2026`)
- **Mechanism:** Pre-open shock `S_ES = (C_0929 - C_0825) / ATR20_ES`, `S_ZN = (C_0929 - C_0825) / ATR20_ZN`.
- **Canonical `G3a_macro_cont` (Confirmed Pre-Open Impulse):** `|S_ES| >= 0.20`, and `09:45` price extends beyond `[low_{0825..0929}, high_{0825..0929}]` in the direction of `S_ES` -> follow `sign(S_ES)` at `09:45`, `stop = 0.25 * ATR20`, `target = 0.50 * ATR20` (or `14:59`).
- **Canonical `G3b_macro_trap` (Failed 08:30 Spike / Cash-Open Reversal):** `|S_ES| >= 0.20`, and between `09:45` and `10:30` (5-min checks) cash-session price crosses back past the midpoint `0.5 * (C_0825 + C_0929)` against `S_ES` -> fade `S_ES` (`side = -sign(S_ES)`), `stop = 0.25 * ATR20`, `target = 0.50 * ATR20`.
- **Canonical `G3c_zn_div` (Bond-Equity Intraday Shock):** Rolling 30-min standardized returns `z_ES, z_ZN` (`10:00–13:30`). When `|z_ES| >= 2.0` and `z_ZN` moves strongly opposite to risk-off/on norm or confirms macro shock, test continuation vs reversion (`16 cells` across thresholds `{0.15, 0.20, 0.30}` and exits).

### Pillar G4 — Cross-Sectional US Equity Breadth Thrust & Divergence (`2016-10 .. 2026-11`, Executed on ES)
- **Mechanism:** From `iex_5min` (liquid US stocks on day `d`), compute 15-min advancing fraction `B_15m(t) = N_up / (N_up + N_dn)` (`N_up + N_dn >= 200` active stocks) at 5-min marks `09:45..13:55 ET`. Trade executed purely on owned `Databento ES` bars (`09:45..14:59`).
- **Canonical `G4a_breadth_thrust`:** `B_15m(t) >= 0.80` (long) or `<= 0.20` (short) -> follow institutional program wave, `stop = 0.25 * ATR20`, `target = 0.50 * ATR20` (and test VWAP trail).
- **Canonical `G4b_breadth_div` (Exhaustion Divergence):** ES makes a new intraday high (or low) `>= 60 min` into RTH (`10:30–13:55`) while `|C_ES - VWAP_ES| >= 1.5 * sd_vwap`, YET broad stock breadth fails to confirm (`B_15m < 0.50` at ES high, or `B_15m > 0.50` at ES low) -> fade exhaustion back to `VWAP_ES`, `stop = 0.25 * ATR20`.
- **Grid (`16 cells`):** Thrust `{0.75, 0.80, 0.85}` / Divergence breadth `{0.48, 0.52}` x follow/fade x exit `{target_2R, VWAP_revert}`.

### Pillar G5 — True Auction Market Theory (AMT) Volume Profile (`2010–2026`)
- **Mechanism:** Exact RTH (`09:30–14:59`) Volume Profile of session `d-1` in 0.50-pt bins: `PD_POC` (mode), `PD_VAL..PD_VAH` (70% volume value area around `PD_POC`). Current day Initial Balance `[IBL, IBH]` (`09:30–10:29`).
- **Canonical `G5a_va80` (Dalton 80% Value Area Rule):** `O_0930 > PD_VAH + 0.05*ATR` (or `< PD_VAL - 0.05*ATR`), `PD_VAH - PD_VAL >= 0.25*ATR`, and two consecutive 5-min closes land strictly inside `[PD_VAL, PD_VAH]` between `09:45` and `11:30` -> enter toward `PD_POC` (`short` from above `PD_VAH`, `long` from below `PD_VAL`), `target = PD_POC` (or opposite VA boundary in grid), `stop = min(session extreme +- 1 pt, 0.30*ATR)`.
- **Canonical `G5b_ib_excess` (Failed Initial-Balance Breakout):** Between `10:35` and `13:30`, high exceeds `IBH + 0.05*ATR` (low breaks `IBL - 0.05*ATR`) and within 15 min a 5-min bar closes back inside `[IBL, IBH]` -> fade failed breakout toward `0.5*(IBH+IBL)`, `stop = min(extreme +- 1 pt, 0.25*ATR)`.
- **Canonical `G5c_ib_init` (Initiative Volume-Confirmed IB Breakout):** Between `10:35` and `13:30`, 5-min close breaks outside `[IBL, IBH]` with 5-min volume `>= 1.5x` trailing 20-day same-clock-bin median volume -> follow breakout, `stop = 0.25*ATR`, `target = 0.50*ATR` / VWAP trail (`18 cells` total across AMT variants).

### Pillar G6 — 0DTE Options Implied-vs-Realized Pinning & Squeeze (`2020-06 .. 2026-11`, Executed on ES)
- **Mechanism:** Read `tickfeat/v1/chain_surface` `straddle` at `09:35:00 ET` (`M_imp`) and `tickfeat/v1/ofi` cumulative `ofi_atm_5s`. Execute strictly on owned `Databento ES` 1m bars.
- **Canonical `G6a_pin_fade`:** At `10:30`, morning ES range `R_60m < 0.40 * M_imp` (muted realized vol vs priced 0DTE straddle). Between `10:35` and `13:30`, if ES deviates `>= 0.35 * M_imp` from `VWAP_ES`, fade back to `VWAP_ES`, `stop = 0.25 * M_imp` (capped `0.30 * ATR20`).
- **Canonical `G6b_gamma_squeeze`:** Between `10:00` and `13:30`, ES breaks `|C_ES - O_0930| >= 0.55 * M_imp` AND trailing 15-min SPXW `ofi_atm` has the same sign -> follow gamma squeeze to `14:59` with `VWAP_ES` / `0.30 * ATR20` stop (`12 cells` grid).

---

## 5. Statistical Gates and Decision Criteria (No Post-Hoc Forgiveness)

1. **Canonical Rules Family Test (`10 canonical rules` across G1–G6):**
   - **Luck Bar:** 2,000 session-level sign-flip permutations (flipping all signals on day `d` simultaneously across rules); compute 95th and 99th percentile of `max |daily t|`.
   - **Drift Check:** Regression / paired difference against `Always-Long` at the exact same entry/exit timestamps, PLUS reporting Long-leg mean and Short-leg mean separately before and after cost.
   - **Era Stability:** Must be net-positive after cost in **BOTH** pre-2023 (`<= 2022`) and modern 0DTE era (`2023–2026`), and positive in `>= 65%` of calendar years.
   - **Cost Resilience:** Must remain net-positive at `0.60 pt` ($30/ES) stress cost.
   - **Risk Gate:** Under Volatility-Targeted MES sizing (or 1 ES if capped), **worst single day >= -$2,000** over the entire multi-year sample.
2. **Walk-Forward Multi-Pillar Procedure (`~96 structured cells` across G1–G5 on 2010–2026 ES):**
   - Expanding training window from start through fold `f-1`; half-year out-of-sample folds `2014H1 .. 2026H2` (`26 OOS folds`).
   - Selection objective on training window: maximize daily `t-stat` (including zero-trade days) subject to `trades >= 0.15 * days`, `worst_day_MES >= -$2,000`, `long_gross > 0`, and `short_gross > 0` (explicitly banning disguised long-only drift!).
   - **GO / Promotable Verdict requires ALL of:**
     - Out-of-sample `daily t >= 3.0` AND walk-forward sign-flip permutation `z >= 3.0` (`p <= 0.01`),
     - Deflated Sharpe Ratio `p <= 0.05` across all candidate cells,
     - Both `<= 2022` and `2023–2026` OOS net positive after cost,
     - Survives `0.60 pt` ES / `0.75 pt` MES slippage stress,
     - Worst day strictly better than `-$2,000` (risk-targeted MES or 1 ES).
   - Anything failing any gate is graded **NO-GO** (or **MARGINAL / RESEARCH-ONLY** with exact flaw disclosed).
