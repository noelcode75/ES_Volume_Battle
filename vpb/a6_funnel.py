"""VPB amendment A6: deep whole-day funnel on owned ES 1-minute bars (procedure-first, as Vertical_3Bag FUNNEL_V2).
Rules: research_out/volprofile_battle_20261202/RULES.md, Amendment A6 (commit 132cdad).

    .venv/bin/python vpb/a6_funnel.py build       # (day x cell) matrices for development days -> a6_store/
    .venv/bin/python vpb/a6_funnel.py develop     # walk-forward, permutation, PBO, deflated Sharpe, Gates A-C
    .venv/bin/python vpb/a6_funnel.py holdout     # Gate D on 2026: only if Gates A-C passed, only once
"""
from __future__ import annotations
import itertools
import json
import os
import sys
import time
from math import comb
from multiprocessing import Pool

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "vpb"))
from a5_fullday import load, sessions, BARS, LAST, COST          # noqa: E402

O = os.path.join(ROOT, "research_out/volprofile_battle_20261202")
STORE = os.path.join(O, "a6_store")
USD = 50.0
DECS = [30 + 5 * j for j in range(59)]                   # 10:00 .. 14:50 (minutes after 09:30)
DEC_CLOCK = [f"{(570 + t) // 60:02d}:{(570 + t) % 60:02d}" for t in DECS]

# ---------------------------------------------------------------- the grid (order = axis order)
KS = [2.5, 3.0, 4.0, 5.0, 6.0, 8.0]
WS = [15, 30, 60]
RS = [4, 8, 12]
WIDTHS = [0.5, 1.0, 2.0]
DIRS = ["follow_mom", "fade_mom", "follow_aggr", "fade_aggr"]
TODS = [("all", 30, 320), ("10:00-11:55", 30, 145), ("12:00-13:25", 150, 235), ("13:30-14:50", 240, 320)]
STOPS = [4.0, 6.0, 8.0]
MULTS = [1, 2, 3]
SHAPE = (len(KS), len(WS), len(RS), len(WIDTHS), len(DIRS), len(TODS), len(STOPS), len(MULTS))
AXES = ["k", "W", "R", "width", "dir", "tod", "stop", "mult"]
ORDERED = [0, 1, 2, 3, 6, 7]
NCELL = int(np.prod(SHAPE))                               # 46,656
B_SHAPE = (len(WS), 2, len(TODS), len(STOPS), len(MULTS))  # benchmark: W x {follow, fade} x tod x stop x mult
B_AXES = ["W", "dir", "tod", "stop", "mult"]
B_ORDERED = [0, 3, 4]
NBENCH = int(np.prod(B_SHAPE))                            # 216
SHAPES9 = [(s, s * m) for s in STOPS for m in MULTS]


def decode(i, shape=SHAPE, axes=AXES):
    idx = np.unravel_index(int(i), shape)
    vals = dict(k=KS, W=WS, R=RS, width=WIDTHS, dir=DIRS, tod=[t[0] for t in TODS], stop=STOPS, mult=MULTS)
    if shape == B_SHAPE:
        vals["dir"] = ["follow_mom", "fade_mom"]
    return {a: vals[a][j] for a, j in zip(axes, idx)}


# ---------------------------------------------------------------- one session -> one row of every matrix
def session_rows(path):
    m, hi, lo, cl, vol = load(path)
    rth = m >= 0
    if rth.sum() < 300:
        return None
    pre_c = cl[~rth][-1] if (~rth).any() else None
    m, hi, lo, cl, vol = m[rth], hi[rth], lo[rth], cl[rth], vol[rth]
    # tick-rule side per bar (as A5)
    sides = np.zeros(len(m)); sign, prev = 0.0, pre_c
    for i, c in enumerate(cl):
        if prev is not None:
            s = np.sign(c - prev)
            if s != 0:
                sign = s
        prev = c; sides[i] = sign
    nbin = LAST // 5 + 2
    acc = []
    for w in WIDTHS:                                       # absolute level boundaries k*w .. (k+1)*w
        off = int(np.floor(lo.min() / w)) - 40
        nlev = int(np.ceil(hi.max() / w)) - off + 40
        bull = np.zeros((nbin, nlev)); bear = np.zeros((nbin, nlev))
        for mm, h, l, v, sg in zip(m, hi, lo, vol, sides):
            if v <= 0 or sg == 0:
                continue
            ticks = np.arange(l, h + 0.001, 0.25)
            lev = np.floor(ticks / w + 1e-9).astype(int) - off
            np.add.at(bull if sg > 0 else bear, (int(mm // 5), lev), v / len(ticks))
        acc.append((w, off, bull, bear))
    nd = len(DECS)
    P = np.full(nd, np.nan); mom = np.zeros((len(WS), nd))
    score = np.full((len(WIDTHS), len(WS), len(RS), nd), np.nan); aggr = np.zeros_like(score)
    L = np.full((9, nd), np.nan); S = np.full((9, nd), np.nan)
    for j, t in enumerate(DECS):
        n = np.searchsorted(m, t)
        if n == 0 or n >= len(m):
            continue
        p = cl[n - 1]; P[j] = p
        for wi, W in enumerate(WS):
            k = np.searchsorted(m, t - W) - 1
            if k >= 0:
                mom[wi, j] = np.sign(p - cl[k])
        lo_s, hi_s = lo[:n].min(), hi[:n].max()
        for a, (w, off, bull, bear) in enumerate(acc):
            lo_i = int(np.floor((np.floor(lo_s) - 2) / w)); hi_i = int(np.floor((np.floor(hi_s) + 2) / w))
            idx = np.arange(lo_i, hi_i + 1)
            for ri, R in enumerate(RS):
                cand = idx[np.abs((idx + 0.5) * w - p) <= R]
                if len(cand) < 3:
                    continue
                for wi, W in enumerate(WS):
                    b_end = t // 5; nb = W // 5
                    if b_end - nb < 0:
                        continue
                    bw = bull[b_end - nb:b_end, cand - off].sum(0); sw = bear[b_end - nb:b_end, cand - off].sum(0)
                    mB, mS = bw.mean(), sw.mean()
                    if mB <= 0 or mS <= 0:
                        continue
                    sc = np.minimum(bw / mB, sw / mS); i = int(np.argmax(sc))
                    score[a, wi, ri, j] = sc[i]; aggr[a, wi, ri, j] = np.sign(bw[i] - sw[i])
        h, l, c = hi[n:], lo[n:], cl[n:]
        for q, (st, tg) in enumerate(SHAPES9):
            for side, arr in ((1, L), (-1, S)):
                if side > 0:
                    hs = np.where(l <= p - st)[0]; ht = np.where(h >= p + tg)[0]
                else:
                    hs = np.where(h >= p + st)[0]; ht = np.where(l <= p - tg)[0]
                aa = hs[0] if len(hs) else 10**9; bb = ht[0] if len(ht) else 10**9
                g = side * (c[-1] - p) if aa == bb == 10**9 else (-st if aa <= bb else tg)
                arr[q, j] = g - COST
    ok = np.isfinite(L[0])
    tmin = np.array(DECS)
    todmask = np.array([(tmin >= a) & (tmin <= b) for _, a, b in TODS])        # [4, nd]
    pnl = np.zeros(SHAPE[:6] + (9,), np.float32); opp = np.zeros_like(pnl); trd = np.zeros(SHAPE[:6], bool)
    for (ki, k), (wi, W), (ri, R), (a, w) in itertools.product(enumerate(KS), enumerate(WS), enumerate(RS), enumerate(WIDTHS)):
        sc = score[a, wi, ri]
        dirs = [mom[wi], -mom[wi], aggr[a, wi, ri], -aggr[a, wi, ri]]
        base = ok & (sc >= k)                                  # NaN >= k is False
        for di, d in enumerate(dirs):
            sig = base & (d != 0)
            for ti in range(len(TODS)):
                js = np.where(sig & todmask[ti])[0]
                if not len(js):
                    continue
                j = js[0]
                if d[j] > 0:
                    pnl[ki, wi, ri, a, di, ti] = L[:, j]; opp[ki, wi, ri, a, di, ti] = S[:, j]
                else:
                    pnl[ki, wi, ri, a, di, ti] = S[:, j]; opp[ki, wi, ri, a, di, ti] = L[:, j]
                trd[ki, wi, ri, a, di, ti] = True
    bp = np.zeros((len(WS), 2, len(TODS), 9), np.float32); bo = np.zeros_like(bp); bt = np.zeros((len(WS), 2, len(TODS)), bool)
    for wi in range(len(WS)):
        for di, d in enumerate((mom[wi], -mom[wi])):
            for ti in range(len(TODS)):
                js = np.where(ok & (d != 0) & todmask[ti])[0]
                if not len(js):
                    continue
                j = js[0]
                bp[wi, di, ti] = L[:, j] if d[j] > 0 else S[:, j]; bo[wi, di, ti] = S[:, j] if d[j] > 0 else L[:, j]
                bt[wi, di, ti] = True
    trd9 = np.repeat(trd[..., None], 9, axis=-1)
    return dict(date=os.path.basename(path)[:8], rng=float(hi.max() - lo.min()),
                pnl=pnl.reshape(-1), opp=opp.reshape(-1), trd=trd9.reshape(-1),
                bpnl=bp.reshape(-1), bopp=bo.reshape(-1), btrd=np.repeat(bt[..., None], 9, axis=-1).reshape(-1))


def _worker(args):
    i, path, store, n = args
    r = session_rows(path)
    if r is None:
        return i, None, None
    mm = {k: np.lib.format.open_memmap(os.path.join(store, f"{k}.npy"), mode="r+") for k in ("pnl", "opp", "trd", "bpnl", "bopp", "btrd")}
    for k, a in mm.items():
        a[i] = r[k]
        a.flush()
    return i, r["date"], r["rng"]


def build(kind="dev"):
    lo, hi = ("2010-06-07", "2025-12-31") if kind == "dev" else ("2026-01-01", "2026-11-10")
    store = STORE if kind == "dev" else STORE + "_holdout"
    os.makedirs(store, exist_ok=True)
    paths = sessions(lo, hi); n = len(paths)
    specs = dict(pnl=(np.float32, NCELL), opp=(np.float32, NCELL), trd=(bool, NCELL),
                 bpnl=(np.float32, NBENCH), bopp=(np.float32, NBENCH), btrd=(bool, NBENCH))
    for k, (dt, w) in specs.items():
        np.lib.format.open_memmap(os.path.join(store, f"{k}.npy"), mode="w+", dtype=dt, shape=(n, w)).flush()
    t0 = time.time()
    ncpu = len(os.sched_getaffinity(0))
    with Pool(ncpu) as pool:
        res = pool.map(_worker, [(i, p, store, n) for i, p in enumerate(paths)], chunksize=2)
    keep = [i for i, d, _ in res if d is not None]
    meta = dict(dates=[res[i][1] for i in keep], rows=keep, rng=[res[i][2] for i in keep], n_files=n,
                build_seconds=round(time.time() - t0, 1))
    json.dump(meta, open(os.path.join(store, "meta.json"), "w"))
    print(f"built {len(keep)}/{n} sessions in {meta['build_seconds']} s -> {store}")


# ---------------------------------------------------------------- statistics on the matrix
def daily_t(s1, s2, D):
    mean = s1 / D
    var = np.maximum((s2 - s1 * s1 / D) / max(D - 1, 1), 1e-12)
    return mean / np.sqrt(var) * np.sqrt(D)


def smooth(score, feas, shape, ordered):
    """Mean of the cell and its feasible one-step neighbours along ordered axes; < 2 neighbours -> raw (flag)."""
    sc = np.where(feas, score, 0.0).reshape(shape); fe = feas.reshape(shape).astype(float)
    tot = np.zeros(shape); cnt = np.zeros(shape)
    for ax in ordered:
        for step in (-1, 1):
            sh = np.roll(sc, step, axis=ax); fh = np.roll(fe, step, axis=ax)
            edge = [slice(None)] * len(shape)
            edge[ax] = 0 if step == 1 else -1                 # rolled-in wraparound is not a neighbour
            fh[tuple(edge)] = 0; sh[tuple(edge)] = 0
            tot += sh * fh; cnt += fh
    out = np.where(cnt >= 2, (sc + tot) / (1 + cnt), sc).reshape(-1)
    return np.where(feas, out, -np.inf), (cnt.reshape(-1) < 2) & feas


class Mat:
    """Block sums of the (day x cell) matrix for walk-forward selection, with an optional per-day direction flip."""

    def __init__(self, pnl, opp, trd, blocks, nblocks):
        self.pnl, self.opp, self.trd = pnl, opp, trd
        self.blocks, self.nb = blocks, nblocks
        self.D = np.bincount(blocks, minlength=nblocks).astype(float)
        Bm = np.zeros((nblocks, len(blocks)), np.float32); Bm[blocks, np.arange(len(blocks))] = 1
        self.Bm = Bm
        self.N = Bm @ trd.astype(np.float32)                       # trades per block (flip-invariant)
        self.parts = {}
        for name, X in (("p", pnl), ("o", opp)):
            self.parts[name] = dict(s1=X, s2=X * X, nw=(X > 0).astype(np.float32), sw=np.where(X > 0, X, 0).astype(np.float32),
                                    sl=np.where(trd & (X <= 0), X, 0).astype(np.float32))

    def block_stats(self, flips=None):
        """dict of [nperm, nblocks, ncell] (nperm = 1 without flips)."""
        if flips is None:
            return {k: (self.Bm @ v)[None] for k, v in self.parts["p"].items()}
        P = flips.shape[0]
        Bk = (self.Bm[None] * (1 - flips[:, None, :])).reshape(P * self.nb, -1)
        Bf = (self.Bm[None] * flips[:, None, :]).reshape(P * self.nb, -1)
        out = {}
        for k in self.parts["p"]:
            out[k] = (Bk @ self.parts["p"][k] + Bf @ self.parts["o"][k]).reshape(P, self.nb, -1)
        return out


def walk_forward(st, N, D, folds, shape, ordered, min_rr=1.15, min_freq=0.3):
    """st: block stats for ONE permutation ([nb, ncell] each). Returns chosen cell per fold and OOS block sums."""
    cs = {k: np.cumsum(v, axis=0) for k, v in st.items()}; cN = np.cumsum(N, axis=0); cD = np.cumsum(D)
    chosen, flags = [], []
    for f in folds:                                  # f = test block index; train = blocks < f
        tr = f - 1
        Dt = cD[tr]
        s1, s2, nw, sw, sl, n = cs["s1"][tr], cs["s2"][tr], cs["nw"][tr], cs["sw"][tr], cs["sl"][tr], cN[tr]
        nl = n - nw
        rr = (sw / np.maximum(nw, 1)) / np.maximum(-sl / np.maximum(nl, 1), 1e-9)
        feas = (n >= min_freq * Dt) & (rr >= min_rr) & (nw > 0) & (nl > 0)
        if not feas.any():
            chosen.append(-1); flags.append(True); continue
        sm, fl = smooth(daily_t(s1, s2, Dt), feas, shape, ordered)
        c = int(np.argmax(sm)); chosen.append(c); flags.append(bool(fl[c]))
    return chosen, flags


def oos_from(st, N, D, folds, chosen):
    s1 = sum(st["s1"][f, c] for f, c in zip(folds, chosen) if c >= 0)
    s2 = sum(st["s2"][f, c] for f, c in zip(folds, chosen) if c >= 0)
    Dt = sum(D[f] for f in folds)
    return float(daily_t(np.array(s1), np.array(s2), Dt))


def develop():
    t0 = time.time()
    meta = json.load(open(os.path.join(STORE, "meta.json")))
    rows = np.array(meta["rows"]); dates = np.array(meta["dates"])
    ld = lambda k: np.load(os.path.join(STORE, f"{k}.npy"), mmap_mode="r")[rows]     # noqa: E731
    pnl, opp, trd = ld("pnl").astype(np.float32), ld("opp").astype(np.float32), ld("trd")
    bpnl, bopp, btrd = ld("bpnl").astype(np.float32), ld("bopp").astype(np.float32), ld("btrd")
    nD = len(dates)
    half = np.array([f"{d[:4]}H{1 if int(d[4:6]) <= 6 else 2}" for d in dates])
    labels = sorted(set(half)); blocks = np.array([labels.index(h) for h in half]); nb = len(labels)
    folds = [labels.index(x) for x in labels if x >= "2014H1"]
    out = dict(sessions=nD, first=dates[0], last=dates[-1], cells=NCELL, bench_cells=NBENCH, half_years=labels,
               folds=[labels[f] for f in folds])
    print(f"develop: {nD} days, {NCELL} cells, {len(folds)} folds; loading done {time.time() - t0:.0f}s", flush=True)

    # --- 0. reproduction of A5 inside the matrix
    a5 = json.load(open(os.path.join(O, "results_a5_dev.json")))
    rep = {}
    for k in (3.0, 4.0, 5.0, 6.0, 8.0):
        c = np.ravel_multi_index((KS.index(k), WS.index(30), RS.index(8), WIDTHS.index(1.0), 0, 0, STOPS.index(6.0), MULTS.index(2)), SHAPE)
        x = pnl[trd[:, c], c]
        ref = a5["thresholds"][str(k)]
        rep[str(k)] = dict(trades=int(len(x)), ref_trades=ref["trades"], pt=round(float(x.mean()), 3), ref_pt=ref["pt_per_trade"])
    out["a5_reproduction"] = rep
    out["a5_reproduced"] = all(v["trades"] == v["ref_trades"] and abs(v["pt"] - v["ref_pt"]) < 0.0015 for v in rep.values())
    print("A5 reproduced:", out["a5_reproduced"], rep, flush=True)
    if not out["a5_reproduced"]:
        json.dump(out, open(os.path.join(O, "results_a6_dev.json"), "w"), indent=1); sys.exit("A5 not reproduced: stop")

    # --- 1. walk-forward of the battle procedure and the benchmark procedure
    M = Mat(pnl, opp, trd, blocks, nb); MB = Mat(bpnl, bopp, btrd, blocks, nb)
    st = {k: v[0] for k, v in M.block_stats().items()}; bst = {k: v[0] for k, v in MB.block_stats().items()}
    ch, fl = walk_forward(st, M.N, M.D, folds, SHAPE, ORDERED)
    bch, bfl = walk_forward(bst, MB.N, MB.D, folds, B_SHAPE, B_ORDERED)
    test_mask = np.isin(blocks, folds)
    def series(X, chosen):
        s = np.zeros(nD, np.float32)
        for f, c in zip(folds, chosen):
            if c >= 0:
                d = blocks == f; s[d] = X[d, c]
        return s
    oos, boos = series(pnl, ch)[test_mask], series(bpnl, bch)[test_mask]
    otr = np.zeros(nD, bool)
    for f, c in zip(folds, ch):
        if c >= 0:
            d = blocks == f; otr[d] = trd[d, c]
    otr = otr[test_mask]
    def summary(s, traded):
        usd = s * USD; cum = np.cumsum(usd); dd = float((cum - np.maximum.accumulate(np.maximum(cum, 0))).min())
        tr = s[traded]; w, l = tr[tr > 0], tr[tr <= 0]
        return dict(days=int(len(s)), trades=int(traded.sum()), daily_t=round(float(daily_t(s.sum(), (s * s).sum(), len(s))), 2),
                    usd_per_day=round(float(usd.mean()), 2), usd_per_year=round(float(usd.mean() * 252)), pt_per_trade=round(float(tr.mean()), 3),
                    win_pct=round(100 * float((tr > 0).mean()), 1), rr=round(float(w.mean() / -l.mean()), 2) if len(l) and len(w) else None,
                    max_dd_usd=round(dd), worst_day_usd=round(float(usd.min())), total_usd=round(float(usd.sum())))
    btr = np.zeros(nD, bool)
    for f, c in zip(folds, bch):
        if c >= 0:
            d = blocks == f; btr[d] = btrd[d, c]
    btr = btr[test_mask]
    out["walk_forward"] = dict(battle=summary(oos, otr), benchmark=summary(boos, btr))
    tdates = dates[test_mask]; tblocks = blocks[test_mask]
    out["folds_detail"] = []
    for f, c, flg, bc in zip(folds, ch, fl, bch):
        d = tblocks == f
        out["folds_detail"].append(dict(fold=labels[f], cell=decode(c) if c >= 0 else None, flagged=flg,
                                        usd=round(float(oos[d].sum() * USD)), trades=int(otr[d].sum()),
                                        bench_cell=decode(bch[folds.index(f)], B_SHAPE, B_AXES), bench_usd=round(float(boos[d].sum() * USD))))
    out["folds_positive_pct"] = round(100 * np.mean([x["usd"] > 0 for x in out["folds_detail"]]), 1)
    yrs = pd.Series(oos * USD, index=tdates).groupby(lambda x: x[:4]).sum(); byrs = pd.Series(boos * USD, index=tdates).groupby(lambda x: x[:4]).sum()
    out["by_year"] = {y: dict(battle=round(float(yrs[y])), benchmark=round(float(byrs[y]))) for y in yrs.index}
    rng = pd.Series(meta["rng"], index=dates).rolling(20).mean().shift(1)
    q = rng[test_mask].quantile([1 / 3, 2 / 3]).values
    terc = np.digitize(rng[test_mask].values, q)
    out["by_vol_tercile"] = {["low", "mid", "high"][i]: dict(battle_usd_per_day=round(float((oos[terc == i] * USD).mean()), 2),
                                                             bench_usd_per_day=round(float((boos[terc == i] * USD).mean()), 2), days=int((terc == i).sum()))
                             for i in range(3)}
    print("walk-forward:", out["walk_forward"], f"{time.time() - t0:.0f}s", flush=True)

    # --- 2. permutation null of the whole procedure (day-level direction flips, same flip for every cell)
    rngp = np.random.default_rng(20261202)
    NPERM, BATCH = 1000, 25
    null_t = []
    actual_t = float(daily_t(oos.sum(), (oos * oos).sum(), len(oos)))
    for b0 in range(0, NPERM, BATCH):
        flips = (rngp.random((BATCH, nD)) < 0.5).astype(np.float32)
        stp = M.block_stats(flips)
        for p in range(BATCH):
            sp = {k: v[p] for k, v in stp.items()}
            c_p, _ = walk_forward(sp, M.N, M.D, folds, SHAPE, ORDERED)
            null_t.append(oos_from(sp, M.N, M.D, folds, c_p))
        if b0 % 100 == 0:
            print(f"  permutations {b0 + BATCH}/{NPERM} ({time.time() - t0:.0f}s)", flush=True)
    null_t = np.array(null_t)
    out["permutation"] = dict(n=NPERM, actual_t=round(actual_t, 3), null_mean=round(float(null_t.mean()), 3), null_sd=round(float(null_t.std(ddof=1)), 3),
                              z=round(float((actual_t - null_t.mean()) / null_t.std(ddof=1)), 2),
                              p=round(float((1 + (null_t >= actual_t).sum()) / (NPERM + 1)), 4))
    print("permutation:", out["permutation"], flush=True)

    # --- 3. full-development fit (the procedure on all development = the cell that would be traded)
    D_all = float(nD)
    s1, s2 = st["s1"].sum(0), st["s2"].sum(0); n = M.N.sum(0); nw = st["nw"].sum(0); sw = st["sw"].sum(0); sl = st["sl"].sum(0)
    rr = (sw / np.maximum(nw, 1)) / np.maximum(-sl / np.maximum(n - nw, 1), 1e-9)
    feas_all = (n >= 0.3 * D_all) & (rr >= 1.15) & (nw > 0) & (n - nw > 0)
    raw_t = daily_t(s1, s2, D_all)
    sm_all, fl_all = smooth(raw_t, feas_all, SHAPE, ORDERED)
    final = int(np.argmax(sm_all))
    out["final_cell"] = dict(cell=decode(final), raw_daily_t=round(float(raw_t[final]), 2), smoothed=round(float(sm_all[final]), 2),
                             trades=int(n[final]), usd_per_year=round(float(s1[final] / D_all * 252 * USD)), rr=round(float(rr[final]), 2))
    out["feasible_cells"] = int(feas_all.sum())
    top = np.argsort(-np.where(feas_all, raw_t, -np.inf))[:20]
    out["top20_raw"] = [dict(cell=decode(c), raw_t=round(float(raw_t[c]), 2), smoothed=round(float(sm_all[c]), 2), trades=int(n[c]),
                             usd_per_year=round(float(s1[c] / D_all * 252 * USD)), rr=round(float(rr[c]), 2)) for c in top]
    marg = {}
    grid_t = np.where(feas_all, sm_all, np.nan).reshape(SHAPE)
    vals = dict(k=KS, W=WS, R=RS, width=WIDTHS, dir=DIRS, tod=[t[0] for t in TODS], stop=STOPS, mult=MULTS)
    for ax, name in enumerate(AXES):
        marg[name] = {}
        for i, v in enumerate(vals[name]):
            sl_ = np.take(grid_t, i, axis=ax).reshape(-1); sl_ = sl_[np.isfinite(sl_)]
            marg[name][str(v)] = dict(feasible=int(len(sl_)), best=round(float(sl_.max()), 2) if len(sl_) else None,
                                      median=round(float(np.median(sl_)), 2) if len(sl_) else None)
    out["marginals_smoothed_t"] = marg
    # all-cell raw t ladder for the A5 family, every k
    out["k_ladder_A5_family"] = {str(k): round(float(raw_t[np.ravel_multi_index((KS.index(k), 1, 1, 1, 0, 0, 1, 1), SHAPE)]), 2) for k in KS}

    # --- 4. deflated Sharpe, measured bar: max daily Sharpe over feasible cells on demeaned, day-resampled data
    X = pnl[:, feas_all]
    X = X - X.mean(0, keepdims=True)
    NB_DS = 1000
    rngd = np.random.default_rng(7)
    maxsr = []
    for b0 in range(0, NB_DS, 50):
        C = rngd.multinomial(nD, np.full(nD, 1 / nD), size=50).astype(np.float32)
        S1 = C @ X; S2 = C @ (X * X)
        mean = S1 / nD; sd = np.sqrt(np.maximum(S2 / nD - mean ** 2, 1e-12))
        maxsr.extend((mean / sd).max(1).tolist())
    maxsr = np.array(maxsr)
    cand_sr = float((s1[final] / D_all) / np.sqrt(max((s2[final] - s1[final] ** 2 / D_all) / (D_all - 1), 1e-12)))
    out["deflated_sharpe"] = dict(candidate_daily_sharpe=round(cand_sr, 4), null_max_mean=round(float(maxsr.mean()), 4),
                                  null_max_p95=round(float(np.percentile(maxsr, 95)), 4), p=round(float((1 + (maxsr >= cand_sr).sum()) / (NB_DS + 1)), 4))
    print("deflated Sharpe:", out["deflated_sharpe"], f"{time.time() - t0:.0f}s", flush=True)

    # --- 5. PBO by CSCV (16 equal blocks, all C(16,8) splits), raw daily t, cells feasible on all development
    S_ = 16
    cb = np.minimum((np.arange(nD) * S_) // nD, S_ - 1)
    Bc = np.zeros((S_, nD), np.float32); Bc[cb, np.arange(nD)] = 1
    Xf = pnl[:, feas_all]
    b1 = Bc @ Xf; b2 = Bc @ (Xf * Xf); bd = Bc.sum(1)
    lam = []
    splits = list(itertools.combinations(range(S_), S_ // 2))
    for sp in splits:
        isb = np.zeros(S_, bool); isb[list(sp)] = True
        ti = daily_t(b1[isb].sum(0), b2[isb].sum(0), bd[isb].sum())
        to = daily_t(b1[~isb].sum(0), b2[~isb].sum(0), bd[~isb].sum())
        best = int(np.argmax(ti))
        w = (np.sum(to < to[best]) + 0.5) / (len(to) + 1)
        lam.append(np.log(w / (1 - w)))
    lam = np.array(lam)
    out["pbo"] = dict(splits=len(splits), pbo=round(float((lam <= 0).mean()), 4), median_logit=round(float(np.median(lam)), 3))
    print("PBO:", out["pbo"], f"{time.time() - t0:.0f}s", flush=True)

    # --- 6. Gate C: paired day bootstrap battle - benchmark (walk-forward days)
    diff = (oos - boos) * USD
    rngb = np.random.default_rng(11)
    bm = np.array([diff[rngb.integers(0, len(diff), len(diff))].mean() for _ in range(10000)])
    bench_mean = float(boos.mean() * USD)
    out["gate_c"] = dict(mean_diff_usd_day=round(float(diff.mean()), 2), p_battle_better=round(float((bm > 0).mean()), 4),
                         materiality_floor=round(max(0.1 * abs(bench_mean), 2.0), 2))
    W_ = out["walk_forward"]["battle"]; Bw = out["walk_forward"]["benchmark"]
    gA = dict(perm_z=out["permutation"]["z"] >= 3.0, perm_p=out["permutation"]["p"] <= 0.05, pbo=out["pbo"]["pbo"] <= 0.5,
              deflated_sharpe=out["deflated_sharpe"]["p"] <= 0.05, folds_positive=out["folds_positive_pct"] >= 70,
              worst_day=W_["worst_day_usd"] >= -2000, rr=(W_["rr"] or 0) >= 1.15)
    gB = W_["max_dd_usd"] >= Bw["max_dd_usd"]
    gC = out["gate_c"]["p_battle_better"] >= 0.90 and out["gate_c"]["mean_diff_usd_day"] >= out["gate_c"]["materiality_floor"]
    out["gates"] = dict(A=gA, A_pass=all(gA.values()), B_pass=bool(gB), C_pass=bool(gC))
    out["ABC_pass"] = bool(all(gA.values()) and gB and gC)
    out["seconds"] = round(time.time() - t0)
    json.dump(out, open(os.path.join(O, "results_a6_dev.json"), "w"), indent=1, default=str)
    print(json.dumps(dict(gates=out["gates"], ABC_pass=out["ABC_pass"]), default=str))


def holdout():
    dev = json.load(open(os.path.join(O, "results_a6_dev.json")))
    if not dev.get("ABC_pass"):
        sys.exit("REFUSED: Gates A-C did not pass; the 2026 hold-out stays sealed (Amendment A6)")
    if os.path.exists(os.path.join(O, "results_a6_holdout.json")):
        sys.exit("REFUSED: the hold-out was already opened")
    sys.exit("Gate D: build the 2026 store (build('holdout')) and evaluate the final cell; implement after the verdict is written")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"build": build, "develop": develop, "holdout": holdout}.get(cmd, lambda: sys.exit(__doc__))()
