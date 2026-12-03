"""Build clean, aligned, strictly causal multi-asset panels in cache/ using 108 workers on compute.slice."""
from __future__ import annotations

import glob
import json
import os
import pickle
import time
from datetime import date
from multiprocessing import Pool
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "research_out" / "gemini_second_opinion_20261203"
CACHE = OUT_DIR / "cache"

DBN_BARS = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars")
IEX_5M = Path("/srv/SND500/Tiingo_extra/iex_5min")
IEX_1M = Path("/srv/SND500/Tiingo_extra/iex_1min")
CBOE_DIR = Path("/srv/ticks2tb/external_free/cboe/indices")
TICKFEAT = Path("/srv/ticks2tb/tickfeat/v1")
IBKR_DIR = ROOT / "data" / "ES_1m_ibkr"


def _compute_value_area(hi: np.ndarray, lo: np.ndarray, vol: np.ndarray, bin_w: float = 0.5) -> tuple[float, float, float]:
    """Compute exact Market Profile 70% Value Area (POC, VAL, VAH) from RTH 1-min bars."""
    valid = np.isfinite(hi) & np.isfinite(lo) & np.isfinite(vol) & (vol > 0)
    if valid.sum() < 10:
        return np.nan, np.nan, np.nan
    h, l, v = hi[valid], lo[valid], vol[valid]
    lo_min = np.floor(l.min() / bin_w) * bin_w
    hi_max = np.ceil(h.max() / bin_w) * bin_w
    nbins = max(1, int(round((hi_max - lo_min) / bin_w)) + 1)
    prof = np.zeros(nbins, dtype=np.float64)
    for hh, ll, vv in zip(h, l, v):
        b0 = int(round((np.floor(ll / bin_w) * bin_w - lo_min) / bin_w))
        b1 = int(round((np.floor(hh / bin_w) * bin_w - lo_min) / bin_w))
        b0 = max(0, min(nbins - 1, b0))
        b1 = max(b0, min(nbins - 1, b1))
        prof[b0 : b1 + 1] += vv / (b1 - b0 + 1)
    tot = prof.sum()
    if tot <= 0:
        return np.nan, np.nan, np.nan
    poc_idx = int(np.argmax(prof))
    acc = prof[poc_idx]
    li, ri = poc_idx, poc_idx
    target = 0.70 * tot
    while acc < target and (li > 0 or ri < nbins - 1):
        up_v = prof[ri + 1] if ri + 1 < nbins else -1.0
        dn_v = prof[li - 1] if li - 1 >= 0 else -1.0
        if up_v >= dn_v:
            ri += 1
            acc += prof[ri]
        else:
            li -= 1
            acc += prof[li]
    poc = lo_min + (poc_idx + 0.5) * bin_w
    val = lo_min + li * bin_w
    vah = lo_min + (ri + 1) * bin_w
    return float(poc), float(val), float(vah)


def _load_one_dbn_day(dstr: str) -> dict | None:
    es_p = DBN_BARS / "ES" / f"{dstr}.csv.gz"
    if not es_p.exists():
        return None
    df = pd.read_csv(es_p)
    if len(df) == 0:
        return None
    ts = pd.to_datetime(df.ts_event, utc=True).dt.tz_convert("America/New_York")
    mins = (ts.dt.hour * 60 + ts.dt.minute - 480).to_numpy()  # 0 = 08:00 ET, 90 = 09:30 ET, 419 = 14:59 ET
    keep = (mins >= 0) & (mins < 420)
    mins = mins[keep]
    rth_cnt = int(((mins >= 90) & (mins < 420)).sum())
    if rth_cnt < 300:
        return None

    o = np.full(420, np.nan, dtype=np.float64)
    h = np.full(420, np.nan, dtype=np.float64)
    l = np.full(420, np.nan, dtype=np.float64)
    c = np.full(420, np.nan, dtype=np.float64)
    v = np.zeros(420, dtype=np.float64)
    inst = np.zeros(420, dtype=np.int64)

    o[mins] = df.open.to_numpy()[keep]
    h[mins] = df.high.to_numpy()[keep]
    l[mins] = df.low.to_numpy()[keep]
    c[mins] = df.close.to_numpy()[keep]
    v[mins] = df.volume.to_numpy()[keep]
    inst[mins] = df.instrument_id.to_numpy()[keep]

    rth_inst = inst[90:][inst[90:] > 0]
    main_inst = int(np.bincount(rth_inst).argmax()) if len(rth_inst) else 0
    poc, val, vah = _compute_value_area(h[90:], l[90:], v[90:], 0.5)

    cross = {}
    for sym in ("ZN", "CL", "GC"):
        sp = DBN_BARS / sym / f"{dstr}.csv.gz"
        sc = np.full(420, np.nan, dtype=np.float64)
        sinst = 0
        if sp.exists():
            sdf = pd.read_csv(sp)
            if len(sdf):
                sts = pd.to_datetime(sdf.ts_event, utc=True).dt.tz_convert("America/New_York")
                sm = (sts.dt.hour * 60 + sts.dt.minute - 480).to_numpy()
                sk = (sm >= 0) & (sm < 420)
                sc[sm[sk]] = sdf.close.to_numpy()[sk]
                si = sdf.instrument_id.to_numpy()[sk]
                if len(si):
                    sinst = int(si[-1])
        cross[sym] = (sc, sinst)

    return dict(
        date=dstr,
        open=o,
        high=h,
        low=l,
        close=c,
        vol=v,
        inst=main_inst,
        inst_open=int(inst[90]) if inst[90] > 0 else main_inst,
        inst_close=int(inst[419]) if inst[419] > 0 else main_inst,
        poc=poc,
        val=val,
        vah=vah,
        zn_close=cross["ZN"][0],
        zn_inst=cross["ZN"][1],
        cl_close=cross["CL"][0],
        cl_inst=cross["CL"][1],
        gc_close=cross["GC"][0],
        gc_inst=cross["GC"][1],
    )


def build_es_multi(ncpu: int) -> None:
    t0 = time.time()
    cal = xc.get_calendar("XNYS")
    days = [d.strftime("%Y%m%d") for d in cal.sessions_in_range("2010-06-07", "2026-11-10")]
    with Pool(ncpu) as pool:
        res = pool.map(_load_one_dbn_day, days, chunksize=8)
    valid = [r for r in res if r is not None]
    valid.sort(key=lambda x: x["date"])
    with open(CACHE / "es_multi.pkl", "wb") as f:
        pickle.dump(valid, f, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"[es_multi] {len(valid)} sessions ({valid[0]['date']}..{valid[-1]['date']}) in {time.time() - t0:.1f}s")


def _process_one_iex5m_ticker(tdir: str) -> dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """Return date -> (up15, dn15, vup15, vdn15) arrays of length 78 (5-min bins 09:30..15:55 ET) for liquid days."""
    p = IEX_5M / tdir
    files = sorted(p.glob("*.json"))
    if not files:
        return {}
    rows = []
    for fp in files:
        try:
            with open(fp) as f:
                data = json.load(f)
            if data:
                rows.extend(data)
        except Exception:
            continue
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    if "date" not in df or "close" not in df or "open" not in df:
        return {}
    ts = pd.to_datetime(df["date"], utc=True).dt.tz_convert("America/New_York")
    dstr = ts.dt.strftime("%Y%m%d").to_numpy()
    bidx = ((ts.dt.hour * 60 + ts.dt.minute - 570) // 5).to_numpy()
    keep = (bidx >= 0) & (bidx < 78)
    if not keep.any():
        return {}
    dstr = dstr[keep]
    bidx = bidx[keep]
    op = df["open"].to_numpy(dtype=np.float64)[keep]
    cl = df["close"].to_numpy(dtype=np.float64)[keep]
    vo = df["volume"].to_numpy(dtype=np.float64)[keep] if "volume" in df else np.ones_like(cl)

    # Group by day; apply strictly causal liquidity filter using PRIOR days' closes/volumes
    out = {}
    uniq_days, day_starts = np.unique(dstr, return_index=True)
    # Sort by date just in case files weren't strictly ordered
    order = np.argsort(dstr, kind="mergesort")
    dstr, bidx, op, cl, vo = dstr[order], bidx[order], op[order], cl[order], vo[order]
    uniq_days, idx_start, counts = np.unique(dstr, return_index=True, return_counts=True)

    hist_px = []
    hist_vol = []
    for d, s, cnt in zip(uniq_days, idx_start, counts):
        b_d = bidx[s : s + cnt]
        o_d = op[s : s + cnt]
        c_d = cl[s : s + cnt]
        v_d = vo[s : s + cnt]
        # Causal liquidity check: require >= 10 prior sessions with median price >= $5 and median daily bars >= 40
        is_liquid = False
        if len(hist_px) >= 10:
            med_px = float(np.median(hist_px[-20:]))
            med_bars = float(np.median(hist_vol[-20:]))
            if med_px >= 5.0 and med_bars >= 40:
                is_liquid = True
        hist_px.append(float(c_d[-1]))
        hist_vol.append(int(cnt))
        if not is_liquid:
            continue
        c_arr = np.full(78, np.nan)
        o_arr = np.full(78, np.nan)
        v_arr = np.zeros(78)
        c_arr[b_d] = c_d
        o_arr[b_d] = o_d
        v_arr[b_d] = v_d
        # Forward-fill missing 5m closes within the session only AFTER first trade of day
        valid_i = np.where(np.isfinite(c_arr))[0]
        if len(valid_i) < 30:
            continue
        for k in range(valid_i[0] + 1, 78):
            if not np.isfinite(c_arr[k]):
                c_arr[k] = c_arr[k - 1]
                o_arr[k] = c_arr[k - 1]
        # 15-min rolling move ending at bin k (covers bins k-2, k-1, k: 15 minutes closed at (k+1)*5 min!)
        # Specifically at bin k (which is [09:30+5k, 09:35+5k)), compare c_arr[k] vs o_arr[k-2] (or c_arr[k-3])
        ref = np.full(78, np.nan)
        ref[2:] = o_arr[:-2]
        diff = c_arr - ref
        v15 = np.zeros(78)
        v15[2:] = v_arr[2:] + v_arr[1:-1] + v_arr[:-2]
        up = (diff > 1e-6).astype(np.int16)
        dn = (diff < -1e-6).astype(np.int16)
        vup = np.where(diff > 1e-6, v15, 0.0)
        vdn = np.where(diff < -1e-6, v15, 0.0)
        out[d] = (up, dn, vup, vdn)
    return out


def _load_iex_1m_sym(sym: str) -> dict[str, dict]:
    p = IEX_1M / sym
    rows = []
    for fp in sorted(p.glob("*.json")):
        with open(fp) as f:
            rows.extend(json.load(f))
    df = pd.DataFrame(rows)
    ts = pd.to_datetime(df["date"], utc=True).dt.tz_convert("America/New_York")
    dstr = ts.dt.strftime("%Y%m%d").to_numpy()
    midx = (ts.dt.hour * 60 + ts.dt.minute - 570).to_numpy()
    keep = (midx >= 0) & (midx < 390)
    dstr, midx = dstr[keep], midx[keep]
    op = df["open"].to_numpy(dtype=np.float64)[keep]
    hi = df["high"].to_numpy(dtype=np.float64)[keep]
    lo = df["low"].to_numpy(dtype=np.float64)[keep]
    cl = df["close"].to_numpy(dtype=np.float64)[keep]
    vo = df["volume"].to_numpy(dtype=np.float64)[keep]
    order = np.argsort(dstr, kind="mergesort")
    dstr, midx, op, hi, lo, cl, vo = dstr[order], midx[order], op[order], hi[order], lo[order], cl[order], vo[order]
    uniq, starts, cnts = np.unique(dstr, return_index=True, return_counts=True)
    out = {}
    for d, s, cnt in zip(uniq, starts, cnts):
        if cnt < 350:
            continue
        m_d = midx[s : s + cnt]
        o_a = np.full(390, np.nan); h_a = np.full(390, np.nan); l_a = np.full(390, np.nan); c_a = np.full(390, np.nan); v_a = np.zeros(390)
        o_a[m_d] = op[s : s + cnt]; h_a[m_d] = hi[s : s + cnt]; l_a[m_d] = lo[s : s + cnt]; c_a[m_d] = cl[s : s + cnt]; v_a[m_d] = vo[s : s + cnt]
        out[d] = dict(open=o_a, high=h_a, low=l_a, close=c_a, vol=v_a)
    return out


def build_iex(ncpu: int) -> None:
    t0 = time.time()
    tdirs = sorted([d.name for d in IEX_5M.iterdir() if d.is_dir()])
    agg: dict[str, list] = {}
    with Pool(ncpu) as pool:
        for part in pool.imap_unordered(_process_one_iex5m_ticker, tdirs, chunksize=8):
            for d, (up, dn, vup, vdn) in part.items():
                if d not in agg:
                    agg[d] = [up.astype(np.int32), dn.astype(np.int32), vup.copy(), vdn.copy()]
                else:
                    a = agg[d]
                    a[0] += up
                    a[1] += dn
                    a[2] += vup
                    a[3] += vdn
    breadth = {d: dict(up=v[0], dn=v[1], vup=v[2], vdn=v[3]) for d, v in sorted(agg.items())}
    with open(CACHE / "iex_breadth.pkl", "wb") as f:
        pickle.dump(breadth, f, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"[iex_breadth] {len(breadth)} sessions across {len(tdirs)} stocks in {time.time() - t0:.1f}s")

    t1 = time.time()
    with Pool(min(ncpu, 4)) as pool:
        syms = ["SPY", "QQQ", "IWM"]
        res = pool.map(_load_iex_1m_sym, syms)
    iex1m = dict(zip(syms, res))
    with open(CACHE / "iex_1m.pkl", "wb") as f:
        pickle.dump(iex1m, f, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"[iex_1m] SPY={len(iex1m['SPY'])}, QQQ={len(iex1m['QQQ'])}, IWM={len(iex1m['IWM'])} in {time.time() - t1:.1f}s")


def _load_one_spxw(dstr: str) -> tuple[str, dict] | None:
    cs_p = TICKFEAT / "chain_surface" / f"{dstr}.npz"
    ofi_p = TICKFEAT / "ofi" / f"{dstr}.npz"
    if not cs_p.exists() or not ofi_p.exists():
        return None
    cs = np.load(cs_p)
    t_sec = cs["t_sec"]
    # 09:35:00 ET = s = 300. Strictly causal: grid label <= 300
    idx300 = np.searchsorted(t_sec, 300, side="right") - 1
    if idx300 < 0:
        return None
    # Use last finite straddle in [60..300]
    st_slice = cs["straddle"][: idx300 + 1]
    iv_slice = cs["atm_iv"][: idx300 + 1]
    fin = np.where(np.isfinite(st_slice))[0]
    if not len(fin):
        return None
    strad_0935 = float(st_slice[fin[-1]])
    iv_0935 = float(iv_slice[fin[-1]]) if np.isfinite(iv_slice[fin[-1]]) else np.nan

    ofi = np.load(ofi_p)
    ofi5 = ofi["ofi_atm_5s"]  # 4680 bins of 5s covering 09:30..16:00 (390 * 12 = 4680)
    if len(ofi5) >= 4680:
        ofi_1m = ofi5[:4680].reshape(390, 12).sum(axis=1).astype(np.float64)
    else:
        pad = np.zeros(4680, dtype=np.float64)
        pad[: len(ofi5)] = ofi5
        ofi_1m = pad.reshape(390, 12).sum(axis=1)
    return dstr, dict(strad_0935=strad_0935, iv_0935=iv_0935, ofi_1m=ofi_1m)


def build_cboe_spxw_ibkr(ncpu: int) -> None:
    t0 = time.time()
    cboe = {}
    for fn, col in [("VIX", "CLOSE"), ("VIX9D", "CLOSE"), ("VIX3M", "CLOSE"), ("VVIX", "VVIX"), ("COR1M", "CLOSE"), ("SKEW", "SKEW")]:
        fp = CBOE_DIR / f"{fn}_History.csv"
        if fp.exists():
            df = pd.read_csv(fp)
            dates = pd.to_datetime(df["DATE"], format="%m/%d/%Y").dt.strftime("%Y%m%d")
            vals = pd.to_numeric(df[col], errors="coerce")
            s = pd.Series(vals.to_numpy(), index=dates.to_numpy()).dropna()
            s = s[~s.index.duplicated(keep="last")].sort_index()
            cboe[fn] = s

    # SPXW panels
    spxw_days = sorted([p.stem for p in (TICKFEAT / "chain_surface").glob("*.npz")])
    with Pool(ncpu) as pool:
        spxw_res = pool.map(_load_one_spxw, spxw_days, chunksize=16)
    spxw = {r[0]: r[1] for r in spxw_res if r is not None}

    # IBKR 24h ES (reuse exact front_name logic from onc/ibkr_fetch.py read-only)
    import sys
    sys.path.insert(0, str(ROOT))
    from onc.pilot import load_contract_sessions, front_name, mins

    cs = load_contract_sessions()
    days = sorted({d for _, d in cs})
    ibkr = {}
    for i, d in enumerate(days):
        fn = front_name(d)
        if (fn, d) not in cs:
            continue
        b = mins(cs[(fn, d)], d)
        # RTH is minute-of-session 930..1319 (since 0 = 18:00 prior day -> 18:00+15h30m = 930 = 09:30 ET; 1319 = 15:59 ET)
        rth = b.loc[930:1319]
        if len(rth) < 380:
            continue
        prev_c = np.nan
        if i > 0 and (fn, days[i - 1]) in cs:
            pb = mins(cs[(fn, days[i - 1])], days[i - 1])
            if 1319 in pb.index:
                prev_c = float(pb.close.loc[1319])
        idx = rth.index.to_numpy() - 930
        o_a = np.full(390, np.nan); h_a = np.full(390, np.nan); l_a = np.full(390, np.nan); c_a = np.full(390, np.nan); v_a = np.zeros(390)
        o_a[idx] = rth.open.to_numpy(); h_a[idx] = rth.high.to_numpy(); l_a[idx] = rth.low.to_numpy()
        c_a[idx] = rth.close.to_numpy(); v_a[idx] = rth.volume.to_numpy()
        ibkr[d.strftime("%Y%m%d")] = dict(open=o_a, high=h_a, low=l_a, close=c_a, vol=v_a, prev_c=prev_c, contract=fn)

    with open(CACHE / "cboe_spxw_ibkr.pkl", "wb") as f:
        pickle.dump(dict(cboe=cboe, spxw=spxw, ibkr=ibkr), f, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"[cboe_spxw_ibkr] cboe={len(cboe)}, spxw={len(spxw)}, ibkr={len(ibkr)} in {time.time() - t0:.1f}s")


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    ncpu = len(os.sched_getaffinity(0))
    print(f"Building panels with {ncpu} worker CPUs...")
    build_es_multi(ncpu)
    build_iex(ncpu)
    build_cboe_spxw_ibkr(ncpu)
    print("All panels cached cleanly.")


if __name__ == "__main__":
    main()
