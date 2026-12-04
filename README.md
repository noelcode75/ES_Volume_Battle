# ES_Volume_Battle — G6B 0DTE Straddle Gamma-Squeeze Paper Bot

Intraday **ES futures** research and **PAPER trading bot** (`1 ES`, IBKR paper port `7497`, `clientId 61`, `orderRef ESVB`, dashboard on `:8804`), promoted **2026-12-03** to **Strategy G6B (0DTE ATM-Straddle Breakout + Developing VWAP Trail)** after the Gemini 4 Carbon independent second-opinion study (`research_out/gemini_second_opinion_20261203/`) retired the earlier zero-edge VPB battle bot before its first session.

---

## Active Paper Strategy: G6B — 0DTE Straddle Gamma-Squeeze Breakout (Since 2026-12-03)

### Motivating Hypothesis (Mechanism Unresolved) & Locked Rule (`bot/rule.py`)
Motivating hypothesis (formally marked **UNRESOLVED** after peer review—see disclosure below): since 2020, SPXW 0DTE options account for >50% of S&P 500 option volume, and the **09:35 ET SPXW 0DTE ATM straddle** ($M_{\text{imp}} = \text{Call}_{\text{mid}} + \text{Put}_{\text{mid}}$) scales the morning breakout band to today's option-implied day move:
1. **Inputs (strictly causal by `09:35:30 ET`):**
   - `straddle`: 09:35 ET SPXW 0DTE ATM straddle read from the local read-only SPX snapshot recorder (`/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/SPX/<ymd>/snap_*_0935*.json` or `SPXP`, **0 extra IBKR streaming lines**, verified `0.05 pt` median match across 139 days; IBKR `MIDPOINT` historical bar fallback).
   - `atr20`: mean `09:30–14:59 ET` high-low range of the previous 20 NYSE sessions $\rightarrow$ hard disaster stop `stop_pts = min(round_tick(0.30 * atr20), 32.0)` pts (`<= $1,600` on 1 ES, strictly inside the owner's `-$2,000` daily limit).
2. **Entry (`10:00 .. 13:30 ET`, every 5 minutes, first signal of the day only, `1 ES`):**
   - `LONG` if `P - Open_0930 >= 0.55 * straddle`, 15-min ES move `P - P_{t-15m} > 0`, and `P > Developing_VWAP`.
   - `SHORT` if `Open_0930 - P >= 0.55 * straddle`, 15-min ES move `P - P_{t-15m} < 0`, and `P < Developing_VWAP`.
3. **Exit Management (`09:30 .. 15:00 ET`):**
   - **Server-side IBKR OCA group (`ocaType=1`):** Hard `StopOrder` at `entry -/+ stop_pts` + `15:00:00 ET` `goodAfterTime` `MarketOrder` (protects and closes on time even if the bot disconnects).
   - **15-minute Developing RTH VWAP Trailing Exit (`10:15, 10:30, ..., 14:45 ET`):** If ES closes back across Developing RTH VWAP against the position, cancels the OCA group and flattens cleanly at market (`vwap_trail`).

### Backtest & Unseen Forward Performance (`live_out/backtest.json`, 1 ES, after 0.35 pt cost, risk first)
| Period | Sessions | Trades (/yr) | Max DD $ | Worst Day $ | Years + | Win % | Avg pt/tr | Daily `t` (Sharpe) | $/yr (1 ES) | Long / Short Net $ |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **2020–2022** | 652 | 402 (155) | -$12,555 | -$1,442 | **3/3** | 38.6% | **+1.325** | +1.31 (0.81) | **+$10,339** | +$18,242 / +$8,510 |
| **2023–2026** | 957 | 867 (228) | -$14,342 | -$1,618 | **4/4** | 38.6% | **+1.306** | +1.82 (0.93) | **+$14,861** | +$37,838 / +$18,795 |
| **Full 2020–2026** | 1,609 | 1,269 (199) | **-$14,342** | **-$1,618** | **7/7** | 38.6% | **+1.312** | **+2.24 (0.89)** | **+$13,037** | **+$56,080 / +$27,305** |
| **Unseen 14d (Nov 12–Dec 2, 2026)** | 14 | 12 | -$5,186 | -$1,618 | – | 41.7% | **+15.63** | – | +$9,378 net | – |

- **Statistical & Review Disclosure (`research_out/claude_review_20261203/REVIEW_OF_G6B.md` & `research_out/gemini_second_opinion_20261203/RESPONSE_TO_REVIEW.md`):**
  - Under `RULES.md §5`, G6B's strict research grade is **`MARGINAL / RESEARCH-ONLY`** (`daily t = 2.24 < 3.0`, `DSR p = 0.762`, walk-forward `OOS t = 0.88`; `Live Capital = NO-GO`), promoted to **PAPER (`1 ES`)** by owner instruction.
  - Three intentional engineering adaptations separate `bot/rule.py` from `RULES.md`'s initial `G6b` spec: (1) 15-min ES momentum (`P - P_15`) replaces 14-line OPRA `SPXW OFI` (`OFI` only dropped `8/1,272` trades), (2) `stop_pts` is capped at `32.0 pt` (`$1,600`) so `1 ES` respects the `-$2,000` daily limit, and (3) `1 ES` is traded instead of `MES` to stay isolated from `spxr02h4`'s `MES` `conId`.
  - The 14 unseen Nov–Dec 2026 sessions (`+$9,378` net across 12 trades) are driven by two right-tail trend days (`11-19: +160.65 pt`, `11-20: +133.15 pt`) while the other 10 trades summed to `-106.25 pt` (`-$5,313`), and `ATR20` earned `+$11,325` over the same 14 days—illustrative of ~39%-win convexity, **not** statistical confirmation.
- **Binding 120-Session Forward Paper Trial Protocol (`research_out/gemini_second_opinion_20261203/AMENDMENTS_AND_TRIAL_PROTOCOL.md`):**
  - **Mechanism status:** **UNRESOLVED** (`straddle` vs `ATR20` paired `t = +0.16`, monthly `0DTE_vol/ES_vol` corr `-0.042`, post-hoc weekday DiD `t ≈ 1.85`; narrative mechanism is not grounds for live capital).
  - **Purpose & Power (`trial_power_bootstrap.json`):** 120 sessions (~95 trades, `SE ≈ 2 pt/trade`) tests **execution fidelity, live slippage, and tail risk**, NOT statistical proof of edge (at `-$8k` kill: H1 `+1.31 pt` has `44.4%` kill / `47.8%` pass; H0 zero-edge has `72.5%` kill / `20.4%` false-pass; at `-$15k` kill: H1 `5.7%` kill / `63.5%` pass vs H0 `22.5%` kill / `32.4%` false-pass).
  - **Unconditional Kill Rule (Owner Amendment B3, 2026-12-03):** Intraday MTM `<= -$2,000` halts the day; cumulative paper DD `<= -$15,000` (`--max-trial-dd 15000`, `5.7%` H1 false-kill / `3.9x` H0/H1 discrimination, effective `2026-12-04`) terminates the trial permanently as **`STOP & RE-RESEARCH (NO-GO)`** (never rationalized post-hoc as variance).
  - **Primary Pass Gate (Execution Fidelity):** `db_same_trade` on `>= 95%` of complete sessions, mean realized excess friction `(rule_pnl_pt - real_net_pt) <= 0.50 pt/trade` (`<= 0.85 pt` total round-trip cost), and median entry slip `<= 0.50 pt`. (`ES_1s` `[t+2..5s]` archive audit `SLIPPAGE_10AM_AUDIT.md`: `+1.302 pt/trade`, `t = +2.23` vs `+1.312` base—passed.)
  - **Operational Freeze Rule:** Zero edits to `bot/*` or `ops/*` between `09:20` and `15:30 ET` on trading days; all changes logged first in `AMENDMENTS_AND_TRIAL_PROTOCOL.md` (session `2026-12-03` ran pre-Amendment-B1 code loaded at `09:20 ET`).

---

## Live Paper Architecture & Operations
- `bot/run.py`: Live runner (`--orders` with `ESVB_ALLOW_PAPER_ORDERS=yes`). Paper port `7497` only, `clientId 61`, `orderRef ESVB`, `$100k` AvailableFunds floor, `$2,000` mark-to-market daily loss flatten-and-halt, `KILL` file emergency flatten, `Error 101 / 10197` immediate yield to priority bots.
  - Shadow dry run any time: `.venv/bin/python -m bot.run --test-start HH:MM --test-minutes 60` (`live_out/test/`).
- `bot/reconcile.py`: Runs at `16:22, 16:27 ET` + `07:40 ET` catch-up (`esvb-reconcile.timer`), pulls the day's IBKR historical 1-minute `TRADES` bars for the traded contract (read-only, paper gateway, `clientId 63`, no paid data; Amendment B4; cache `data/ES_1m_ibkr_forward/`), replays `bot.rule.run_day_1m`, and populates `db_*` columns in `live_out/ledger.csv`.
- `bot/backtest.py`: Rebuilds `live_out/backtest.json` across all 1,609 library sessions + 14 unseen Nov–Dec 2026 sessions.
- `bot/dash.py` + `dash/index.html`: Dashboard at **http://100.95.31.37:8804** (Tailscale + localhost only; Today chart with live Developing VWAP & breakout bands, Forward Record, Backtest, System).
- `ops/`: Installed in `/etc/systemd/system/`: `esvb-bot.timer` (weekdays `09:20 ET`, re-checked every 10 min to `14:40 ET`), `esvb-reconcile.timer` (`16:22, 16:27 ET`, catch-up `07:40 ET`), `esvb-dashboard.service`.
- Tests: `.venv/bin/python -m pytest -q tests` (verifies tick-by-tick live state machine == offline `run_day_1m` across 20 library sessions).

---

## Prior Closed Studies (Preserved for Provenance)
1. **Gemini 4 Carbon Second-Opinion Study (2026-12-03, `research_out/gemini_second_opinion_20261203/`, `gemini_v2/`):**
   - Diagnosed 54.5% aggressor sign error at VPB battle levels (`D1`), 20.3% missing RTH volume in `15:00–15:59 ET` (`D2`), and nominal index scaling distortion (`D3`). Tested 6 multi-asset pillars across `Dataset_Library`; surfaced G6B (`7/7` years positive) and retired VPB `bot/rule.py` (`live_out/_retired_vpb_20261202/`).
2. **ONC Pilot (2026-12-03, `research_out/overnight_context_20261203/`, `onc/`):**
   - IBKR 24-h ES 1-minute bars `2024-09..2026-12`; `0 of 8` overnight hypotheses flagged.
3. **VPB Volume-Profile Battle Study (2026-12-02, `research_out/volprofile_battle_20261202/`, `vpb/`):**
   - Amendments `A1–A7` (`419,904` cells) + `lookahead_check.py`: **CLOSED / NO-GO** (`-0.005 pt/trade` once look-ahead removed).
4. **Lessons from the G6B miss (2026-12-03, `research_out/claude_review_20261203/LESSONS_FROM_G6B_MISS.md`):**
   - Why Claude's narrow search (owner hypothesis only, fixed-point stops, pooled 2010–25, proxy validated on average) missed what Carbon's broad baseline sweep found. These are research-breadth habits for future work.
5. **Opening-Bell First-Second Spike & Pre-Open ES -> 9:30 ET 5-Minute Study (2026-12-03, `research_out/open_spike_5m_20261203/`, `open_spike/`):**
   - Tested predicting 5-minute (`09:30–09:35 ET`) SPY / SPXW / ES direction from final-minute (`09:29`) and final-seconds (`09:29:55..59`) ES volume + strength and tuning profit-target "catch" (`72` pre-registered cells across `bars/ES` `2010–2026`, `ES_1s` `2020–2026`, `SPY`, `SPXW 0DTE` `book1s`, and 55-day `IBKR` pre-open 1s): **CLOSED / NO-GO**.
   - Confirmed the `09:30:00` volume spike (`1,353` median ES/sec vs `25`/sec in `09:29:00..49`), but showed (1) SPY's `09:30` open already locks ES pre-open 1-for-1 (`corr = 0.9902`), (2) SPXW 0DTE ATM quotes are `0%` two-sided at `09:30:00` (`94.2%` by `09:30:05` at `$35–$40` median spread), (3) all opening momentum baselines lose before costs (`B5_last1m_mom` `-0.689 pt` net, `t = -2.90`; walk-forward `t = -0.54`), and (4) tight fade scalps (`Fade 0.25x`: `76.9%` win rate, `R:R = 0.27`, `-$1,051` net) and `0.50x` fades (`t <= 1.42`, `< 2.98` luck bar) fail statistical and spread gates across ES, SPY (`-1.74 bps`), and SPXW (`-$79`/contract).
