# Opening-Bell First-Second Spike & Pre-Open ES -> 9:30 ET 5-Minute Study — VERDICT: NO-GO (2026-12-03)

- **Pre-registered specification:** `RULES.md` (`SHA-256: e8ee2b7eaffaca9bb57d5b922a51cbe49212d6759a12d63b4ad1818ee3380318`, locked before writing or running any test code).
- **Code & outputs:** `open_spike/{fetch_ibkr_1s.py, build_open_panel.py, run_diagnostics.py, run_baselines_and_catch.py}`; results in `diagnostics.json`, `baselines.json`, `catch_study_results.json`.
- **Outcome (`RULES.md §7`):** **NO-GO** on both the owner's momentum/follow hypothesis (decisively negative before and after costs across ES, SPY, and SPXW 0DTE) and the opposite mean-reversion/fade variant (weakly positive on ES 1s at ~`0.5 * sigma_5m` catch, but fails the 72-cell sign-flip luck bar `p95 = 2.98`, fails walk-forward `t = -0.54`, and loses on SPY and SPXW 0DTE after opening spreads).

---

## 1. Microstructure & Execution Findings (`D1–D4`, `diagnostics.json`)

### D1 — Your Visual Observation Is 100% Real: Massive `09:30:00 ET` First-Second Spike
Across both the 55-session IBKR 1-second continuous window (`09:26:00..09:35:59 ET`) and 1,520 sessions of Databento `ES_1s` (`2020–2026`), volume and range explode in the single second `09:30:00`:

| Window (ET, per 1-second bar) | Median ES Vol | 90th-Pct Vol | Median High–Low | 90th-Pct High–Low | Median Trades/s |
|---|---:|---:|---:|---:|---:|
| `09:28:00..59` (2m pre-open) | 17 | 63 | 0.25 pt | 0.50 pt | 6 |
| `09:29:00..49` (early last min) | 25 | 78 | 0.25 pt | 0.50 pt | 8 |
| `09:29:50..54` | 42 | 121 | 0.25 pt | 0.75 pt | 14 |
| `09:29:55..58` | 63 | 198 | 0.50 pt | 1.00 pt | 21 |
| `09:29:59` (final pre-open sec) | 172 | 292 | 0.75 pt | 1.50 pt | 52 |
| **`09:30:00` (OPEN 1st sec — IBKR 2026)** | **1,275** | **1,739** | **2.00 pt** | **4.40 pt** | **426** |
| **`09:30:00` (OPEN 1st sec — DBN 2020–26)** | **1,353** | **2,055** | **1.50 pt** | **3.00 pt** | — |
| `09:30:01` (2nd sec — DBN) | 616 | 1,011 | 1.00 pt | 2.25 pt | — |
| `09:30:02` (3rd sec — DBN) | 418 | 770 | 0.75 pt | 2.00 pt | — |
| `09:31:00..09:34:59` (mins 2–5) | 93 | 223 | 0.50 pt | 1.00 pt | — |

### D2 & D3 — Three Reasons Pre-Open ES Cannot Profitably "Front-Run" SPY / SPX at 9:30 ET
1. **Zero Price Lag Between ES and SPY at `09:30:00` (`corr = 0.9902`):**
   - SPY trades continuously in pre-market (`04:00–09:30 ET`). Across 2,419 sessions, `ES(prev_close -> Open_0930)` and `SPY(prev_close -> Open_0930)` have **`corr = 0.9902` (`97.2%` sign agreement, `t = 43.27`)**. Every tick ES moved during `09:29:00..09:29:59` is **already baked into SPY's `09:30:00` opening print**.
   - While the *printed SPX cash index* lags for a few seconds at `09:30` until NYSE single-stock auctions finish uncrossing, **you cannot trade the SPX index print**—you trade ES, SPY, or SPXW options.
2. **SPXW 0DTE Options Have an Opening-Rotation Delay + Wide `09:30` Spreads (`1,438` sessions):**
   - Percentage of sessions with live two-sided ATM Call & Put quotes: **`0.0%` at `09:30:00`**, **`0.5%` at `09:30:01`**, **`3.0%` at `09:30:02`**, **`38.7%` at `09:30:03`**, and **`94.2%` at `09:30:05`**.
   - At `09:30:05`, the median ATM bid-ask spread is **`0.35–0.40 pt` (`$35–$40`/contract, 90th pct `$100`)**, vs `$20` by `09:35:00`.
3. **Microstructure Direction After `09:29` and `09:30:00` Is Mean-Reverting, NOT Momentum:**
   - High-volume + strong `09:29` ES bars (`477` days, `Vol >= 1.5x`, `|Body| >= 1.5x`) negatively correlate with the first second `09:30:00` (`corr = -0.178`, `42.8%` sign agreement) and first minute (`corr = -0.162`, `follow t = -1.92`).
   - Following the `09:30:00` first-second spike (`1,490` days) into `09:30:01..05` (`follow t = -3.36`) and `09:30:01..60` (`follow t = -2.95`) is **significantly negative before costs**: synchronized `09:30:00` market-on-open / retail order flow temporarily overshoots book depth (`6.4%` net aggressor imbalance on `1,272` median contracts in `ES_trades`) and partially snaps back.

---

## 2. Canonical 5-Minute Opening-Bell Baseline Sweep (`B0–B7`, 1 ES, After `0.35 pt` Cost, Risk First)

### Full 16.4-Year `bars/ES` (`2010–2026`, `4,062` Sessions) & Exact `ES_1s` (`2020–2026`, `[09:30:01..02]` Fill)
| Rule (`09:30 -> 09:35 ET`) | Trades | Max DD $ | Worst Day $ | Years + | Win % | Gross pt | Net pt (`0.35`) | Stress (`0.60`) | Daily `t` | OOS `23–26` Net (`t`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_always_long_5m` (1m) | 4,062 | -$61,685 | -$1,268 | 1/17 | 49.0% | +0.059 | -0.291 | -0.541 | -3.86 | -0.154 (-0.68) |
| `B1_gap_follow_5m` (1m) | 3,091 | -$103,635 | -$1,268 | 1/17 | 45.4% | -0.293 | -0.643 | -0.893 | -7.31 | -0.747 (-2.73) |
| `B2_gap_fade_5m` (1m) | 3,091 | -$25,530 | -$1,268 | 5/17 | 50.8% | +0.263 | -0.087 | -0.337 | -0.97 | +0.036 (+0.13) |
| `B3_preopen_30m_mom` (1m) | 426 | -$16,065 | -$1,018 | 2/17 | 44.1% | -0.319 | -0.669 | -0.919 | -2.43 | -0.819 (-1.03) |
| `B4_preopen_5m_mom` (1m) | 400 | -$16,048 | -$1,018 | 2/17 | 45.5% | -0.261 | -0.611 | -0.861 | -2.14 | -0.081 (-0.11) |
| `B4r_preopen_5m_fade` (1m) | 400 | -$8,272 | -$1,268 | 11/17 | 49.8% | +0.192 | -0.158 | -0.408 | -0.52 | -0.667 (-0.90) |
| **`B5_last1m_mom` (Owner Idea, 1m)** | **477** | **-$17,515** | **-$1,018** | **3/17** | **43.6%** | **-0.339** | **-0.689** | **-0.939** | **-2.90** | **-1.019 (-1.62)** |
| `B5r_last1m_fade` (1m) | 477 | -$6,458 | -$1,268 | 9/17 | 51.2% | +0.421 | +0.071 | -0.179 | +0.31 | +0.404 (+0.67) |
| `B7_first1m_mom` (`09:31->35`, 1m) | 606 | -$33,325 | -$1,268 | 1/17 | 42.1% | -0.728 | -1.078 | -1.328 | -5.08 | -1.180 (-2.46) |
| `B7r_first1m_fade` (`09:31->35`, 1m) | 606 | -$4,882 | -$1,155 | 8/17 | 46.0% | +0.743 | +0.393 | +0.143 | +1.81 | +0.326 (+0.71) |
| **`B5_last1m_mom_1s` (`20–26` 1s)** | **184** | **-$10,176** | **-$1,026** | **2/7** | **44.6%** | **-0.143** | **-0.493** | **-0.743** | **-0.91** | **-0.574 (-0.92)** |
| `B5r_last1m_fade_1s` (`20–26` 1s) | 184 | -$5,248 | -$1,271 | 3/7 | 49.5% | +0.215 | -0.135 | -0.385 | -0.25 | -0.081 (-0.13) |
| `B6_first1s_mom_1s` (`20–26` 1s) | 48 | -$4,451 | -$849 | 2/7 | 35.4% | -1.000 | -1.350 | -1.600 | -1.14 | -0.494 (-0.30) |
| `B6r_first1s_fade_1s` (`20–26` 1s) | 48 | -$1,641 | -$894 | 4/7 | 50.0% | +1.411 | +1.061 | +0.811 | +0.89 | +0.018 (+0.01) |

- **Key Baseline Lesson:** Every single opening-bell **momentum/follow** family (`B1, B3, B4, B5, B6, B7`) loses **even before costs**. Even passive `Always-Long 09:30->09:35` (`B0`) has near-zero gross drift (`+0.059 pt` over 16.4 years) and loses `-0.291 pt/trade` (`t = -3.86`) to round-trip friction.

---

## 3. Tuning "the Amount of Catch" & Out-of-Sample Protocol (`catch_study_results.json`)

### Why Tight Profit Targets ("Catch") Look High-Win-Rate Yet Lose Money in Follow Mode
Evaluating the owner's `S1` signal (`09:29` Vol `>= 1.5x`, `|Body| >= 1.5x`, `|CLV| >= 0.20`, `stop = 0.80 * sigma_5m`, exact 1-second path `2020–2026`, `n = 121` trades; `1.0 * sigma_5m ≈ 8–10 ES pts` in 2025–2026):

| Mode | Catch Target (`* sigma_5m`) | ~ES Pts (2026) | Win % | R:R | Target / Stop / Time Exits | Gross pt | Net pt (`0.35`) | Stress (`0.60`) | Daily `t` |
|---|---|---|---|---:|---|---:|---:|---:|---:|
| **Follow** | `0.25 * sigma_5m` | ~2.2 pt | **66.1%** | 0.32 | `80 / 30 / 11` | -0.482 | **-0.832** | -1.082 | **-1.99** |
| **Follow** | `0.50 * sigma_5m` | ~4.5 pt | 48.8% | 0.63 | `45 / 38 / 38` | -0.918 | **-1.268** | -1.518 | **-2.40** |
| **Follow** | `0.80 * sigma_5m` | ~7.0 pt | 44.6% | 0.92 | `30 / 39 / 52` | -0.490 | **-0.840** | -1.090 | **-1.39** |
| **Follow** | `inf` (hold 5m) | — | 43.0% | 1.05 | `0 / 41 / 80` | -0.348 | **-0.698** | -0.948 | **-1.03** |
| **Fade** | `0.25 * sigma_5m` | ~2.2 pt | **76.9%** | 0.27 | `92 / 19 / 10` | +0.176 | -0.174 | -0.424 | -0.43 |
| **Fade** | `0.50 * sigma_5m` | ~4.5 pt | 63.6% | 0.65 | `67 / 24 / 30` | +0.639 | **+0.289** | +0.039 | +0.57 |
| **Fade** | `0.80 * sigma_5m` | ~7.0 pt | 52.9% | 0.94 | `39 / 30 / 52` | +0.490 | +0.140 | -0.110 | +0.23 |
| **Fade** | `inf` (hold 5m) | — | 48.8% | 1.00 | `0 / 33 / 88` | +0.199 | -0.151 | -0.401 | -0.23 |

- **Exact Dollar Anatomy of the `76.9%` Win-Rate Trap (`S1_Fade_T2_med_catch0.25_stop0.8`, `1 ES`, `2020–2026`, `121` trades):**
  - **Risk:** Max DD **`-$2,774`**, Worst Day **`-$796`**, Years positive **`4/7`** (`2020: -$2,186`, `2021: +$127`, `2022: +$71`, `2023: +$528`, `2024: +$1,002`, `2025: -$174`, `2026: -$419`).
  - **93 Wins (`76.9%`):** avg `+1.98 pt` (`+$99.14`) $\rightarrow$ **`+$9,220`**; **28 Losses (`23.1%`):** avg `-7.34 pt` (`-$366.80`) $\rightarrow$ **`-$10,270`** (`R:R = 0.27`; 1 stop erases 3.7 wins; breakeven win rate is `78.7%`).
  - **Totals:** Gross `+21.33 pts` (**`+$1,067`**) minus `0.35 pt` friction (`-42.35 pts` = **`-$2,118`**) = **`-21.02 pts` (`-$1,051` net, `-$178/yr`)**; under `0.60 pt` opening-slip stress = **`-$2,563` net** (`stop = 0.5x`: `-$290` net; `stop = 1.2x`: `-$2,275` net).

### Strict Train/OOS, Walk-Forward, and Permutation Luck Bar (`72` Pre-Registered Cells)
- **72-Cell Sign-Flip Permutation Luck Bar (`2,000` trials):** `95th pct max |t| = 2.98`, `99th pct = 3.45`.
- **Train (`2020–2022`) Selection:** `0 of 72` cells achieved positive net expectancy on both Long and Short legs in `2020–2022`. The unrestricted Train winner (`S1_Follow_T1_broad_catch0.8_stop0.8`, Train `t = +0.26`) failed OOS (`2023–2026`: `-0.429 pt/trade`, `t = -0.95`, `1/4` years positive, `-$5,553` Max DD).
- **Expanding Walk-Forward (`2021–2026`, 6 annual OOS folds):** `189` trades, Max DD `-$8,120`, Worst Day `-$1,064`, `4/6` years positive, **`-0.238 pt/trade` net (`t = -0.54`, `-$424/yr`)**.
- **In-Sample Best Cell Across All 72 (`S1_Fade_T2_med_catch0.5_stop0.5`):** Full `2020–2026` `t = +1.42` (`+0.607 pt`, `121` trades, `$621/yr`; Long leg `-0.279 pt`, Short leg `+1.636 pt`; lost in `2020` and `2021`), well below the `2.98` luck bar.
- **First-Second (`09:30:00`) Spike Fade (`S4_first1s_Fade_catch0.5_stop0.5`):** Best cell across `S4` (`48` trades in 6.9 years = `8.1 trades/yr`, `+1.342 pt/trade`, `$545/yr`, `t = +2.12`), still well below the `2.98` multiple-testing bar and highly sensitive to sub-second fill latency at `09:30:01`.
- **Sub-Minute IBKR Checks (`S2` 537-day `09:29` `WAP` push & `S3` 55-day literal `09:29:55..59` last-5s):** `S2_Follow` lost `-0.982 pt/trade` (`t = -1.39`, `0/3` yrs+); `S2_Fade` `-0.051 pt` (`t = -0.07`). In the 55-day `S3` sample (`n = 11` trades), `hold5m` lost in both directions (`Follow -2.09 pt`, `Fade -4.16 pt`); `Follow catch 5pt` had `t = +0.97` (`11` trades, completely unpowered noise).

---

## 4. Cross-Instrument Execution Comparison (`ES` vs `SPY` vs `SPXW 0DTE`)

| Instrument & Rule (`T2_med`, `catch = 0.5 * sigma_5m`, `<= 5m` hold) | Period | Sessions | Trades | Max DD | Worst Day | Win % | Mean Net / Trade | Daily `t` |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **ES 1s (`Follow`, `0.35 pt` cost)** | 2020–26 | 1,490 | 121 | -$8,790 | -$707 | 48.8% | **-1.268 pt (-$63.40)** | **-2.40** |
| **ES 1s (`Fade`, `0.35 pt` cost)** | 2020–26 | 1,490 | 121 | -$3,434 | -$698 | 63.6% | +0.289 pt (+$14.45) | +0.57 |
| **SPY Shares (`Follow`, `2 bps` / `4 bps`)** | 2016–26 | 2,460 | 194 | — | — | 49.0% / 46.9% | **-2.79 / -4.79 bps** | **-3.41 / -5.56** |
| **SPY Shares (`Fade`, `2 bps` / `4 bps`)** | 2016–26 | 2,460 | 194 | — | — | 56.7% / 53.1% | **-1.74 / -3.74 bps** | **-2.07 / -4.29** |
| **SPXW 0DTE 1-Lot ATM (`Follow`, ask->bid)** | 2020–26 | 1,426 | 104 | -$11,250 | -$1,631 | 40.4% | **-$106.97 / contract** | **-3.14** |
| **SPXW 0DTE 1-Lot ATM (`Fade`, ask->bid)** | 2020–26 | 1,426 | 107 | -$8,708 | -$741 | 40.2% | **-$79.24 / contract** | **-2.63** |

---

## 5. Practical Takeaway

1. **Do NOT deploy an opening-bell `09:30:00` 5-minute sniper on SPY, SPXW, or ES.** The visual `09:30:00` spike is an auction-uncrossing liquidity burst (`~1,350 ES/sec`) whose pre-open lead is already 99% arbitraged into SPY's `09:30` open and whose immediate post-`09:30:00` impulse mean-reverts rather than continues.
2. **Even flipping the idea to a 5-minute Opening-Spike Fade (`catch ≈ 0.5 * sigma_5m`, ~4–4.5 ES pts)** produces only `+0.29` to `+0.61 pt/trade` (`t = 0.57–1.42`, `~$620/yr`) on ES after conservative 1s latency + `0.35 pt` friction, fails the multiple-testing luck bar (`2.98`), and loses outright on SPY and SPXW 0DTE options due to opening spreads (`$35–$40`/contract on SPXW at `09:30:05`).
3. **Why G6B works where `09:30:00` scalping fails:** Waiting until `10:00+ ET` (after opening rotation spreads compress by 50% and the initial auction noise settles) and holding trend breakouts to `15:00 ET` captures `~15–40+ pt` right-tail moves where `0.35–0.50 pt` execution friction is `<3%` of the move rather than `>50%` of a 5-minute scalp.
