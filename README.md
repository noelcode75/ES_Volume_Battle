# ES_Volume_Battle

Research on intraday **ES futures** day trading from the rolling volume profile: price levels where
buyers and sellers both arrive in size ("battles"), and what the fight says about direction.
Forked 2026-12-02 from `Vertical_3Bag` (study `VPB`, commits replayed with their original dates,
so the rules-before-results order is preserved). No bot, no orders, research only.

## Status (2026-12-02)
- Options (SPXW strikes as levels), ES hit-rate, ES trading with stop/target, SPY tape: NO-GO.
- Tune-then-apply walk-forward on ES (amendment A3): passed the registered bar, failed the
  robustness checks. NOT CONFIRMED.
- Lead for forward testing only, **version B**: when a level within +-8 pts carries a strong
  two-sided battle (both sides >= 3x the average 1-pt level over the last 30 min), follow the
  30-min price move; stop 6, target 12, out by 11:10 ET. Found after looking at 2023-26, so
  unproven. One trade a day: ~$7.6k/yr per ES contract 2020-26, max drawdown -$7.6k, and only
  $1.5k/yr in 2020-22.
- **No untouched ES data remains** (2020-01..2026-11-11 all used). The next real test is forward
  recording of new sessions.

Read `research_out/volprofile_battle_20261202/RULES.md` (rules and amendments A1-A3, each written
before its run) and `VERDICT.md` (all results), then `ab_table.csv`.

## Data (read-only, catalogued in `/home/noel/repos/Dataset_Library`)
- ES 1-second OHLCV 09:30-11:10 ET, 2020-01..2026-11:
  `/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_1s`
  (+ 29 ES trade-by-trade days with aggressor side in `ticks/ES_trades`).
- SPX parity spot and SPXW signed trades: `/srv/ticks2tb/tickfeat/v1/{spot,trades_signed}`.
- SPY tape: `/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/tape/SPY` (written by the
  Vertical_3Bag tape recorder; never write there). Use the quote mid, not trade prints, for prices.

## Code (`vpb/`, run from the repo root with `/home/noel/venvs/ml/bin/python`)
`extract.py` (events, options + ES), `analyze.py` (hit-rate cells), `es_trade.py` (A1),
`spy.py` (A2/A2b), `tune.py` (A3 walk-forward), `tune_checks.py` (post-hoc checks), `ab_table.py`.
Caches (`*.pkl`, `*.parquet`) are gitignored and rebuild in about a minute.
