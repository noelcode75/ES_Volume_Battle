"""VPB analysis per RULES.md. Development only unless a cell passes every bar."""
import json, sys
import numpy as np
import pandas as pd

O = "research_out/volprofile_battle_20261202"
rng = np.random.default_rng(20261202)


def cl_ols(X, y, g):
    XtX = np.linalg.inv(X.T @ X)
    b = XtX @ X.T @ y
    e = y - X @ b
    G = g.max() + 1
    sc = np.zeros((G, X.shape[1]))
    np.add.at(sc, g, X * e[:, None])
    V = XtX @ (sc.T @ sc) @ XtX * G / (G - 1)
    return b, np.sqrt(np.diag(V))


def cell_data(ev, pcol, ocol):
    d = ev[(ev[pcol] != 0) & (ev[ocol] != 0)].copy()
    cols = ["mom"] + (["side"] if ocol == "o3" else [])
    X = np.column_stack([np.ones(len(d))] + [d[c].to_numpy(float) for c in cols] + [d[pcol].to_numpy(float)])
    g = pd.factorize(d.date)[0]
    return d, X, d[ocol].to_numpy(float), g


def tstat(X, y, g):
    b, se = cl_ols(X, y, g)
    return b[-1], b[-1] / se[-1]


def summarise(ev, pcol, ocol):
    d, X, y, g = cell_data(ev, pcol, ocol)
    p = d[pcol].to_numpy()
    hit = (p == y).mean()
    pu = (y > 0).mean(); su = (p > 0).mean()
    drift = su * pu + (1 - su) * (1 - pu)
    momhit = (d.mom.to_numpy() == y)[d.mom.to_numpy() != 0].mean()
    coef, t = tstat(X, y, g)
    yrs = {}
    for yr, dd in d.groupby(d.date.str[:4]):
        _, Xy, yy, gy = cell_data(dd, pcol, ocol)
        if len(yy) > 50:
            yrs[yr] = float(np.linalg.lstsq(Xy, yy, rcond=None)[0][-1])
    early = d[d.s <= 5400]
    _, Xe, ye, ge = cell_data(early, pcol, ocol)
    ce, te = tstat(Xe, ye, ge) if len(ye) > 100 else (np.nan, np.nan)
    return dict(n=len(d), sessions=int(g.max() + 1), hit=hit, drift=drift, edge_pts=100 * (hit - drift),
                mom_hit=momhit, corr_with_mom=float(np.corrcoef(p, d.mom)[0, 1]),
                coef=float(coef), t=float(t), years_pos=sum(v > 0 for v in yrs.values()),
                years=yrs, early_t=float(te), early_n=len(ye))


def perm_null(cells, n=1000):
    prep = []
    for ev, pcol, ocol in cells:
        d, X, y, g = cell_data(ev, pcol, ocol)
        prep.append((X, y, g))
    mx = []
    for _ in range(n):
        best = 0
        for X, y, g in prep:
            fl = rng.choice([-1.0, 1.0], g.max() + 1)[g]
            Xp = X.copy(); Xp[:, -1] *= fl
            best = max(best, abs(tstat(Xp, y, g)[1]))
        mx.append(best)
    return np.array(mx)


if __name__ == "__main__":
    evs = {"A": pd.read_parquet(f"{O}/events_opt.parquet"), "E": pd.read_parquet(f"{O}/events_es.parquet")}
    dev = {a: e[e.date < "20250101"] for a, e in evs.items()}
    cells = [(a, p, o) for a in "AE" for p in ("p1", "p2", "p3") for o in ("o1", "o2", "o3")]
    res = {f"{a}|{p}|{o}": summarise(dev[a], p, o) for a, p, o in cells}
    null = perm_null([(dev[a], p, o) for a, p, o in cells], int(sys.argv[1]) if len(sys.argv) > 1 else 1000)
    q95 = float(np.quantile(null, 0.95))
    for k, r in res.items():
        r["pass_dev"] = bool(r["edge_pts"] >= 2 and r["t"] >= 3 and r["years_pos"] >= 4 and r["t"] > q95)
    sealed = {}
    for k, r in res.items():
        if r["pass_dev"]:
            a, p, o = k.split("|")
            sealed[k] = summarise(evs[a][evs[a].date >= "20250101"], p, o)
    out = dict(null_max_t_q95=q95, cells=res, sealed=sealed,
               events={a: dict(total=len(e), dev=len(dev[a]), dev_sessions=dev[a].date.nunique()) for a, e in evs.items()})
    json.dump(out, open(f"{O}/results.json", "w"), indent=1, default=float)
    print(f"null max|t| 95% = {q95:.2f}")
    print(f"{'cell':12s} {'n':>6s} {'hit':>6s} {'drift':>6s} {'edge':>6s} {'momhit':>6s} {'corrM':>6s} {'t':>6s} {'yrs+':>4s} {'earlyt':>6s} pass")
    for k, r in res.items():
        print(f"{k:12s} {r['n']:6d} {r['hit']:6.3f} {r['drift']:6.3f} {r['edge_pts']:6.2f} {r['mom_hit']:6.3f} "
              f"{r['corr_with_mom']:6.2f} {r['t']:6.2f} {r['years_pos']:4d} {r['early_t']:6.2f} {r['pass_dev']}")
    print("sealed opened for:", list(sealed) or "none")
