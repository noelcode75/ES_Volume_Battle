"""G6B 0DTE Straddle Gamma-Squeeze Breakout + Developing VWAP Trail — pure, causal, incremental rule.

Specification (locked from Gemini 4 Carbon Second-Opinion Study, 2026-12-03):
- Session window: 09:30:00 .. 15:00:00 ET (END_SEC = 19800 s, 330 one-minute RTH bars m = 0..329).
- Exogenous causal inputs known by 09:35:30 ET:
  1. `straddle`: 09:35 ET SPXW 0DTE ATM Call mid + Put mid (implied day move M_imp).
  2. `atr20`: mean 09:30-14:59 high-low range of the previous 20 NYSE sessions.
     Hard disaster stop distance: `stop_d = min(rtick(max(1.0, 0.30 * atr20)), MAX_STOP_PT)` (MAX_STOP_PT = 32.0 pt = $1,600 on 1 ES).
- Entry decisions: every 5 minutes from 10:00:00 to 13:30:00 ET (`j = 0..42`, `m_dec = 30 + 5*j`, `s_t = m_dec * 60`),
  using ONLY closed bars strictly before `s_t` (`0 .. m_dec - 1`).
  Let `O_0930 = open[0]`, `P = close[m_dec - 1]`, `P_15 = close[max(0, m_dec - 16)]`, `VWAP = developing RTH VWAP(0..m_dec-1)`,
  and `band = BRK_MULT * straddle` (`BRK_MULT = 0.55`).
  - LONG (+1) if `P - O_0930 >= band` and `P - P_15 > 0` and `P > VWAP`.
  - SHORT (-1) if `O_0930 - P >= band` and `P - P_15 < 0` and `P < VWAP`.
  First signal of the day only, 1 ES.
- Exit management after entry at `entry_px` on bar `m_entry = m_dec - 1` (path starts at bar `m_dec`):
  1. Hard intrabar stop on every bar: `entry_px - side * stop_d` (if touched, stop fills at `stop_px`).
  2. Developing RTH VWAP trailing check every 15 minutes (`10:15, 10:30, ..., 14:45 ET`, i.e. bar `m` with `(m + 1) % 15 == 0`
     and `m < 329`): if `side * (close[m] - vwap[m]) < 0`, exit at `close[m]`.
  3. Session time exit at `15:00:00 ET` (`close[329]`, or last bar before `END_SEC`).
"""
from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import numpy as np

BRK_MULT = 0.55
STOP_ATR_MULT = 0.30
MAX_STOP_PT = 32.0
TRAIL_CADENCE_MIN = 15
COST = 0.35
TICK = 0.25

FIRST_DEC_MIN = 30       # 10:00 ET (30 min after 09:30)
LAST_DEC_MIN = 240       # 13:30 ET (240 min after 09:30)
DEC_STEP_MIN = 5
ND = (LAST_DEC_MIN - FIRST_DEC_MIN) // DEC_STEP_MIN + 1   # 43 entry decision checks
N_RTH_MIN = 330          # 09:30 .. 14:59 (330 one-minute bars)
END_SEC = N_RTH_MIN * 60 # 19,800 seconds (15:00:00 ET)

# Trail check minutes after 09:30: 15, 30, 45, ..., 315 (09:45 .. 14:45 ET)
TRAIL_MINS = [m for m in range(15, N_RTH_MIN, TRAIL_CADENCE_MIN)]

REC_SPX = Path("/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/SPX")
REC_SPXP = Path("/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/SPXP")


def rtick(x: float, min_pt: float = 1.0) -> float:
    return round(max(min_pt, round(float(x) / TICK) * TICK), 2)


def stop_distance(atr20: float) -> float:
    if not np.isfinite(atr20) or atr20 <= 0:
        return 15.0
    return min(rtick(STOP_ATR_MULT * float(atr20), 1.0), MAX_STOP_PT)


def dec_min(j: int) -> int:
    return FIRST_DEC_MIN + DEC_STEP_MIN * int(j)


def dec_sec(j: int) -> int:
    return dec_min(j) * 60


def clock(sec: int) -> str:
    t = 9 * 3600 + 30 * 60 + int(sec)
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"


def read_recorded_straddle_0935(ymd: str) -> tuple[float | None, str | None]:
    """Read 09:35 ET SPXW 0DTE ATM straddle from read-only live/paper SPX snapshot recorder if available."""
    ymd_clean = ymd.replace("-", "")
    for label, base in (("SPX_recorder", REC_SPX), ("SPXP_recorder", REC_SPXP)):
        dpath = base / ymd_clean
        if not dpath.is_dir():
            continue
        snaps = sorted(glob.glob(str(dpath / "snap_*.json")))
        chosen = None
        for sp in snaps:
            hhmmss = os.path.basename(sp).replace(".json", "").split("_")[-1]
            if "093500" <= hhmmss <= "093630":
                chosen = sp
        if not chosen:
            continue
        try:
            data = json.loads(Path(chosen).read_text())
            opts = data.get("options", {})
            if not opts:
                continue
            strikes = sorted({
                int(v["strike"]) for v in opts.values()
                if v.get("bid", -1) is not None and v.get("ask", -1) is not None
                and float(v.get("bid", -1)) > 0 and float(v.get("ask", -1)) >= float(v.get("bid", -1))
            })
            best_dist, best_strad, best_k = 1e9, None, None
            for k in strikes:
                c = opts.get(f"{k}_C"); p = opts.get(f"{k}_P")
                if not (c and p):
                    continue
                cb, ca = float(c.get("bid", -1)), float(c.get("ask", -1))
                pb, pa = float(p.get("bid", -1)), float(p.get("ask", -1))
                if cb > 0 and pb > 0 and ca >= cb and pa >= pb:
                    cmid = 0.5 * (cb + ca); pmid = 0.5 * (pb + pa)
                    f_est = k + cmid - pmid
                    dist = abs(k - f_est)
                    if dist < best_dist:
                        best_dist = dist
                        best_strad = round(cmid + pmid, 4)
                        best_k = k
            if best_strad is not None and best_strad > 2.0:
                return best_strad, f"{label}:{os.path.basename(chosen)}:K{best_k}"
        except Exception:
            continue
    return None, None


class Day:
    """Causal incremental 1-minute RTH aggregator & G6B signal/trail state machine."""

    def __init__(self, straddle: float | None = None, atr20: float | None = None):
        self.straddle: float | None = float(straddle) if straddle is not None and np.isfinite(straddle) else None
        self.atr20: float | None = float(atr20) if atr20 is not None and np.isfinite(atr20) else None
        self.op = np.full(N_RTH_MIN, np.nan, dtype=np.float64)
        self.hi = np.full(N_RTH_MIN, np.nan, dtype=np.float64)
        self.lo = np.full(N_RTH_MIN, np.nan, dtype=np.float64)
        self.cl = np.full(N_RTH_MIN, np.nan, dtype=np.float64)
        self.vo = np.zeros(N_RTH_MIN, dtype=np.float64)
        self.last_sec = -1

    @property
    def stop_pts(self) -> float:
        return stop_distance(self.atr20 if self.atr20 is not None else np.nan)

    @property
    def open_0930(self) -> float | None:
        fin = np.where(np.isfinite(self.op))[0]
        if not len(fin) or fin[0] > 5:
            return None
        return float(self.op[fin[0]])

    def add_1s(self, sec: int, o: float, h: float, l: float, c: float, v: float) -> None:
        """Ingest one finalized 1-second RTH bar (0 <= sec < END_SEC) in chronological order."""
        if sec < 0 or sec >= END_SEC:
            return
        if sec <= self.last_sec:
            raise ValueError(f"1s bar {sec} out of order (last {self.last_sec})")
        self.last_sec = int(sec)
        m = int(sec // 60)
        if not np.isfinite(self.op[m]):
            self.op[m] = float(o)
            self.hi[m] = float(h)
            self.lo[m] = float(l)
        else:
            if h > self.hi[m]:
                self.hi[m] = float(h)
            if l < self.lo[m]:
                self.lo[m] = float(l)
        self.cl[m] = float(c)
        self.vo[m] += float(v)

    def add_1m(self, m: int, o: float, h: float, l: float, c: float, v: float) -> None:
        """Ingest one finalized 1-minute RTH bar (0 <= m < N_RTH_MIN)."""
        if m < 0 or m >= N_RTH_MIN:
            return
        s_end = (m + 1) * 60 - 1
        if s_end <= self.last_sec:
            raise ValueError(f"1m bar {m} overlaps/precedes last_sec {self.last_sec}")
        self.last_sec = s_end
        self.op[m] = float(o)
        self.hi[m] = float(h)
        self.lo[m] = float(l)
        self.cl[m] = float(c)
        self.vo[m] = float(v)

    def vwap_at(self, m_inclusive: int) -> float | None:
        """Developing RTH VWAP over bars 0 .. m_inclusive (strictly causal)."""
        sl = slice(0, m_inclusive + 1)
        tp = (self.hi[sl] + self.lo[sl] + self.cl[sl]) / 3.0
        v = np.where(np.isfinite(tp) & (self.vo[sl] > 0), self.vo[sl], 0.0)
        tot_v = float(v.sum())
        if tot_v > 0:
            return float(np.sum(np.where(v > 0, tp, 0.0) * v) / tot_v)
        fin = np.where(np.isfinite(self.cl[sl]))[0]
        return float(self.cl[fin[-1]]) if len(fin) else None

    def vwap_series(self, upto_min_excl: int | None = None) -> np.ndarray:
        """Developing RTH VWAP array for 0 .. upto_min_excl - 1 (for charting and simulation)."""
        end = N_RTH_MIN if upto_min_excl is None else min(N_RTH_MIN, int(upto_min_excl))
        tp = (self.hi[:end] + self.lo[:end] + self.cl[:end]) / 3.0
        v = np.where(np.isfinite(tp) & (self.vo[:end] > 0), self.vo[:end], 0.0)
        tp_c = np.where(v > 0, tp, 0.0)
        cv = np.cumsum(v)
        ctp = np.cumsum(tp_c * v)
        return np.where(cv > 0, ctp / np.maximum(cv, 1e-9), self.cl[:end])

    def _last_closed_price(self, m_excl: int) -> float | None:
        fin = np.where(np.isfinite(self.cl[:m_excl]))[0]
        return float(self.cl[fin[-1]]) if len(fin) else None

    def decide(self, j: int) -> dict:
        """Evaluate entry decision j at clock minute m_dec = dec_min(j) from bars 0 .. m_dec - 1."""
        m_dec = dec_min(j)
        s_t = m_dec * 60
        if self.last_sec >= s_t:
            raise ValueError(f"decide({j}) called after bars >= {s_t}s were already added")
        o930 = self.open_0930
        p = self._last_closed_price(m_dec)
        p15 = self._last_closed_price(max(1, m_dec - 15))
        vw = self.vwap_at(m_dec - 1)
        band = round(BRK_MULT * self.straddle, 4) if (self.straddle is not None and self.straddle > 2.0) else None
        out = dict(
            j=int(j),
            m_dec=m_dec,
            time=clock(s_t),
            open_0930=o930,
            price=p,
            move_open=round(p - o930, 2) if (p is not None and o930 is not None) else None,
            mom15=round(p - p15, 2) if (p is not None and p15 is not None) else None,
            vwap=round(vw, 2) if vw is not None else None,
            straddle=round(self.straddle, 2) if self.straddle is not None else None,
            band=round(band, 2) if band is not None else None,
            upper_band=round(o930 + band, 2) if (o930 is not None and band is not None) else None,
            lower_band=round(o930 - band, 2) if (o930 is not None and band is not None) else None,
            stop_pts=self.stop_pts,
            signal=0,
        )
        if p is None or o930 is None or p15 is None or vw is None or band is None:
            return out
        mv = p - o930
        mv15 = p - p15
        if mv >= band and mv15 > 0 and p > vw:
            out["signal"] = 1
        elif mv <= -band and mv15 < 0 and p < vw:
            out["signal"] = -1
        return out

    def check_vwap_trail(self, m_trail: int, side: int) -> dict:
        """At 15-min mark m_trail (e.g. 45 = 10:15 ET), check bar m_trail - 1 close vs developing VWAP."""
        s_t = m_trail * 60
        if self.last_sec >= s_t:
            raise ValueError(f"check_vwap_trail({m_trail}) called with future bars present")
        p = self._last_closed_price(m_trail)
        vw = self.vwap_at(m_trail - 1)
        crossed = bool(p is not None and vw is not None and side * (p - vw) < 0)
        return dict(m_trail=m_trail, time=clock(s_t), price=p, vwap=round(vw, 2) if vw is not None else None, exit=crossed)


def simulate_from_1m(
    side: int,
    entry: float,
    stop_pts: float,
    m_entry_dec: int,
    hi: np.ndarray,
    lo: np.ndarray,
    cl: np.ndarray,
    vwap: np.ndarray,
) -> dict:
    """Exact 1-minute RTH simulation starting at bar m_entry_dec (09:30 + m_entry_dec) through 329 (14:59)."""
    sp = rtick(entry - side * stop_pts, 0.25)
    last_c = entry
    last_m = m_entry_dec
    for k in range(m_entry_dec, min(len(cl), N_RTH_MIN)):
        hk, lk, ck = hi[k], lo[k], cl[k]
        if not np.isfinite(ck):
            continue
        last_c = float(ck)
        last_m = k
        hit_s = (lk <= sp) if side > 0 else (hk >= sp)
        if hit_s:
            return dict(exit="stop", exit_px=sp, gross=float(side * (sp - entry)), exit_min=k + 1)
        if ((k + 1) % TRAIL_CADENCE_MIN == 0) and k < N_RTH_MIN - 1:
            if side * (ck - vwap[k]) < 0:
                return dict(exit="vwap_trail", exit_px=float(ck), gross=float(side * (ck - entry)), exit_min=k + 1)
    return dict(exit="time", exit_px=last_c, gross=float(side * (last_c - entry)), exit_min=last_m + 1)


def run_day_1m(op, hi, lo, cl, vol, straddle: float | None, atr20: float) -> dict:
    """Offline whole-session evaluation on 330 one-minute RTH bars (used by backtest & reconciliation)."""
    day = Day(straddle=straddle, atr20=atr20)
    n = 0
    decisions = []
    chosen = None
    for j in range(ND):
        m_dec = dec_min(j)
        while n < m_dec and n < len(cl):
            if np.isfinite(cl[n]):
                day.add_1m(n, op[n], hi[n], lo[n], cl[n], vol[n])
            n += 1
        r = day.decide(j)
        decisions.append(r)
        if r["signal"] and chosen is None:
            # Guard: need at least 5 finite bars after entry
            if np.isfinite(cl[m_dec:N_RTH_MIN]).sum() >= 5:
                chosen = r
    while n < min(len(cl), N_RTH_MIN):
        if np.isfinite(cl[n]):
            day.add_1m(n, op[n], hi[n], lo[n], cl[n], vol[n])
        n += 1
    vwap = day.vwap_series(N_RTH_MIN)
    if chosen is None:
        return dict(decision=None, decisions=decisions, side=0, vwap=vwap, stop_pts=day.stop_pts)
    sim = simulate_from_1m(chosen["signal"], chosen["price"], day.stop_pts, chosen["m_dec"], day.hi, day.lo, day.cl, vwap)
    return dict(
        decision=chosen,
        decisions=decisions,
        side=int(chosen["signal"]),
        entry=float(chosen["price"]),
        stop_pts=day.stop_pts,
        stop_px=rtick(chosen["price"] - chosen["signal"] * day.stop_pts, 0.25),
        vwap=vwap,
        **sim,
        exit_time=clock(sim["exit_min"] * 60),
        pnl_pt=round(sim["gross"] - COST, 4),
    )
