"""VPB event extraction. See research_out/volprofile_battle_20261202/RULES.md.

python vpb/extract.py opt|es <out.parquet> [workers]
"""
import os, sys, glob
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

TS = "/srv/ticks2tb/tickfeat/v1/trades_signed"
SP = "/srv/ticks2tb/tickfeat/v1/spot"
ES = "/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_1s"
OPEN_MS = 34_200_000
NB = 78  # 5-min bins in a session


def load_spot(date):
    f = f"{SP}/{date}.npz"
    if not os.path.exists(f):
        return None
    s = np.load(f)["spot"].astype(float)
    ok = np.isfinite(s)
    if ok.sum() < 1000:
        return None
    return s


def outcomes(spot, s_t, K):
    F = spot[s_t]
    fin = np.where(np.isfinite(spot))[0]
    close = spot[fin[-1]]
    path = spot[s_t + 1:]
    up = np.where(path >= F + 10)[0]
    dn = np.where(path <= F - 10)[0]
    iu = up[0] if len(up) else 10**9
    idn = dn[0] if len(dn) else 10**9
    o1 = 0 if iu == idn else (1 if iu < idn else -1)
    o2 = int(np.sign(close - F))
    o3 = int(np.sign(close - K))
    return o1, o2, o3


def predictors(bull, bear, b_end, F_t, F_prev):
    """bull/bear: per-bin arrays for one level; window = bins b_end-3..b_end-1."""
    w = slice(b_end - 3, b_end)
    B, S = bull[w].sum(), bear[w].sum()
    eB = bull[b_end - 1] - bull[b_end - 3:b_end - 1].mean()
    eS = bear[b_end - 1] - bear[b_end - 3:b_end - 1].mean()
    p1 = int(np.sign(eB - eS))
    agg = int(np.sign(B - S))
    p2 = agg
    move = F_t - F_prev
    p3 = -agg if (agg != 0 and agg * move <= 0) else 0
    mom = int(np.sign(move))
    return p1, p2, p3, mom


def pick_battle(bullW, bearW):
    mB, mS = bullW.mean(), bearW.mean()
    if mB <= 0 or mS <= 0:
        return None
    ok = (bullW >= 2 * mB) & (bearW >= 2 * mS)
    if not ok.any():
        return None
    score = np.minimum(bullW / mB, bearW / mS)
    score[~ok] = -1
    return int(np.argmax(score))


def do_opt(path):
    date = os.path.basename(path)[:8]
    spot = load_spot(date)
    if spot is None:
        return []
    t = pq.read_table(path, columns=["t", "strike", "size", "sign", "cclass", "delta", "F"]).to_pandas()
    t = t[(t.cclass == 0) & (t.sign != 0) & np.isfinite(t.delta) & np.isfinite(t.F)]
    t = t[(t.strike - t.F).abs() <= 40]
    t["b"] = (t.t - OPEN_MS) // 300_000
    t = t[(t.b >= 0) & (t.b < NB)]
    if len(t) == 0:
        return []
    flow = (t.sign * t["size"] * t.delta).to_numpy()
    Ks = np.unique(t.strike.to_numpy())
    ki = np.searchsorted(Ks, t.strike.to_numpy())
    b = t.b.to_numpy().astype(int)
    bull = np.zeros((NB, len(Ks)))
    bear = np.zeros((NB, len(Ks)))
    np.add.at(bull, (b, ki), np.where(flow > 0, flow, 0))
    np.add.at(bear, (b, ki), np.where(flow < 0, -flow, 0))
    rows = []
    for j in range(58):  # 09:45 .. 14:30
        s_t = 900 + 300 * j
        b_end = s_t // 300
        F_t, F_prev = spot[s_t], spot[s_t - 900]
        if not (np.isfinite(F_t) and np.isfinite(F_prev)):
            continue
        cand = np.where(np.abs(Ks - F_t) <= 25)[0]
        if len(cand) < 3:
            continue
        bw = bull[b_end - 3:b_end, cand].sum(0)
        sw = bear[b_end - 3:b_end, cand].sum(0)
        i = pick_battle(bw, sw)
        if i is None:
            continue
        k = cand[i]
        p1, p2, p3, mom = predictors(bull[:, k], bear[:, k], b_end, F_t, F_prev)
        o1, o2, o3 = outcomes(spot, s_t, float(Ks[k]))
        rows.append(dict(date=date, arm="A", s=s_t, K=float(Ks[k]), F=F_t, p1=p1, p2=p2, p3=p3,
                         mom=mom, side=int(np.sign(F_t - Ks[k])), o1=o1, o2=o2, o3=o3,
                         vol=bw[i] + sw[i]))
    return rows


def do_es(path):
    date = os.path.basename(path)[:8]
    spot = load_spot(date)
    if spot is None:
        return []
    d = pd.read_csv(path, usecols=["ts_event", "high", "low", "close", "volume"])
    ts = pd.to_datetime(d.ts_event, utc=True).dt.tz_convert("America/New_York")
    sec = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
    d = d[(sec >= 0) & (sec < 6000)].copy()
    d["sec"] = sec[(sec >= 0) & (sec < 6000)]
    if len(d) < 3000:
        return []
    c = d.close.to_numpy()
    sg = np.sign(np.diff(c, prepend=c[0]))
    for i in range(1, len(sg)):  # tick rule, carry previous sign
        if sg[i] == 0:
            sg[i] = sg[i - 1]
    lo = np.floor(d.low.min()) - 1
    nL = int(np.ceil(d.high.max()) - lo) + 2
    bull = np.zeros((20, nL)); bear = np.zeros((20, nL))
    for sec_, h, l, v, s in zip(d.sec.to_numpy(), d.high.to_numpy(), d.low.to_numpy(),
                                d.volume.to_numpy(), sg):
        if v <= 0 or s == 0:
            continue
        ticks = np.arange(l, h + 0.001, 0.25)
        lev = np.floor(ticks - lo).astype(int)
        tgt = bull if s > 0 else bear
        np.add.at(tgt[sec_ // 300], lev, v / len(ticks))
    close_at = pd.Series(c, index=d.sec.to_numpy())
    rows = []
    for j in range(18):  # 09:45 .. 11:10
        s_t = 900 + 300 * j
        b_end = s_t // 300
        prior = close_at[close_at.index < s_t]
        if not len(prior):
            continue
        P = prior.iloc[-1]
        F_t, F_prev = spot[s_t], spot[s_t - 900]
        if not (np.isfinite(F_t) and np.isfinite(F_prev)):
            continue
        Lvals = np.arange(nL) + lo
        cand = np.where(np.abs(Lvals - P) <= 8)[0]
        bw = bull[b_end - 3:b_end, cand].sum(0)
        sw = bear[b_end - 3:b_end, cand].sum(0)
        i = pick_battle(bw, sw)
        if i is None:
            continue
        k = cand[i]
        K = Lvals[k] + 0.5 - (P - F_t)
        p1, p2, p3, mom = predictors(bull[:, k], bear[:, k], b_end, F_t, F_prev)
        o1, o2, o3 = outcomes(spot, s_t, K)
        rows.append(dict(date=date, arm="E", s=s_t, K=K, F=F_t, p1=p1, p2=p2, p3=p3,
                         mom=mom, side=int(np.sign(F_t - K)), o1=o1, o2=o2, o3=o3,
                         vol=bw[i] + sw[i]))
    return rows


if __name__ == "__main__":
    from multiprocessing import Pool
    arm, out = sys.argv[1], sys.argv[2]
    nw = int(sys.argv[3]) if len(sys.argv) > 3 else 32
    files = sorted(glob.glob(f"{TS}/*.parquet")) if arm == "opt" else sorted(glob.glob(f"{ES}/*.csv.gz"))
    fn = do_opt if arm == "opt" else do_es
    rows = []
    with Pool(nw) as p:
        for i, r in enumerate(p.imap_unordered(fn, files, chunksize=4)):
            rows += r
            if i % 200 == 0:
                print(i, len(files), len(rows), flush=True)
    pd.DataFrame(rows).to_parquet(out)
    print("done", len(rows))
