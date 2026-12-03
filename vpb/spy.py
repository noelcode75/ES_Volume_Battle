"""VPB amendment A2: SPY tape arm (hit-rate cells + SPY trading). python vpb/spy.py [perm_draws]"""
import glob, json, os, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from extract import pick_battle, predictors
from analyze import cl_ols

TAPE = "/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/tape/SPY"  # read-only: Vertical_3Bag tape recordings
O = "research_out/volprofile_battle_20261202"
SHAPES = [(s, s * m) for s in (0.2, 0.4, 0.6) for m in (1, 2, 3, 5)]
COST = 0.02


def et_sec(ts):
    t = pd.to_datetime(ts, utc=True, format="ISO8601").dt.tz_convert("America/New_York")
    return (t.dt.hour * 3600 + t.dt.minute * 60 + t.dt.second + t.dt.microsecond / 1e6 - 34200).to_numpy()


def session(day):
    try:
        tr = pd.read_json(f"{TAPE}/{day}/trades.jsonl.gz", lines=True)
        qu = pd.read_json(f"{TAPE}/{day}/quotes.jsonl.gz", lines=True)
    except Exception:
        return [], []
    if len(tr) < 10000 or len(qu) < 1000:
        return [], []
    tr["sec"] = et_sec(tr.ts); qu["sec"] = et_sec(qu.ts)
    tr = tr[(tr.sec >= 0) & (tr.sec < 23400)].sort_values("sec", kind="stable")
    qu = qu[(qu.sec >= 0) & (qu.sec < 23400) & (qu.b > 0) & (qu.a > 0)].sort_values("sec", kind="stable")
    m = pd.merge_asof(tr, qu[["sec", "b", "a"]], on="sec", allow_exact_matches=False)
    px = m.px.to_numpy(); b = m.b.to_numpy(); a = m.a.to_numpy(); mid = (a + b) / 2
    sg = np.where(px >= a, 1, np.where(px <= b, -1, np.sign(px - mid)))
    sg = np.where(np.isnan(a), 0, sg).astype(float)
    tick = np.sign(np.diff(px, prepend=px[0]))
    last = 0
    for i in range(len(sg)):  # tick rule for mid / unquoted prints
        if tick[i] != 0:
            last = tick[i]
        if sg[i] == 0:
            sg[i] = last
    good = (px <= a + 0.05) & (px >= b - 0.05) & ~np.isnan(a)
    px = px[good]; sg = sg[good]
    sec = m.sec.to_numpy()[good]; sz = m.sz.to_numpy()[good]
    qu = qu[qu.a > qu.b]
    qs = qu.sec.to_numpy(); qm = ((qu.a + qu.b) / 2).to_numpy()
    lo = np.floor(px.min() * 10) / 10 - 0.1
    lev = np.floor((px - lo) * 10 + 1e-6).astype(int)
    nL = lev.max() + 2
    bins = (sec // 300).astype(int)
    bull = np.zeros((78, nL)); bear = np.zeros((78, nL))
    np.add.at(bull, (bins, lev), np.where(sg > 0, sz, 0))
    np.add.at(bear, (bins, lev), np.where(sg < 0, sz, 0))
    close = qm[-1]
    ev, trades = [], []
    for j in range(64):  # 09:45 .. 15:00
        s_t = 900 + 300 * j; b_end = s_t // 300
        i_now = np.searchsorted(qs, s_t) - 1; i_prev = np.searchsorted(qs, s_t - 900) - 1
        if i_now < 0 or i_prev < 0:
            continue
        P, Pp = qm[i_now], qm[i_prev]
        Lv = lo + np.arange(nL) / 10 + 0.05
        cand = np.where(np.abs(Lv - P) <= 0.80)[0]
        if len(cand) < 3:
            continue
        bw = bull[b_end - 3:b_end, cand].sum(0); sw = bear[b_end - 3:b_end, cand].sum(0)
        i = pick_battle(bw, sw)
        if i is None:
            continue
        k = cand[i]; K = Lv[k]
        p1, p2, p3, mom = predictors(bull[:, k], bear[:, k], b_end, P, Pp)
        path = qm[i_now + 1:]; ps = qs[i_now + 1:]
        up = np.where(path >= P + 1.0)[0]; dn = np.where(path <= P - 1.0)[0]
        iu = up[0] if len(up) else 10**9; idn = dn[0] if len(dn) else 10**9
        o1 = 0 if iu == idn else (1 if iu < idn else -1)
        ev.append(dict(date=day, arm="S", s=s_t, K=K, F=P, p1=p1, p2=p2, p3=p3, mom=mom,
                       side=int(np.sign(P - K)), o1=o1, o2=int(np.sign(close - P)), o3=int(np.sign(close - K))))
        pth = path[ps < 23340]  # exit by 15:59
        if len(pth) < 10:
            continue
        L, S = [], []
        for st, tg in SHAPES:
            for side, acc in ((1, L), (-1, S)):
                rel = side * (pth - P)
                hs = np.where(rel <= -st)[0]; ht = np.where(rel >= tg)[0]
                a_, b_ = (hs[0] if len(hs) else 10**9), (ht[0] if len(ht) else 10**9)
                g = rel[-1] if a_ == b_ == 10**9 else (-st if a_ <= b_ else tg)
                acc.append(g - COST)
        trades.append(dict(date=day, s=s_t, p1=p1, p2=p2, mom=mom, absorbed=int(p2 * mom < 0), L=L, S=S))
    return ev, trades


if __name__ == "__main__":
    from multiprocessing import Pool
    import analyze as an
    import es_trade as et
    nd = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    days = sorted(os.listdir(TAPE))
    with Pool(32) as p:
        res = p.map(session, days)
    ev = pd.DataFrame([r for e, _ in res for r in e]); tr = pd.DataFrame([r for _, t in res for r in t])
    ev.to_parquet(f"{O}/events_spy.parquet"); tr.to_pickle(f"{O}/spy_trades.pkl")
    ds = sorted(ev.date.unique()); half = ds[len(ds) // 2]
    print(f"sessions {len(ds)} ({ds[0]}..{ds[-1]}), events {len(ev)}, trades {len(tr)}")
    # hit-rate cells
    cells = [("p1", o) for o in ("o1", "o2", "o3")] + [("p2", o) for o in ("o1", "o2", "o3")]
    hit = {f"S|{p}|{o}": an.summarise(ev, p, o) for p, o in cells}
    nullh = an.perm_null([(ev, p, o) for p, o in cells], nd); qh = float(np.quantile(nullh, 0.95))
    for k, r in hit.items():
        _, pp, oo = k.split("|")
        h1 = an.summarise(ev[ev.date < half], pp, oo)["coef"]; h2 = an.summarise(ev[ev.date >= half], pp, oo)["coef"]
        r["halves"] = [h1, h2]
        r["pass"] = bool(r["edge_pts"] >= 2 and r["t"] >= 3 and r["t"] > qh and h1 > 0 and h2 > 0)
    print(f"\nHIT-RATE cells (luck 95% = {qh:.2f})")
    print(f"{'cell':10s} {'n':>5s} {'hit':>6s} {'drift':>6s} {'edge':>6s} {'momhit':>6s} {'t':>6s} {'half1':>7s} {'half2':>7s} pass")
    for k, r in hit.items():
        print(f"{k:10s} {r['n']:5d} {r['hit']:6.3f} {r['drift']:6.3f} {r['edge_pts']:6.2f} {r['mom_hit']:6.3f} {r['t']:6.2f} "
              f"{r['halves'][0]:7.3f} {r['halves'][1]:7.3f} {r['pass']}")
    # trading cells
    out = {}; prep = []
    for name in ("P1", "P2", "P4", "MOM"):
        pv = et.sig(tr, name); k = pv != 0; d = tr[k]; pk = pv[k]; g = pd.factorize(d.date)[0]; mk = d.mom.to_numpy()
        for j, (st, tg) in enumerate(SHAPES):
            v = et.pnl(d, pk, j); m, t = et.mean_t(v, g)
            hv = [float(v[(d.date < half).to_numpy()].mean()), float(v[(d.date >= half).to_numpy()].mean())]
            vs = {}
            if name in ("P1", "P2"):
                ok = mk != 0; dif = v[ok] - et.pnl(d[ok], mk[ok], j)
                vs = dict(zip(("diff", "t"), et.mean_t(dif, pd.factorize(d.date[ok])[0])))
            out[f"{name}|s{st}|t{tg:g}"] = dict(n=int(len(v)), win=float((v > 0).mean()), mean=float(m), t=float(t),
                                                halves=hv, vs_mom=vs)
            prep.append((pk, np.stack(d.L.to_numpy())[:, j], np.stack(d.S.to_numpy())[:, j], g))
    rng = np.random.default_rng(7)
    mx = []
    for _ in range(nd):
        best = -99
        for pk, L, S, g in prep:
            fl = rng.choice([-1, 1], g.max() + 1)[g]
            best = max(best, et.mean_t(np.where(pk * fl > 0, L, S), g)[1])
        mx.append(best)
    qt = float(np.quantile(mx, 0.95))
    for k, r in out.items():
        r["pass"] = bool(r["t"] >= 3 and r["t"] > qt and min(r["halves"]) > 0 and
                         (not r["vs_mom"] or r["vs_mom"]["t"] >= 2) and not k.startswith("P4"))
    print(f"\nTRADING cells, $/share (x100 = per 100 shares); random-direction 95% of best t = {qt:.2f}")
    print(f"{'cell':16s} {'n':>5s} {'win':>5s} {'$/sh':>7s} {'t':>6s} {'half1':>7s} {'half2':>7s} {'vsMOM':>7s} {'t':>5s} pass")
    for k, r in out.items():
        vm = r["vs_mom"]
        print(f"{k:16s} {r['n']:5d} {r['win']:5.2f} {r['mean']:7.4f} {r['t']:6.2f} {r['halves'][0]:7.4f} {r['halves'][1]:7.4f} "
              f"{vm.get('diff', float('nan')):7.4f} {vm.get('t', float('nan')):5.2f} {r['pass']}")
    json.dump(dict(luck_hit_q95=qh, luck_trade_q95=qt, hit=hit, trade=out, sessions=len(ds)),
              open(f"{O}/results_spy.json", "w"), indent=1, default=float)
