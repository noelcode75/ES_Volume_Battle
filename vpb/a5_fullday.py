"""VPB amendment A5: whole-day battle on owned ES 1-minute bars, k in {3,4,5,6,8} side by side, 2026 held back.

    .venv/bin/python vpb/a5_fullday.py --phase dev        # 2010-06 .. 2025-12, benchmarks, measurement check
    .venv/bin/python vpb/a5_fullday.py --phase holdout    # 2026, ONCE, k* read from the dev result
Rules: research_out/volprofile_battle_20261202/RULES.md, Amendment A5 (commit f0428af).
"""
from __future__ import annotations
import argparse
import glob
import json
import os
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
O = os.path.join(ROOT, "research_out/volprofile_battle_20261202")
BARS = "/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars/ES"
ES1S = "/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_1s"
KS = [3.0, 4.0, 5.0, 6.0, 8.0]
W, RANGE, STOP, TARGET, COST, STRESS = 30, 8, 6.0, 12.0, 0.35, 0.5
DECS = [30 + 5 * j for j in range(59)]          # minutes after 09:30: 10:00 .. 14:50
LAST = 329                                      # 14:59 bar
NB = W // 5
DRAWS = 2000
USD = 50.0


def load(path):
    d = pd.read_csv(path)
    ts = pd.to_datetime(d.ts_event, utc=True).dt.tz_convert("America/New_York")
    m = (ts.dt.hour * 60 + ts.dt.minute - 570).to_numpy()
    k = (m >= -1) & (m <= LAST)
    return m[k], d.high.to_numpy()[k], d.low.to_numpy()[k], d.close.to_numpy()[k], d.volume.to_numpy()[k].astype(float)


def session(path, check_1s=False):
    date = os.path.basename(path)[:8]
    m, hi, lo, cl, vol = load(path)
    rth = m >= 0
    if rth.sum() < 300:
        return None
    pre_c = cl[~rth][-1] if (~rth).any() else None
    m, hi, lo, cl, vol = m[rth], hi[rth], lo[rth], cl[rth], vol[rth]
    off = int(np.floor(lo.min())) - 12            # storage offset only (array sizing); logic below is causal
    nlev = int(np.ceil(hi.max())) - off + 12
    bull = np.zeros((LAST // 5 + 2, nlev)); bear = np.zeros_like(bull)
    sign, prev = 0.0, pre_c
    for mm, h, l, c, v in zip(m, hi, lo, cl, vol):
        if prev is not None:
            s = np.sign(c - prev)
            if s != 0:
                sign = s
        prev = c
        if v <= 0 or sign == 0:
            continue
        ticks = np.arange(l, h + 0.001, 0.25)
        lev = np.floor(ticks + 1e-9).astype(int) - off
        np.add.at(bull if sign > 0 else bear, (int(mm // 5), lev), v / len(ticks))
    nd = len(DECS)
    score = np.full(nd, np.nan); mom = np.zeros(nd); P = np.full(nd, np.nan); L = np.full(nd, np.nan); S = np.full(nd, np.nan)
    for j, t in enumerate(DECS):
        n = np.searchsorted(m, t)                 # bars with label < t are closed at t
        if n == 0 or n >= len(m):
            continue
        p = cl[n - 1]; P[j] = p
        k = np.searchsorted(m, t - W) - 1         # last bar with label < t - 30 (ends at or before t - 30)
        if k >= 0:
            mom[j] = np.sign(p - cl[k])
        lo_s, hi_s = lo[:n].min(), hi[:n].max()
        base = int(np.floor(lo_s)) - 2; nL = int(hi_s - base) + 3
        idx = np.arange(base, base + nL)
        cand = idx[np.abs(idx + 0.5 - p) <= RANGE]
        if len(cand) >= 3:
            b_end = t // 5
            bw = bull[b_end - NB:b_end, cand - off].sum(0); sw = bear[b_end - NB:b_end, cand - off].sum(0)
            mB, mS = bw.mean(), sw.mean()
            if mB > 0 and mS > 0:
                score[j] = float(np.minimum(bw / mB, sw / mS).max())
        h, l, c = hi[n:], lo[n:], cl[n:]
        for side, arr in ((1, L), (-1, S)):
            if side > 0:
                hs = np.where(l <= p - STOP)[0]; ht = np.where(h >= p + TARGET)[0]
            else:
                hs = np.where(h >= p + STOP)[0]; ht = np.where(l <= p - TARGET)[0]
            a = hs[0] if len(hs) else 10**9; b = ht[0] if len(ht) else 10**9
            g = side * (c[-1] - p) if a == b == 10**9 else (-STOP if a <= b else TARGET)
            arr[j] = g - COST
    out = dict(date=date, score=score, mom=mom, P=P, L=L, S=S)
    if check_1s:
        out["agree"] = agree_1s(date, score, mom)
    return out


def agree_1s(date, score1m, mom1m):
    """1-minute vs 1-second (bot.rule) battle score at the 10:00..11:05 decisions (report only)."""
    p = f"{ES1S}/{date}.csv.gz"
    if not os.path.exists(p):
        return None
    from bot.backtest import load as load1s
    from bot import rule as R
    sec, hi, lo, cl, vol = load1s(p)
    if len(cl) < 3000:
        return None
    d = R.Day("sofar"); n = 0; rows = []
    for j1 in range(3, 17):                      # 1-second decisions 10:00 .. 11:05
        s_t = R.dec_sec(j1)
        while n < len(sec) and sec[n] < s_t:
            d.add(int(sec[n]), hi[n], lo[n], cl[n], vol[n]); n += 1
        r = d.decide(j1)
        jm = j1 - 3                              # the same clock time in the 1-minute grid
        rows.append((r["score"] if r["score"] is not None else np.nan, r["mom"], score1m[jm], mom1m[jm]))
    return rows


def stats(pnl: dict, days: list) -> dict:
    """pnl: date -> pt (one trade a day, after cost) for traded days."""
    p = pd.Series({d: pnl.get(d, 0.0) for d in days})
    t = np.array([pnl[d] for d in days if d in pnl])
    if len(t) < 2:
        return dict(trades=len(t))
    cum = p.cumsum() * USD
    yrs = len(days) / 252
    by_y = p.groupby(p.index.str[:4]).sum()
    return dict(trades=len(t), trades_per_year=round(len(t) / yrs, 1), pt_per_trade=round(float(t.mean()), 3),
                t=round(float(t.mean() / t.std(ddof=1) * np.sqrt(len(t))), 2), win_pct=round(100 * float((t > 0).mean()), 1),
                usd_per_year=round(float(t.sum() * USD / yrs)), max_dd_usd=round(float((cum - cum.cummax().clip(lower=0)).min())),
                worst_day_usd=round(float(t.min() * USD)), years_positive=f"{int((by_y > 0).sum())}/{len(by_y)}",
                by_year={y: round(float(v * USD)) for y, v in by_y.items()})


def first_signals(res, k):
    """date -> (j, side) of the first decision with score >= k and momentum != 0."""
    out = {}
    for r in res:
        ok = np.where((r["score"] >= k) & (r["mom"] != 0) & np.isfinite(r["L"]))[0]
        if len(ok):
            j = int(ok[0]); out[r["date"]] = (j, int(r["mom"][j]))
    return out


def pnl_of(res_by_date, sig, extra_cost=0.0):
    return {d: (res_by_date[d]["L"][j] if s > 0 else res_by_date[d]["S"][j]) - extra_cost for d, (j, s) in sig.items()}


def tstat(x):
    x = np.asarray(x)
    return x.mean() / x.std(ddof=1) * np.sqrt(len(x)) if len(x) > 1 else np.nan


def run(paths, check):
    ncpu = len(os.sched_getaffinity(0))
    with Pool(ncpu) as pool:
        res = pool.starmap(session, [(p, check) for p in paths], chunksize=4)
    return sorted([r for r in res if r], key=lambda r: r["date"])


def sessions(lo, hi):
    import exchange_calendars as xc
    days = set(xc.get_calendar("XNYS").sessions_in_range(lo, hi).strftime("%Y%m%d"))
    return [p for p in sorted(glob.glob(BARS + "/*.csv.gz")) if os.path.basename(p)[:8] in days]


def phase_dev():
    paths = sessions("2010-06-07", "2025-12-31")
    res = run(paths, check=True)
    byd = {r["date"]: r for r in res}; days = [r["date"] for r in res]
    out = dict(phase="dev", sessions=len(days), first=days[0], last=days[-1], thresholds={})
    sigs = {}
    for k in KS:
        sigs[k] = first_signals(res, k)
        out["thresholds"][str(k)] = stats(pnl_of(byd, sigs[k]), days)
    # (a) random direction at the same moments: luck bar = 95th pct of max t over the thresholds
    rng = np.random.default_rng(20261202)
    maxt = []
    for _ in range(DRAWS):
        ts = []
        for k in KS:
            x = [(byd[d]["L"][j] if rng.random() < 0.5 else byd[d]["S"][j]) for d, (j, s) in sigs[k].items()]
            ts.append(tstat(x))
        maxt.append(np.nanmax(ts))
    out["luck_bar_t"] = round(float(np.percentile(maxt, 95)), 2)
    # (b) momentum at a random decision time of the day (one trade a day)
    means = []
    for _ in range(DRAWS):
        x = []
        for r in res:
            ok = np.where((r["mom"] != 0) & np.isfinite(r["L"]))[0]
            if len(ok):
                j = int(rng.choice(ok)); x.append(r["L"][j] if r["mom"][j] > 0 else r["S"][j])
        means.append(np.mean(x))
    out["random_time_momentum"] = dict(mean_pt=round(float(np.mean(means)), 3), p5=round(float(np.percentile(means, 5)), 3),
                                       p95=round(float(np.percentile(means, 95)), 3))
    # measurement check: 1-minute vs 1-second scores, 2020-2025, 10:00-11:05
    rows = [x for r in res if r.get("agree") for x in r["agree"]]
    a = np.array(rows, dtype=float)
    chk = {"decisions": len(a)}
    if len(a):
        ok = np.isfinite(a[:, 0]) & np.isfinite(a[:, 2])
        chk["score_corr"] = round(float(np.corrcoef(a[ok, 0], a[ok, 2])[0, 1]), 3)
        chk["mom_same_pct"] = round(100 * float((a[:, 1] == a[:, 3]).mean()), 1)
        for k in KS:
            s1, s2 = a[ok, 0] >= k, a[ok, 2] >= k
            chk[f"k{k:g}"] = dict(sec_rate_pct=round(100 * float(s1.mean()), 1), min_rate_pct=round(100 * float(s2.mean()), 1),
                                  both_of_either_pct=round(100 * float((s1 & s2).sum() / max((s1 | s2).sum(), 1)), 1))
    out["measurement_check"] = chk
    best = max(KS, key=lambda k: out["thresholds"][str(k)].get("t", -9))
    out["k_star"] = best
    out["k_star_beats_luck_bar"] = bool(out["thresholds"][str(best)]["t"] > out["luck_bar_t"])
    json.dump(out, open(f"{O}/results_a5_dev.json", "w"), indent=1)
    show(out)


def phase_holdout():
    dev = json.load(open(f"{O}/results_a5_dev.json"))
    marker = f"{O}/results_a5_holdout.json"
    if os.path.exists(marker):
        print("REFUSED: the 2026 hold-out was already run (results_a5_holdout.json)"); sys.exit(1)
    paths = sessions("2026-01-01", "2026-11-10")
    res = run(paths, check=False)
    byd = {r["date"]: r for r in res}; days = [r["date"] for r in res]
    out = dict(phase="holdout", sessions=len(days), first=days[0], last=days[-1], k_star=dev["k_star"], thresholds={}, stress={})
    for k in KS:
        sig = first_signals(res, k)
        out["thresholds"][str(k)] = stats(pnl_of(byd, sig), days)
        out["stress"][str(k)] = stats(pnl_of(byd, sig, STRESS), days)
    ks = str(dev["k_star"])
    h, hs = out["thresholds"][ks], out["stress"][ks]
    out["PASS"] = bool(dev["k_star_beats_luck_bar"] and h.get("pt_per_trade", -1) > 0 and h.get("t", -9) >= 2.0
                       and hs.get("pt_per_trade", -1) > 0)
    json.dump(out, open(marker, "w"), indent=1)
    show(out)


def show(out):
    print(f"{out['phase']}: {out['sessions']} sessions {out['first']}..{out['last']}")
    print(f"{'k':>4} {'trades':>6} {'/yr':>6} {'win%':>5} {'pt/tr':>7} {'t':>6} {'$/yr':>8} {'maxDD$':>8} {'worst$':>7} {'yrs+':>6}")
    for k, s in out["thresholds"].items():
        if s.get("trades", 0) < 2:
            print(f"{k:>4} {s.get('trades', 0):>6}"); continue
        print(f"{k:>4} {s['trades']:>6} {s['trades_per_year']:>6} {s['win_pct']:>5} {s['pt_per_trade']:>+7.3f} {s['t']:>+6.2f} "
              f"{s['usd_per_year']:>8,} {s['max_dd_usd']:>8,} {s['worst_day_usd']:>7,} {s['years_positive']:>6}")
    for k in ("luck_bar_t", "random_time_momentum", "measurement_check", "k_star", "k_star_beats_luck_bar", "stress", "PASS"):
        if k in out:
            print(k, json.dumps(out[k]) if not isinstance(out[k], dict) or k != "stress" else
                  {kk: v.get("pt_per_trade") for kk, v in out[k].items()})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--phase", choices=["dev", "holdout"], required=True)
    a = ap.parse_args()
    phase_dev() if a.phase == "dev" else phase_holdout()
