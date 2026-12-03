"""Run Forensic Diagnostics D1-D4 verifying structural distortions in prior VPB/ONC studies."""
from __future__ import annotations

import glob
import json
import os
import pickle
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "research_out" / "gemini_second_opinion_20261203"
CACHE = OUT_DIR / "cache"
ES_TRADES_DIR = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_trades")
DBN_ES_BARS = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars/ES")


def _d1_one_day(tpath: str) -> dict | None:
    dstr = os.path.basename(tpath)[:8]
    bpath = DBN_ES_BARS / f"{dstr}.csv.gz"
    if not bpath.exists():
        return None
    # Load 1m bars as in VPB A5/A6
    bdf = pd.read_csv(bpath)
    bts = pd.to_datetime(bdf.ts_event, utc=True).dt.tz_convert("America/New_York")
    bm = (bts.dt.hour * 60 + bts.dt.minute - 570).to_numpy()
    bk = (bm >= -1) & (bm <= 100)  # 09:29 .. 11:10
    bm, bop, bhi, blo, bcl, bvol = (
        bm[bk], bdf.open.to_numpy()[bk], bdf.high.to_numpy()[bk],
        bdf.low.to_numpy()[bk], bdf.close.to_numpy()[bk], bdf.volume.to_numpy()[bk].astype(float)
    )
    rth = bm >= 0
    if rth.sum() < 90:
        return None
    pre_c = bcl[~rth][-1] if (~rth).any() else None
    bm, bop, bhi, blo, bcl, bvol = bm[rth], bop[rth], bhi[rth], blo[rth], bcl[rth], bvol[rth]

    # Load true exchange prints
    tdf = pd.read_csv(tpath, usecols=["ts_event", "action", "side", "price", "size"])
    tdf = tdf[(tdf["action"] == "T") & (tdf["side"].isin(["A", "B"]))]
    if len(tdf) < 1000:
        return None
    tts = pd.to_datetime(tdf["ts_event"], utc=True).dt.tz_convert("America/New_York")
    tm = (tts.dt.hour * 60 + tts.dt.minute - 570).to_numpy()
    tk = (tm >= 0) & (tm < 100)
    tm = tm[tk]
    side_b = (tdf["side"].to_numpy()[tk] == "B")  # True = Buyer aggressor, False = Seller aggressor
    px = tdf["price"].to_numpy(dtype=np.float64)[tk]
    sz = tdf["size"].to_numpy(dtype=np.float64)[tk]

    # 1. Per-1m-bar comparison, especially wick/reversal bars
    sign_1m = np.zeros(len(bm))
    sg, prev = 0.0, pre_c
    for i, c in enumerate(bcl):
        if prev is not None:
            s = np.sign(c - prev)
            if s != 0:
                sg = s
        prev = c
        sign_1m[i] = sg

    bar_total, bar_wrong = 0, 0
    wick_total, wick_wrong = 0, 0
    for i, m in enumerate(bm):
        if m >= 100:
            continue
        mk = tm == m
        if not mk.any():
            continue
        tbull = sz[mk & side_b].sum()
        tbear = sz[mk & (~side_b)].sum()
        true_net = np.sign(tbull - tbear)
        if true_net == 0 or sign_1m[i] == 0:
            continue
        bar_total += 1
        wrong = int(sign_1m[i] != true_net)
        bar_wrong += wrong
        rng = bhi[i] - blo[i]
        body = abs(bcl[i] - bop[i])
        if rng >= 2.0 and (rng - body) >= 0.65 * rng:
            wick_total += 1
            wick_wrong += wrong

    # 2. 5-min x 1-pt battle level comparison at 10:00..11:05 (decisions 30,35,...,95)
    lo_all = min(float(blo.min()), float(px.min()))
    hi_all = max(float(bhi.max()), float(px.max()))
    off = int(np.floor(lo_all)) - 15
    nlev = int(np.ceil(hi_all)) - off + 15

    bull_1m = np.zeros((22, nlev)); bear_1m = np.zeros((22, nlev))
    for m, h, l, v, s in zip(bm, bhi, blo, bvol, sign_1m):
        if m >= 100 or v <= 0 or s == 0:
            continue
        ticks = np.arange(l, h + 0.001, 0.25)
        lev = np.floor(ticks + 1e-9).astype(int) - off
        np.add.at(bull_1m if s > 0 else bear_1m, (int(m // 5), lev), v / len(ticks))

    bull_tr = np.zeros((22, nlev)); bear_tr = np.zeros((22, nlev))
    b5 = (tm // 5).astype(int)
    lv = np.floor(px + 1e-9).astype(int) - off
    np.add.at(bull_tr, (b5[side_b], lv[side_b]), sz[side_b])
    np.add.at(bear_tr, (b5[~side_b], lv[~side_b]), sz[~side_b])

    decs = list(range(30, 100, 5))
    n_dec = 0
    flag_1m, flag_both, aggr_disagree = 0, 0, 0
    sc_pairs = []
    for t in decs:
        n = np.searchsorted(bm, t)
        if n == 0:
            continue
        p = bcl[n - 1]
        lo_s, hi_s = blo[:n].min(), bhi[:n].max()
        cand = np.arange(int(np.floor(lo_s)) - 2, int(np.floor(hi_s)) + 3)
        cand = cand[np.abs((cand + 0.5) - p) <= 8.0]
        if len(cand) < 3:
            continue
        b_end = t // 5
        bw1 = bull_1m[b_end - 6 : b_end, cand - off].sum(0)
        sw1 = bear_1m[b_end - 6 : b_end, cand - off].sum(0)
        bwt = bull_tr[b_end - 6 : b_end, cand - off].sum(0)
        swt = bear_tr[b_end - 6 : b_end, cand - off].sum(0)
        if bw1.mean() <= 0 or sw1.mean() <= 0 or bwt.mean() <= 0 or swt.mean() <= 0:
            continue
        sc1 = np.minimum(bw1 / bw1.mean(), sw1 / sw1.mean())
        sct = np.minimum(bwt / bwt.mean(), swt / swt.mean())
        i1 = int(np.argmax(sc1))
        it = int(np.argmax(sct))
        n_dec += 1
        sc_pairs.append((float(sc1[i1]), float(sct[it])))
        if sc1[i1] >= 3.0:
            flag_1m += 1
            if sct[it] >= 3.0:
                flag_both += 1
            ag1 = np.sign(bw1[i1] - sw1[i1])
            agt = np.sign(bwt[i1] - swt[i1])
            if ag1 != 0 and agt != 0 and ag1 != agt:
                aggr_disagree += 1

    return dict(
        date=dstr,
        bar_total=bar_total, bar_wrong=bar_wrong,
        wick_total=wick_total, wick_wrong=wick_wrong,
        n_dec=n_dec, flag_1m=flag_1m, flag_both=flag_both,
        aggr_disagree=aggr_disagree, sc_pairs=sc_pairs,
    )


def run_all() -> None:
    ncpu = len(os.sched_getaffinity(0))
    with open(CACHE / "es_multi.pkl", "rb") as f:
        es_multi = pickle.load(f)
    with open(CACHE / "iex_1m.pkl", "rb") as f:
        iex_1m = pickle.load(f)
    with open(CACHE / "cboe_spxw_ibkr.pkl", "rb") as f:
        aux = pickle.load(f)

    # ---------------- D1: ES_trades vs 1m tick-rule smearing ----------------
    tfiles = sorted(glob.glob(str(ES_TRADES_DIR / "*.csv.gz")))
    with Pool(min(ncpu, 29)) as pool:
        d1_rows = [r for r in pool.map(_d1_one_day, tfiles) if r is not None]
    bt = sum(r["bar_total"] for r in d1_rows)
    bw = sum(r["bar_wrong"] for r in d1_rows)
    wt = sum(r["wick_total"] for r in d1_rows)
    ww = sum(r["wick_wrong"] for r in d1_rows)
    f1 = sum(r["flag_1m"] for r in d1_rows)
    fb = sum(r["flag_both"] for r in d1_rows)
    ad = sum(r["aggr_disagree"] for r in d1_rows)
    pairs = np.array([p for r in d1_rows for p in r["sc_pairs"]])
    d1 = dict(
        sessions=len(d1_rows),
        all_1m_bars=bt,
        all_1m_wrong_side_pct=round(100.0 * bw / max(bt, 1), 2),
        wick_reversal_1m_bars=wt,
        wick_reversal_wrong_side_pct=round(100.0 * ww / max(wt, 1), 2),
        decisions_checked=sum(r["n_dec"] for r in d1_rows),
        score_corr_1m_vs_true=round(float(np.corrcoef(pairs[:, 0], pairs[:, 1])[0, 1]), 3) if len(pairs) else None,
        flagged_k3_by_1m=f1,
        confirmed_k3_by_true_prints=fb,
        false_battle_rate_pct=round(100.0 * (1.0 - fb / max(f1, 1)), 1),
        battle_level_aggressor_sign_error_pct=round(100.0 * ad / max(f1, 1), 1),
    )

    # ---------------- D2: Missing 15:00-15:59 ET hour analysis ----------------
    spy = iex_1m["SPY"]
    ibkr = aux["ibkr"]
    cboe_vix = aux["cboe"]["VIX"]
    cboe_v3m = aux["cboe"]["VIX3M"]

    # Check SPY vs IBKR ES 1m return correlation on overlap
    ov_corrs = []
    ib_last_hr_vol_share = []
    for d, ibd in ibkr.items():
        vtot = ibd["vol"].sum()
        if vtot > 0:
            ib_last_hr_vol_share.append(ibd["vol"][330:390].sum() / vtot)
        if d in spy:
            sc = spy[d]["close"]; ic = ibd["close"]
            ok = np.isfinite(sc[1:]) & np.isfinite(sc[:-1]) & np.isfinite(ic[1:]) & np.isfinite(ic[:-1])
            if ok.sum() > 300:
                sr = np.diff(np.log(sc))[ok]
                ir = np.diff(np.log(ic))[ok]
                ov_corrs.append(float(np.corrcoef(sr, ir)[0, 1]))

    spy_days = sorted(spy.keys())
    r_pre15, r_last1h, vix_back = [], [], []
    hr_rv = np.zeros(7)  # half-hours / hours
    for d in spy_days:
        sd = spy[d]
        o930, c1459, c1559 = sd["open"][0], sd["close"][329], sd["close"][389]
        if not (np.isfinite(o930) and np.isfinite(c1459) and np.isfinite(c1559)):
            continue
        r_pre15.append((c1459 - o930) / o930)
        r_last1h.append((c1559 - c1459) / c1459)
        pv = cboe_vix[cboe_vix.index < d]
        p3 = cboe_v3m[cboe_v3m.index < d]
        is_back = bool(len(pv) and len(p3) and (pv.iloc[-1] / p3.iloc[-1] >= 1.0))
        vix_back.append(is_back)

    r_pre15 = np.array(r_pre15); r_last1h = np.array(r_last1h); vix_back = np.array(vix_back)
    big_trend = np.abs(r_pre15) >= 0.01  # >= 1.0% move 09:30..14:59
    dir_last1h = np.sign(r_pre15) * r_last1h * 1e4  # in bps in direction of 09:30..14:59 move
    d2 = dict(
        spy_ibkr_es_1m_median_corr=round(float(np.median(ov_corrs)), 4),
        ibkr_es_1500_1559_volume_share_pct=round(100.0 * float(np.mean(ib_last_hr_vol_share)), 2),
        spy_sessions=len(r_pre15),
        corr_0930_1459_vs_1459_1559_all=round(float(np.corrcoef(r_pre15, r_last1h)[0, 1]), 4),
        corr_0930_1459_vs_1459_1559_backwardation=round(float(np.corrcoef(r_pre15[vix_back], r_last1h[vix_back])[0, 1]), 4),
        corr_0930_1459_vs_1459_1559_contango=round(float(np.corrcoef(r_pre15[~vix_back], r_last1h[~vix_back])[0, 1]), 4),
        big_trend_days_n=int(big_trend.sum()),
        big_trend_last_hour_continuation_bps=round(float(dir_last1h[big_trend].mean()), 2),
        big_trend_last_hour_t=round(float(dir_last1h[big_trend].mean() / (dir_last1h[big_trend].std(ddof=1) / np.sqrt(big_trend.sum()))), 2),
        big_trend_backwardation_continuation_bps=round(float(dir_last1h[big_trend & vix_back].mean()), 2),
    )

    # ---------------- D3: Nominal Index Level Scaling Distortion ----------------
    eras = [("2010-2013", "2010", "2013"), ("2014-2017", "2014", "2017"), ("2018-2021", "2018", "2021"), ("2022-2026", "2022", "2026")]
    d3_eras = {}
    rth_ranges = [float(np.nanmax(r["high"][90:]) - np.nanmin(r["low"][90:])) for r in es_multi]
    for label, y0, y1 in eras:
        pxs, atrs, stop6_15m = [], [], []
        for i, r in enumerate(es_multi):
            yr = r["date"][:4]
            if not (y0 <= yr <= y1) or i < 20:
                continue
            atr = float(np.mean(rth_ranges[i - 20 : i]))
            p10 = r["close"][119]  # 09:59 close (10:00 ET)
            if not np.isfinite(p10):
                continue
            pxs.append(p10)
            atrs.append(atr)
            # Check if 6-pt stop hit within 15 min (10:00..10:14 = indices 120..134)
            hi15 = np.nanmax(r["high"][120:135])
            lo15 = np.nanmin(r["low"][120:135])
            hit_l = lo15 <= p10 - 6.0
            hit_s = hi15 >= p10 + 6.0
            stop6_15m.append(0.5 * (float(hit_l) + float(hit_s)))
        med_p = float(np.median(pxs))
        med_atr = float(np.median(atrs))
        d3_eras[label] = dict(
            median_es_px=round(med_p, 1),
            median_atr20_pts=round(med_atr, 2),
            stop6_pct_of_px=round(100.0 * 6.0 / med_p, 3),
            stop6_pct_of_atr=round(100.0 * 6.0 / med_atr, 1),
            prob_6pt_stopped_in_15min_pct=round(100.0 * float(np.mean(stop6_15m)), 1),
            stop_025atr_1ES_risk_usd=round(0.25 * med_atr * 50.0, 0),
        )

    # ---------------- D4: Return Drift Decomposition (No Roll Contamination) ----------------
    r_on_pre8, r_8_930, r_930_1459 = [], [], []
    pts_930_1459 = []
    for i in range(1, len(es_multi)):
        cur, prv = es_multi[i], es_multi[i - 1]
        c_prev = prv["close"][419]
        o_800 = cur["open"][0]
        o_930 = cur["open"][90]
        c_1459 = cur["close"][419]
        if np.isfinite(o_930) and np.isfinite(c_1459):
            r_930_1459.append((c_1459 - o_930) / o_930)
            pts_930_1459.append(c_1459 - o_930)
        # Same contract check for overnight
        if cur["inst_open"] == prv["inst_close"] and cur["inst_open"] > 0:
            if np.isfinite(c_prev) and np.isfinite(o_800) and np.isfinite(o_930):
                r_on_pre8.append((o_800 - c_prev) / c_prev)
                r_8_930.append((o_930 - o_800) / o_800)

    def _seg_stat(arr):
        a = np.asarray(arr) * 1e4  # bps
        return dict(
            n=len(a),
            mean_bps=round(float(a.mean()), 2),
            ann_sharpe=round(float(a.mean() / a.std(ddof=1) * np.sqrt(252)), 2),
            t=round(float(a.mean() / (a.std(ddof=1) / np.sqrt(len(a)))), 2),
        )

    d4 = dict(
        es_2010_2026_1459_to_0800=_seg_stat(r_on_pre8),
        es_2010_2026_0800_to_0930=_seg_stat(r_8_930),
        es_2010_2026_0930_to_1459=_seg_stat(r_930_1459),
        es_2010_2026_0930_to_1459_mean_pts=round(float(np.mean(pts_930_1459)), 3),
        spy_2016_2026_0930_to_1459=_seg_stat(r_pre15),
        spy_2016_2026_1459_to_1559=_seg_stat(r_last1h),
    )

    out = dict(D1_tick_rule_smearing=d1, D2_missing_1500_1559_hour=d2, D3_nominal_scaling=d3_eras, D4_drift_decomposition=d4)
    with open(OUT_DIR / "diagnostics.json", "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    run_all()
