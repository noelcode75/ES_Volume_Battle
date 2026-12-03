"""VPB amendment A1: trade ES on ES-arm battle events. python vpb/es_trade.py [perm_draws]"""
import glob, json, os, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import extract as x
from analyze import cl_ols

O = "research_out/volprofile_battle_20261202"
STOPS = [2, 4, 6]; MULTS = [1, 2, 3, 5]
SHAPES = [(s, s * m) for s in STOPS for m in MULTS]
COST = 0.35


def bars(path):
    d = pd.read_csv(path, usecols=["ts_event", "high", "low", "close"])
    ts = pd.to_datetime(d.ts_event, utc=True).dt.tz_convert("America/New_York")
    sec = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
    k = (sec >= 0) & (sec < 6000)
    return sec[k], d.high.to_numpy()[k], d.low.to_numpy()[k], d.close.to_numpy()[k]


def sim(hi, lo, cl, entry, stop, tgt, side):
    if side > 0:
        hs = np.where(lo <= entry - stop)[0]; ht = np.where(hi >= entry + tgt)[0]
    else:
        hs = np.where(hi >= entry + stop)[0]; ht = np.where(lo <= entry - tgt)[0]
    i_s = hs[0] if len(hs) else 10**9; i_t = ht[0] if len(ht) else 10**9
    if i_s == 10**9 and i_t == 10**9:
        g = side * (cl[-1] - entry) if len(cl) else 0.0
    elif i_s <= i_t:
        g = -stop
    else:
        g = tgt
    return g - COST


def session(path):
    rows = x.do_es(path)
    if not rows:
        return []
    sec, hi, lo, cl = bars(path)
    out = []
    for r in rows:
        pre = np.where(sec < r["s"])[0]
        post = np.where(sec >= r["s"])[0]
        if not len(pre) or len(post) < 30:
            continue
        e = cl[pre[-1]]
        h, l, c = hi[post], lo[post], cl[post]
        L = [sim(h, l, c, e, s, t, 1) for s, t in SHAPES]
        S = [sim(h, l, c, e, s, t, -1) for s, t in SHAPES]
        out.append(dict(date=r["date"], s=r["s"], p1=r["p1"], p2=r["p2"], mom=r["mom"],
                        absorbed=int(r["p2"] * r["mom"] < 0), L=L, S=S))
    return out


def sig(d, name):
    if name == "P1": return d.p1.to_numpy()
    if name == "P2": return d.p2.to_numpy()
    if name == "P4": return np.where(d.absorbed == 1, d.mom, 0)
    return d.mom.to_numpy()


def pnl(d, p, j):
    L = np.stack(d.L.to_numpy())[:, j]; S = np.stack(d.S.to_numpy())[:, j]
    return np.where(p > 0, L, S)


def mean_t(v, g):
    b, se = cl_ols(np.ones((len(v), 1)), v, g)
    return b[0], b[0] / se[0]


if __name__ == "__main__":
    from multiprocessing import Pool
    ndraw = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    f = f"{O}/es_trades.pkl"
    if not os.path.exists(f):
        with Pool(40) as pool:
            rows = [r for rs in pool.imap_unordered(session, sorted(glob.glob(x.ES + "/*.csv.gz")), 4) for r in rs]
        pd.DataFrame(rows).to_pickle(f)
    ev = pd.read_pickle(f)
    dev = ev[ev.date < "20250101"].reset_index(drop=True)
    res = {}; prep = []
    for name in ("P1", "P2", "P4", "MOM"):
        p = sig(dev, name); k = p != 0
        d = dev[k]; pk = p[k]; g = pd.factorize(d.date)[0]
        momk = d.mom.to_numpy()
        for j, (st, tg) in enumerate(SHAPES):
            v = pnl(d, pk, j)
            m, t = mean_t(v, g)
            yrs = {y: float(v[(d.date.str[:4] == y).to_numpy()].mean()) for y in sorted(d.date.str[:4].unique())}
            vs = {}
            if name != "MOM":
                ok = momk != 0
                dif = v[ok] - pnl(d[ok], momk[ok], j)
                vs = dict(zip(("diff", "t"), mean_t(dif, pd.factorize(d.date[ok])[0])))
            res[f"{name}|s{st}|t{tg}"] = dict(n=int(len(v)), win=float((v > 0).mean()), mean=float(m), t=float(t),
                                              usd_es=float(m * 50), years_pos=sum(a > 0 for a in yrs.values()),
                                              years=yrs, vs_mom=vs)
            L = np.stack(d.L.to_numpy())[:, j]; S = np.stack(d.S.to_numpy())[:, j]
            prep.append((pk, L, S, g))
    rng = np.random.default_rng(1202)
    mx = []
    for _ in range(ndraw):
        best = -9
        for pk, L, S, g in prep:
            fl = rng.choice([-1, 1], g.max() + 1)[g]
            v = np.where(pk * fl > 0, L, S)
            best = max(best, mean_t(v, g)[1])
        mx.append(best)
    q95 = float(np.quantile(mx, 0.95))
    for k, r in res.items():
        r["pass_dev"] = bool(r["t"] >= 3 and r["t"] > q95 and r["years_pos"] >= 4 and
                             (k.startswith("MOM") or r["vs_mom"].get("t", 0) >= 2))
    json.dump(dict(null_max_t_q95=q95, cells=res), open(f"{O}/results_es_trade.json", "w"), indent=1, default=float)
    print(f"random-direction null: 95th pct of max t over 48 cells = {q95:.2f}")
    print(f"{'cell':14s} {'n':>6s} {'win':>5s} {'pts/tr':>7s} {'$ES':>6s} {'t':>6s} {'yrs+':>4s} {'vsMOM':>7s} {'t':>5s} pass")
    for k, r in res.items():
        vm = r["vs_mom"]
        print(f"{k:14s} {r['n']:6d} {r['win']:5.2f} {r['mean']:7.3f} {r['usd_es']:6.1f} {r['t']:6.2f} {r['years_pos']:4d} "
              f"{vm.get('diff', float('nan')):7.3f} {vm.get('t', float('nan')):5.2f} {r['pass_dev']}")
