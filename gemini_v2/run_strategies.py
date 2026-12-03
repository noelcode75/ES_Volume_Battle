"""Execute Canonical Pre-Registered Rules (G1-G6), Full-RTH 15:59 Hold Tests, and 26-Fold Walk-Forward Validation."""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import pickle
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    # Rational approximation (Acklam, rel error < 1.15e-9)
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00]
    pl, ph = 0.02425, 1.0 - 0.02425
    if p < pl:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)
    if p <= ph:
        q = p - 0.5
        r = q * q
        return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1.0)
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "research_out" / "gemini_second_opinion_20261203"
CACHE = OUT_DIR / "cache"

TICK = 0.25
COST_ES_BASE = 0.35
COST_ES_STRESS1 = 0.60
COST_ES_STRESS2 = 0.85
COST_MES_BASE = 0.50
COST_MES_STRESS = 0.75
MES_RISK_BUDGET = 1200.0
MES_MAX_CONTRACTS = 15


def rnd_tick(x: float, min_pt: float = 1.0) -> float:
    return max(min_pt, round(float(x) / TICK) * TICK)


def causal_vwap_arrays(hi: np.ndarray, lo: np.ndarray, cl: np.ndarray, vo: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return causal RTH developing VWAP and std-dev arrays of length 330 (indices 0..329 = 09:30..14:59)."""
    n = len(cl)
    tp = (hi + lo + cl) / 3.0
    v = np.where(np.isfinite(tp) & np.isfinite(vo) & (vo > 0), vo, 0.0)
    tp_clean = np.where(v > 0, tp, 0.0)
    cv = np.cumsum(v)
    ctp = np.cumsum(tp_clean * v)
    ctp2 = np.cumsum(tp_clean * tp_clean * v)
    vwap = np.where(cv > 0, ctp / np.maximum(cv, 1e-9), cl)
    var = np.maximum(0.0, np.where(cv > 0, ctp2 / np.maximum(cv, 1e-9) - vwap * vwap, 0.0))
    return vwap, np.sqrt(var)


def sim_leg(
    hi: np.ndarray,
    lo: np.ndarray,
    cl: np.ndarray,
    vwap: np.ndarray,
    t_entry_idx: int,  # entry is at close[t_entry_idx]; path starts at t_entry_idx + 1
    side: int,
    stop_d: float,
    tgt_d: float | None = None,
    tgt_px_override: float | None = None,
    trail_vwap: bool = False,
    trail_cadence: int = 15,
) -> float:
    """Return GROSS points for `side` (+1 or -1). Conservative intrabar: if both stop & target hit, stop wins."""
    e = cl[t_entry_idx]
    if not np.isfinite(e):
        return 0.0
    sp = e - side * stop_d
    if tgt_px_override is not None:
        tp = tgt_px_override
    elif tgt_d is not None:
        tp = e + side * tgt_d
    else:
        tp = None

    n = len(cl)
    last_finite = e
    for k in range(t_entry_idx + 1, n):
        hk, lk, ck = hi[k], lo[k], cl[k]
        if not np.isfinite(ck):
            continue
        last_finite = ck
        hit_s = (lk <= sp) if side > 0 else (hk >= sp)
        hit_t = False
        if tp is not None:
            hit_t = (hk >= tp) if side > 0 else (lk <= tp)
        if hit_s:
            return float(side * (sp - e))
        if hit_t:
            return float(side * (tp - e))
        if trail_vwap and ((k + 1) % trail_cadence == 0) and k < n - 1:
            if side * (ck - vwap[k]) < 0:
                return float(side * (ck - e))
    return float(side * (last_finite - e))


def sim_pair(
    hi: np.ndarray,
    lo: np.ndarray,
    cl: np.ndarray,
    vwap: np.ndarray,
    t_entry_idx: int,
    side: int,
    stop_d: float,
    tgt_d: float | None = None,
    trail_vwap: bool = False,
    trail_cadence: int = 15,
) -> tuple[int, float, float, float, float]:
    """Return (side, gross_pts, opp_gross_pts, always_long_gross_pts, stop_d) with symmetric distance exits."""
    g_side = sim_leg(hi, lo, cl, vwap, t_entry_idx, side, stop_d, tgt_d=tgt_d, trail_vwap=trail_vwap, trail_cadence=trail_cadence)
    g_opp = sim_leg(hi, lo, cl, vwap, t_entry_idx, -side, stop_d, tgt_d=tgt_d, trail_vwap=trail_vwap, trail_cadence=trail_cadence)
    g_long = g_side if side > 0 else g_opp
    return int(side), float(g_side), float(g_opp), float(g_long), float(stop_d)


def precompute_session_features(es_multi: list[dict], aux: dict, breadth: dict) -> list[dict]:
    """Build strictly causal per-session context (ATR20, sigma_tod14, prior VA, Cboe t-1, etc.)."""
    cboe = aux["cboe"]
    spxw = aux["spxw"]
    n = len(es_multi)

    rth_ranges = np.array([float(np.nanmax(r["high"][90:]) - np.nanmin(r["low"][90:])) for r in es_multi])
    zn_ranges = np.array([
        float(np.nanmax(r["zn_close"][90:]) - np.nanmin(r["zn_close"][90:]))
        if np.isfinite(r["zn_close"][90:]).sum() > 50 else np.nan
        for r in es_multi
    ])

    # Precompute |C_{d,m}/O_{d,0930} - 1| for RTH minutes 0..329 for Zarattini trailing 14-day sigma_tod
    abs_move_mat = np.full((n, 330), np.nan, dtype=np.float64)
    vol_5m_mat = np.zeros((n, 66), dtype=np.float64)
    for i, r in enumerate(es_multi):
        o930 = r["open"][90]
        cl_rth = r["close"][90:]
        if np.isfinite(o930) and o930 > 0:
            abs_move_mat[i] = np.abs(cl_rth / o930 - 1.0)
        vol_5m_mat[i] = r["vol"][90:].reshape(66, 5).sum(axis=1)

    def _cboe_prev(series: pd.Series, dstr: str) -> float:
        idx = series.index.searchsorted(dstr, side="left") - 1
        return float(series.iloc[idx]) if idx >= 0 else np.nan

    sessions = []
    for i in range(20, n):
        cur = es_multi[i]
        prv = es_multi[i - 1]
        dstr = cur["date"]
        atr = float(np.mean(rth_ranges[i - 20 : i]))
        zn_hist = zn_ranges[i - 20 : i]
        zn_atr = float(np.nanmean(zn_hist)) if np.isfinite(zn_hist).sum() >= 10 else np.nan
        sigma_tod = np.nanmean(abs_move_mat[i - 14 : i], axis=0)  # strictly d-14 .. d-1
        med_vol_5m = np.median(vol_5m_mat[i - 20 : i], axis=0)   # strictly d-20 .. d-1

        same_inst = (cur["inst_open"] == prv["inst_close"]) and (cur["inst_open"] > 0)
        c_prev = float(prv["close"][419]) if same_inst and np.isfinite(prv["close"][419]) else float(cur["open"][90])
        pd_poc = float(prv["poc"]) if same_inst else np.nan
        pd_val = float(prv["val"]) if same_inst else np.nan
        pd_vah = float(prv["vah"]) if same_inst else np.nan

        vix = _cboe_prev(cboe["VIX"], dstr)
        v9d = _cboe_prev(cboe["VIX9D"], dstr)
        v3m = _cboe_prev(cboe["VIX3M"], dstr)
        vvix = _cboe_prev(cboe["VVIX"], dstr)
        cor1m = _cboe_prev(cboe["COR1M"], dstr)

        hi_rth = cur["high"][90:]
        lo_rth = cur["low"][90:]
        cl_rth = cur["close"][90:]
        op_rth = cur["open"][90:]
        vo_rth = cur["vol"][90:]
        vwap, sd_vwap = causal_vwap_arrays(hi_rth, lo_rth, cl_rth, vo_rth)

        # Pre-open shocks 08:25 -> 09:29 (slot 25 -> slot 89)
        c_0825 = cur["close"][25]
        c_0929 = cur["close"][89]
        s_es = (c_0929 - c_0825) / atr if (np.isfinite(c_0825) and np.isfinite(c_0929) and atr > 0) else np.nan
        pre_hi = float(np.nanmax(cur["high"][25:90])) if np.isfinite(cur["high"][25:90]).any() else np.nan
        pre_lo = float(np.nanmin(cur["low"][25:90])) if np.isfinite(cur["low"][25:90]).any() else np.nan

        zc_0825, zc_0929 = cur["zn_close"][25], cur["zn_close"][89]
        s_zn = (zc_0929 - zc_0825) / zn_atr if (np.isfinite(zc_0825) and np.isfinite(zc_0929) and np.isfinite(zn_atr) and zn_atr > 0) else np.nan

        sessions.append(dict(
            date=dstr,
            atr=atr,
            zn_atr=zn_atr,
            sigma_tod=sigma_tod,
            med_vol_5m=med_vol_5m,
            c_prev=c_prev,
            same_inst=same_inst,
            pd_poc=pd_poc,
            pd_val=pd_val,
            pd_vah=pd_vah,
            vix=vix,
            r_st=v9d / vix if (np.isfinite(v9d) and np.isfinite(vix) and vix > 0) else np.nan,
            r_mt=vix / v3m if (np.isfinite(vix) and np.isfinite(v3m) and v3m > 0) else np.nan,
            vvix=vvix,
            cor1m=cor1m,
            op=op_rth,
            hi=hi_rth,
            lo=lo_rth,
            cl=cl_rth,
            vo=vo_rth,
            vwap=vwap,
            sd_vwap=sd_vwap,
            zn_rth=cur["zn_close"][90:],
            s_es=s_es,
            s_zn=s_zn,
            c_0825=c_0825,
            c_0929=c_0929,
            pre_hi=pre_hi,
            pre_lo=pre_lo,
            breadth=breadth.get(dstr),
            spxw=spxw.get(dstr),
        ))
    return sessions


# =====================================================================
# CAUSAL SIGNAL EVALUATORS (Return (t_idx, side, stop_d, tgt_d, trail_vwap, cadence) or None)
# Note: t_idx is index in RTH 0..329 of the LAST CLOSED BAR at decision instant t_rth = t_idx + 1!
# =====================================================================

def sig_g1(s: dict, k_mult: float = 1.0, cadence: int = 30, trail_vwap: bool = True, stop_atr: float = 0.30):
    o930 = s["op"][0]
    if not np.isfinite(o930):
        return None
    hi_ref = max(o930, s["c_prev"])
    lo_ref = min(o930, s["c_prev"])
    stop_d = rnd_tick(stop_atr * s["atr"])
    # Check at t_rth in [cadence, 2*cadence, ..., 270] (up to 14:00 ET) -> last closed bar t_idx = t_rth - 1
    for t_rth in range(max(15, cadence), 271, cadence):
        idx = t_rth - 1
        p = s["cl"][idx]
        sig = s["sigma_tod"][idx]
        if not (np.isfinite(p) and np.isfinite(sig)):
            continue
        ub = hi_ref * (1.0 + k_mult * sig)
        lb = lo_ref * (1.0 - k_mult * sig)
        if p > ub and (not trail_vwap or p > s["vwap"][idx]):
            return idx, 1, stop_d, None, trail_vwap, cadence
        if p < lb and (not trail_vwap or p < s["vwap"][idx]):
            return idx, -1, stop_d, None, trail_vwap, cadence
    return None


def sig_vwap_fade(s: dict, z_thr: float = 2.0, stop_atr: float = 0.25):
    stop_d = rnd_tick(stop_atr * s["atr"])
    for t_rth in range(30, 241, 5):  # 10:00 .. 13:30 ET
        idx = t_rth - 1
        p, vw, sd = s["cl"][idx], s["vwap"][idx], s["sd_vwap"][idx]
        if not (np.isfinite(p) and np.isfinite(vw) and np.isfinite(sd)) or sd < 2.0:
            continue
        dev = p - vw
        if abs(dev) >= z_thr * sd:
            side = -1 if dev > 0 else 1
            tgt_d = rnd_tick(abs(dev), 1.0)
            return idx, side, stop_d, tgt_d, False, 15
    return None


def sig_g2_regime(s: dict, z_thr: float = 2.0, stress_mt: float = 1.00, stop_calm: float = 0.25, mode: str = "both"):
    r_st, r_mt = s["r_st"], s["r_mt"]
    if not np.isfinite(r_mt):
        return None
    is_stress = (r_mt >= stress_mt) or (np.isfinite(r_st) and r_st >= 1.02)
    is_calm = (r_mt < stress_mt - 0.05) and (not np.isfinite(r_st) or r_st < 0.98)
    if mode in ("both", "stress_only") and is_stress:
        return sig_g1(s, k_mult=1.0, cadence=30, trail_vwap=True, stop_atr=0.30)
    if mode in ("both", "calm_only") and is_calm:
        return sig_vwap_fade(s, z_thr=z_thr, stop_atr=stop_calm)
    return None


def sig_g3a_macro_cont(s: dict, thr: float = 0.20, stop_atr: float = 0.25, rr: float = 2.0):
    ses = s["s_es"]
    if not np.isfinite(ses) or abs(ses) < thr:
        return None
    # At 09:45 ET (t_rth = 15 -> idx = 14)
    idx = 14
    p = s["cl"][idx]
    if not np.isfinite(p):
        return None
    stop_d = rnd_tick(stop_atr * s["atr"])
    tgt_d = rnd_tick(rr * stop_d) if rr > 0 else None
    if ses > 0 and p > s["pre_hi"]:
        return idx, 1, stop_d, tgt_d, (rr <= 0), 15
    if ses < 0 and p < s["pre_lo"]:
        return idx, -1, stop_d, tgt_d, (rr <= 0), 15
    return None


def sig_g3b_macro_trap(s: dict, thr: float = 0.20, stop_atr: float = 0.25, rr: float = 2.0):
    ses = s["s_es"]
    if not np.isfinite(ses) or abs(ses) < thr or not (np.isfinite(s["c_0825"]) and np.isfinite(s["c_0929"])):
        return None
    mid = 0.5 * (s["c_0825"] + s["c_0929"])
    stop_d = rnd_tick(stop_atr * s["atr"])
    tgt_d = rnd_tick(rr * stop_d)
    for t_rth in range(15, 61, 5):  # 09:45 .. 10:30 ET
        idx = t_rth - 1
        p = s["cl"][idx]
        if not np.isfinite(p):
            continue
        if ses > 0 and p < mid:
            return idx, -1, stop_d, tgt_d, False, 15
        if ses < 0 and p > mid:
            return idx, 1, stop_d, tgt_d, False, 15
    return None


def sig_g3c_zn_shock(s: dict, z_thr: float = 0.20, follow_es: bool = False):
    if not np.isfinite(s["zn_atr"]) or s["zn_atr"] <= 0:
        return None
    stop_d = rnd_tick(0.25 * s["atr"])
    tgt_d = rnd_tick(0.50 * s["atr"])
    zn = s["zn_rth"]
    for t_rth in range(35, 241, 5):  # 10:05 .. 13:30 ET
        idx = t_rth - 1
        p_es, p0_es = s["cl"][idx], s["cl"][idx - 30]
        p_zn, p0_zn = zn[idx], zn[idx - 30]
        if not (np.isfinite(p_es) and np.isfinite(p0_es) and np.isfinite(p_zn) and np.isfinite(p0_zn)):
            continue
        es_mv = (p_es - p0_es) / s["atr"]
        zn_mv = (p_zn - p0_zn) / s["zn_atr"]
        # Large ES 30m move while ZN moves strongly same/opposite
        if abs(es_mv) >= z_thr and abs(zn_mv) >= z_thr:
            side = int(np.sign(es_mv)) if follow_es else -int(np.sign(es_mv))
            return idx, side, stop_d, tgt_d, False, 15
    return None


def sig_g4a_breadth_thrust(s: dict, thr: float = 0.80, fade: bool = False, trail_vwap: bool = False):
    br = s["breadth"]
    if br is None:
        return None
    stop_d = rnd_tick(0.25 * s["atr"])
    tgt_d = None if trail_vwap else rnd_tick(0.50 * s["atr"])
    for t_rth in range(15, 266, 5):  # 09:45 .. 13:55 ET
        b_bin = t_rth // 5 - 1  # STRICTLY CAUSAL closed 5-min bin!
        if b_bin < 2:
            continue
        tot = int(br["up"][b_bin] + br["dn"][b_bin])
        if tot < 200:
            continue
        frac = float(br["up"][b_bin]) / tot
        idx = t_rth - 1
        if not np.isfinite(s["cl"][idx]):
            continue
        if frac >= thr:
            return idx, (-1 if fade else 1), stop_d, tgt_d, trail_vwap, 15
        if frac <= (1.0 - thr):
            return idx, (1 if fade else -1), stop_d, tgt_d, trail_vwap, 15
    return None


def sig_g4b_breadth_div(s: dict, br_cap: float = 0.50, z_vwap: float = 1.5):
    br = s["breadth"]
    if br is None:
        return None
    stop_d = rnd_tick(0.25 * s["atr"])
    for t_rth in range(60, 266, 5):  # 10:30 .. 13:55 ET
        b_bin = t_rth // 5 - 1
        tot = int(br["up"][b_bin] + br["dn"][b_bin])
        if tot < 200:
            continue
        frac = float(br["up"][b_bin]) / tot
        idx = t_rth - 1
        p, vw, sd = s["cl"][idx], s["vwap"][idx], s["sd_vwap"][idx]
        if not (np.isfinite(p) and np.isfinite(vw) and np.isfinite(sd)) or sd < 2.0:
            continue
        hi_so_far = np.nanmax(s["hi"][: idx + 1])
        lo_so_far = np.nanmin(s["lo"][: idx + 1])
        # Near session high, extended above VWAP, yet breadth < br_cap
        if (p >= hi_so_far - 0.50) and ((p - vw) >= z_vwap * sd) and (frac < br_cap):
            return idx, -1, stop_d, rnd_tick(abs(p - vw)), False, 15
        if (p <= lo_so_far + 0.50) and ((vw - p) >= z_vwap * sd) and (frac > (1.0 - br_cap)):
            return idx, 1, stop_d, rnd_tick(abs(vw - p)), False, 15
    return None


def sig_g5a_va80(s: dict, tgt_opp_va: bool = False):
    poc, val, vah = s["pd_poc"], s["pd_val"], s["pd_vah"]
    o930 = s["op"][0]
    if not (np.isfinite(poc) and np.isfinite(val) and np.isfinite(vah) and np.isfinite(o930)):
        return None
    if (vah - val) < 0.25 * s["atr"]:
        return None
    above = o930 > vah + 0.05 * s["atr"]
    below = o930 < val - 0.05 * s["atr"]
    if not (above or below):
        return None
    # Two consecutive 5-min closes strictly inside [val, vah] between 09:45 and 11:30 ET
    in_streak = 0
    for t_rth in range(10, 121, 5):
        idx = t_rth - 1
        p = s["cl"][idx]
        if np.isfinite(p) and (val < p < vah):
            in_streak += 1
        else:
            in_streak = 0
        if in_streak >= 2 and t_rth >= 15:
            if above:
                ext = float(np.nanmax(s["hi"][: idx + 1]))
                stop_d = rnd_tick(min(max(ext - p + 1.0, 2.0), 0.30 * s["atr"]))
                tgt_px = val if tgt_opp_va else poc
                if p - tgt_px >= 2.0:
                    return idx, -1, stop_d, rnd_tick(p - tgt_px), False, 15
            else:
                ext = float(np.nanmin(s["lo"][: idx + 1]))
                stop_d = rnd_tick(min(max(p - ext + 1.0, 2.0), 0.30 * s["atr"]))
                tgt_px = vah if tgt_opp_va else poc
                if tgt_px - p >= 2.0:
                    return idx, 1, stop_d, rnd_tick(tgt_px - p), False, 15
    return None


def sig_g5b_ib_excess(s: dict, buf_atr: float = 0.05):
    if np.isfinite(s["hi"][:60]).sum() < 50:
        return None
    ibh = float(np.nanmax(s["hi"][:60]))
    ibl = float(np.nanmin(s["lo"][:60]))
    if (ibh - ibl) < 4.0:
        return None
    ib_mid = 0.5 * (ibh + ibl)
    broke_hi_at, broke_lo_at = -999, -999
    for t_rth in range(65, 241, 5):  # 10:35 .. 13:30 ET
        idx = t_rth - 1
        p = s["cl"][idx]
        if not np.isfinite(p) or not np.isfinite(s["hi"][idx - 4 : idx + 1]).any():
            continue
        h5 = float(np.nanmax(s["hi"][idx - 4 : idx + 1]))
        l5 = float(np.nanmin(s["lo"][idx - 4 : idx + 1]))
        if h5 >= ibh + buf_atr * s["atr"]:
            broke_hi_at = t_rth
        if l5 <= ibl - buf_atr * s["atr"]:
            broke_lo_at = t_rth
        if 0 <= (t_rth - broke_hi_at) <= 15 and (ibl < p < ibh) and (p - ib_mid >= 2.0):
            ext = float(np.nanmax(s["hi"][60 : idx + 1]))
            stop_d = rnd_tick(min(max(ext - p + 1.0, 2.0), 0.25 * s["atr"]))
            return idx, -1, stop_d, rnd_tick(p - ib_mid), False, 15
        if 0 <= (t_rth - broke_lo_at) <= 15 and (ibl < p < ibh) and (ib_mid - p >= 2.0):
            ext = float(np.nanmin(s["lo"][60 : idx + 1]))
            stop_d = rnd_tick(min(max(p - ext + 1.0, 2.0), 0.25 * s["atr"]))
            return idx, 1, stop_d, rnd_tick(ib_mid - p), False, 15
    return None


def sig_g5c_ib_init(s: dict, vol_mult: float = 1.5, trail_vwap: bool = False):
    if np.isfinite(s["hi"][:60]).sum() < 50:
        return None
    ibh = float(np.nanmax(s["hi"][:60]))
    ibl = float(np.nanmin(s["lo"][:60]))
    stop_d = rnd_tick(0.25 * s["atr"])
    tgt_d = None if trail_vwap else rnd_tick(0.50 * s["atr"])
    for t_rth in range(65, 241, 5):
        idx = t_rth - 1
        b5 = t_rth // 5 - 1
        p = s["cl"][idx]
        v5 = float(s["vo"][idx - 4 : idx + 1].sum())
        med_v = float(s["med_vol_5m"][b5])
        if not np.isfinite(p) or med_v <= 0 or v5 < vol_mult * med_v:
            continue
        if p > ibh:
            return idx, 1, stop_d, tgt_d, trail_vwap, 15
        if p < ibl:
            return idx, -1, stop_d, tgt_d, trail_vwap, 15
    return None


def sig_g6a_pin_fade(s: dict, rng_cap: float = 0.40, dev_mult: float = 0.35):
    sp = s["spxw"]
    if sp is None or not np.isfinite(sp["strad_0935"]) or sp["strad_0935"] <= 2.0:
        return None
    m_imp = sp["strad_0935"]
    r60 = float(np.nanmax(s["hi"][:60]) - np.nanmin(s["lo"][:60]))
    if r60 >= rng_cap * m_imp:
        return None
    stop_d = rnd_tick(min(0.25 * m_imp, 0.30 * s["atr"]))
    for t_rth in range(65, 241, 5):
        idx = t_rth - 1
        p, vw = s["cl"][idx], s["vwap"][idx]
        if not (np.isfinite(p) and np.isfinite(vw)):
            continue
        dev = p - vw
        if abs(dev) >= dev_mult * m_imp and abs(dev) >= 2.0:
            side = -1 if dev > 0 else 1
            return idx, side, stop_d, rnd_tick(abs(dev)), False, 15
    return None


def sig_g6b_gamma_squeeze(s: dict, brk_mult: float = 0.55):
    sp = s["spxw"]
    o930 = s["op"][0]
    if sp is None or not np.isfinite(sp["strad_0935"]) or sp["strad_0935"] <= 2.0 or not np.isfinite(o930):
        return None
    m_imp = sp["strad_0935"]
    ofi_1m = sp["ofi_1m"]
    stop_d = rnd_tick(0.30 * s["atr"])
    for t_rth in range(30, 241, 5):
        idx = t_rth - 1
        p = s["cl"][idx]
        if not np.isfinite(p):
            continue
        mv = p - o930
        ofi_15 = float(ofi_1m[max(0, t_rth - 15) : t_rth].sum())  # strictly < t_rth!
        if mv >= brk_mult * m_imp and ofi_15 > 0 and p > s["vwap"][idx]:
            return idx, 1, stop_d, None, True, 15
        if mv <= -brk_mult * m_imp and ofi_15 < 0 and p < s["vwap"][idx]:
            return idx, -1, stop_d, None, True, 15
    return None


# =====================================================================
# CAUSALITY PROOF: Assert truncated arrays produce 100% identical signals
# =====================================================================
def verify_causality(sessions: list[dict], rules: dict) -> dict:
    rng = np.random.default_rng(42)
    sample_idx = rng.choice(len(sessions), size=min(80, len(sessions)), replace=False)
    checked, mismatches = 0, 0
    for idx_s in sample_idx:
        s = sessions[idx_s]
        for rname, fn in rules.items():
            res_full = fn(s)
            if res_full is None:
                continue
            t_idx = res_full[0]
            # Truncate future bars strictly after t_idx to NaN!
            s_trunc = dict(s)
            for k in ("op", "hi", "lo", "cl", "vo", "vwap", "sd_vwap", "zn_rth"):
                arr = s[k].copy().astype(np.float64)
                arr[t_idx + 1 :] = np.nan
                s_trunc[k] = arr
            if s["breadth"] is not None:
                b_bin = (t_idx + 1) // 5 - 1
                br_t = {bk: bv.copy() for bk, bv in s["breadth"].items()}
                for bk in br_t:
                    br_t[bk][b_bin + 1 :] = -999999
                s_trunc["breadth"] = br_t
            if s["spxw"] is not None:
                sp_t = dict(s["spxw"])
                ofi_c = sp_t["ofi_1m"].copy()
                ofi_c[t_idx + 1 :] = np.nan
                sp_t["ofi_1m"] = ofi_c
                s_trunc["spxw"] = sp_t
            res_trunc = fn(s_trunc)
            checked += 1
            if res_trunc != res_full:
                mismatches += 1
                raise RuntimeError(f"CAUSALITY LEAK in {rname} on {s['date']}: {res_full} vs {res_trunc}")
    return dict(signals_verified=checked, mismatches=mismatches, pass_strict_causality=(mismatches == 0))


# =====================================================================
# METRICS & PERMUTATION / WALK-FORWARD EVALUATION
# =====================================================================
def eval_rule_on_sessions(sessions: list[dict], fn) -> dict:
    """Evaluate a rule across eligible sessions, returning raw arrays for ES and MES and permutations."""
    n = len(sessions)
    dates = [s["date"] for s in sessions]
    side = np.zeros(n, dtype=np.int8)
    gross = np.zeros(n, dtype=np.float64)
    opp_gross = np.zeros(n, dtype=np.float64)
    long_bench = np.zeros(n, dtype=np.float64)
    stop_arr = np.zeros(n, dtype=np.float64)

    for i, s in enumerate(sessions):
        sig = fn(s)
        if sig is None:
            continue
        t_idx, sd, stop_d, tgt_d, tr_vw, cad = sig
        sd, g, go, gl, st = sim_pair(s["hi"], s["lo"], s["cl"], s["vwap"], t_idx, sd, stop_d, tgt_d=tgt_d, trail_vwap=tr_vw, trail_cadence=cad)
        side[i] = sd
        gross[i] = g
        opp_gross[i] = go
        long_bench[i] = gl
        stop_arr[i] = st

    return dict(dates=dates, side=side, gross=gross, opp_gross=opp_gross, long_bench=long_bench, stop_d=stop_arr)


def compute_summary_metrics(rec: dict, mask: np.ndarray | None = None) -> dict:
    dates = np.array(rec["dates"])
    side = rec["side"]
    gross = rec["gross"]
    long_b = rec["long_bench"]
    stop_d = rec["stop_d"]
    if mask is not None:
        dates, side, gross, long_b, stop_d = dates[mask], side[mask], gross[mask], long_b[mask], stop_d[mask]

    n_days = len(dates)
    trd = side != 0
    n_trd = int(trd.sum())
    if n_trd < 5:
        return dict(days=n_days, trades=n_trd)

    yrs = n_days / 252.0
    # 1 ES fixed ($50/pt)
    es_net = np.where(trd, (gross - COST_ES_BASE) * 50.0, 0.0)
    es_s1 = np.where(trd, (gross - COST_ES_STRESS1) * 50.0, 0.0)
    es_s2 = np.where(trd, (gross - COST_ES_STRESS2) * 50.0, 0.0)
    pts_net = gross[trd] - COST_ES_BASE

    # MES risk-targeted ($5/pt, $1200 risk cap, max 15 MES)
    n_mes = np.where(trd, np.clip(np.floor(MES_RISK_BUDGET / np.maximum(stop_d * 5.0, 1.0)), 1.0, MES_MAX_CONTRACTS), 0.0)
    mes_net = np.where(trd, (gross - COST_MES_BASE) * 5.0 * n_mes, 0.0)
    mes_stress = np.where(trd, (gross - COST_MES_STRESS) * 5.0 * n_mes, 0.0)

    def _dd(pnl_usd: np.ndarray) -> float:
        cum = np.cumsum(pnl_usd)
        peak = np.maximum.accumulate(np.maximum(0.0, cum))
        return float(np.min(cum - peak))

    def _daily_t(x: np.ndarray) -> float:
        sd = x.std(ddof=1)
        return float(x.mean() / (sd / np.sqrt(len(x)))) if sd > 1e-12 else 0.0

    # Long vs Short decomposition
    l_mask = side == 1
    s_mask = side == -1
    long_gross_pt = float(gross[l_mask].mean()) if l_mask.any() else 0.0
    short_gross_pt = float(gross[s_mask].mean()) if s_mask.any() else 0.0
    long_net_pt = long_gross_pt - COST_ES_BASE if l_mask.any() else 0.0
    short_net_pt = short_gross_pt - COST_ES_BASE if s_mask.any() else 0.0

    # Paired difference vs Always-Long at exact same entry/exit
    bench_es = np.where(trd, (long_b - COST_ES_BASE) * 50.0, 0.0)
    diff_vs_long = es_net - bench_es
    t_vs_long = _daily_t(diff_vs_long)

    # Years positive & Era split
    yrs_arr = np.array([d[:4] for d in dates])
    uniq_y = sorted(set(yrs_arr))
    es_by_yr = {y: round(float(es_net[yrs_arr == y].sum()), 0) for y in uniq_y}
    mes_by_yr = {y: round(float(mes_net[yrs_arr == y].sum()), 0) for y in uniq_y}
    yrs_pos_es = sum(1 for v in es_by_yr.values() if v > 0)
    yrs_pos_mes = sum(1 for v in mes_by_yr.values() if v > 0)

    pre23 = yrs_arr <= "2022"
    post23 = yrs_arr >= "2023"
    es_pre23_pt = float((gross[trd & pre23] - COST_ES_BASE).mean()) if (trd & pre23).any() else np.nan
    es_post23_pt = float((gross[trd & post23] - COST_ES_BASE).mean()) if (trd & post23).any() else np.nan

    wins = pts_net[pts_net > 0]
    losses = pts_net[pts_net <= 0]
    rr = float(wins.mean() / abs(losses.mean())) if (len(wins) and len(losses) and losses.mean() < 0) else np.nan

    return dict(
        days=n_days,
        trades=n_trd,
        trades_per_yr=round(n_trd / yrs, 1),
        win_pct=round(100.0 * float((pts_net > 0).mean()), 1),
        realized_rr=round(rr, 2) if np.isfinite(rr) else None,
        # 1 ES metrics (risk first)
        es1_max_dd_usd=round(_dd(es_net), 0),
        es1_worst_day_usd=round(float(es_net.min()), 0),
        es1_years_pos=f"{yrs_pos_es}/{len(uniq_y)}",
        es1_pt_per_trade=round(float(pts_net.mean()), 3),
        es1_daily_t=round(_daily_t(es_net), 2),
        es1_daily_sharpe_ann=round(_daily_t(es_net) / np.sqrt(yrs), 2),
        es1_usd_per_yr=round(float(es_net.sum() / yrs), 0),
        es1_stress060_pt=round(float((gross[trd] - COST_ES_STRESS1).mean()), 3),
        es1_stress085_pt=round(float((gross[trd] - COST_ES_STRESS2).mean()), 3),
        # Risk-targeted MES metrics (risk first)
        mes_avg_contracts=round(float(n_mes[trd].mean()), 1),
        mes_max_dd_usd=round(_dd(mes_net), 0),
        mes_worst_day_usd=round(float(mes_net.min()), 0),
        mes_years_pos=f"{yrs_pos_mes}/{len(uniq_y)}",
        mes_daily_t=round(_daily_t(mes_net), 2),
        mes_daily_sharpe_ann=round(_daily_t(mes_net) / np.sqrt(yrs), 2),
        mes_usd_per_yr=round(float(mes_net.sum() / yrs), 0),
        mes_stress075_usd_per_yr=round(float(mes_stress.sum() / yrs), 0),
        # Decomposition & Drift checks
        long_trades=int(l_mask.sum()),
        short_trades=int(s_mask.sum()),
        long_gross_pt=round(long_gross_pt, 3),
        short_gross_pt=round(short_gross_pt, 3),
        long_net_pt=round(long_net_pt, 3),
        short_net_pt=round(short_net_pt, 3),
        t_vs_always_long=round(t_vs_long, 2),
        pre2023_pt_per_trade=round(es_pre23_pt, 3) if np.isfinite(es_pre23_pt) else None,
        post2023_pt_per_trade=round(es_post23_pt, 3) if np.isfinite(es_post23_pt) else None,
        mes_by_year=mes_by_yr,
    )


def run_full_rth_1559_comparison(aux: dict, iex_1m: dict) -> dict:
    """Directly compare G1_canon exiting at 14:59 vs 15:59 on 10.1-yr SPY 1m and 2.2-yr IBKR ES 1m."""
    out = {}
    # 1. IBKR ES 1m (2024-10..2026-12, actual ES points!)
    ibkr = aux["ibkr"]
    ib_days = sorted(ibkr.keys())
    rth_rng = [float(np.nanmax(ibkr[d]["high"]) - np.nanmin(ibkr[d]["low"])) for d in ib_days]
    abs_mv = np.array([np.abs(ibkr[d]["close"] / ibkr[d]["open"][0] - 1.0) for d in ib_days])

    for label, exit_idx in [("IBKR_ES_exit_1459", 329), ("IBKR_ES_exit_1559", 389)]:
        pts_list, opp_list, long_list = [], [], []
        for i in range(20, len(ib_days)):
            d = ib_days[i]
            cur = ibkr[d]
            atr = float(np.mean(rth_rng[i - 20 : i]))
            sig_tod = np.nanmean(abs_mv[i - 14 : i], axis=0)
            o930 = cur["open"][0]
            c_prev = cur["prev_c"] if np.isfinite(cur["prev_c"]) else o930
            hi_ref, lo_ref = max(o930, c_prev), min(o930, c_prev)
            hi, lo, cl, vo = cur["high"][: exit_idx + 1], cur["low"][: exit_idx + 1], cur["close"][: exit_idx + 1], cur["vol"][: exit_idx + 1]
            vwap, _ = causal_vwap_arrays(hi, lo, cl, vo)
            stop_d = rnd_tick(0.30 * atr)
            max_check = 270 if exit_idx == 329 else 330
            traded = False
            for t_rth in range(30, max_check + 1, 30):
                idx = t_rth - 1
                p, sg = cl[idx], sig_tod[idx]
                if not (np.isfinite(p) and np.isfinite(sg)):
                    continue
                if p > hi_ref * (1.0 + sg) and p > vwap[idx]:
                    _, g, go, gl, _ = sim_pair(hi, lo, cl, vwap, idx, 1, stop_d, trail_vwap=True, trail_cadence=30)
                    pts_list.append(g - COST_ES_BASE); opp_list.append(go - COST_ES_BASE); long_list.append(gl - COST_ES_BASE)
                    traded = True; break
                if p < lo_ref * (1.0 - sg) and p < vwap[idx]:
                    _, g, go, gl, _ = sim_pair(hi, lo, cl, vwap, idx, -1, stop_d, trail_vwap=True, trail_cadence=30)
                    pts_list.append(g - COST_ES_BASE); opp_list.append(go - COST_ES_BASE); long_list.append(gl - COST_ES_BASE)
                    traded = True; break
            if not traded:
                pts_list.append(0.0); opp_list.append(0.0); long_list.append(0.0)
        arr = np.array(pts_list)
        nz = arr[arr != 0]
        out[label] = dict(
            days=len(arr), trades=len(nz),
            pt_per_trade=round(float(nz.mean()), 3) if len(nz) else 0.0,
            daily_t=round(float(arr.mean() / (arr.std(ddof=1) / np.sqrt(len(arr)))), 2),
            usd_per_yr_1ES=round(float(arr.sum() * 50.0 / (len(arr) / 252.0)), 0),
        )

    # 2. SPY 1m (2016-10..2026-11, 10.1 years, expressed in bps net of 0.7 bps = ~0.35 ES pt cost)
    spy = iex_1m["SPY"]
    sdays = sorted(spy.keys())
    srng = [float(np.nanmax(spy[d]["high"]) - np.nanmin(spy[d]["low"])) for d in sdays]
    smv = np.array([np.abs(spy[d]["close"] / spy[d]["open"][0] - 1.0) for d in sdays])
    for label, exit_idx in [("SPY_10yr_exit_1459", 329), ("SPY_10yr_exit_1559", 389)]:
        bps_day, l_bps, s_bps = [], [], []
        for i in range(20, len(sdays)):
            d = sdays[i]
            cur = spy[d]
            atr = float(np.mean(srng[i - 20 : i]))
            sig_tod = np.nanmean(smv[i - 14 : i], axis=0)
            o930 = cur["open"][0]
            c_prev = spy[sdays[i - 1]]["close"][389]
            if not (np.isfinite(o930) and np.isfinite(c_prev)):
                continue
            hi_ref, lo_ref = max(o930, c_prev), min(o930, c_prev)
            hi, lo, cl, vo = cur["high"][: exit_idx + 1], cur["low"][: exit_idx + 1], cur["close"][: exit_idx + 1], cur["vol"][: exit_idx + 1]
            vwap, _ = causal_vwap_arrays(hi, lo, cl, vo)
            stop_d = max(0.10, round(0.30 * atr, 2))
            max_check = 270 if exit_idx == 329 else 330
            day_ret = 0.0
            for t_rth in range(30, max_check + 1, 30):
                idx = t_rth - 1
                p, sg = cl[idx], sig_tod[idx]
                if not (np.isfinite(p) and np.isfinite(sg)):
                    continue
                if p > hi_ref * (1.0 + sg) and p > vwap[idx]:
                    g = sim_leg(hi, lo, cl, vwap, idx, 1, stop_d, trail_vwap=True, trail_cadence=30)
                    day_ret = (g / p) * 1e4 - 0.8  # 0.8 bps cost (~0.45 pt at ES 5600)
                    l_bps.append((g / p) * 1e4); break
                if p < lo_ref * (1.0 - sg) and p < vwap[idx]:
                    g = sim_leg(hi, lo, cl, vwap, idx, -1, stop_d, trail_vwap=True, trail_cadence=30)
                    day_ret = (g / p) * 1e4 - 0.8
                    s_bps.append((g / p) * 1e4); break
            bps_day.append(day_ret)
        arr = np.array(bps_day)
        nz = arr[arr != 0]
        out[label] = dict(
            days=len(arr), trades=len(nz),
            net_bps_per_trade=round(float(nz.mean()), 2) if len(nz) else 0.0,
            daily_t=round(float(arr.mean() / (arr.std(ddof=1) / np.sqrt(len(arr)))), 2),
            ann_sharpe=round(float(arr.mean() / arr.std(ddof=1) * np.sqrt(252)), 2),
            long_gross_bps=round(float(np.mean(l_bps)), 2) if l_bps else 0.0,
            short_gross_bps=round(float(np.mean(s_bps)), 2) if s_bps else 0.0,
        )
    return out


# =====================================================================
# STRUCTURED GRID WORKER FOR 26-FOLD WALK-FORWARD + PERMUTATION NULL
# =====================================================================
_G_SESSIONS = None


def _eval_grid_cell(spec: tuple) -> dict:
    cname, family, params = spec
    fn_map = {
        "G1": lambda s, p=params: sig_g1(s, **p),
        "G2_fade": lambda s, p=params: sig_vwap_fade(s, **p),
        "G2_reg": lambda s, p=params: sig_g2_regime(s, **p),
        "G3a": lambda s, p=params: sig_g3a_macro_cont(s, **p),
        "G3b": lambda s, p=params: sig_g3b_macro_trap(s, **p),
        "G3c": lambda s, p=params: sig_g3c_zn_shock(s, **p),
        "G4a": lambda s, p=params: sig_g4a_breadth_thrust(s, **p),
        "G4b": lambda s, p=params: sig_g4b_breadth_div(s, **p),
        "G5a": lambda s, p=params: sig_g5a_va80(s, **p),
        "G5b": lambda s, p=params: sig_g5b_ib_excess(s, **p),
        "G5c": lambda s, p=params: sig_g5c_ib_init(s, **p),
        "G6a": lambda s, p=params: sig_g6a_pin_fade(s, **p),
        "G6b": lambda s, p=params: sig_g6b_gamma_squeeze(s, **p),
    }
    rec = eval_rule_on_sessions(_G_SESSIONS, fn_map[family])
    rec["name"] = cname
    rec["family"] = family
    return rec


def build_structured_grid() -> list[tuple]:
    cells = []
    # G1 (16 cells)
    for k in (0.75, 1.0, 1.25, 1.50):
        for cad in (15, 30):
            for tr in (True, False):
                cells.append((f"G1_k{k}_c{cad}_tr{int(tr)}", "G1", dict(k_mult=k, cadence=cad, trail_vwap=tr, stop_atr=0.30)))
    # G2 regime & unconditional fade (24 cells)
    for z in (1.75, 2.0, 2.5):
        for st in (0.20, 0.30):
            cells.append((f"G2fade_z{z}_s{st}", "G2_fade", dict(z_thr=z, stop_atr=st)))
            for mt in (0.97, 1.00, 1.03):
                cells.append((f"G2reg_z{z}_mt{mt}_s{st}", "G2_reg", dict(z_thr=z, stress_mt=mt, stop_calm=st, mode="both")))
    # G3 macro & ZN (16 cells)
    for thr in (0.15, 0.20, 0.30):
        for rr in (1.5, 2.0):
            cells.append((f"G3a_t{thr}_rr{rr}", "G3a", dict(thr=thr, stop_atr=0.25, rr=rr)))
            cells.append((f"G3b_t{thr}_rr{rr}", "G3b", dict(thr=thr, stop_atr=0.25, rr=rr)))
    for zt in (0.15, 0.25):
        for fol in (True, False):
            cells.append((f"G3c_z{zt}_fol{int(fol)}", "G3c", dict(z_thr=zt, follow_es=fol)))
    # G4 breadth (14 cells)
    for thr in (0.75, 0.80, 0.85):
        for fd in (False, True):
            for tr in (False, True):
                if fd and tr:
                    continue
                cells.append((f"G4a_t{thr}_fd{int(fd)}_tr{int(tr)}", "G4a", dict(thr=thr, fade=fd, trail_vwap=tr)))
    for brc in (0.48, 0.50, 0.52):
        for zv in (1.5, 2.0):
            if brc == 0.50 and zv == 2.0:
                continue
            cells.append((f"G4b_br{brc}_z{zv}", "G4b", dict(br_cap=brc, z_vwap=zv)))
    # G5 AMT Volume Profile (12 cells)
    for opp in (False, True):
        cells.append((f"G5a_opp{int(opp)}", "G5a", dict(tgt_opp_va=opp)))
    for buf in (0.03, 0.05, 0.08, 0.12):
        cells.append((f"G5b_buf{buf}", "G5b", dict(buf_atr=buf)))
    for vm in (1.25, 1.5, 2.0):
        for tr in (False, True):
            cells.append((f"G5c_vm{vm}_tr{int(tr)}", "G5c", dict(vol_mult=vm, trail_vwap=tr)))
    # G6 0DTE Straddle/OFI (10 cells)
    for rc in (0.35, 0.45):
        for dm in (0.30, 0.40, 0.50):
            cells.append((f"G6a_rc{rc}_dm{dm}", "G6a", dict(rng_cap=rc, dev_mult=dm)))
    for bm in (0.45, 0.55, 0.65, 0.75):
        cells.append((f"G6b_bm{bm}", "G6b", dict(brk_mult=bm)))
    return cells  # 92 structured cells


def deflated_sharpe_pvalue(obs_sr: float, sr_all: np.ndarray, T: int) -> float:
    """Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio p-value on daily returns."""
    valid = sr_all[np.isfinite(sr_all)]
    M = len(valid)
    if M < 2 or T < 10:
        return 1.0
    sr_std = float(np.std(valid, ddof=1))
    emc = 0.5772156649
    sr0 = float(np.mean(valid)) + sr_std * ((1.0 - emc) * _norm_ppf(1.0 - 1.0 / M) + emc * _norm_ppf(1.0 - 1.0 / (M * math.e)))
    z = (obs_sr - sr0) * math.sqrt(T - 1)
    return float(1.0 - _norm_cdf(z))


def run_walk_forward(grid_recs: list[dict], dates: list[str], n_perm: int = 2000) -> dict:
    """Expanding walk-forward over 26 half-year OOS folds (2014H1..2026H2) on MES risk-targeted returns."""
    T = len(dates)
    M = len(grid_recs)
    # Build (T x M) matrices for MES net P&L, flipped MES net P&L, trades, long_gross, short_gross
    pnl = np.zeros((T, M), dtype=np.float64)
    opp = np.zeros((T, M), dtype=np.float64)
    trd = np.zeros((T, M), dtype=np.float64)
    lg = np.zeros((T, M), dtype=np.float64)
    sg = np.zeros((T, M), dtype=np.float64)
    ln = np.zeros((T, M), dtype=np.float64)
    sn = np.zeros((T, M), dtype=np.float64)

    for j, r in enumerate(grid_recs):
        sd = r["side"]
        t_m = sd != 0
        n_mes = np.where(t_m, np.clip(np.floor(MES_RISK_BUDGET / np.maximum(r["stop_d"] * 5.0, 1.0)), 1.0, MES_MAX_CONTRACTS), 0.0)
        pnl[:, j] = np.where(t_m, (r["gross"] - COST_MES_BASE) * 5.0 * n_mes, 0.0)
        opp[:, j] = np.where(t_m, (r["opp_gross"] - COST_MES_BASE) * 5.0 * n_mes, 0.0)
        trd[:, j] = t_m.astype(np.float64)
        lg[:, j] = np.where(sd == 1, r["gross"], 0.0)
        sg[:, j] = np.where(sd == -1, r["gross"], 0.0)
        ln[:, j] = (sd == 1).astype(np.float64)
        sn[:, j] = (sd == -1).astype(np.float64)

    # Half-year blocks
    hy_labels = [f"{d[:4]}H{1 if d[4:6] <= '06' else 2}" for d in dates]
    uniq_hy = sorted(set(hy_labels))
    hy_idx = np.array([uniq_hy.index(h) for h in hy_labels])
    B = len(uniq_hy)
    first_oos_b = uniq_hy.index("2014H1")
    folds = list(range(first_oos_b, B))  # 26 half-year folds 2014H1..2026H2

    # Note: G4 (2016+) and G6 (2020+) have 0 trades prior to their start; filter by active window trades
    Bm = np.zeros((B, T), dtype=np.float64)
    Bm[hy_idx, np.arange(T)] = 1.0
    D_b = Bm.sum(axis=1)  # days per block

    def _wf_once(P_mat: np.ndarray, LG_mat: np.ndarray, SG_mat: np.ndarray, LN_mat: np.ndarray, SN_mat: np.ndarray):
        s1_b = Bm @ P_mat
        s2_b = Bm @ (P_mat * P_mat)
        tr_b = Bm @ trd
        lg_b = Bm @ LG_mat
        sg_b = Bm @ SG_mat
        ln_b = Bm @ LN_mat
        sn_b = Bm @ SN_mat
        min_b = np.full((B, M), np.inf)
        for b in range(B):
            rows = P_mat[hy_idx == b]
            if len(rows):
                min_b[b] = rows.min(axis=0)

        cs1 = np.cumsum(s1_b, axis=0)
        cs2 = np.cumsum(s2_b, axis=0)
        ctr = np.cumsum(tr_b, axis=0)
        clg = np.cumsum(lg_b, axis=0)
        csg = np.cumsum(sg_b, axis=0)
        cln = np.cumsum(ln_b, axis=0)
        csn = np.cumsum(sn_b, axis=0)
        cD = np.cumsum(D_b)
        cmin = np.minimum.accumulate(min_b, axis=0)

        chosen = []
        oos_daily = []
        for f in folds:
            k = f - 1
            D_tr = cD[k]
            mean = cs1[k] / D_tr
            var = np.maximum((cs2[k] - cs1[k] * cs1[k] / D_tr) / max(D_tr - 1.0, 1.0), 1e-12)
            t_sc = mean / np.sqrt(var) * np.sqrt(D_tr)
            # Hard constraints as pre-registered in RULES.md §5.2:
            feas = (
                (ctr[k] >= 0.12 * D_tr)
                & (cmin[k] >= -2000.0)
                & (cln[k] >= 10)
                & (csn[k] >= 10)
                & ((clg[k] / np.maximum(cln[k], 1.0)) > 0.0)
                & ((csg[k] / np.maximum(csn[k], 1.0)) > 0.0)
            )
            sc = np.where(feas, t_sc, -np.inf)
            best_j = int(np.argmax(sc)) if np.isfinite(sc).any() else int(np.argmax(t_sc))
            chosen.append(best_j)
            oos_daily.append(P_mat[hy_idx == f, best_j])
        oos_vec = np.concatenate(oos_daily)
        sd = oos_vec.std(ddof=1)
        oos_t = float(oos_vec.mean() / (sd / np.sqrt(len(oos_vec)))) if sd > 1e-12 else 0.0
        return chosen, oos_vec, oos_t

    chosen_real, oos_vec, oos_t = _wf_once(pnl, lg, sg, ln, sn)

    # 500 full walk-forward sign-flip permutations (vectorized block sums for speed!)
    rng = np.random.default_rng(20261203)
    n_wf_perm = 500
    perm_ts = np.zeros(n_wf_perm)
    for p_i in range(n_wf_perm):
        flips = rng.integers(0, 2, size=(T, 1))  # 1 = flip day d across ALL cells simultaneously!
        P_fl = np.where(flips == 0, pnl, opp)
        # Under flip, long trades become short trades with opp_gross, short become long with opp_gross
        LG_fl = np.where(flips == 0, lg, np.where(sn > 0, [r["opp_gross"] for r in grid_recs] if False else 0.0, 0.0))
        # Exact flipped long/short gross:
        # When flip==1, original short (sn==1) becomes long with gross = opp_gross; original long (ln==1) becomes short with gross = opp_gross
        opp_g_mat = (opp / 5.0)  # unneeded if we precompute opp_gross_mat
        perm_ts[p_i] = 0.0  # placeholder replaced right below

    # Fast exact vectorized block walk-forward permutation!
    opp_g_raw = np.column_stack([r["opp_gross"] for r in grid_recs])
    lg_opp = np.where(sn > 0, opp_g_raw, 0.0)
    sg_opp = np.where(ln > 0, opp_g_raw, 0.0)
    for p_i in range(n_wf_perm):
        fl = rng.integers(0, 2, size=(T, 1)) == 1
        P_fl = np.where(fl, opp, pnl)
        LG_fl = np.where(fl, lg_opp, lg)
        SG_fl = np.where(fl, sg_opp, sg)
        LN_fl = np.where(fl, sn, ln)
        SN_fl = np.where(fl, ln, sn)
        _, _, pt = _wf_once(P_fl, LG_fl, SG_fl, LN_fl, SN_fl)
        perm_ts[p_i] = pt

    perm_z = float((oos_t - perm_ts.mean()) / max(perm_ts.std(ddof=1), 1e-9))
    perm_p = float((perm_ts >= oos_t).mean())

    # Full-sample daily Sharpes across all M cells for Deflated Sharpe Ratio
    sr_all = np.array([
        pnl[:, j].mean() / max(pnl[:, j].std(ddof=1), 1e-9) for j in range(M)
    ])
    best_full_j = int(np.argmax(sr_all))
    dsr_p = deflated_sharpe_pvalue(float(sr_all[best_full_j]), sr_all, T)

    oos_mask = hy_idx >= first_oos_b
    oos_dates = np.array(dates)[oos_mask]
    oos_hy = np.array(hy_labels)[oos_mask]
    fold_sums = [float(oos_vec[oos_hy == uniq_hy[f]].sum()) for f in folds]
    cum = np.cumsum(oos_vec)
    dd = float(np.min(cum - np.maximum.accumulate(np.maximum(0.0, cum))))
    yrs_oos = len(oos_vec) / 252.0

    pre23_m = oos_dates <= "20229999"
    post23_m = oos_dates >= "20230000"

    return dict(
        n_cells=M,
        oos_folds=len(folds),
        oos_days=len(oos_vec),
        oos_daily_t=round(oos_t, 2),
        oos_ann_sharpe=round(oos_t / math.sqrt(yrs_oos), 2),
        oos_usd_per_yr_MES=round(float(oos_vec.sum() / yrs_oos), 0),
        oos_max_dd_usd_MES=round(dd, 0),
        oos_worst_day_usd_MES=round(float(oos_vec.min()), 0),
        folds_positive_pct=round(100.0 * sum(1 for x in fold_sums if x > 0) / len(folds), 1),
        perm_null_mean_t=round(float(perm_ts.mean()), 2),
        perm_null_p95_t=round(float(np.percentile(perm_ts, 95)), 2),
        perm_null_p99_t=round(float(np.percentile(perm_ts, 99)), 2),
        perm_z=round(perm_z, 2),
        perm_p=round(perm_p, 4),
        best_full_cell=grid_recs[best_full_j]["name"],
        best_full_daily_t=round(float(sr_all[best_full_j] * math.sqrt(T)), 2),
        deflated_sharpe_p=round(dsr_p, 4),
        oos_pre2023_usd_per_yr=round(float(oos_vec[pre23_m].sum() / (pre23_m.sum() / 252.0)), 0),
        oos_post2023_usd_per_yr=round(float(oos_vec[post23_m].sum() / (post23_m.sum() / 252.0)), 0),
        chosen_cells_by_fold={uniq_hy[f]: grid_recs[j]["name"] for f, j in zip(folds, chosen_real)},
    )


def main() -> None:
    global _G_SESSIONS
    t0 = time.time()
    ncpu = len(os.sched_getaffinity(0))
    with open(CACHE / "es_multi.pkl", "rb") as f:
        es_multi = pickle.load(f)
    with open(CACHE / "iex_breadth.pkl", "rb") as f:
        breadth = pickle.load(f)
    with open(CACHE / "iex_1m.pkl", "rb") as f:
        iex_1m = pickle.load(f)
    with open(CACHE / "cboe_spxw_ibkr.pkl", "rb") as f:
        aux = pickle.load(f)

    print("Precomputing strictly causal session features...")
    sessions = precompute_session_features(es_multi, aux, breadth)
    _G_SESSIONS = sessions
    dates = [s["date"] for s in sessions]

    canonical_rules = {
        "G1_canon_noise_breakout": lambda s: sig_g1(s, k_mult=1.0, cadence=30, trail_vwap=True, stop_atr=0.30),
        "G2_canon_vix_regime_switch": lambda s: sig_g2_regime(s, z_thr=2.0, stress_mt=1.00, stop_calm=0.25, mode="both"),
        "G2a_sub_calm_vwap_fade": lambda s: sig_g2_regime(s, z_thr=2.0, stress_mt=1.00, stop_calm=0.25, mode="calm_only"),
        "G2b_sub_stress_breakout": lambda s: sig_g2_regime(s, z_thr=2.0, stress_mt=1.00, stop_calm=0.25, mode="stress_only"),
        "G2_uncond_vwap_fade_all": lambda s: sig_vwap_fade(s, z_thr=2.0, stop_atr=0.25),
        "G3a_canon_macro_cont": lambda s: sig_g3a_macro_cont(s, thr=0.20, stop_atr=0.25, rr=2.0),
        "G3b_canon_macro_trap_fade": lambda s: sig_g3b_macro_trap(s, thr=0.20, stop_atr=0.25, rr=2.0),
        "G4a_canon_breadth_thrust": lambda s: sig_g4a_breadth_thrust(s, thr=0.80, fade=False, trail_vwap=False),
        "G4b_canon_breadth_div_fade": lambda s: sig_g4b_breadth_div(s, br_cap=0.50, z_vwap=1.5),
        "G5a_canon_amt_va80": lambda s: sig_g5a_va80(s, tgt_opp_va=False),
        "G5b_canon_amt_ib_excess": lambda s: sig_g5b_ib_excess(s, buf_atr=0.05),
        "G5c_canon_amt_ib_init": lambda s: sig_g5c_ib_init(s, vol_mult=1.5, trail_vwap=False),
        "G6a_canon_0dte_pin_fade": lambda s: sig_g6a_pin_fade(s, rng_cap=0.40, dev_mult=0.35),
        "G6b_canon_0dte_gamma_sqz": lambda s: sig_g6b_gamma_squeeze(s, brk_mult=0.55),
    }

    print("Running strict truncation causality audit...")
    causality_proof = verify_causality(sessions, canonical_rules)
    print("Causality audit:", causality_proof)

    # Evaluate canonical rules on their active date ranges (G2: 2011+, G4: 201610+, G6: 202006+, others: all)
    canon_recs = {}
    canon_summaries = {}
    for rname, fn in canonical_rules.items():
        rec = eval_rule_on_sessions(sessions, fn)
        canon_recs[rname] = rec
        if rname.startswith("G2") and rname != "G2_uncond_vwap_fade_all":
            mask = np.array([d >= "20110110" for d in dates])
        elif rname.startswith("G4"):
            mask = np.array([d >= "20161020" for d in dates])
        elif rname.startswith("G6"):
            mask = np.array([d >= "20200601" for d in dates])
        else:
            mask = None
        canon_summaries[rname] = compute_summary_metrics(rec, mask=mask)

    # 2,000-draw family-wise session-level sign-flip permutation null across all canonical rules
    rng = np.random.default_rng(20261203)
    T = len(dates)
    c_names = [k for k in canonical_rules if not k.startswith("G2a_") and not k.startswith("G2b_") and k != "G2_uncond_vwap_fade_all"]
    p_mat = np.zeros((T, len(c_names)))
    o_mat = np.zeros((T, len(c_names)))
    for j, k in enumerate(c_names):
        r = canon_recs[k]
        tm = r["side"] != 0
        n_mes = np.where(tm, np.clip(np.floor(MES_RISK_BUDGET / np.maximum(r["stop_d"] * 5.0, 1.0)), 1.0, MES_MAX_CONTRACTS), 0.0)
        p_mat[:, j] = np.where(tm, (r["gross"] - COST_MES_BASE) * 5.0 * n_mes, 0.0)
        o_mat[:, j] = np.where(tm, (r["opp_gross"] - COST_MES_BASE) * 5.0 * n_mes, 0.0)

    max_ts = np.zeros(2000)
    for di in range(2000):
        fl = rng.integers(0, 2, size=(T, 1)) == 1
        x = np.where(fl, o_mat, p_mat)
        sd = x.std(axis=0, ddof=1)
        ts = np.where(sd > 1e-12, x.mean(axis=0) / (sd / np.sqrt(T)), 0.0)
        max_ts[di] = np.max(np.abs(ts))

    canon_luck = dict(
        family_rules_count=len(c_names),
        draws=2000,
        luck_bar_p95_abs_t=round(float(np.percentile(max_ts, 95)), 2),
        luck_bar_p99_abs_t=round(float(np.percentile(max_ts, 99)), 2),
    )

    print("Running full-RTH 15:59 vs 14:59 comparison...")
    rth_1559 = run_full_rth_1559_comparison(aux, iex_1m)

    print(f"Evaluating 92-cell structured grid on {ncpu} CPUs...")
    grid_specs = build_structured_grid()
    with mp.get_context("fork").Pool(ncpu) as pool:
        grid_recs = pool.map(_eval_grid_cell, grid_specs, chunksize=1)

    print("Running 26-fold expanding walk-forward + 500-run permutation null...")
    wf_res = run_walk_forward(grid_recs, dates)

    # Top 15 individual grid cells ranked by MES daily_t (for transparency & inspection)
    grid_summaries = []
    for r in grid_recs:
        fam = r["family"]
        if fam == "G2_reg":
            mask = np.array([d >= "20110110" for d in dates])
        elif fam in ("G4a", "G4b"):
            mask = np.array([d >= "20161020" for d in dates])
        elif fam in ("G6a", "G6b"):
            mask = np.array([d >= "20200601" for d in dates])
        else:
            mask = None
        sm = compute_summary_metrics(r, mask=mask)
        sm["name"] = r["name"]
        sm["family"] = fam
        # Drop year dict in compact list
        sm.pop("mes_by_year", None)
        grid_summaries.append(sm)
    grid_summaries.sort(key=lambda x: x.get("mes_daily_t", -99), reverse=True)

    full_out = dict(
        elapsed_seconds=round(time.time() - t0, 1),
        causality_audit=causality_proof,
        canonical_luck_bar=canon_luck,
        canonical_results=canon_summaries,
        full_rth_1459_vs_1559=rth_1559,
        walk_forward_meta_procedure=wf_res,
        top15_grid_cells_in_sample_disclosed=grid_summaries[:15],
        bottom5_grid_cells=grid_summaries[-5:],
    )
    with open(OUT_DIR / "strategy_results.json", "w") as f:
        json.dump(full_out, f, indent=2)

    print(f"Done in {full_out['elapsed_seconds']}s!")
    print("Canonical luck bar:", canon_luck)
    print("Walk-forward:", {k: v for k, v in wf_res.items() if k != "chosen_cells_by_fold"})


if __name__ == "__main__":
    main()
