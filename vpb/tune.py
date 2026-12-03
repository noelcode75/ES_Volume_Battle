"""VPB amendment A3: tune on past ES years, apply to untuned years. python vpb/tune.py"""
import glob, itertools, json, os, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import extract as x
from es_trade import bars, SHAPES, COST

O = "research_out/volprofile_battle_20261202"
WIDTHS = [0.5, 1.0, 2.0]; WINS = [10, 15, 30]; RANGES = [4, 8]
KS = [1.5, 2.0, 3.0]; IMBS = [0.0, 0.2]; SIGS = ["P1", "P2", "P4"]
ND = 18


def session(path):
    date = os.path.basename(path)[:8]
    try:
        sec, hi, lo_, cl = bars(path)
        vol = pd.read_csv(path, usecols=["ts_event", "volume"]).volume.to_numpy()
    except Exception:
        return None
    # bars() filtered to 09:30-11:10; re-align volume with the same filter
    d = pd.read_csv(path, usecols=["ts_event", "volume"])
    ts = pd.to_datetime(d.ts_event, utc=True).dt.tz_convert("America/New_York")
    s_all = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
    vol = d.volume.to_numpy()[(s_all >= 0) & (s_all < 6000)]
    if len(cl) < 3000:
        return None
    sg = np.sign(np.diff(cl, prepend=cl[0]))
    for i in range(1, len(sg)):
        if sg[i] == 0:
            sg[i] = sg[i - 1]
    base = np.floor(lo_.min()) - 2
    L = np.full((ND, 12), np.nan); S = np.full((ND, 12), np.nan); P = np.full(ND, np.nan)
    mom = np.zeros((3, ND))
    for j in range(ND):
        s_t = 900 + 300 * j
        pre = np.where(sec < s_t)[0]; post = np.where(sec >= s_t)[0]
        if not len(pre) or len(post) < 30:
            continue
        e = cl[pre[-1]]; P[j] = e
        h, l, c = hi[post], lo_[post], cl[post]
        for q, (st, tg) in enumerate(SHAPES):
            for side, arr in ((1, L), (-1, S)):
                if side > 0:
                    hs = np.where(l <= e - st)[0]; ht = np.where(h >= e + tg)[0]
                else:
                    hs = np.where(h >= e + st)[0]; ht = np.where(l <= e - tg)[0]
                a_ = hs[0] if len(hs) else 10**9; b_ = ht[0] if len(ht) else 10**9
                g = side * (c[-1] - e) if a_ == b_ == 10**9 else (-st if a_ <= b_ else tg)
                arr[j, q] = g - COST
        for wi, W in enumerate(WINS):
            pw = np.where(sec < s_t - W * 60)[0]
            if len(pw):
                mom[wi, j] = np.sign(e - cl[pw[-1]])
    feat = np.full((len(WIDTHS), len(WINS), len(RANGES), ND, 4), np.nan)  # score, B, S, esc
    for a, w in enumerate(WIDTHS):
        nL = int((hi.max() - base) / w) + 3
        bull = np.zeros((20, nL)); bear = np.zeros((20, nL))
        for s_, h_, l_, v, sgn in zip(sec, hi, lo_, vol, sg):
            if v <= 0 or sgn == 0:
                continue
            ticks = np.arange(l_, h_ + 0.001, 0.25)
            lev = np.floor((ticks - base) / w + 1e-9).astype(int)
            np.add.at(bull if sgn > 0 else bear, (int(s_ // 300), lev), v / len(ticks))
        centers = base + (np.arange(nL) + 0.5) * w
        for wi, W in enumerate(WINS):
            nb = W // 5
            for ri, R in enumerate(RANGES):
                for j in range(ND):
                    b_end = (900 + 300 * j) // 300
                    if b_end - nb < 0 or np.isnan(P[j]):
                        continue
                    cand = np.where(np.abs(centers - P[j]) <= R)[0]
                    if len(cand) < 3:
                        continue
                    bw = bull[b_end - nb:b_end, cand].sum(0); sw = bear[b_end - nb:b_end, cand].sum(0)
                    mB, mS = bw.mean(), sw.mean()
                    if mB <= 0 or mS <= 0:
                        continue
                    sc = np.minimum(bw / mB, sw / mS); i = int(np.argmax(sc)); k = cand[i]
                    eB = bull[b_end - 1, k] - bull[b_end - nb:b_end - 1, k].mean()
                    eS = bear[b_end - 1, k] - bear[b_end - nb:b_end - 1, k].mean()
                    feat[a, wi, ri, j] = (sc[i], bw[i], sw[i], eB - eS)
    return dict(date=date, L=L, S=S, mom=mom, feat=feat)


def agg(pnl, mask, sess, nS):
    """per-session sum and count of pnl over masked events; pnl [n,12] -> [nS,12], [nS]"""
    s = np.zeros((nS, pnl.shape[1])); c = np.zeros(nS)
    np.add.at(s, sess[mask], pnl[mask]); np.add.at(c, sess[mask], 1)
    return s, c


def stat(s, c, keep):
    s, c = s[keep], c[keep]
    n = c.sum()
    if n < 2:
        return np.full(s.shape[1], np.nan), np.full(s.shape[1], np.nan), n
    m = s.sum(0) / n
    G = (c > 0).sum()
    r = s - c[:, None] * m
    se = np.sqrt((r ** 2).sum(0)) / n * np.sqrt(G / max(G - 1, 1))
    return m, m / se, n


if __name__ == "__main__":
    from multiprocessing import Pool
    cache = f"{O}/tune_sessions.pkl"
    if not os.path.exists(cache):
        with Pool(48) as p:
            res = [r for r in p.imap_unordered(session, sorted(glob.glob(x.ES + "/*.csv.gz")), 4) if r]
        pd.to_pickle(res, cache)
    res = sorted(pd.read_pickle(cache), key=lambda r: r["date"])
    dates = np.array([r["date"] for r in res]); years = np.array([int(d[:4]) for d in dates]); nS = len(res)
    sess = np.repeat(np.arange(nS), ND)
    L = np.concatenate([r["L"] for r in res]); S = np.concatenate([r["S"] for r in res])
    ok = ~np.isnan(L[:, 0])
    MOM = np.concatenate([r["mom"].T for r in res])            # [n,3]
    F = np.concatenate([np.moveaxis(r["feat"], 3, 0) for r in res])  # [n,3,3,2,4]
    cells = {}  # name -> (session sums [nS,12], counts [nS])
    for (a, w), (wi, W), (ri, R) in itertools.product(enumerate(WIDTHS), enumerate(WINS), enumerate(RANGES)):
        sc, B, Sv, esc = [F[:, a, wi, ri, q] for q in range(4)]
        imb = np.abs(B - Sv) / (B + Sv)
        m = MOM[:, wi]
        for k, ib in itertools.product(KS, IMBS):
            ev = ok & np.isfinite(sc) & (sc >= k) & (imb >= ib)
            sigs = {"P1": np.sign(esc), "P2": np.sign(B - Sv),
                    "P4": np.where(np.sign(B - Sv) * m < 0, m, 0)}
            for sn in SIGS:
                for fd, mult in (("follow", 1), ("fade", -1)):
                    d = mult * sigs[sn]
                    msk = ev & (d != 0)
                    pnl = np.where(d[:, None] > 0, L, S)
                    cells[f"w{w}|W{W}|r{R}|k{k}|imb{ib}|{sn}|{fd}"] = agg(pnl, msk, sess, nS)
    bench = {}
    for (wi, W) in enumerate(WINS):
        for fd, mult in (("follow", 1), ("fade", -1)):
            d = mult * MOM[:, wi]; msk = ok & (d != 0)
            bench[f"MOM|W{W}|{fd}"] = agg(np.where(d[:, None] > 0, L, S), msk, sess, nS)

    def tune(pool, train):
        best = (None, None, -np.inf)
        for name, (s, c) in pool.items():
            m, t, n = stat(s, c, train)
            if n < 300:
                continue
            q = int(np.nanargmax(t)) if np.isfinite(t).any() else None
            if q is not None and t[q] > best[2]:
                best = (name, q, t[q])
        return best

    def walk(pool):
        rows = []; oos_s = []; oos_c = []
        for Y in (2023, 2024, 2025, 2026):
            name, q, tt = tune(pool, years < Y)
            s, c = pool[name]; te = years == Y
            m, t, n = stat(s[:, [q]], c, te)
            rows.append(dict(year=Y, cell=name, shape=SHAPES[q], tune_t=float(tt), oos_mean=float(m[0]),
                             oos_t=float(t[0]), oos_n=int(n), oos_usd_es=float(m[0] * 50)))
            oos_s.append(s[te][:, [q]]); oos_c.append(c[te])
        m, t, n = stat(np.concatenate(oos_s), np.concatenate(oos_c), np.ones(sum(len(c) for c in oos_c), bool))
        return rows, dict(mean=float(m[0]), t=float(t[0]), n=int(n), usd_es=float(m[0] * 50),
                          years_pos=sum(r["oos_mean"] > 0 for r in rows))

    out = {"sessions": int(nS), "first": dates[0], "last": dates[-1], "cells": len(cells)}
    out["walk_volume"], out["walk_volume_pooled"] = walk(cells)
    out["walk_bench"], out["walk_bench_pooled"] = walk(bench)
    # fixed: tuned on 2020-22
    tr = years <= 2022
    ranked = []
    for name, (s, c) in cells.items():
        m, t, n = stat(s, c, tr)
        if n >= 300:
            for q in range(12):
                if np.isfinite(t[q]):
                    ranked.append((t[q], name, q))
    ranked.sort(reverse=True)
    fixed = []
    for tt, name, q in ranked[:20]:
        s, c = cells[name]
        r = dict(cell=name, shape=SHAPES[q], tune_t=float(tt), tune_mean=float(stat(s[:, [q]], c, tr)[0][0]))
        for lab, msk in (("y2023_24", (years >= 2023) & (years <= 2024)), ("y2025_26", years >= 2025)):
            m, t, n = stat(s[:, [q]], c, msk)
            r[lab] = dict(mean=float(m[0]), t=float(t[0]), n=int(n))
        fixed.append(r)
    out["fixed_top20"] = fixed
    pv = out["walk_volume_pooled"]; pb = out["walk_bench_pooled"]
    out["PASS"] = bool(pv["t"] >= 2 and pv["years_pos"] >= 3 and pv["mean"] > pb["mean"])
    json.dump(out, open(f"{O}/results_tune.json", "w"), indent=1, default=float)
    print(f"sessions {nS} ({dates[0]}..{dates[-1]}), volume cells {len(cells)} x 12 shapes")
    for lab in ("walk_volume", "walk_bench"):
        print(f"\n{lab}:")
        for r in out[lab]:
            print(f"  {r['year']} cell {r['cell']} shape {r['shape']} tune t {r['tune_t']:.2f} -> "
                  f"OOS {r['oos_mean']:+.3f} pt/tr (${r['oos_usd_es']:+.1f} ES) t {r['oos_t']:+.2f} n {r['oos_n']}")
        p = out[lab + "_pooled"]
        print(f"  POOLED OOS {p['mean']:+.3f} pt/tr (${p['usd_es']:+.1f}) t {p['t']:+.2f} n {p['n']} years+ {p['years_pos']}/4")
    print("\nfixed: top-10 cells tuned on 2020-22 -> 2023-24 | 2025-26")
    for r in fixed[:10]:
        print(f"  {r['cell']:42s} {str(r['shape']):10s} tune t {r['tune_t']:.2f} {r['tune_mean']:+.3f} | "
              f"{r['y2023_24']['mean']:+.3f} t {r['y2023_24']['t']:+.2f} | {r['y2025_26']['mean']:+.3f} t {r['y2025_26']['t']:+.2f}")
    print("\nPASS:", out["PASS"])
