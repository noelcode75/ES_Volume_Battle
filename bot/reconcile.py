"""After the session: pull the day's Databento ES.v.0 1-second bars (09:30-11:10 ET, ~$0.02), run the backtest's
rule on them (bot.rule.run_day, edges = range so far) and compare with what the bot saw and did.
Fills the db_* columns of live_out/ledger.csv. Databento's historical feed lags real time by ~10 minutes, so this
runs from 11:30 ET (systemd timer esvb-reconcile, retried in the evening).

    .venv/bin/python -m bot.reconcile [YYYY-MM-DD]
Exit 75 = data not available yet (try again later)."""
from __future__ import annotations
import gzip
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from bot import rule as R
from bot.backtest import load
from bot.run import DIR, ET, write_ledger
from bot.sessions import is_trading_day

ROOT = Path(__file__).resolve().parents[1]
FWD = ROOT / "data" / "ES_1s_forward"
KEYFILE = Path.home() / ".databento.env"


def pull(day: str) -> Path | None:
    import databento as db
    p = FWD / f"{day.replace('-', '')}.csv.gz"
    if p.exists():
        return p
    key = KEYFILE.read_text().strip().split("=", 1)[1].strip().strip("\"'")
    c = db.Historical(key)
    s = pd.Timestamp(f"{day} 09:30", tz=ET); e = pd.Timestamp(f"{day} 11:10", tz=ET)
    avail = pd.Timestamp(c.metadata.get_dataset_range(dataset="GLBX.MDP3")["end"])
    if avail < e:
        print(f"Databento has data to {avail}; the window ends {e.tz_convert('UTC')}: try later"); return None
    df = c.timeseries.get_range(dataset="GLBX.MDP3", symbols=["ES.v.0"], stype_in="continuous", schema="ohlcv-1s", start=s, end=e).to_df()
    if not len(df):
        print("Databento returned no rows"); return None
    FWD.mkdir(parents=True, exist_ok=True)
    with gzip.open(str(p) + ".tmp", "wt") as f:
        df.to_csv(f)
    os.replace(str(p) + ".tmp", p)
    return p


def main(day: str) -> int:
    ok, why = is_trading_day(day)
    if not ok:
        print(f"{day}: {why}"); return 0
    p = pull(day)
    if p is None:
        return 75
    sec, hi, lo, cl, vol = load(p)
    r = R.run_day(sec, hi, lo, cl, vol, "sofar")
    row = dict(date=day, db_signal_time=r["decision"]["time"][:5] if r["side"] else "", db_side=int(r["side"]),
               db_pnl_pt=r.get("pnl_pt", 0) if r["side"] else 0, db_usd=round(r.get("pnl_pt", 0) * 50, 2) if r["side"] else 0)
    bp = DIR / f"bars_{day}.csv"
    if bp.exists():
        b = pd.read_csv(bp).set_index("sec")
        d = pd.DataFrame(dict(close=cl, volume=vol), index=sec)
        both = b.join(d, rsuffix="_db", how="inner")
        row["db_vol_ratio"] = round(float(b.volume.sum() / d.volume.sum()), 4) if d.volume.sum() else ""
        row["db_close_match_pct"] = round(100 * float((both.close == both.close_db).mean()), 1) if len(both) else ""
    led = DIR / "ledger.csv"
    if led.exists():
        import csv
        mine = next((x for x in csv.DictReader(led.open()) if x["date"] == day), None)
        if mine and mine.get("signal_time") is not None:
            row["db_same_trade"] = (mine.get("signal_time", "") == row["db_signal_time"] and str(mine.get("side", "0")) == str(row["db_side"]))
    DIR.mkdir(parents=True, exist_ok=True)
    write_ledger(row)
    print(day, row)
    return 0


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else pd.Timestamp.now(tz=ET).strftime("%Y-%m-%d")
    sys.exit(main(d))
