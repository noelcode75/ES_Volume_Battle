# G6B Paper Bot — Binding Forward Trial Protocol & Dated Amendments

Date created: 2026-12-03 (10:05 ET, during session 1; zero `bot/` or `ops/` files modified after 09:38:58 ET).
References:
- `research_out/claude_review_20261203/REVIEW_OF_G6B.md`
- `research_out/claude_review_20261203/REVIEW_OF_RESPONSE.md`
- `research_out/claude_review_20261203/REVIEW_OF_AMENDMENTS.md`
- `research_out/gemini_second_opinion_20261203/trial_power_bootstrap.json`
- `research_out/gemini_second_opinion_20261203/{RULES_10AM_SLIPPAGE.md, SLIPPAGE_10AM_AUDIT.md, es1s_10am_slippage_audit.json}`

---

## 1. Standing Operational Rule (Adopted Immediately, 2026-12-03)

1. **No In-Session Code Edits:** Zero edits to `bot/*` or `ops/*` are permitted between **`09:20 ET` and `15:30 ET`** on any NYSE trading day (until both `esvb-bot.service` and the `15:30 ET` `esvb-reconcile` pass have completed).
2. **Amendments Before Changes:** Every future code change to `bot/*` or `ops/*` must be logged as a dated amendment in this file *before* taking effect, and any session run on prior code must be tagged in notes/provenance.
3. **Mechanism Status (`C2`):** The economic mechanism behind G6B's post-2020 backtest performance (`0DTE dealer gamma` vs `generic post-2020 breakout momentum`) is formally marked **UNRESOLVED** (`straddle` vs `ATR20` paired `t = +0.16`, `OFI` removes `8/1,272` trades, monthly `0DTE_vol / ES_vol` correlation `-0.042`, post-hoc weekday DiD `t ≈ 1.85` decides nothing). Narrative mechanism arguments are **never** grounds for live-capital promotion; any future mechanism test must be pre-registered and run strictly on forward data.

---

## 2. Binding 120-Session Forward Paper-Trial Protocol

### A. Purpose of the Trial (Execution Fidelity & Tail Risk — Not Statistical Proof of Edge)
With ~199 trades/year (`mean 94.5` trades in 120 sessions) and fat right-tail skew (`SD ≈ 16–20 pt/trade`, `SE ≈ 2.0 pt/trade`), **120 sessions is statistically underpowered to prove or disprove a `+1.3 pt/trade` directional edge on P&L alone.**
- Therefore, **neither passing nor failing the P&L sign over 120 sessions is statistical proof of edge on its own.**
- What 120 forward paper sessions **do** measure with high precision (`SE < 0.15 pt/trade`) is **live execution fidelity, real market-order slippage at 5-minute boundaries (such as 10:00 ET macro prints), bar/signal agreement against Databento, and operational tail-risk compliance.**

### B. Pre-Computed Outcome Probabilities (10,000-Draw 5-Day Block Bootstrap, `trial_power_bootstrap.json`, 1 ES)

| Hypothesis (120 Sessions, ~94.5 Trades) | Kill Threshold | `P(Killed by DD)` | `P(Survive & Mean >= +0.50 pt)` | `P(Survive & Net > $0)` | `P(Survive & Fail)` | Unstopped Median Net $ (`p10 .. p90`) | Unstopped Median Max DD (`p90`) |
|---|---:|---:|---:|---:|---:|---|---|
| **H1: Backtest Edge (`+1.31 pt` net)** | **-$8,000** | **44.4%** | 47.8% | 51.8% | 7.9% | +$5,750 (-$6.2k .. +$19.0k) | -$7,498 (-$13,285) |
| **H1: Backtest Edge (`+1.31 pt` net)** | **-$15,000** | **5.7%** | 63.5% | 72.2% | 30.8% | +$5,750 (-$6.2k .. +$19.0k) | -$7,498 (-$13,285) |
| **H1 + Extra `0.50 pt` Live Slip (`+0.81 pt`)** | **-$8,000** | **53.2%** | 38.7% | 42.6% | 8.2% | +$3,386 (-$8.6k .. +$16.6k) | -$8,320 (-$14,638) |
| **H1 + Extra `0.50 pt` Live Slip (`+0.81 pt`)** | **-$15,000** | **9.0%** | 53.8% | 63.2% | 37.2% | +$3,386 (-$8.6k .. +$16.6k) | -$8,320 (-$14,638) |
| **H0: Zero Gross Edge (`-0.35 pt` net)** | **-$8,000** | **72.5%** | **20.4%** | 23.2% | 7.1% | -$2,107 (-$14.0k .. +$11.1k) | -$10,725 (-$18,506) |
| **H0: Zero Gross Edge (`-0.35 pt` net)** | **-$15,000** | **22.5%** | **32.4%** | 40.9% | 45.1% | -$2,107 (-$14.0k .. +$11.1k) | -$10,725 (-$18,506) |

*(Owner Decision 2026-12-03 10:29:53 ET — see **Amendment B3** below: owner selected **`-$15,000`** (`5.7%` false-kill under H1 vs `22.5%` kill under H0, `3.9x` discrimination, matching 2025 historical max DD `-$14,342`), effective from session `2026-12-04` and applied to `bot/run.py` / `ops/esvb-bot.service` after `15:30 ET` today.)*

### C. Unconditional Pre-Commitment on Kill Interpretation
- **Daily Halt (`--max-loss 2000`):** Flattens and halts trading for the remainder of that day. Any single realized day worse than `-$2,500` (indicating severe stop-slippage breach beyond the `32-pt` / `$1,600` cap) triggers an immediate pause and execution review.
- **Cumulative Trial Kill (`--max-trial-dd 15000`, per Amendment B3):** **Pre-committed interpretation = `STOP AND RE-RESEARCH (NO-GO)`.** If cumulative forward paper net drawdown reaches `-$15,000`, the G6B paper trial terminates permanently and is **not** excused post-hoc as "expected variance."

### D. Primary & Secondary Evaluation Gates After 120 Complete Sessions
1. **Gate 1 — Primary Execution & Reconciliation Fidelity (High Power, Required):**
   - `db_same_trade == True` on **`>= 95%`** of complete sessions (`bot` signal time & side match offline Databento replay).
   - Mean realized excess execution drag `(rule_pnl_pt - real_net_pt) <= 0.50 pt/trade` (`$25/ES` beyond the `0.35 pt` already deducted in `rule_pnl_pt`, i.e., total realized round-trip friction `<= 0.85 pt/trade`), AND median entry slippage `<= 0.50 pt` (2 ticks). *(Note: session 1 on `2026-12-03` experienced `4.00 pt` entry slippage on the `10:00:00 ET` macro release bar: decision `7380.75` vs market fill `7384.75`—demonstrating why Gate 1 is decisive.)*
2. **Gate 2 — Secondary Return Sanity Check (Low Power, Necessary but Not Sufficient for Live Capital):**
   - Cumulative real paper net P&L `> $0` and realized mean `>= +0.50 pt/trade`, with zero `-$8,000` kill breach. Passing Gates 1 & 2 still does **not** auto-promote to live capital without a separate owner review of pooled statistical significance (`t >= 3.0` remains unmet in 120 days).

---

## 3. Dated Code Amendments Log

### Amendment B1 — 2026-12-03 (Applied 09:38:58 ET; Effective From Session 2026-12-04)
- **What changed:**
  1. `bot/rule.py`: Tightened SPX recorder filename window from `"093000" <= hhmmss <= "093545"` to `"093500" <= hhmmss <= "093630"` so a `09:30` snapshot can never be locked.
  2. `bot/broker.py`: Added `if self.my_fills(): skip("already traded today")` in `Broker.enter()` to block double-entry after a mid-day restart following an earlier closed trade.
  3. `bot/sessions.py`: Added `NYSE_EARLY_CLOSES` (`13:00 ET` half-days) to skip early-close days.
  4. `bot/run.py`: Added `check_trial_drawdown` and `--max-trial-dd 8000.0`.
- **Provenance of Session `2026-12-03`:** Process `PID 924526` started at `09:20:00 ET` on **pre-Amendment-B1 code** (locked `SPXP_recorder:snap_0002_093502.json = 45.95 pt`, entered `LONG 1 ESZ6` at `10:00:03 ET` @ `7384.75`, OCA `stop 7352.75` + `20:00 UTC` time-exit). Because B1 occurred during market hours before the no-in-session-edits rule was adopted, session `2026-12-03` will be tagged `"pre-amendment-B1"` in provenance notes after `15:30 ET` (or `"mixed pre/post-B1"` if `esvb-bot.service` restarts mid-session today, per `REVIEW_OF_AMENDMENTS.md §4`). No signal math changed.

### Amendment B2 — Pre-Registered 2026-12-03 10:05 ET (To Be Applied ONLY After `15:30 ET` Today; Effective 2026-12-04)
- **Issue identified in `REVIEW_OF_RESPONSE.md §5`:** In `bot/run.py:520-523`, `check_trial_drawdown` currently returns exit code `7` *before* `Broker.verify_account()`, `close_stale()`, and adopted-position flattening run. If an earlier session crashed after `15:00 ET` leaving a stale ES position open on the exact day cumulative drawdown crosses the cap, exiting early would leave the stale position unclosed.
- **Planned fix (scheduled strictly after `15:30 ET` session + reconcile completion):** Move the `check_trial_drawdown` halt *after* `verify_account()`, `close_stale()`, and `if broker.position(): await broker.flatten("trial_dd_halt")` have executed, then set `broker.halted` and exit `7`.

### Amendment B3 — Owner-Approved 2026-12-03 10:29:53 ET (To Be Applied ONLY After `15:30 ET` Today; Effective 2026-12-04)
- **Owner Decision (`REVIEW_OF_AMENDMENTS.md §2`):** Set `--max-trial-dd` to **`15000.0`** (`-$15,000` cumulative forward paper net drawdown, matching 2025 backtest max DD `-$14,342`; `5.7%` H1 false-kill vs `22.5%` H0 kill, `3.9x` discrimination; unconditional `STOP & RE-RESEARCH (NO-GO)` on breach).
- **Planned fix (scheduled strictly after `15:30 ET` alongside Amendment B2):** Update default `--max-trial-dd` in `bot/run.py` to `15000.0` and pass `--max-trial-dd 15000` explicitly in `ops/esvb-bot.service` (`daemon-reload`), with zero `bot/*` or `ops/*` edits before `15:30 ET`.
