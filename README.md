# ES_Volume_Battle

Research on intraday **ES futures** day trading from the rolling volume profile: price levels where
buyers and sellers both arrive in size ("battles"), and what the fight says about direction.
Forked 2026-12-02 from `Vertical_3Bag` (study `VPB`, commits replayed with their original dates,
so the rules-before-results order is preserved). Since 2026-12-03 also a PAPER trading bot (owner's decision), see "Paper bot" below.

## ONC pilot (2026-12-03): overnight (Asia/Europe) context for the US session — NOTHING FLAGGED
Owner: look at the whole 23-hour day (Asia, Europe) and many data points before deciding in US hours. Rules
`research_out/overnight_context_20261203/RULES.md` (commit `533dade`, before any analysis), verdict `VERDICT.md` there.
- Data: IBKR ES 1-minute 24-h bars 2024-09..2026-12 (live gateway, READ-ONLY, clientId 62, `onc/ibkr_fetch.py`),
  checked bar for bar against the owned Databento bars (451 sessions, 0 missing, 0.17% differ by one tick).
- 8 fixed rules on 526 sessions, 1 ES, after cost: overnight continuation t 0.61, gap fill -0.69, Europe leads -0.43,
  overnight-range breakout 0.80, intraday momentum -1.66, 18-feature model (overnight, first 30 min, VIX family, ZN, CL)
  **-1.94 (worst)**, long overnight 1.26, long across the European open 1.06. Luck bar 1.86; flag needs t >= 2: **0 of 8**.
  Every rule's worst day breaks the $2,000 limit at 1 ES. Overnight moves barely correlate with the RTH move (|r| <= 0.11).
- Decision (pre-registered): do not buy the 16-year Databento 24-h data ($21.05). Two years cannot see edges below
  ~2 pt/trade, so small effects are not ruled out. Greeks/dealer positioning were already NO-GO in Vertical_3Bag R03/R05.
- Code `onc/pilot.py` (`check`, then `run`; `run` refuses unless the check passed). Data `data/ES_1m_ibkr/` (gitignored).

## Status (2026-12-03): the battle idea is CLOSED (no edge once the look-ahead is removed)
| test | period | trades | total $ (1 ES) | max DD $ | pt/trade | t |
|---|---|---|---|---|---|---|
| version B as first tested (LOOK-AHEAD, not tradable) | 2020-26 | 1,403 | +45,735 | -7,582 | +0.652 | +3.16 |
| version B, bot rule (causal) | 2020-26 | 1,219 | -308 | -11,542 | -0.005 | -0.02 |
| version B, 14 never-used Databento sessions | 2026-11-12..12-02 | 11 | -1,692 | -1,958 | -3.08 | – |
| A5 whole day, k 3..8 (best: k 4) | 2010-25 | 3,466 | -18,196 | -34,863 | -0.105 | -0.90 |
| A6 deep funnel, walk-forward (23,328 cells) | 2014-25 | 2,238 | -5,403 | -29,420 | -0.048 | -0.29 |
| A7 funnel + risk management (419,904 cells) | 2014-25 | 819 | -16,483 | -17,188 | -0.403 | -1.75 |
| momentum benchmark (A7 grid, no volume) | 2014-25 | 1,143 | -45,415 | -48,648 | -0.795 | -2.54 |
- Options (SPXW strikes as levels), ES hit-rate, ES stop/target (A1), SPY tape (A2): NO-GO.
- A3 "pass" and version B: **look-ahead** (the level grid used the session's later low/high). Withdrawn.
- A5-A7 (whole day, owned 1-minute bars 2010-25, causal): every variant loses; Gate A fails (A6 permutation
  z 1.39, A7 z -0.75; deflated Sharpe p 1.0). The battle filter loses LESS than plain momentum, never beats cost.
  Later decision times (12:00, 13:30) are worse, not better.
- **2026 is still sealed** for the 1-minute whole-day data (A5-A7 hold-out never opened). The 09:30-11:10 1-second
  window of 2020-01..2026-11-11 is fully used.

Read `research_out/volprofile_battle_20261202/RULES.md` (rules and amendments A1-A7, each committed before its run)
and `VERDICT.md` (all results), then `ab_table.csv`.

## Data (read-only, catalogued in `/home/noel/repos/Dataset_Library`)
- ES 1-second OHLCV 09:30-11:10 ET, 2020-01..2026-11:
  `/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_1s`
  (+ 29 ES trade-by-trade days with aggressor side in `ticks/ES_trades`).
- SPX parity spot and SPXW signed trades: `/srv/ticks2tb/tickfeat/v1/{spot,trades_signed}`.
- ES 1-minute OHLCV 08:00-14:59 ET, 2010-06..2026-11-10 (owned, used for A5-A7):
  `/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars/ES`.
- SPY tape: `/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/tape/SPY` (written by the
  Vertical_3Bag tape recorder; never write there). Use the quote mid, not trade prints, for prices.

## Code (`vpb/`, run from the repo root)
With `/home/noel/venvs/ml/bin/python`: `extract.py` (events, options + ES), `analyze.py` (hit-rate cells), `es_trade.py`
(A1), `spy.py` (A2/A2b), `tune.py` (A3 walk-forward), `tune_checks.py` (post-hoc checks), `ab_table.py`.
With `.venv/bin/python`: `lookahead_check.py` (the look-ahead proof), `a5_fullday.py` (A5), `a6_funnel.py` and
`a7_funnel.py` (`build` then `develop`; matrices in `a6_store/`, `a7_store/`, gitignored, rebuilt in under a minute;
`develop` takes ~2 min (A6) / ~45 min (A7) on 108 threads). Heavy runs: compute.slice, CPUs 2-55,58-111.
Caches (`*.pkl`, `*.parquet`, stores) are gitignored.

## Paper bot (owner instruction 2026-12-02: "build the bot anyway")
Trades version B **without the look-ahead** (`bot/rule.py`: candidate levels trimmed to the range seen so far)
on the IBKR **paper** account, 1 ES, every NYSE trading day, first session 2026-12-03. Backtest of exactly this rule:
2020-26 -0.005 pt/trade (no edge); the 14 never-used Databento sessions 2026-11-12..12-02: 11 trades, -$1,692. It is a
forward record and a plumbing check, not an expected profit; recommendation (2026-12-03): switch it off after a few
sessions unless the owner wants a longer record (owner decision open).
- `bot/run.py` live bot: IBKR tick-by-tick ES trades -> 1-second bars (identical to Databento's, checked) ->
  decision every 5 min 09:45-11:05 ET -> first signal: market entry, then stop 6 / target 12 / 11:10 time exit
  as ONE OCA group at IBKR. Paper port 7497 only, clientId 61, orderRef ESVB, own orders only, funds floor $100k,
  `KILL` file in the repo root flattens and halts, Error 101/10197 -> stand down. Shadow dry run any time:
  `.venv/bin/python -m bot.run --test-start HH:MM --test-minutes 30` (output `live_out/test/`).
- `bot/reconcile.py` from 11:30 ET: pulls the day's Databento bars (~$0.02, `data/ES_1s_forward/`) and replays the
  rule on them next to what the bot did (`db_*` columns of `live_out/ledger.csv`).
- `bot/backtest.py` rebuilds `live_out/backtest.json` and checks the rule against the research code (1,507/1,507).
- `bot/dash.py` + `dash/index.html`: dashboard **http://100.95.31.37:8804** (phone friendly; Today, Forward
  record, Backtest, System). Read-only, never connects to IBKR.
- systemd (`ops/`, installed in /etc/systemd/system): `esvb-bot.timer` (weekdays 09:20 ET, re-checks to 11:00),
  `esvb-reconcile.timer` (11:30, 12:30, 17:30 ET), `esvb-dashboard.service`.
- Tests: `.venv/bin/python -m pytest -q tests` (live code path == backtest on 21 library sessions).
- Venv: `.venv` (Python 3.14, ib_async, databento). Logs: `live_out/troubleshoot_<date>.log`, `<date>.jsonl`.
