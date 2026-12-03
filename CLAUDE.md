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
- All ES data 2020-01..2026-11-11 has been opened; any further ES "test" on it is in-sample.
- ES 1-s bars carry no aggressor side; the tick rule matches the true side 72% of the time.
- SPY tape trade prints include late/odd prints up to $4.98 off the quote; use the quote mid.
- "Absorption" defined as "price moved against the aggressor" is identical to momentum on those events.
