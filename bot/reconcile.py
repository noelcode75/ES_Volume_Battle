"""After 15:00 ET: pull the day's Databento ES.v.0 1-minute bars (09:30-15:00 ET, <$0.01), replay the G6B rule
(using the day's recorded 09:35 straddle and ATR20), and compare against what the live paper bot saw and traded.
Fills the `db_*` columns of `live_out/ledger.csv`.

    .venv/bin/python -m bot.reconcile [YYYY-MM-DD]
Exit 75 = Databento data not available yet (systemd timer retries later)."""
from __future__ import annotations

import csv
import gzip
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from bot import rule as R
from bot.run import DIR, ET, local_fallback_atr20, write_ledger
from bot.sessions import is_trading_day

ROOT = Path(__file__).resolve().parents[1]
FWD = ROOT / "data" / "ES_1m_forward"
KEYFILE = Path.home() / ".databento.env"


def pull_1m(day: str) -> Path | None:
    import databento as db
    p = FWD / f"{day.replace('-', '')}.csv.gz"
    if p.exists():
        return p
    if not KEYFILE.exists():
        print(f"Missing {KEYFILE}"); return None
    key = KEYFILE.read_text().strip().split("=", 1)[1].strip().strip("\"'")
    c = db.Historical(key)
    s = pd.Timestamp(f"{day} 09:30", tz=ET)
    e = pd.Timestamp(f"{day} 15:00", tz=ET)
    avail = pd.Timestamp(c.metadata.get_dataset_range(dataset="GLBX.MDP3")["end"])
    if avail < e:
        print(f"Databento has data to {avail}; session window ends {e.tz_convert('UTC')}: try later")
        return None
    df = c.timeseries.get_range(
        dataset="GLBX.MDP3", symbols=["ES.v.0"], stype_in="continuous", schema="ohlcv-1m", start=s, end=e
    ).to_df()
    if not len(df):
        print("Databento returned no rows"); return None
    FWD.mkdir(parents=True, exist_ok=True)
    with gzip.open(str(p) + ".tmp", "wt") as f:
        df.to_csv(f)
    os.replace(str(p) + ".tmp", p)
    return p


def load_1m_arrays(p: Path):
    df = pd.read_csv(p)
    ts_col = "ts_event" if "ts_event" in df.columns else df.columns[0]
    ts = pd.to_datetime(df[ts_col], utc=True).dt.tz_convert(ET)
    m = (ts.dt.hour * 60 + ts.dt.minute - 570).to_numpy()
    k = (m >= 0) & (m < R.N_RTH_MIN)
    op = np.full(R.N_RTH_MIN, np.nan); hi = np.full(R.N_RTH_MIN, np.nan)
    lo = np.full(R.N_RTH_MIN, np.nan); cl = np.full(R.N_RTH_MIN, np.nan); vo = np.zeros(R.N_RTH_MIN)
    mm = m[k]
    op[mm] = df.open.to_numpy()[k]; hi[mm] = df.high.to_numpy()[k]
    lo[mm] = df.low.to_numpy()[k]; cl[mm] = df.close.to_numpy()[k]; vo[mm] = df.volume.to_numpy()[k]
    return op, hi, lo, cl, vo


def main(day: str) -> int:
    ok, why = is_trading_day(day)
    if not ok:
        print(f"{day}: {why}"); return 0
    p = pull_1m(day)
    if p is None:
        return 75
    op, hi, lo, cl, vo = load_1m_arrays(p)

    # Read straddle & atr20 from ledger if logged today, else compute from recorder/archive
    led = DIR / "ledger.csv"
    mine = next((x for x in csv.DictReader(led.open()) if x["date"] == day), None) if led.exists() else None
    strad = float(mine["straddle"]) if (mine and mine.get("straddle") not in ("", None)) else R.read_recorded_straddle_0935(day)[0]
    atr20 = float(mine["atr20"]) if (mine and mine.get("atr20") not in ("", None)) else local_fallback_atr20(day)[0]

    r = R.run_day_1m(op, hi, lo, cl, vo, straddle=strad, atr20=atr20)
    row = dict(
        date=day,
        db_signal_time=r["decision"]["time"][:5] if r["side"] else "",
        db_side=int(r["side"]),
        db_pnl_pt=r.get("pnl_pt", 0) if r["side"] else 0,
        db_usd=round(r.get("pnl_pt", 0) * 50, 2) if r["side"] else 0,
    )

    bp = DIR / f"bars_{day}.csv"
    if bp.exists():
        b = pd.read_csv(bp)
        if len(b):
            b["m"] = b.sec // 60
            bm = b.groupby("m").agg(close=("close", "last"), volume=("volume", "sum"))
            db_df = pd.DataFrame(dict(close_db=cl, volume_db=vo), index=np.arange(R.N_RTH_MIN)).dropna()
            both = bm.join(db_df, how="inner")
            if len(both) and both.volume_db.sum() > 0:
                row["db_vol_ratio"] = round(float(both.volume.sum() / both.volume_db.sum()), 4)
                row["db_close_match_pct"] = round(100 * float((np.abs(both.close - both.close_db) <= 0.25).mean()), 1)

    if mine and mine.get("signal_time") is not None:
        row["db_same_trade"] = (mine.get("signal_time", "") == row["db_signal_time"] and str(mine.get("side", "0")) == str(row["db_side"]))

    DIR.mkdir(parents=True, exist_ok=True)
    write_ledger(row)
    print(day, row)
    return 0


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else pd.Timestamp.now(tz=ET).strftime("%Y-%m-%d")
    sys.exit(main(d))
