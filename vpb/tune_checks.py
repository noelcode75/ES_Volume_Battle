"""Post-hoc robustness checks of the A3 walk-forward result (report only, decides nothing)."""
import itertools, json, os, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from tune import WIDTHS, WINS, RANGES, ND, stat, agg
from es_trade import SHAPES, COST

O = "research_out/volprofile_battle_20261202"
res = sorted(pd.read_pickle(f"{O}/tune_sessions.pkl"), key=lambda r: r["date"])
dates = np.array([r["date"] for r in res]); years = np.array([int(d[:4]) for d in dates]); nS = len(res)
sess = np.repeat(np.arange(nS), ND); dec = np.tile(np.arange(ND), nS)
L = np.concatenate([r["L"] for r in res]); S = np.concatenate([r["S"] for r in res])
ok = ~np.isnan(L[:, 0])
MOM = np.concatenate([r["mom"].T for r in res]); F = np.concatenate([np.moveaxis(r["feat"], 3, 0) for r in res])
OOS = years >= 2023; IS = years <= 2022
out = {}
lines = []


def run(mask, d, shape, extra_cost=0.0, label=""):
    pnl = np.where(d[:, None] > 0, L, S) - extra_cost
    s, c = agg(pnl, mask & (d != 0), sess, nS)
    r = {}
    for lab, keep in (("IS_2020_22", IS), ("OOS_2023_26", OOS)):
        m, t, n = stat(s[:, [shape]], c, keep); r[lab] = (round(float(m[0]), 3), round(float(t[0]), 2), int(n))
    yr = {}
    for y in range(2020, 2027):
        m, t, n = stat(s[:, [shape]], c, years == y); yr[y] = round(float(m[0]), 2)
    r["years"] = yr
    lines.append(f"{label:62s} IS {r['IS_2020_22']}  OOS {r['OOS_2023_26']}  yrs {list(yr.values())}")
    out[label] = r


def feats(w, W, R):
    a, wi, ri = WIDTHS.index(w), WINS.index(W), RANGES.index(R)
    sc, B, Sv, esc = [F[:, a, wi, ri, q] for q in range(4)]
    return sc, B, Sv, MOM[:, wi]


q12 = SHAPES.index((6, 12)); q6 = SHAPES.index((6, 6))
# 1. the chosen cell, and costs
sc, B, Sv, m = feats(1.0, 30, 8)
ev = ok & np.isfinite(sc) & (sc >= 3)
absorbed = np.sign(B - Sv) * m < 0
for c in (0.0, 0.15, 0.35):
    run(ev & absorbed, m, q12, c, f"chosen w1 W30 r8 k3 P4 6/12, cost +{c}")
run(ev & absorbed, m, q6, 0, "chosen, shape 6/6")
# 2. decomposition: is it the absorption?
run(ev & ~absorbed, m, q12, 0, "momentum on k3 battles where price FOLLOWED the aggressor")
run(ev, m, q12, 0, "momentum on all k3 battles")
run(ok, m, q12, 0, "momentum on all decisions (W30)")
run(ev & absorbed, -np.sign(B - Sv), q12, 0, "same events, trade AGAINST aggressor (= P4)")
# 3. neighbours (fixed shape 6/12)
for w, W, R, k in itertools.product(WIDTHS, (15, 30), RANGES, (2.0, 3.0)):
    sc_, B_, S_, m_ = feats(w, W, R)
    e_ = ok & np.isfinite(sc_) & (sc_ >= k) & (np.sign(B_ - S_) * m_ < 0)
    run(e_, m_, q12, 0, f"neighbour w{w} W{W} r{R} k{k} P4 6/12")
# 4. one trade per day: first qualifying decision only
first = np.zeros(len(ev), bool)
cand = ev & absorbed & (m != 0)
seen = set()
for i in np.where(cand)[0]:
    if sess[i] not in seen:
        first[i] = True; seen.add(sess[i])
run(first, m, q12, 0, "chosen, FIRST signal of the day only")
run(first, m, q12, 0.15, "chosen, first of day, cost +0.15")
# 5. time of decision
for lo_, hi_ in ((0, 6), (6, 12), (12, 18)):
    tm = (dec >= lo_) & (dec < hi_)
    run(ev & absorbed & tm, m, q12, 0, f"chosen, decisions {lo_}..{hi_ - 1} (09:45+5min*j)")
open(f"{O}/tune_checks.txt", "w").write("\n".join(lines) + "\n")
json.dump(out, open(f"{O}/tune_checks.json", "w"), indent=1, default=str)
print("\n".join(lines))
