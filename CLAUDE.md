# ES_Volume_Battle — project reference

Start with `README.md`, then `research_out/volprofile_battle_20261202/RULES.md` and `VERDICT.md`.

## Standing rules (inherited from the owner's other repos)
- **Rules before results.** Every new test gets a dated rules section (or amendment), committed
  ALONE before the run. Post-hoc checks are labelled post-hoc and decide nothing.
- **Never delete or overwrite a dataset** without the owner's explicit approval in the current
  conversation. All source data here is read-only and belongs to other repos / Dataset_Library.
- For any dataset question, `git -C /home/noel/repos/Dataset_Library pull` and read its catalogue first.
- Heavy jobs: `sudo systemd-run --slice=compute.slice --uid=noel ...`; never use the trading CPUs
  (0,1,56,57) and do not disturb the Vertical_3Bag trading day (08:00-16:20 ET weekdays).
- Report risk first (drawdown, worst day, years positive), not only P&L. Owner's day-loss limit
  elsewhere is $2,000.
- GitHub: `origin` = git@github.com:noelcode75/ES_Volume_Battle.git (branch main). Commit and push only when the owner says so.

## Known traps
- All ES 1-second data 2020-01..2026-11-11 (09:30-11:10) has been opened; any further test on it is in-sample.
  ES 1-minute bars 2010-06..2025-12 are opened (A5-A7). **2026 is no longer sealed:** the ONC pilot (2026-12-03,
  `research_out/overnight_context_20261203/`) opened IBKR 24-h ES 1-minute bars 2024-09..2026-12 (overnight, RTH, 15:00-16:59).
  Never opened: ES overnight 2010-06..2024-08 (not owned; Databento 24-h 1-minute 2010-26 quoted $21.05).
- **Look-ahead in level grids:** never size or trim a price-level grid with the session's low/high
  (`floor(day low)`, `day high`): it includes prices after the decision. That leak made A3/version B look profitable
  (+0.65 pt/trade, t 3.2) when the causal rule makes 0.00. Use the range seen so far (`bot/rule.py`) and check any new
  rule against a causal re-implementation fed one bar at a time.
- ES 1-s bars carry no aggressor side; the tick rule matches the true side 72% of the time.
- SPY tape trade prints include late/odd prints up to $4.98 off the quote; use the quote mid.
- "Absorption" defined as "price moved against the aggressor" is identical to momentum on those events.

## Paper bot (since 2026-12-02, see README "Paper bot")
- Authorised by the owner for PAPER only, 1 ES. Bigger size, another symbol or live trading needs a new owner
  instruction. Never remove the paper-port / paper-account guards.
- Guest on the shared paper account DUP849242: other bots have priority. clientId 61 (others use 1, 11-25,
  31-34, 50, 51, 88, 98, 99, 701-704), orderRef ESVB, never reqGlobalCancel, never touch other orders or positions.
  The MES hedge of Vertical_3Bag spxr02h4 filters by its own conId, so ES does not disturb it.
- Do not change the rule in `bot/rule.py`; the forward record only means something if it stays fixed.
- Dashboard http://100.95.31.37:8804 (`esvb-dashboard`); bot `esvb-bot.timer`; reconcile `esvb-reconcile.timer`.
- On problems: read `live_out/troubleshoot_<date>.log` and `<date>.jsonl`; log and stand down, do not fight.
