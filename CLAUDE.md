# ES_Volume_Battle — project reference

Start with `README.md`, then `research_out/gemini_second_opinion_20261203/{RULES.md,VERDICT.md,RESPONSE_TO_REVIEW.md,AMENDMENTS_AND_TRIAL_PROTOCOL.md}` and `research_out/claude_review_20261203/{REVIEW_OF_G6B.md,REVIEW_OF_RESPONSE.md}` (active G6B strategy & peer review), `research_out/open_spike_5m_20261203/{RULES.md,VERDICT.md}` (closed 9:30 opening-spike study), and `research_out/volprofile_battle_20261202/{RULES.md,VERDICT.md}` (retired VPB study).

## Standing rules (inherited from the owner's other repos)
- **Rules before results.** Every new test gets a dated rules section (or amendment) locked before the run. Post-hoc checks decide nothing.
- **Never delete or overwrite a dataset** without the owner's explicit approval in the current conversation. All source data in `/srv/` is read-only and belongs to other repos / `Dataset_Library`.
- For any dataset question, `git -C /home/noel/repos/Dataset_Library pull` and read its catalogue first.
- Heavy jobs: `sudo systemd-run --slice=compute.slice --uid=noel --pipe taskset -c 2-55,58-111 ...`; never use the trading CPUs (`0,1,56,57`) and do not disturb the `Vertical_3Bag` trading day (`08:00-16:20 ET` weekdays).
- Report risk first (drawdown, worst day, years positive), not only P&L. Owner's day-loss limit is `$2,000`.
- GitHub: `origin` = `git@github.com:noelcode75/ES_Volume_Battle.git` (branch `main`). Commit and push only when the owner says so.

## Research breadth (lessons from the G6B miss, 2026-12-03)
Claude's VPB/ONC work found nothing. Carbon found G6B by sweeping canonical families across the whole `Dataset_Library`. The cause was a narrow search angle, not too strict a bar. Full write-up: `research_out/claude_review_20261203/LESSONS_FROM_G6B_MISS.md`. Before going deep on any idea:
- Run a zero-tuning **baseline sweep of canonical strategy families** and report it by year. The owner's idea must beat these baselines, and a baseline may itself be the lead.
- Validate proxies **where the signal fires**, not on average; volatility-normalise all units; check data-forced design choices against other datasets.
- Outcomes are GO / NO-GO / **FORWARD-TEST LEAD**; state the maximum reachable t for the sample before the run.
- When a family fails, change the angle (data, instrument, mechanism, horizon), not the grid size.

## Known traps
- All `2020–2026` ES and SPXW archives on this server have been opened; only the live forward paper record from `2026-12-03` onward is genuinely unseen.
- **Look-ahead in level grids (`VPB`):** never size a grid with the full session's low/high; always test causal incremental state against bar-truncation checks.
- **1-minute tick-rule smearing (`VPB D1`):** close-to-close bar signing smeared across `[low, high]` gets net aggressor sign backwards `54.5%` of the time at flagged battle levels vs CME `ES_trades`.
- **SPXW archive strike coverage:** `rr25/bf25/n_two_sided` in `tickfeat/v1/chain_surface` leak the day's range; `straddle` and `atm_iv` at `09:35 ET` are strictly causal.
- **`09:30:00 ET` opening-bell microstructure (`open_spike`):** SPY's `09:30` open already arbitrages ES's `09:29` move (`corr = 0.990`); SPXW 0DTE ATM options are `0%` two-sided at `09:30:00` and take `3–5s` to open with `$35–$40` median spreads; tight `0.25x` scalp targets create `66–77%` win-rate illusions (`R:R ≈ 0.27–0.32`) that lose net of friction.

## Active Paper Bot — G6B 0DTE Straddle Breakout (promoted 2026-12-03)
- Authorised by the owner for **PAPER only, 1 ES** (`port 7497`, `DUP849242`). Bigger size, another symbol or live trading needs a new owner instruction. Never remove the paper-port / paper-account guards.
- Guest on shared paper account `DUP849242` alongside 3 sibling bots (`Vertical_3Bag` SPXW + `spxr02h4` MES on `11-25`, `Josh_0DTE_SPX` QQQ on `clientId 31` / `orderRef SPXBOT`, and `Multi_day_Multi_Ticker` afternoon/EOD jobs): other bots have priority. `clientId 61`, `orderRef ESVB`, never `reqGlobalCancel`, never touch other orders or positions, `$100k` AvailableFunds floor, `$2,000` mark-to-market daily loss cap, `-$15,000` cumulative forward trial drawdown kill (`--max-trial-dd 15000`, Amendment B3 = permanent `STOP & RE-RESEARCH`).
- Zero extra IBKR streaming market-data lines: reads the `09:35 ET` SPXW 0DTE ATM straddle from `/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/SPX/<ymd>/snap_*_0935*.json` (`SPXP` / IBKR historical `MIDPOINT` fallback).
- Keep `bot/rule.py` (G6B) fixed during the forward paper trial (`research_out/gemini_second_opinion_20261203/AMENDMENTS_AND_TRIAL_PROTOCOL.md`). **Never edit `bot/*` or `ops/*` between `09:20` and `15:30 ET` on NYSE trading days**; pre-register any plumbing fix as a dated amendment and apply after `15:30 ET`.
- Dashboard: `http://100.95.31.37:8804` (`esvb-dashboard.service`); bot: `esvb-bot.timer` (`09:20–14:40 ET`); reconcile: `esvb-reconcile.timer` (`16:22, 16:27 ET`, catch-up `07:40 ET`; IBKR historical 1m bars, read-only `clientId 63`; no Databento purchases, Amendment B4).
- On problems: read `live_out/troubleshoot_<date>.log` and `<date>.jsonl`; log and stand down, do not fight.
