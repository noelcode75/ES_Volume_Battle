"""Post-hoc (2026-12-02): is version B's edge look-ahead? Decides nothing; see VERDICT.md "Correction".
Run from the repo root: .venv/bin/python vpb/lookahead_check.py"""
import sys, glob, numpy as np, pandas as pd
from multiprocessing import Pool
sys.path.insert(0, '.')
import bot.rule as R
from bot.backtest import load, ES
class Full(R.Day):
    """causal, never trimmed: all 1-pt levels with centre within 8 of P"""
    def decide(self, j):
        lo, hi = self.lo_min, self.hi_max
        self.edges = (min(lo, self.cl[-1] - 20), max(hi, self.cl[-1] + 20)) if self.cl else "sofar"
        return super().decide(j)
DAYR=[None]
def run(sec, hi, lo, cl, vol, day):
    n = 0
    for j in range(R.ND):
        s_t = R.dec_sec(j)
        while n < len(sec) and sec[n] < s_t:
            day.add(int(sec[n]), hi[n], lo[n], cl[n], vol[n]); n += 1
        r = day.decide(j)
        if r["signal"] and len(sec) - n >= 30:
            s = R.simulate(r["signal"], r["price"], hi[n:], lo[n:], cl[n:])
            # did the whole-day range reach further than the range so far, inside the +-8 window, at decision time?
            P = r["price"]
            def cand(lo_, hi_):
                b = int(np.floor(lo_)) - 2; idx = np.arange(b, b + int(hi_ - b) + 3); return set(idx[np.abs(idx + 0.5 - P) <= 8])
            bind = cand(day.lo_min, day.hi_max) != cand(*DAYR[0])
            return dict(pnl=s["gross"] - R.COST, side=r["signal"], time=r["time"], edge_binds=bool(bind))
    return None
def one(path):
    sec, hi, lo, cl, vol = load(path)
    if len(cl) < 3000: return None
    DAYR[0] = (lo.min(), hi.max())
    return (path[-15:-7], run(sec, hi, lo, cl, vol, R.Day((lo.min(), hi.max()))), run(sec, hi, lo, cl, vol, R.Day("sofar")),
            run(sec, hi, lo, cl, vol, Full("sofar")))
if __name__ == "__main__":
    with Pool(24) as p: rows = [r for r in p.map(one, sorted(glob.glob(ES + "/*.csv.gz")), chunksize=8) if r]
    def st(xs, lab):
        x = np.array(xs); print(f"  {lab:58s} n {len(x):5d}  {x.mean():+.3f} pt/tr  t {x.mean()/x.std(ddof=1)*np.sqrt(len(x)):+.2f}") if len(x) > 1 else print(lab, len(x))
    print("all 2020-26 sessions:", len(rows))
    st([r[1]['pnl'] for r in rows if r[1]], "TEST rule (whole-day edges, look-ahead)")
    st([r[2]['pnl'] for r in rows if r[2]], "causal: edges = range so far")
    st([r[3]['pnl'] for r in rows if r[3]], "causal: fixed +-8 window, never trimmed")
    st([r[1]['pnl'] for r in rows if r[1] and not r[1]['edge_binds']], "TEST trades where the edge trim did NOT bind at decision")
    st([r[1]['pnl'] for r in rows if r[1] and r[1]['edge_binds']], "TEST trades where the future range mattered (trim binds)")
    for y0, y1 in (("2020", "2023"), ("2023", "2027")):
        sub = [r for r in rows if y0 <= r[0][:4] < y1]
        print(f" {y0}-{int(y1)-1}:"); st([r[3]['pnl'] for r in sub if r[3]], "causal fixed +-8"); st([r[2]['pnl'] for r in sub if r[2]], "causal range so far")
