"""VPB amendment A7: risk-management funnel (vol-scaled exits, breakeven, trailing, regime gate) on owned ES 1-minute bars.
Rules: research_out/volprofile_battle_20261202/RULES.md, Amendment A7 (commit ec01469).

    .venv/bin/python vpb/a7_funnel.py build      # ATR/regime pass, then (day x base-cell) matrices -> a7_store/
    .venv/bin/python vpb/a7_funnel.py develop    # A6 check, walk-forward, 1,000 permutations, PBO, deflated Sharpe, Gates A-C
The regime gate is a day mask applied in `develop` (cell = base cell x gate), so the stored matrix has 139,968 columns.
"""
from __future__ import annotations
import itertools
import json
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "vpb"))
from a5_fullday import load, sessions, LAST, COST                 # noqa: E402
from a6_funnel import KS, WS, RS, WIDTHS, DIRS, TODS, DECS  # noqa: E402


def daily_t(s1, s2, D):
    """Daily t over D days (no-trade days are zeros); D may be an array (one value per fold)."""
    mean = s1 / D
    var = np.maximum((s2 - s1 * s1 / D) / np.maximum(D - 1, 1), 1e-12)
    return mean / np.sqrt(var) * np.sqrt(D)

O = os.path.join(ROOT, "research_out/volprofile_battle_20261202")
STORE = os.path.join(O, "a7_store")
USD = 50.0
FAMS = ["fixed", "vol"]
FIXED = [4.0, 6.0, 8.0]
VOLF = [0.08, 0.12, 0.18]
MULTS = [1, 2, 3]
MGMT = ["none", "breakeven", "trailing"]
GATES = ["all", "mid+high", "high"]
BASE = (len(KS), len(WS), len(RS), len(WIDTHS), len(DIRS), len(TODS), len(FAMS), 3, len(MULTS), len(MGMT))
SHAPE = BASE + (len(GATES),)
AXES = ["k", "W", "R", "width", "dir", "tod", "exit", "stop", "mult", "mgmt", "gate"]
ORDERED = [0, 1, 2, 3, 7, 8]
NBASE = int(np.prod(BASE))                                       # 139,968
B_BASE = (len(WS), 2, len(TODS), len(FAMS), 3, len(MULTS), len(MGMT))
B_SHAPE = B_BASE + (len(GATES),)
B_AXES = ["W", "dir", "tod", "exit", "stop", "mult", "mgmt", "gate"]
B_ORDERED = [0, 4, 5]
NBBASE = int(np.prod(B_BASE))                                    # 1,296
NEX = len(FAMS) * 3 * len(MULTS) * len(MGMT)                     # 54 exit variants per signal


def decode(i, bench=False):
    shape, axes = (B_SHAPE, B_AXES) if bench else (SHAPE, AXES)
    vals = dict(k=KS, W=WS, R=RS, width=WIDTHS, dir=(["follow_mom", "fade_mom"] if bench else DIRS), tod=[t[0] for t in TODS],
                exit=FAMS, stop=["s1", "s2", "s3"], mult=MULTS, mgmt=MGMT, gate=GATES)
    d = {a: vals[a][j] for a, j in zip(axes, np.unravel_index(int(i), shape))}
    d["stop"] = {"s1": 0, "s2": 1, "s3": 2}[d["stop"]]
    d["stop"] = (FIXED if d["exit"] == "fixed" else VOLF)[d["stop"]]
    return d


def ranges_pass(path):
    m, hi, lo, cl, vol = load(path)
    rth = m >= 0
    if rth.sum() < 300:
        return os.path.basename(path)[:8], None
    return os.path.basename(path)[:8], float(hi[rth].max() - lo[rth].min())


def sim(side, p, h, l, c, st, tg, mode):
    """One exit on the bars from the decision on. Stop/target levels from the entry p; conservative same-bar rule."""
    n = len(c)
    if side > 0:
        if mode == 0:
            lvl = np.full(n, p - st)
        elif mode == 1:
            reach = np.where(h >= p + st)[0]
            lvl = np.full(n, p - st)
            if len(reach):
                lvl[reach[0] + 1:] = p
        else:
            best = np.maximum.accumulate(h)
            lvl = np.empty(n); lvl[0] = p - st; lvl[1:] = np.maximum(p - st, best[:-1] - st)
        hs = np.where(l <= lvl)[0]; ht = np.where(h >= p + tg)[0]
    else:
        if mode == 0:
            lvl = np.full(n, p + st)
        elif mode == 1:
            reach = np.where(l <= p - st)[0]
            lvl = np.full(n, p + st)
            if len(reach):
                lvl[reach[0] + 1:] = p
        else:
            best = np.minimum.accumulate(l)
            lvl = np.empty(n); lvl[0] = p + st; lvl[1:] = np.minimum(p + st, best[:-1] + st)
        hs = np.where(h >= lvl)[0]; ht = np.where(l <= p - tg)[0]
    a = hs[0] if len(hs) else 10**9; b = ht[0] if len(ht) else 10**9
    if a == b == 10**9:
        g = side * (c[-1] - p)
    elif a <= b:
        g = side * (lvl[a] - p)
    else:
        g = tg
    return g - COST


def session_rows(path, atr):
    m, hi, lo, cl, vol = load(path)
    rth = m >= 0
    pre_c = cl[~rth][-1] if (~rth).any() else None
    m, hi, lo, cl, vol = m[rth], hi[rth], lo[rth], cl[rth], vol[rth]
    sides = np.zeros(len(m)); sign, prev = 0.0, pre_c
    for i, c in enumerate(cl):
        if prev is not None:
            s = np.sign(c - prev)
            if s != 0:
                sign = s
        prev = c; sides[i] = sign
    nbin = LAST // 5 + 2
    acc = []
    for w in WIDTHS:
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
    mom = np.zeros((len(WS), nd))
    score = np.full((len(WIDTHS), len(WS), len(RS), nd), np.nan); aggr = np.zeros_like(score)
    exits = []                                                    # (fam, si, mult, mgmt) -> (st, tg, mode)
    for fi, fam in enumerate(FAMS):
        for si in range(3):
            st = FIXED[si] if fam == "fixed" else max(1.0, round(VOLF[si] * atr * 4) / 4)
            for mu in MULTS:
                for mo in range(len(MGMT)):
                    exits.append((st, st * mu, mo))
    L = np.full((NEX, nd), np.nan); S = np.full((NEX, nd), np.nan)
    for j, t in enumerate(DECS):
        n = np.searchsorted(m, t)
        if n == 0 or n >= len(m):
            continue
        p = cl[n - 1]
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
        for e, (st, tg, mo) in enumerate(exits):
            L[e, j] = sim(1, p, h, l, c, st, tg, mo); S[e, j] = sim(-1, p, h, l, c, st, tg, mo)
    ok = np.isfinite(L[0])
    tmin = np.array(DECS)
    todmask = np.array([(tmin >= a) & (tmin <= b) for _, a, b in TODS])
    pnl = np.zeros(BASE[:6] + (NEX,), np.float32); opp = np.zeros_like(pnl); trd = np.zeros(BASE[:6], bool)
    for (ki, k), (wi, W), (ri, R), (a, w) in itertools.product(enumerate(KS), enumerate(WS), enumerate(RS), enumerate(WIDTHS)):
        base = ok & (score[a, wi, ri] >= k)
        for di, d in enumerate([mom[wi], -mom[wi], aggr[a, wi, ri], -aggr[a, wi, ri]]):
            sig = base & (d != 0)
            for ti in range(len(TODS)):
                js = np.where(sig & todmask[ti])[0]
                if not len(js):
                    continue
                j = js[0]
                fw, bk = (L, S) if d[j] > 0 else (S, L)
                pnl[ki, wi, ri, a, di, ti] = fw[:, j]; opp[ki, wi, ri, a, di, ti] = bk[:, j]; trd[ki, wi, ri, a, di, ti] = True
    bp = np.zeros((len(WS), 2, len(TODS), NEX), np.float32); bo = np.zeros_like(bp); bt = np.zeros((len(WS), 2, len(TODS)), bool)
    for wi in range(len(WS)):
        for di, d in enumerate((mom[wi], -mom[wi])):
            for ti in range(len(TODS)):
                js = np.where(ok & (d != 0) & todmask[ti])[0]
                if not len(js):
                    continue
                j = js[0]
                fw, bk = (L, S) if d[j] > 0 else (S, L)
                bp[wi, di, ti] = fw[:, j]; bo[wi, di, ti] = bk[:, j]; bt[wi, di, ti] = True
    rep = lambda x: np.repeat(x[..., None], NEX, axis=-1).reshape(-1)          # noqa: E731
    return dict(pnl=pnl.reshape(-1), opp=opp.reshape(-1), trd=rep(trd), bpnl=bp.reshape(-1), bopp=bo.reshape(-1), btrd=rep(bt))


def _worker(args):
    i, path, atr, store = args
    r = session_rows(path, atr)
    for k in ("pnl", "opp", "trd", "bpnl", "bopp", "btrd"):
        a = np.lib.format.open_memmap(os.path.join(store, f"{k}.npy"), mode="r+")
        a[i] = r[k]; a.flush(); del a
    return i


def build():
    t0 = time.time()
    os.makedirs(STORE, exist_ok=True)
    paths = sessions("2010-06-07", "2025-12-31")
    ncpu = len(os.sched_getaffinity(0))
    with Pool(ncpu) as pool:
        rr = pool.map(ranges_pass, paths, chunksize=8)
    ok = [(p, d, r) for p, (d, r) in zip(paths, rr) if r is not None]
    rngs = np.array([r for _, _, r in ok])
    atr = pd.Series(rngs).rolling(20).mean().shift(1).values             # previous 20 sessions
    lab = np.full(len(ok), 1)
    for i in range(len(ok)):
        prev = atr[max(0, i - 252):i]; prev = prev[np.isfinite(prev)]
        if np.isfinite(atr[i]) and len(prev) >= 60:
            q1, q2 = np.quantile(prev, [1 / 3, 2 / 3]); lab[i] = 0 if atr[i] < q1 else (2 if atr[i] >= q2 else 1)
    keep = [i for i in range(len(ok)) if np.isfinite(atr[i])]
    n = len(keep)
    for k, (dt, w) in dict(pnl=(np.float32, NBASE), opp=(np.float32, NBASE), trd=(bool, NBASE),
                           bpnl=(np.float32, NBBASE), bopp=(np.float32, NBBASE), btrd=(bool, NBBASE)).items():
        np.lib.format.open_memmap(os.path.join(STORE, f"{k}.npy"), mode="w+", dtype=dt, shape=(n, w)).flush()
    print(f"ATR pass {time.time() - t0:.0f}s: {len(ok)} sessions, {n} with ATR20; building...", flush=True)
    with Pool(ncpu) as pool:
        pool.map(_worker, [(r, ok[i][0], float(atr[i]), STORE) for r, i in enumerate(keep)], chunksize=2)
    meta = dict(dates=[ok[i][1] for i in keep], atr=[float(atr[i]) for i in keep], regime=[int(lab[i]) for i in keep],
                build_seconds=round(time.time() - t0, 1))
    json.dump(meta, open(os.path.join(STORE, "meta.json"), "w"))
    print(f"built {n} sessions in {meta['build_seconds']} s", flush=True)


# ---------------------------------------------------------------- selection machinery (regime gate = day mask)
def smooth(score, feas, shape, ordered):
    """score/feas [F, C]; neighbours along ordered axes of `shape`; < 2 feasible neighbours -> raw."""
    F = score.shape[0]
    sc = np.where(feas, score, 0).astype(np.float32).reshape((F,) + shape); fe = feas.reshape((F,) + shape).astype(np.float32)
    tot = np.zeros_like(sc); cnt = np.zeros_like(sc)
    for ax in ordered:
        ax1 = ax + 1
        for step in (-1, 1):
            sh = np.roll(sc, step, axis=ax1); fh = np.roll(fe, step, axis=ax1)
            edge = [slice(None)] * sc.ndim; edge[ax1] = 0 if step == 1 else -1
            sh[tuple(edge)] = 0; fh[tuple(edge)] = 0
            tot += sh * fh; cnt += fh
    out = np.where(cnt >= 2, (sc + tot) / (1 + cnt), sc).reshape(F, -1)
    return np.where(feas, out, -np.inf)


class Mat:
    def __init__(self, pnl, opp, trd, blocks, nb, G):
        self.nb, self.G = nb, G
        nD = len(blocks)
        Bm = np.zeros((nb, nD), np.float32); Bm[blocks, np.arange(nD)] = 1
        self.BmG = (Bm[None] * G[:, None, :]).reshape(len(G) * nb, nD)      # [gate*nb, days]
        self.D = Bm.sum(1)
        self.E = (Bm @ G.T).T                                              # eligible days [gate, nb]
        self.ncell = pnl.shape[1] * len(G)
        self.N = self._g(self.BmG @ trd.astype(np.float32))[None]           # [1, nb, cells]
        self.parts = {}
        for name, X in (("p", pnl), ("o", opp)):
            self.parts[name] = dict(s1=X, s2=X * X, nw=(X > 0).astype(np.float32), sw=np.where(X > 0, X, 0).astype(np.float32),
                                    sl=np.where(trd & (X <= 0), X, 0).astype(np.float32))

    def _g(self, Y, P=None):
        """[P*gate*nb, base] -> [P, nb, base*gate] (cell = base*3 + gate)."""
        ng = len(self.G); base = Y.shape[-1]
        Y = Y.reshape((P or 1), ng, self.nb, base).transpose(0, 2, 3, 1).reshape((P or 1), self.nb, base * ng)
        return Y if P else Y[0]

    def stats(self, flips=None):
        if flips is None:
            return {k: self._g(self.BmG @ v, 1) for k, v in self.parts["p"].items()}
        P = flips.shape[0]
        Bk = (self.BmG[None] * (1 - flips[:, None, :])).reshape(P * self.BmG.shape[0], -1)
        Bf = (self.BmG[None] * flips[:, None, :]).reshape(P * self.BmG.shape[0], -1)
        return {k: self._g(Bk @ self.parts["p"][k] + Bf @ self.parts["o"][k], P) for k in self.parts["p"]}


def select(st, N, D, E, folds, shape, ordered):
    """st: dict of [nb, C] for one permutation. Returns the chosen cell per fold (vectorised over folds)."""
    trn = np.array(folds) - 1
    cs = {k: np.cumsum(v, axis=0)[trn] for k, v in st.items()}
    n = np.cumsum(N, axis=0)[trn]
    Dt = np.cumsum(D)[trn][:, None]
    ng = E.shape[0]
    Et = np.repeat(np.cumsum(E, axis=1)[:, trn].T[:, None, :], N.shape[1] // ng, axis=1).reshape(len(folds), -1)
    nl = n - cs["nw"]
    rr = (cs["sw"] / np.maximum(cs["nw"], 1)) / np.maximum(-cs["sl"] / np.maximum(nl, 1), 1e-9)
    feas = (n >= 0.3 * Et) & (rr >= 1.15) & (cs["nw"] > 0) & (nl > 0)
    t = daily_t(cs["s1"], cs["s2"], Dt)
    sm = smooth(t, feas, shape, ordered)
    ch = sm.argmax(1)
    ch[~feas.any(1)] = -1
    return ch


def develop():
    t0 = time.time()
    meta = json.load(open(os.path.join(STORE, "meta.json")))
    dates = np.array(meta["dates"]); nD = len(dates); regime = np.array(meta["regime"])
    G = np.stack([np.ones(nD), (regime >= 1).astype(float), (regime == 2).astype(float)]).astype(np.float32)
    ld = lambda k: np.load(os.path.join(STORE, f"{k}.npy"))                          # noqa: E731
    pnl, opp, trd = ld("pnl"), ld("opp"), ld("trd")
    half = np.array([f"{d[:4]}H{1 if int(d[4:6]) <= 6 else 2}" for d in dates])
    labels = sorted(set(half)); blocks = np.array([labels.index(h) for h in half]); nb = len(labels)
    folds = [labels.index(x) for x in labels if x >= "2014H1"]
    out = dict(sessions=nD, first=dates[0], last=dates[-1], cells=NBASE * 3, bench_cells=NBBASE * 3, folds=[labels[f] for f in folds],
               regime_days={g: int(G[i].sum()) for i, g in enumerate(GATES)})
    print(f"develop: {nD} days, {NBASE * 3} cells; loaded {time.time() - t0:.0f}s", flush=True)

    # --- 0. check: every A6 cell = the A7 cell (fixed exit, no management) on the common days
    a6m = json.load(open(os.path.join(O, "a6_store", "meta.json")))
    a6p = np.load(os.path.join(O, "a6_store", "pnl.npy"), mmap_mode="r")
    a6row = {d: r for d, r in zip(a6m["dates"], a6m["rows"])}
    common = [i for i, d in enumerate(dates) if d in a6row]
    a6x = np.asarray(a6p[[a6row[dates[i]] for i in common]]).reshape((len(common),) + (6, 3, 3, 3, 4, 4, 3, 3))
    a7x = pnl[common].reshape((len(common),) + BASE)[..., 0, :, :, 0]            # fixed family, mgmt none
    maxdiff = float(np.abs(a6x - a7x).max())
    out["a6_check"] = dict(common_days=len(common), cells=int(np.prod(a6x.shape[1:])), max_abs_diff_pt=maxdiff)
    print("A6 check:", out["a6_check"], flush=True)
    if maxdiff > 1e-4:
        json.dump(out, open(os.path.join(O, "results_a7_dev.json"), "w"), indent=1); sys.exit("A6 cells not reproduced: stop")
    del a6x, a7x

    M = Mat(pnl, opp, trd, blocks, nb, G)
    MB = Mat(ld("bpnl"), ld("bopp"), ld("btrd"), blocks, nb, G)
    print(f"matrices ready {time.time() - t0:.0f}s", flush=True)
    st = {k: v[0] for k, v in M.stats().items()}; bst = {k: v[0] for k, v in MB.stats().items()}
    ch = select(st, M.N[0], M.D, M.E, folds, SHAPE, ORDERED)
    bch = select(bst, MB.N[0], MB.D, MB.E, folds, B_SHAPE, B_ORDERED)
    test = np.isin(blocks, folds)

    def series(X, T, chosen):
        s = np.zeros(nD, np.float32); tr = np.zeros(nD, bool)
        for f, c in zip(folds, chosen):
            if c < 0:
                continue
            base, g = divmod(int(c), 3); d = blocks == f
            s[d] = X[d, base] * G[g, d]; tr[d] = T[d, base] & (G[g, d] > 0)
        return s[test], tr[test]
    oos, otr = series(pnl, trd, ch)
    boos, btr = series(MB.parts["p"]["s1"], ld("btrd"), bch)

    def summary(s, traded):
        usd = s * USD; cum = np.cumsum(usd); dd = float((cum - np.maximum.accumulate(np.maximum(cum, 0))).min())
        tr = s[traded]; w, l = tr[tr > 0], tr[tr <= 0]
        return dict(days=int(len(s)), trades=int(traded.sum()), daily_t=round(float(daily_t(s.sum(), (s * s).sum(), len(s))), 2),
                    usd_per_day=round(float(usd.mean()), 2), usd_per_year=round(float(usd.mean() * 252)),
                    pt_per_trade=round(float(tr.mean()), 3) if len(tr) else None, win_pct=round(100 * float((tr > 0).mean()), 1) if len(tr) else None,
                    rr=round(float(w.mean() / -l.mean()), 2) if len(w) and len(l) else None, max_dd_usd=round(dd),
                    worst_day_usd=round(float(usd.min())), total_usd=round(float(usd.sum())))
    out["walk_forward"] = dict(battle=summary(oos, otr), benchmark=summary(boos, btr))
    tdates = dates[test]; tb = blocks[test]
    out["folds_detail"] = [dict(fold=labels[f], cell=decode(c) if c >= 0 else None, usd=round(float(oos[tb == f].sum() * USD)),
                                trades=int(otr[tb == f].sum()), bench_cell=decode(bc, True) if bc >= 0 else None,
                                bench_usd=round(float(boos[tb == f].sum() * USD))) for f, c, bc in zip(folds, ch, bch)]
    out["folds_positive_pct"] = round(100 * float(np.mean([x["usd"] > 0 for x in out["folds_detail"]])), 1)
    ys = pd.Series(oos * USD, index=tdates).groupby(lambda x: x[:4]).sum(); bys = pd.Series(boos * USD, index=tdates).groupby(lambda x: x[:4]).sum()
    out["by_year"] = {y: dict(battle=round(float(ys[y])), benchmark=round(float(bys[y]))) for y in ys.index}
    rt = regime[test]
    out["by_regime"] = {["low", "mid", "high"][i]: dict(days=int((rt == i).sum()), battle_usd_per_day=round(float((oos[rt == i] * USD).mean()), 2),
                                                        bench_usd_per_day=round(float((boos[rt == i] * USD).mean()), 2)) for i in range(3)}
    print("walk-forward:", out["walk_forward"], f"{time.time() - t0:.0f}s", flush=True)

    # --- 1. permutation null = risk management on random-direction entries (whole procedure, 1,000 runs)
    rngp = np.random.default_rng(20261203)
    NPERM, BATCH = 1000, 8
    actual_t = float(daily_t(oos.sum(), (oos * oos).sum(), len(oos)))
    null_t, null_usd = [], []
    Dtest = float(sum(M.D[f] for f in folds))
    for b0 in range(0, NPERM, BATCH):
        flips = (rngp.random((BATCH, nD)) < 0.5).astype(np.float32)
        stp = M.stats(flips)
        for p in range(BATCH):
            sp = {k: v[p] for k, v in stp.items()}
            c_p = select(sp, M.N[0], M.D, M.E, folds, SHAPE, ORDERED)
            s1 = sum(float(sp["s1"][f, c]) for f, c in zip(folds, c_p) if c >= 0)
            s2 = sum(float(sp["s2"][f, c]) for f, c in zip(folds, c_p) if c >= 0)
            null_t.append(float(daily_t(np.array(s1), np.array(s2), Dtest))); null_usd.append(s1 / Dtest * 252 * USD)
        del stp
        if (b0 // BATCH) % 10 == 0:
            el = time.time() - t0
            print(f"  permutations {b0 + BATCH}/{NPERM} ({el:.0f}s)", flush=True)
    null_t = np.array(null_t); null_usd = np.array(null_usd)
    out["permutation"] = dict(n=NPERM, actual_t=round(actual_t, 3), null_mean=round(float(null_t.mean()), 3), null_sd=round(float(null_t.std(ddof=1)), 3),
                              z=round(float((actual_t - null_t.mean()) / null_t.std(ddof=1)), 2), p=round(float((1 + (null_t >= actual_t).sum()) / (NPERM + 1)), 4),
                              random_entry_usd_per_year=dict(mean=round(float(null_usd.mean())), p5=round(float(np.percentile(null_usd, 5))),
                                                             p95=round(float(np.percentile(null_usd, 95)))))
    print("permutation:", out["permutation"], f"{time.time() - t0:.0f}s", flush=True)

    # --- 2. the procedure on all development (the cell that would be traded), marginals, top cells
    D_all = float(nD)
    tot = {k: v.sum(0) for k, v in st.items()}; n = M.N[0].sum(0)
    Eall = np.tile(M.E.sum(1), NBASE)
    nl = n - tot["nw"]
    rr = (tot["sw"] / np.maximum(tot["nw"], 1)) / np.maximum(-tot["sl"] / np.maximum(nl, 1), 1e-9)
    feas = (n >= 0.3 * Eall) & (rr >= 1.15) & (tot["nw"] > 0) & (nl > 0)
    raw = daily_t(tot["s1"], tot["s2"], D_all)
    sm = smooth(raw[None], feas[None], SHAPE, ORDERED)[0]
    final = int(np.argmax(sm))
    out["feasible_cells"] = int(feas.sum())
    out["final_cell"] = dict(cell=decode(final), raw_daily_t=round(float(raw[final]), 2), smoothed=round(float(sm[final]), 2), trades=int(n[final]),
                             usd_per_year=round(float(tot["s1"][final] / D_all * 252 * USD)), rr=round(float(rr[final]), 2))
    top = np.argsort(-np.where(feas, raw, -np.inf))[:20]
    out["top20_raw"] = [dict(cell=decode(c), raw_t=round(float(raw[c]), 2), smoothed=round(float(sm[c]), 2), trades=int(n[c]),
                             usd_per_year=round(float(tot["s1"][c] / D_all * 252 * USD)), rr=round(float(rr[c]), 2)) for c in top]
    gt = np.where(feas, sm, np.nan).reshape(SHAPE)
    vals = dict(k=KS, W=WS, R=RS, width=WIDTHS, dir=DIRS, tod=[t[0] for t in TODS], exit=FAMS, stop=["s1", "s2", "s3"], mult=MULTS, mgmt=MGMT, gate=GATES)
    out["marginals_smoothed_t"] = {}
    for ax, name in enumerate(AXES):
        out["marginals_smoothed_t"][name] = {}
        for i, v in enumerate(vals[name]):
            x = np.take(gt, i, axis=ax).reshape(-1); x = x[np.isfinite(x)]
            out["marginals_smoothed_t"][name][str(v)] = dict(feasible=int(len(x)), best=round(float(x.max()), 2) if len(x) else None,
                                                             median=round(float(np.median(x)), 2) if len(x) else None)

    # --- 3. deflated Sharpe, measured bar over all feasible cells (gated columns)
    fc = np.where(feas)[0]
    base, g = np.divmod(fc, 3)
    rngd = np.random.default_rng(7)
    maxsr = np.full(1000, -np.inf)
    CH = 20000
    Cs = [rngd.multinomial(nD, np.full(nD, 1 / nD), size=50).astype(np.float32) for _ in range(20)]
    for c0 in range(0, len(fc), CH):
        X = pnl[:, base[c0:c0 + CH]] * G[g[c0:c0 + CH]].T
        X = X - X.mean(0, keepdims=True); X2 = X * X
        for bi, C in enumerate(Cs):
            mean = (C @ X) / nD; sd = np.sqrt(np.maximum((C @ X2) / nD - mean ** 2, 1e-12))
            maxsr[bi * 50:(bi + 1) * 50] = np.maximum(maxsr[bi * 50:(bi + 1) * 50], (mean / sd).max(1))
        del X, X2
    cand = float((tot["s1"][final] / D_all) / np.sqrt(max((tot["s2"][final] - tot["s1"][final] ** 2 / D_all) / (D_all - 1), 1e-12)))
    out["deflated_sharpe"] = dict(candidate_daily_sharpe=round(cand, 4), null_max_mean=round(float(maxsr.mean()), 4),
                                  null_max_p95=round(float(np.percentile(maxsr, 95)), 4), p=round(float((1 + (maxsr >= cand).sum()) / 1001), 4))
    print("deflated Sharpe:", out["deflated_sharpe"], f"{time.time() - t0:.0f}s", flush=True)

    # --- 4. PBO by CSCV over feasible cells
    S_ = 16
    cb = np.minimum((np.arange(nD) * S_) // nD, S_ - 1)
    b1 = np.zeros((S_, len(fc)), np.float32); b2 = np.zeros_like(b1)
    for c0 in range(0, len(fc), CH):
        X = pnl[:, base[c0:c0 + CH]] * G[g[c0:c0 + CH]].T
        for s in range(S_):
            xs = X[cb == s]; b1[s, c0:c0 + CH] = xs.sum(0); b2[s, c0:c0 + CH] = (xs * xs).sum(0)
        del X
    bd = np.bincount(cb, minlength=S_).astype(float)
    lam = []
    for sp in itertools.combinations(range(S_), S_ // 2):
        isb = np.zeros(S_, bool); isb[list(sp)] = True
        ti = daily_t(b1[isb].sum(0), b2[isb].sum(0), bd[isb].sum()); to = daily_t(b1[~isb].sum(0), b2[~isb].sum(0), bd[~isb].sum())
        bst_ = int(np.argmax(ti)); w = (np.sum(to < to[bst_]) + 0.5) / (len(to) + 1); lam.append(np.log(w / (1 - w)))
    lam = np.array(lam)
    out["pbo"] = dict(splits=len(lam), pbo=round(float((lam <= 0).mean()), 4), median_logit=round(float(np.median(lam)), 3))
    print("PBO:", out["pbo"], f"{time.time() - t0:.0f}s", flush=True)

    # --- 5. Gates
    diff = (oos - boos) * USD
    rngb = np.random.default_rng(11)
    bm = np.array([diff[rngb.integers(0, len(diff), len(diff))].mean() for _ in range(10000)])
    out["gate_c"] = dict(mean_diff_usd_day=round(float(diff.mean()), 2), p_battle_better=round(float((bm > 0).mean()), 4),
                         materiality_floor=round(max(0.1 * abs(float(boos.mean() * USD)), 2.0), 2))
    Wb, Bb = out["walk_forward"]["battle"], out["walk_forward"]["benchmark"]
    gA = dict(perm_z=out["permutation"]["z"] >= 3.0, perm_p=out["permutation"]["p"] <= 0.05, pbo=out["pbo"]["pbo"] <= 0.5,
              deflated_sharpe=out["deflated_sharpe"]["p"] <= 0.05, folds_positive=out["folds_positive_pct"] >= 70,
              worst_day=Wb["worst_day_usd"] >= -2000, rr=(Wb["rr"] or 0) >= 1.15)
    gB = Wb["max_dd_usd"] >= Bb["max_dd_usd"]
    gC = out["gate_c"]["p_battle_better"] >= 0.90 and out["gate_c"]["mean_diff_usd_day"] >= out["gate_c"]["materiality_floor"]
    out["gates"] = dict(A={k: bool(v) for k, v in gA.items()}, A_pass=bool(all(gA.values())), B_pass=bool(gB), C_pass=bool(gC))
    out["ABC_pass"] = bool(all(gA.values()) and gB and gC)
    out["seconds"] = round(time.time() - t0)
    json.dump(out, open(os.path.join(O, "results_a7_dev.json"), "w"), indent=1, default=str)
    print(json.dumps(dict(gates=out["gates"], ABC_pass=out["ABC_pass"]), default=str), flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"build": build, "develop": develop}.get(cmd, lambda: sys.exit(__doc__))()
