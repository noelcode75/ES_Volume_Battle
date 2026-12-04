"""ES-only band study (RULES.md, SHA-256 in RULES.sha256). Read-only use of bot.rule and bot.backtest loaders.

   cd /home/noel/repos/ES_Volume_Battle && .venv/bin/python -m research_out.es_only_band_20261204.study
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bot import rule as R  # noqa: E402
from bot.backtest import _load_dbn_1m, _load_tickfeat_straddle, stats  # noqa: E402

OUT = Path(__file__).resolve().parent
USD = 50.0
SEED = 20261204


def trade(op, hi, lo, cl, vo, band, atr):
    r = R.run_day_1m(op, hi, lo, cl, vo, straddle=band / R.BRK_MULT, atr20=atr)
    if not r["side"]:
        return None
    return dict(time=r["decision"]["time"][:5], side=int(r["side"]), pnl_pt=float(r["pnl_pt"]), atr=atr)


def daily(days, tr):
    return pd.Series({d: (tr[d]["pnl_pt"] * USD if tr.get(d) else 0.0) for d in days})


def yearly(days, tr):
    p = daily(days, tr)
    rows = []
    for y, g in p.groupby(p.index.str[:4]):
        c = g.cumsum()
        t = [tr[d] for d in g.index if tr.get(d)]
        rows.append(dict(year=y, pnl=round(float(g.sum())), trades=len(t),
                         win=round(100 * np.mean([x["pnl_pt"] > 0 for x in t]), 1) if t else 0.0,
                         maxDD=round(float((c - c.cummax().clip(lower=0)).min())),
                         pt_per_atr=round(float(sum(x["pnl_pt"] / x["atr"] for x in t)), 3)))
    return rows


def block_boot_lo(diff: np.ndarray, block=5, n=10_000, seed=SEED):
    rng = np.random.default_rng(seed)
    T = len(diff); nb = int(np.ceil(T / block))
    starts = rng.integers(0, T - block + 1, size=(n, nb))
    idx = (starts[:, :, None] + np.arange(block)).reshape(n, -1)[:, :T]
    means = diff[idx].mean(axis=1)
    return float(np.percentile(means, 5)), float(np.percentile(means, 95)), float(diff.mean())


def main():
    cal = xc.get_calendar("XNYS")
    all_days = [d.strftime("%Y%m%d") for d in cal.sessions_in_range("2010-06-01", "2026-11-10")]
    ncpu = min(32, len(os.sched_getaffinity(0)))
    with mp.get_context("fork").Pool(ncpu) as pool:
        loaded = [x for x in pool.map(_load_dbn_1m, all_days, chunksize=16) if x is not None]
        p1_names = [x[0] for x in loaded if x[0] >= "20200601"]
        strads = dict(zip(p1_names, pool.map(_load_tickfeat_straddle, p1_names, chunksize=16)))
    ranges = [float(np.nanmax(hi) - np.nanmin(lo)) for _, _, hi, lo, _, _ in loaded]
    atrs = {x[0]: float(np.mean(ranges[i - 20:i])) for i, x in enumerate(loaded) if i >= 20}

    # A2 calibration: 2020-06-01 .. 2022-12-30 only
    cal_ratios = [strads[d] / atrs[d] for d in p1_names if d <= "20221230" and strads.get(d) and d in atrs]
    k_star = round(R.BRK_MULT * float(np.median(cal_ratios)), 2)
    print(f"A2 calibration: n={len(cal_ratios)} median straddle/ATR20={np.median(cal_ratios):.4f} -> k*={k_star}")

    arms = {"S0": {}, "A1": {}, "A2": {}}
    p1, p3 = [], []
    for dstr, op, hi, lo, cl, vo in loaded:
        if dstr not in atrs:
            continue
        atr = atrs[dstr]
        if dstr >= "20200601":
            p1.append(dstr)
            st = strads.get(dstr)
            arms["S0"][dstr] = trade(op, hi, lo, cl, vo, R.BRK_MULT * st, atr) if st else None
        else:
            p3.append(dstr)
        arms["A1"][dstr] = trade(op, hi, lo, cl, vo, 0.35 * atr, atr)
        arms["A2"][dstr] = trade(op, hi, lo, cl, vo, k_star * atr, atr)

    # P2 fresh sessions on IBKR bars (same loader as bot/backtest.py)
    from onc.pilot import load_contract_sessions, front_name, mins
    cs = load_contract_sessions()
    ibl = []
    for d in sorted({d for _, d in cs}):
        fn = front_name(d)
        if (fn, d) not in cs:
            continue
        b = mins(cs[(fn, d)], d).loc[930:930 + R.N_RTH_MIN - 1]
        if len(b) < 300:
            continue
        ix = b.index.to_numpy() - 930
        a = [np.full(R.N_RTH_MIN, np.nan) for _ in range(4)] + [np.zeros(R.N_RTH_MIN)]
        for arr, col in zip(a, ("open", "high", "low", "close", "volume")):
            arr[ix] = b[col].to_numpy()
        ibl.append((d.strftime("%Y%m%d"), *a))
    ibr = [float(np.nanmax(h) - np.nanmin(l)) for _, _, h, l, _, _ in ibl]
    p2, fresh = [], {"S0": {}, "A1": {}, "A2": {}}
    for i, (dstr, op, hi, lo, cl, vo) in enumerate(ibl):
        if i < 20 or not ("20261112" <= dstr <= "20261202"):
            continue
        st, _ = R.read_recorded_straddle_0935(dstr)
        if st is None:
            continue
        atr = float(np.mean(ibr[i - 20:i]))
        p2.append(dstr)
        fresh["S0"][dstr] = trade(op, hi, lo, cl, vo, R.BRK_MULT * st, atr)
        fresh["A1"][dstr] = trade(op, hi, lo, cl, vo, 0.35 * atr, atr)
        fresh["A2"][dstr] = trade(op, hi, lo, cl, vo, k_star * atr, atr)

    s0 = daily(p1, arms["S0"])
    p1b = [d for d in p1 if d >= "20230101"]
    res = dict(rules_sha256=(OUT / "RULES.sha256").read_text().split()[0], k_star=k_star,
               calib_n=len(cal_ratios), calib_median_ratio=round(float(np.median(cal_ratios)), 4),
               P1={}, P1b={}, P2={}, P3={}, gates={}, yearly_P1={}, yearly_P3={}, agreement={})
    for k in arms:
        res["P1"][k] = stats(p1, arms[k], k)
        res["P1b"][k] = stats(p1b, arms[k], k)
        res["P2"][k] = stats(p2, fresh[k], k)
        res["yearly_P1"][k] = yearly(p1, arms[k])
    g6b_dd = res["P1"]["S0"]["max_dd"]
    for k in ("A1", "A2"):
        res["P3"][k] = stats(p3, arms[k], k)
        res["yearly_P3"][k] = yearly(p3, arms[k])
        lo, hi, mu = block_boot_lo((daily(p1, arms[k]) - s0).to_numpy())
        s = res["P1"][k]
        e1 = s["max_dd"] >= 1.15 * g6b_dd and s["worst_day"] >= -2000
        e2 = lo > -26.0
        e3 = int(s["years_positive"].split("/")[0]) >= 6
        p3y = res["yearly_P3"][k]
        res["gates"][k] = dict(E1_risk=e1, max_dd=s["max_dd"], dd_limit=round(1.15 * g6b_dd), worst_day=s["worst_day"],
                               E2_equiv=e2, diff_mean_usd_day=round(mu, 2), diff_ci90=[round(lo, 2), round(hi, 2)],
                               E3_years=e3, years_positive=s["years_positive"], PASS=bool(e1 and e2 and e3),
                               P3_net=res["P3"][k]["net"], P3_years_negative=sum(r["pnl"] < 0 for r in p3y), P3_years=len(p3y))
        both = [d for d in p1 if arms["S0"][d] or arms[k][d]]
        same = [d for d in both if arms["S0"][d] and arms[k][d] and arms["S0"][d]["side"] == arms[k][d]["side"]
                and arms["S0"][d]["time"] == arms[k][d]["time"]]
        res["agreement"][k] = dict(days_either_trades=len(both), same_time_and_side=len(same),
                                   pct=round(100 * len(same) / max(len(both), 1), 1))
    passing = [k for k in ("A1", "A2") if res["gates"][k]["PASS"]]
    res["verdict"] = ("SWITCH to " + min(passing, key=lambda k: -res["P1"][k]["max_dd"])) if passing else "KEEP G6B"
    (OUT / "results.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("k_star", "gates", "agreement", "verdict")}, indent=1))


if __name__ == "__main__":
    main()
