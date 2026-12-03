"""Compare version A (absorption) and B (momentum on strong battles): risk table. Report only."""
import numpy as np, pandas as pd, sys, os, json
sys.path.insert(0, os.path.dirname(__file__))
from tune_checks import feats, ok, L, S, sess, dec, dates, years, nS, OOS, IS
from es_trade import SHAPES
q = SHAPES.index((6, 12))
sc, B, Sv, m = feats(1.0, 30, 8)
ev = ok & np.isfinite(sc) & (sc >= 3) & (m != 0)
absorbed = np.sign(B - Sv) * m < 0
rows = {}
def first_only(mask):
    f = np.zeros(len(mask), bool); seen = set()
    for i in np.where(mask)[0]:
        if sess[i] not in seen: f[i] = True; seen.add(sess[i])
    return f
for name, mask in (("A absorption", ev & absorbed), ("B strong battle", ev),
                   ("A, 1 trade/day", first_only(ev & absorbed)), ("B, 1 trade/day", first_only(ev))):
    pnl = np.where(m > 0, L[:, q], S[:, q])[mask]; ss = sess[mask]
    for per, keep in (("2020-22 (tuning)", IS), ("2023-26 (not tuned)", OOS), ("all 2020-26", np.ones(nS, bool))):
        k = keep[ss]; p = pnl[k]; s_ = ss[k]
        day = pd.Series(p).groupby(s_).sum()
        alldays = pd.Series(0.0, index=np.where(keep)[0]); alldays[day.index] = day.values
        cum = alldays.cumsum(); dd = (cum - cum.cummax()).min()
        nyr = keep.sum() / 252
        tpd = pd.Series(1, index=s_).groupby(level=0).sum()
        w = p[p > 0]; l = p[p <= 0]
        rows[(name, per)] = {
            "trades/yr": len(p) / nyr, "win %": 100 * len(w) / len(p), "avg win pt": w.mean(), "avg loss pt": l.mean(),
            "pt/trade": p.mean(), "$/yr (1 ES)": p.sum() * 50 / nyr, "max DD $": dd * 50, "worst day $": day.min() * 50,
            "best day $": day.max() * 50, "losing days %": 100 * (day < 0).mean(), "max trades in a day": tpd.max(),
            "years +": sum(pd.Series(p).groupby(years[s_]).sum() > 0), "years": len(set(years[s_])),
        }
df = pd.DataFrame(rows).T
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 20)
print(df.round(1).to_string())
df.round(2).to_csv("research_out/volprofile_battle_20261202/ab_table.csv")
