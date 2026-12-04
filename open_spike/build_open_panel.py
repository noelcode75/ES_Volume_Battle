"""Build fast, read-only opening-bell panels (09:25..09:36 ET) across ES_1s, IBKR_1m, SPXW book1s, SPY tape, and ES_trades."""
from __future__ import annotations

import glob
import gzip
import json
import os
import pickle
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "research_out" / "open_spike_5m_20261203"
CACHE = OUT_DIR / "cache"

ES1S_DIR = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_1s")
FWD1S_DIR = ROOT / "data" / "ES_1s_forward"
ESTRADES_DIR = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_trades")
TICKFEAT = Path("/srv/ticks2tb/tickfeat/v1")
SPY_TAPE_DIR = Path("/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/tape/SPY")


def _load_one_es1s(p_str: str) -> tuple[str, dict] | None:
    p = Path(p_str)
    dstr = p.name.split(".")[0]
    if not (len(dstr) == 8 and dstr.isdigit()):
        return None
    try:
        df = pd.read_csv(p, usecols=["ts_event", "open", "high", "low", "close", "volume"])
    except Exception:
        return None
    if len(df) < 100:
        return None
    ts = pd.to_datetime(df.ts_event, utc=True).dt.tz_convert("America/New_York")
    sec = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
    keep = (sec >= 0) & (sec < 360)
    if keep.sum() < 60:
        return None
    s = sec[keep]
    op = np.full(360, np.nan, dtype=np.float32)
    hi = np.full(360, np.nan, dtype=np.float32)
    lo = np.full(360, np.nan, dtype=np.float32)
    cl = np.full(360, np.nan, dtype=np.float32)
    vo = np.zeros(360, dtype=np.float32)

    # In case multiple rows map to same second, aggregate properly in chronological order
    df_k = df.iloc[np.where(keep)[0]].copy()
    df_k["sec"] = s
    if df_k["sec"].duplicated().any():
        g = df_k.groupby("sec", sort=True)
        idx = g.size().index.to_numpy()
        op[idx] = g["open"].first().to_numpy(dtype=np.float32)
        hi[idx] = g["high"].max().to_numpy(dtype=np.float32)
        lo[idx] = g["low"].min().to_numpy(dtype=np.float32)
        cl[idx] = g["close"].last().to_numpy(dtype=np.float32)
        vo[idx] = g["volume"].sum().to_numpy(dtype=np.float32)
    else:
        op[s] = df_k["open"].to_numpy(dtype=np.float32)
        hi[s] = df_k["high"].to_numpy(dtype=np.float32)
        lo[s] = df_k["low"].to_numpy(dtype=np.float32)
        cl[s] = df_k["close"].to_numpy(dtype=np.float32)
        vo[s] = df_k["volume"].to_numpy(dtype=np.float32)

    return dstr, dict(open=op, high=hi, low=lo, close=cl, vol=vo)


def _load_one_spxw_open(dstr: str) -> tuple[str, dict] | None:
    sp_p = TICKFEAT / "spot" / f"{dstr}.npz"
    bk_p = TICKFEAT / "book1s" / f"{dstr}.npz"
    of_p = TICKFEAT / "ofi" / f"{dstr}.npz"
    if not (sp_p.exists() and bk_p.exists()):
        return None
    sp = np.load(sp_p)
    spot = sp["spot"][:301].astype(np.float32)
    age = sp["age_ms"][:301].astype(np.int32)
    valid_s = np.where(np.isfinite(spot) & (age >= 0))[0]
    if not len(valid_s):
        return None
    s_first = int(valid_s[0])

    bk = np.load(bk_p)
    K = bk["K"].astype(np.float32)
    # Causal ATM strike at s_ref = max(s_first, 5) (or s_first if <= 5, and also at s_ent=5 if spot[5] finite)
    s_ref = 5 if (len(spot) > 5 and np.isfinite(spot[5])) else s_first
    if s_ref > 30:
        return None
    k_idx = int(np.argmin(np.abs(K - spot[s_ref])))
    K_atm = float(K[k_idx])

    cb = bk["call_bid"][:301, k_idx].astype(np.float32)
    ca = bk["call_ask"][:301, k_idx].astype(np.float32)
    pb = bk["put_bid"][:301, k_idx].astype(np.float32)
    pa = bk["put_ask"][:301, k_idx].astype(np.float32)

    ofi_1s = None
    if of_p.exists():
        of = np.load(of_p)
        ofi_1s = of["ofi_atm_1s"][:301].astype(np.float32)

    return dstr, dict(
        spot=spot,
        age_ms=age,
        s_first=s_first,
        s_ref=s_ref,
        K_atm=K_atm,
        call_bid=cb,
        call_ask=ca,
        put_bid=pb,
        put_ask=pa,
        ofi_1s=ofi_1s,
    )


def _load_one_estrades(p_str: str) -> tuple[str, dict] | None:
    p = Path(p_str)
    dstr = p.name.split(".")[0]
    df = pd.read_csv(p, usecols=["ts_event", "side", "price", "size"])
    if not len(df):
        return None
    ts = pd.to_datetime(df.ts_event, utc=True).dt.tz_convert("America/New_York")
    sec = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
    keep = (sec >= 0) & (sec < 301)
    if not keep.any():
        return None
    s = sec[keep]
    side = df["side"].to_numpy()[keep]
    sz = df["size"].to_numpy(dtype=np.float64)[keep]
    buy_v = np.zeros(301, dtype=np.float32)
    sell_v = np.zeros(301, dtype=np.float32)
    np.add.at(buy_v, s[side == "B"], sz[side == "B"])
    np.add.at(sell_v, s[side == "A"], sz[side == "A"])
    return dstr, dict(buy_vol=buy_v, sell_vol=sell_v)


def _load_one_spy_tape(d_dir: str) -> tuple[str, dict] | None:
    p = Path(d_dir) / "quotes.jsonl.gz"
    dstr = Path(d_dir).name
    if not p.exists():
        return None
    # Read only quotes up to 09:35:05 ET
    rows = []
    try:
        with gzip.open(p, "rt") as f:
            for line in f:
                r = json.loads(line)
                ts = pd.Timestamp(r["ts"]).tz_convert("America/New_York")
                sec = (ts.hour * 3600 + ts.minute * 60 + ts.second + ts.microsecond * 1e-6) - 34200.0
                if sec > 305.0:
                    break
                if sec >= -60.0 and r.get("b") and r.get("a") and r["a"] >= r["b"] > 0:
                    rows.append((sec, float(r["b"]), float(r["a"])))
    except Exception:
        return None
    if not rows:
        return None
    arr = np.array(rows, dtype=np.float64)
    # Sample last quote <= s for s in [0.5, 1, 2, 3, 5, 10, 30, 60, 300]
    snaps = {}
    for st in (0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 30.0, 60.0, 300.0):
        idx = np.searchsorted(arr[:, 0], st, side="right") - 1
        if idx >= 0:
            b, a = arr[idx, 1], arr[idx, 2]
            snaps[st] = (b, a, a - b, (a - b) / (0.5 * (a + b)) * 1e4)
    return dstr, dict(first_sec=float(arr[0, 0]), snaps=snaps)


def build_ibkr_1m_open() -> dict[str, dict]:
    from onc.pilot import front_name, load_contract_sessions, mins

    cs = load_contract_sessions()
    days = sorted({d for _, d in cs})
    out = {}
    for i, d in enumerate(days):
        fn = front_name(d)
        if (fn, d) not in cs:
            continue
        b = mins(cs[(fn, d)], d)
        # Session minute 930 = 09:30 ET; 870..940 = 08:30..09:40 ET (71 mins)
        win = b.loc[870:940]
        if 929 not in win.index or 930 not in win.index:
            continue
        idx = win.index.to_numpy() - 870
        n = 71
        op = np.full(n, np.nan); hi = np.full(n, np.nan); lo = np.full(n, np.nan); cl = np.full(n, np.nan)
        vo = np.zeros(n); wp = np.full(n, np.nan); ct = np.zeros(n)
        op[idx] = win.open.to_numpy(); hi[idx] = win.high.to_numpy(); lo[idx] = win.low.to_numpy(); cl[idx] = win.close.to_numpy()
        vo[idx] = win.volume.to_numpy()
        if "wap" in win.columns:
            wp[idx] = win.wap.to_numpy()
        if "count" in win.columns:
            ct[idx] = win["count"].to_numpy()
        prev_c = np.nan
        if i > 0 and (fn, days[i - 1]) in cs:
            pb = mins(cs[(fn, days[i - 1])], days[i - 1])
            if 1319 in pb.index:
                prev_c = float(pb.close.loc[1319])
        out[d.strftime("%Y%m%d")] = dict(open=op, high=hi, low=lo, close=cl, vol=vo, wap=wp, count=ct, prev_c=prev_c)
    return out


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    ncpu = max(1, min(64, len(os.sched_getaffinity(0))))
    t0 = time.time()
    print(f"[open_panel] Building with {ncpu} workers...")

    es1s_files = sorted(glob.glob(str(ES1S_DIR / "*.csv.gz"))) + sorted(glob.glob(str(FWD1S_DIR / "*.csv.gz")))
    with Pool(ncpu) as pool:
        r1 = pool.map(_load_one_es1s, es1s_files, chunksize=16)
    es_1s = {k: v for r in r1 if r is not None for k, v in [r]}
    print(f"  es_1s: {len(es_1s)} sessions ({min(es_1s)}..{max(es_1s)}) in {time.time() - t0:.1f}s")

    t1 = time.time()
    spxw_days = sorted([p.stem for p in (TICKFEAT / "spot").glob("*.npz")])
    with Pool(ncpu) as pool:
        r2 = pool.map(_load_one_spxw_open, spxw_days, chunksize=16)
    spxw_open = {k: v for r in r2 if r is not None for k, v in [r]}
    print(f"  spxw_open: {len(spxw_open)} sessions in {time.time() - t1:.1f}s")

    t2 = time.time()
    tr_files = sorted(glob.glob(str(ESTRADES_DIR / "*.csv.gz")))
    with Pool(min(ncpu, 29)) as pool:
        r3 = pool.map(_load_one_estrades, tr_files)
    es_trades = {k: v for r in r3 if r is not None for k, v in [r]}
    print(f"  es_trades: {len(es_trades)} sessions in {time.time() - t2:.1f}s")

    t3 = time.time()
    tape_dirs = sorted([str(p) for p in SPY_TAPE_DIR.iterdir() if p.is_dir()]) if SPY_TAPE_DIR.exists() else []
    with Pool(min(ncpu, 32)) as pool:
        r4 = pool.map(_load_one_spy_tape, tape_dirs, chunksize=4)
    spy_tape = {k: v for r in r4 if r is not None for k, v in [r]}
    print(f"  spy_tape: {len(spy_tape)} sessions in {time.time() - t3:.1f}s")

    t4 = time.time()
    ibkr_1m = build_ibkr_1m_open()
    print(f"  ibkr_1m_open: {len(ibkr_1m)} sessions in {time.time() - t4:.1f}s")

    with open(CACHE / "open_panel.pkl", "wb") as f:
        pickle.dump(
            dict(es_1s=es_1s, spxw_open=spxw_open, es_trades=es_trades, spy_tape=spy_tape, ibkr_1m=ibkr_1m),
            f,
            protocol=pickle.HIGHEST_PROTOCOL,
        )
    print(f"[open_panel] Saved cleanly in {time.time() - t0:.1f}s total.")


if __name__ == "__main__":
    main()
