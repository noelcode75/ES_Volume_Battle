"""Version B, causal and incremental: the rule the paper bot trades. Pure (no I/O, no clock).

Same arithmetic as vpb/tune.session() for width 1 pt, window 30 min, range +-8 pts, k = 3:
1-second bars from 09:30 ET (sec = seconds after 09:30), tick-rule side per bar (carry the last non-zero sign),
each bar's volume spread evenly over its 0.25-pt ticks into 1-pt levels and 5-minute bins. At decision
j (s_t = 900 + 300 j, i.e. 09:45 .. 11:05) with bars sec < s_t: candidate levels are those whose centre is
within 8 pts of the last close; score = max over candidates of min(bull/mean bull, bear/mean bear) over the
last 6 bins; momentum = sign(last close - close of the last bar before s_t - 30 min). Trade if score >= 3
and momentum != 0, first time only, follow momentum, stop 6 / target 12 from the entry, out by 11:10.

The one unavoidable difference from the test: tune.session() trims the candidate levels to the WHOLE DAY's
range (base = floor(day low) - 2, top from the day high), which is not known at decision time. Here
`edges="sofar"` uses the range of the bars seen so far; `edges=(day_low, day_high)` reproduces the test
exactly (used by tests/test_rule.py on all library sessions).
"""
from __future__ import annotations
import numpy as np

W_MIN, RANGE, K, STOP, TARGET, COST = 30, 8, 3.0, 6.0, 12.0, 0.35
NB = W_MIN // 5
ND = 18
END_SEC = 6000                       # 11:10:00 ET
NLEV = 40000                         # 1-pt levels 0 .. 39999 (ES price < 40,000)


def dec_sec(j: int) -> int:
    return 900 + 300 * j


def clock(sec: int) -> str:
    t = 9 * 3600 + 30 * 60 + int(sec)
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"


class Day:
    def __init__(self, edges="sofar"):
        self.edges = edges
        self.sec: list[int] = []
        self.cl: list[float] = []
        self.lo_min = np.inf
        self.hi_max = -np.inf
        self.bull = np.zeros((ND + 3, NLEV))
        self.bear = np.zeros((ND + 3, NLEV))
        self.prev_c = None
        self.sign = 0

    def add(self, sec: int, h: float, l: float, c: float, v: float) -> None:
        """One closed 1-second bar, in time order, 0 <= sec < 6000."""
        if sec < 0 or sec >= END_SEC:
            return
        if self.sec and sec <= self.sec[-1]:
            raise ValueError(f"bar {sec} out of order (last {self.sec[-1]})")
        s = 0.0 if self.prev_c is None else float(np.sign(c - self.prev_c))
        if s != 0:
            self.sign = s
        self.prev_c = c
        self.sec.append(int(sec)); self.cl.append(float(c))
        self.lo_min = min(self.lo_min, l); self.hi_max = max(self.hi_max, h)
        if v <= 0 or self.sign == 0:
            return
        ticks = np.arange(l, h + 0.001, 0.25)
        lev = np.floor(ticks + 1e-9).astype(int)
        np.add.at(self.bull if self.sign > 0 else self.bear, (int(sec // 300), lev), v / len(ticks))

    def decide(self, j: int) -> dict:
        """Decision j from the bars added so far (all of them must be < s_t)."""
        s_t = dec_sec(j)
        out = dict(j=j, time=clock(s_t), score=None, mom=0, price=None, level=None, bull=None, bear=None, signal=0)
        if not self.sec:
            return out
        if self.sec[-1] >= s_t:
            raise ValueError("decide() called with bars at or after the decision time")
        P = self.cl[-1]; out["price"] = P
        sec = np.asarray(self.sec)
        k = np.searchsorted(sec, s_t - W_MIN * 60, side="left") - 1      # last bar strictly before s_t - 30 min
        if k >= 0:
            out["mom"] = int(np.sign(P - self.cl[k]))
        b_end = s_t // 300
        if b_end - NB < 0:
            return out
        lo, hi = (self.lo_min, self.hi_max) if self.edges == "sofar" else self.edges
        base = int(np.floor(lo)) - 2
        nL = int((hi - base) / 1.0) + 3
        idx = np.arange(base, base + nL)
        cand = idx[np.abs(idx + 0.5 - P) <= RANGE]
        if len(cand) < 3:
            return out
        bw = self.bull[b_end - NB:b_end, cand].sum(0); sw = self.bear[b_end - NB:b_end, cand].sum(0)
        mB, mS = bw.mean(), sw.mean()
        if mB <= 0 or mS <= 0:
            return out
        sc = np.minimum(bw / mB, sw / mS); i = int(np.argmax(sc))
        out.update(score=float(sc[i]), level=float(cand[i] + 0.5), bull=float(bw[i]), bear=float(sw[i]))
        if out["score"] >= K and out["mom"] != 0:
            out["signal"] = out["mom"]
        return out


def simulate(side: int, entry: float, hi, lo, cl) -> dict:
    """The test's exit rule on the bars from the decision second to 11:10 (stop wins a same-bar tie)."""
    hi, lo, cl = map(np.asarray, (hi, lo, cl))
    if side > 0:
        hs = np.where(lo <= entry - STOP)[0]; ht = np.where(hi >= entry + TARGET)[0]
    else:
        hs = np.where(hi >= entry + STOP)[0]; ht = np.where(lo <= entry - TARGET)[0]
    a = hs[0] if len(hs) else 10**9; b = ht[0] if len(ht) else 10**9
    if a == b == 10**9:
        return dict(exit="time", gross=float(side * (cl[-1] - entry)) if len(cl) else 0.0, at=len(cl) - 1)
    if a <= b:
        return dict(exit="stop", gross=-STOP, at=int(a))
    return dict(exit="target", gross=TARGET, at=int(b))


def run_day(sec, hi, lo, cl, vol, edges="sofar") -> dict | None:
    """Whole session offline: the first signal and its simulated result (used for backtests and reconciliation)."""
    sec, hi, lo, cl, vol = map(np.asarray, (sec, hi, lo, cl, vol))
    d = Day(edges)
    n = 0
    decisions = []
    for j in range(ND):
        s_t = dec_sec(j)
        while n < len(sec) and sec[n] < s_t:
            d.add(int(sec[n]), hi[n], lo[n], cl[n], vol[n]); n += 1
        r = d.decide(j)
        decisions.append(r)
        if r["signal"]:
            post = slice(n, None)
            if len(sec[post]) < 30:          # the test's own data guard (needs 30 bars after the decision)
                continue
            res = simulate(r["signal"], r["price"], hi[post], lo[post], cl[post])
            return dict(decision=r, decisions=decisions, side=r["signal"], entry=r["price"], **res,
                        exit_time=clock(int(sec[n + res["at"]])), pnl_pt=round(res["gross"] - COST, 4))
    return dict(decision=None, decisions=decisions, side=0)
