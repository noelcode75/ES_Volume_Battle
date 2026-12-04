"""Run zero-tuning canonical 5-minute opening-bell baseline sweep (B0-B7, RULES.md Section 5)
and pre-registered 'Amount of Catch' tuning grid & cross-instrument tests (S1-S4, RULES.md Sections 6-7).
"""
from __future__ import annotations

import argparse
import json
import math
import pickle
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "research_out" / "open_spike_5m_20261203"
CACHE = OUT_DIR / "cache"
G2_CACHE = ROOT / "research_out" / "gemini_second_opinion_20261203" / "cache"
IB1S_DIR = CACHE / "ibkr_es_1s_open"

USD_ES = 50.0
USD_MES = 5.0
BASE_COST_ES = 0.35
STRESS_COST_ES = 0.60
EXTREME_COST_ES = 0.85
BASE_COST_MES = 0.50


def rtick(x: float, tick: float = 0.25) -> float:
    return round(x / tick) * tick


def sim_1m_window(
    side: int,
    entry_px: float,
    op: np.ndarray,
    hi: np.ndarray,
    lo: np.ndarray,
    cl: np.ndarray,
    m_start: int,
    m_end: int,
    catch_pts: float,
    stop_pts: float,
) -> tuple[float, str]:
    """Conservative 1-minute bar simulator over minutes [m_start .. m_end - 1]. Returns (gross_pts, reason)."""
    stop_c = min(stop_pts, 25.0)
    sp = rtick(entry_px - side * stop_c)
    use_tp = math.isfinite(catch_pts) and catch_pts > 0
    tp = rtick(entry_px + side * catch_pts) if use_tp else math.inf

    last_c = entry_px
    for m in range(m_start, m_end):
        ok, hk, lk, ck = op[m], hi[m], lo[m], cl[m]
        if not np.isfinite(ck):
            continue
        last_c = float(ck)
        hit_stop = (lk <= sp) if side > 0 else (hk >= sp)
        hit_tp = ((hk >= tp) if side > 0 else (lk <= tp)) if use_tp else False
        if hit_stop and hit_tp:
            # Conservative tie-break: stop wins
            fill_s = (min(sp, float(ok)) if side > 0 else max(sp, float(ok))) if (m > m_start and np.isfinite(ok)) else sp
            return float(side * (fill_s - entry_px)), "stop_tie"
        if hit_stop:
            fill_s = (min(sp, float(ok)) if side > 0 else max(sp, float(ok))) if (m > m_start and np.isfinite(ok)) else sp
            return float(side * (fill_s - entry_px)), "stop"
        if hit_tp:
            return float(side * (tp - entry_px)), "target"
    return float(side * (last_c - entry_px)), "time"


def sim_1s_exact(
    side: int,
    r1s: dict,
    s_fill_mode: str,
    s_end: int,
    catch_pts: float,
    stop_pts: float,
) -> tuple[float | None, str, float]:
    """Exact 1-second trajectory simulator over [09:30:00 .. 09:30:00 + s_end].
    s_fill_mode:
      - 'o0': ideal 09:30:00 open (zero latency benchmark)
      - 's1_2': realistic [09:30:01..09:30:02] VWAP fill (default causal)
      - 's2_5': stress [09:30:02..09:30:05] VWAP fill
    Returns (gross_pts, exit_reason, fill_px).
    """
    op, hi, lo, cl, vo = r1s["open"], r1s["high"], r1s["low"], r1s["close"], r1s["vol"]
    if s_fill_mode == "o0":
        if not np.isfinite(op[0]):
            return None, "no_fill", np.nan
        fill_px = float(op[0])
        s_after = 0
    elif s_fill_mode == "s1_2":
        w = np.isfinite(cl[1:3])
        if w.any():
            fill_px = float(np.average(cl[1:3][w], weights=np.maximum(vo[1:3][w], 1.0)))
            s_after = 3
        elif np.isfinite(cl[0]):
            fill_px = float(cl[0])
            s_after = 1
        else:
            w2 = np.where(np.isfinite(cl[:15]))[0]
            if not len(w2):
                return None, "no_fill", np.nan
            fill_px = float(cl[w2[0]])
            s_after = int(w2[0]) + 1
    elif s_fill_mode == "s2_5":
        w = np.isfinite(cl[2:6])
        if w.any():
            fill_px = float(np.average(cl[2:6][w], weights=np.maximum(vo[2:6][w], 1.0)))
            s_after = 6
        else:
            w2 = np.where(np.isfinite(cl[1:15]))[0]
            if not len(w2):
                return None, "no_fill", np.nan
            idx = int(w2[0]) + 1
            fill_px = float(cl[idx])
            s_after = idx + 1
    else:
        raise ValueError(s_fill_mode)

    stop_c = min(stop_pts, 25.0)
    sp = rtick(fill_px - side * stop_c)
    use_tp = math.isfinite(catch_pts) and catch_pts > 0
    tp = rtick(fill_px + side * catch_pts) if use_tp else math.inf

    last_c = fill_px
    for s in range(s_after, min(s_end, len(cl))):
        ck = cl[s]
        if not np.isfinite(ck):
            continue
        ok, hk, lk = float(op[s]), float(hi[s]), float(lo[s])
        last_c = float(ck)
        hit_stop = (lk <= sp) if side > 0 else (hk >= sp)
        hit_tp = ((hk >= tp) if side > 0 else (lk <= tp)) if use_tp else False
        if hit_stop and hit_tp:
            fill_s = (min(sp, ok) if side > 0 else max(sp, ok)) if s > s_after else sp
            return float(side * (fill_s - fill_px)), "stop_tie", fill_px
        if hit_stop:
            fill_s = (min(sp, ok) if side > 0 else max(sp, ok)) if s > s_after else sp
            return float(side * (fill_s - fill_px)), "stop", fill_px
        if hit_tp:
            return float(side * (tp - fill_px)), "target", fill_px
    return float(side * (last_c - fill_px)), "time", fill_px


def summarize_trades(
    all_days: list[str],
    trades: dict[str, tuple[int, float, float, str]],
    cost_es: float = BASE_COST_ES,
) -> dict:
    """trades: date -> (side, gross_pt, stop_pts, reason)."""
    n_sess = len(all_days)
    if n_sess == 0:
        return {}
    daily_net_pt = np.zeros(n_sess, dtype=np.float64)
    daily_mes_usd = np.zeros(n_sess, dtype=np.float64)
    gross_list, net_list, stress_list = [], [], []
    long_net, short_net = [], []
    reasons: dict[str, int] = {}

    for idx, d in enumerate(all_days):
        if d in trades:
            side, gpt, st_pt, rsn = trades[d]
            npt = gpt - cost_es
            spt = gpt - STRESS_COST_ES
            daily_net_pt[idx] = npt
            gross_list.append(gpt)
            net_list.append(npt)
            stress_list.append(spt)
            if side > 0:
                long_net.append(npt)
            else:
                short_net.append(npt)
            reasons[rsn] = reasons.get(rsn, 0) + 1

            n_mes = int(np.clip(math.floor(1000.0 / max(min(st_pt, 25.0) * USD_MES, 1.0)), 1, 15))
            daily_mes_usd[idx] = n_mes * (gpt - BASE_COST_MES) * USD_MES

    daily_usd = daily_net_pt * USD_ES
    cum = np.cumsum(daily_usd)
    peak = np.maximum.accumulate(np.maximum(cum, 0.0))
    max_dd = float(np.min(cum - peak))
    worst_day = float(np.min(daily_usd))
    worst_day_mes = float(np.min(daily_mes_usd))

    sd = float(np.std(daily_usd, ddof=1)) if n_sess > 1 else 0.0
    dt = float(np.mean(daily_usd) / (sd / math.sqrt(n_sess))) if sd > 1e-12 else 0.0
    sd_mes = float(np.std(daily_mes_usd, ddof=1)) if n_sess > 1 else 0.0
    dt_mes = float(np.mean(daily_mes_usd) / (sd_mes / math.sqrt(n_sess))) if sd_mes > 1e-12 else 0.0
    yrs = max(n_sess / 252.0, 1e-6)

    by_yr: dict[str, float] = {}
    for idx, d in enumerate(all_days):
        y = d[:4]
        by_yr[y] = by_yr.get(y, 0.0) + float(daily_usd[idx])
    yrs_pos = sum(1 for v in by_yr.values() if v > 0)

    n_tr = len(net_list)
    net_arr = np.array(net_list) if n_tr else np.zeros(0)
    wins = net_arr[net_arr > 0]
    losses = net_arr[net_arr <= 0]
    rr = float(wins.mean() / abs(losses.mean())) if (len(wins) and len(losses) and losses.mean() < 0) else 0.0

    return dict(
        sessions=n_sess,
        trades=n_tr,
        trades_per_yr=round(n_tr / yrs, 1),
        max_dd_usd=round(max_dd),
        worst_day_usd=round(worst_day),
        worst_day_mes_usd=round(worst_day_mes),
        years_positive=f"{yrs_pos}/{len(by_yr)}",
        win_pct=round(100.0 * len(wins) / n_tr, 1) if n_tr else 0.0,
        rr=round(rr, 2),
        gross_pt=round(float(np.mean(gross_list)), 3) if n_tr else 0.0,
        net_pt_035=round(float(np.mean(net_list)), 3) if n_tr else 0.0,
        stress_pt_060=round(float(np.mean(stress_list)), 3) if n_tr else 0.0,
        daily_t=round(dt, 2),
        mes_daily_t=round(dt_mes, 2),
        sharpe=round(dt / math.sqrt(yrs), 2),
        usd_per_yr=round(float(np.sum(daily_usd) / yrs)),
        long_net_pt=round(float(np.mean(long_net)), 3) if long_net else 0.0,
        short_net_pt=round(float(np.mean(short_net)), 3) if short_net else 0.0,
        long_n=len(long_net),
        short_n=len(short_net),
        exit_reasons=reasons,
        by_year_usd={k: round(v) for k, v in sorted(by_yr.items())},
    )


def build_feature_table(es_multi: list[dict], es_1s: dict, ibkr_1m: dict, spy_1m: dict, spxw_open: dict) -> list[dict]:
    n = len(es_multi)
    rth_rng = np.array([float(np.nanmax(r["high"][90:]) - np.nanmin(r["low"][90:])) for r in es_multi])
    rng_5m = np.array([float(np.nanmax(r["high"][90:95]) - np.nanmin(r["low"][90:95])) for r in es_multi])
    v_0929 = np.array([float(r["vol"][89]) for r in es_multi])
    m_0929 = np.array([float(r["close"][89] - r["open"][89]) for r in es_multi])

    s0_vols = []
    for r in es_multi:
        r1 = es_1s.get(r["date"])
        s0_vols.append(float(r1["vol"][0]) if (r1 is not None and np.isfinite(r1["vol"][0])) else np.nan)
    s0_vols_arr = np.array(s0_vols)

    sessions = []
    for i in range(25, n):
        r = es_multi[i]
        d = r["date"]
        atr20 = float(np.nanmean(rth_rng[i - 20 : i]))
        sig5 = float(np.nanmedian(rng_5m[i - 20 : i]))
        vmed_29 = float(np.nanmedian(v_0929[i - 20 : i]))
        smed_29 = float(np.nanmedian(np.abs(m_0929[i - 20 : i])))
        vmed_s0 = float(np.nanmedian(s0_vols_arr[i - 20 : i])) if np.isfinite(s0_vols_arr[i - 20 : i]).sum() >= 10 else np.nan

        if not (np.isfinite(sig5) and sig5 > 0 and np.isfinite(r["open"][90]) and np.isfinite(r["close"][94]) and np.isfinite(r["close"][89])):
            continue

        prev_r = es_multi[i - 1]
        prev_c = float(prev_r["close"][419]) if r["inst_open"] == prev_r["inst_close"] else np.nan
        gap = float(r["open"][90] - prev_c) if np.isfinite(prev_c) else np.nan

        o29, h29, l29, c29, v29 = float(r["open"][89]), float(r["high"][89]), float(r["low"][89]), float(r["close"][89]), float(r["vol"][89])
        body29 = c29 - o29
        clv29 = (c29 - l29) / max(h29 - l29, 0.25) - 0.5
        pre30 = c29 - float(r["open"][60]) if np.isfinite(r["open"][60]) else np.nan
        pre5 = c29 - float(r["open"][85]) if np.isfinite(r["open"][85]) else np.nan
        first1m = float(r["close"][90] - r["open"][90])

        ib1m = ibkr_1m.get(d)
        wap_push29 = np.nan
        if ib1m is not None and np.isfinite(ib1m["wap"][59]) and np.isfinite(ib1m["close"][59]):
            wap_push29 = float(ib1m["close"][59] - ib1m["wap"][59])

        sessions.append(
            dict(
                date=d,
                year=int(d[:4]),
                atr20=atr20,
                sig5=sig5,
                vmed_29=max(vmed_29, 1.0),
                smed_29=max(smed_29, 0.25),
                vmed_s0=vmed_s0,
                gap=gap,
                body29=body29,
                clv29=clv29,
                v29=v29,
                pre30=pre30,
                pre5=pre5,
                first1m=first1m,
                wap_push29=wap_push29,
                es_1m=r,
                es_1s=es_1s.get(d),
                spy_1m=spy_1m.get(d),
                spxw=spxw_open.get(d),
            )
        )
    return sessions


def run_baselines(sessions: list[dict]) -> dict:
    all_days = [s["date"] for s in sessions]
    days_1s = [s["date"] for s in sessions if s["es_1s"] is not None]
    days_pre20 = [s["date"] for s in sessions if s["year"] <= 2019]
    days_post20 = [s["date"] for s in sessions if s["year"] >= 2020]
    days_oos = [s["date"] for s in sessions if s["year"] >= 2023]

    rules_1m: dict[str, dict[str, tuple[int, float, float, str]]] = {
        "B0_always_long_5m": {},
        "B1_gap_follow_5m": {},
        "B2_gap_fade_5m": {},
        "B3_preopen_30m_mom": {},
        "B4_preopen_5m_mom": {},
        "B4r_preopen_5m_fade": {},
        "B5_last1m_mom": {},
        "B5r_last1m_fade": {},
        "B7_first1m_mom": {},
        "B7r_first1m_fade": {},
    }
    rules_1s: dict[str, dict[str, tuple[int, float, float, str]]] = {
        "B0_always_long_5m_1s": {},
        "B5_last1m_mom_1s": {},
        "B5r_last1m_fade_1s": {},
        "B6_first1s_mom_1s": {},
        "B6r_first1s_fade_1s": {},
    }

    for s in sessions:
        d = s["date"]
        r = s["es_1m"]
        op, hi, lo, cl = r["open"], r["high"], r["low"], r["close"]
        o90 = float(op[90])
        st_pt = min(1.5 * s["sig5"], 25.0)

        # B0
        g0, rsn0 = sim_1m_window(+1, o90, op, hi, lo, cl, 90, 95, math.inf, st_pt)
        rules_1m["B0_always_long_5m"][d] = (+1, g0, st_pt, rsn0)

        # B1 / B2: Gap follow / fade
        if np.isfinite(s["gap"]) and abs(s["gap"]) >= 0.15 * s["atr20"] and s["gap"] != 0:
            sg = 1 if s["gap"] > 0 else -1
            gf, rf = sim_1m_window(sg, o90, op, hi, lo, cl, 90, 95, math.inf, st_pt)
            gfd, rfd = sim_1m_window(-sg, o90, op, hi, lo, cl, 90, 95, math.inf, st_pt)
            rules_1m["B1_gap_follow_5m"][d] = (sg, gf, st_pt, rf)
            rules_1m["B2_gap_fade_5m"][d] = (-sg, gfd, st_pt, rfd)

        # B3: Pre-open 30m mom
        if np.isfinite(s["pre30"]) and abs(s["pre30"]) >= 1.0 * s["sig5"] and s["pre30"] != 0:
            sg = 1 if s["pre30"] > 0 else -1
            g, rsn = sim_1m_window(sg, o90, op, hi, lo, cl, 90, 95, math.inf, st_pt)
            rules_1m["B3_preopen_30m_mom"][d] = (sg, g, st_pt, rsn)

        # B4 / B4r: Pre-open 5m
        if np.isfinite(s["pre5"]) and abs(s["pre5"]) >= 0.5 * s["sig5"] and s["pre5"] != 0:
            sg = 1 if s["pre5"] > 0 else -1
            gf, rf = sim_1m_window(sg, o90, op, hi, lo, cl, 90, 95, math.inf, st_pt)
            gfd, rfd = sim_1m_window(-sg, o90, op, hi, lo, cl, 90, 95, math.inf, st_pt)
            rules_1m["B4_preopen_5m_mom"][d] = (sg, gf, st_pt, rf)
            rules_1m["B4r_preopen_5m_fade"][d] = (-sg, gfd, st_pt, rfd)

        # B5 / B5r: Owner's zero-tuning 09:29 volume + strength
        cond_b5 = (s["v29"] >= 1.5 * s["vmed_29"]) and (abs(s["body29"]) >= 1.5 * s["smed_29"]) and (s["body29"] != 0)
        if cond_b5:
            sg = 1 if s["body29"] > 0 else -1
            gf, rf = sim_1m_window(sg, o90, op, hi, lo, cl, 90, 95, math.inf, st_pt)
            gfd, rfd = sim_1m_window(-sg, o90, op, hi, lo, cl, 90, 95, math.inf, st_pt)
            rules_1m["B5_last1m_mom"][d] = (sg, gf, st_pt, rf)
            rules_1m["B5r_last1m_fade"][d] = (-sg, gfd, st_pt, rfd)

        # B7 / B7r: First 1-minute ORB (enter 09:31 -> 09:35)
        if np.isfinite(op[91]) and abs(s["first1m"]) >= 0.5 * s["sig5"] and s["first1m"] != 0:
            sg = 1 if s["first1m"] > 0 else -1
            o91 = float(op[91])
            gf, rf = sim_1m_window(sg, o91, op, hi, lo, cl, 91, 95, math.inf, st_pt)
            gfd, rfd = sim_1m_window(-sg, o91, op, hi, lo, cl, 91, 95, math.inf, st_pt)
            rules_1m["B7_first1m_mom"][d] = (sg, gf, st_pt, rf)
            rules_1m["B7r_first1m_fade"][d] = (-sg, gfd, st_pt, rfd)

        # 1-second exact execution baselines (2020-2026)
        r1s = s["es_1s"]
        if r1s is not None:
            g0s, rs0, _ = sim_1s_exact(+1, r1s, "s1_2", 300, math.inf, st_pt)
            if g0s is not None:
                rules_1s["B0_always_long_5m_1s"][d] = (+1, g0s, st_pt, rs0)
            if cond_b5:
                sg = 1 if s["body29"] > 0 else -1
                gf, rf, _ = sim_1s_exact(sg, r1s, "s1_2", 300, math.inf, st_pt)
                gfd, rfd, _ = sim_1s_exact(-sg, r1s, "s1_2", 300, math.inf, st_pt)
                if gf is not None:
                    rules_1s["B5_last1m_mom_1s"][d] = (sg, gf, st_pt, rf)
                if gfd is not None:
                    rules_1s["B5r_last1m_fade_1s"][d] = (-sg, gfd, st_pt, rfd)
            # B6 / B6r: First-second 09:30:00 spike
            if np.isfinite(r1s["open"][0]) and np.isfinite(r1s["close"][0]) and np.isfinite(s["vmed_s0"]):
                m_s0 = float(r1s["close"][0] - r1s["open"][0])
                v_s0 = float(r1s["vol"][0])
                if abs(m_s0) >= 0.15 * s["sig5"] and v_s0 >= 1.5 * s["vmed_s0"] and m_s0 != 0:
                    sg = 1 if m_s0 > 0 else -1
                    gf, rf, _ = sim_1s_exact(sg, r1s, "s1_2", 300, math.inf, st_pt)
                    gfd, rfd, _ = sim_1s_exact(-sg, r1s, "s1_2", 300, math.inf, st_pt)
                    if gf is not None:
                        rules_1s["B6_first1s_mom_1s"][d] = (sg, gf, st_pt, rf)
                    if gfd is not None:
                        rules_1s["B6r_first1s_fade_1s"][d] = (-sg, gfd, st_pt, rfd)

    out_1m = {}
    for k, tr in rules_1m.items():
        out_1m[k] = dict(
            full_2010_2026=summarize_trades(all_days, tr),
            era_2010_2019=summarize_trades(days_pre20, tr),
            era_2020_2026=summarize_trades(days_post20, tr),
            oos_2023_2026=summarize_trades(days_oos, tr),
        )
    out_1s = {}
    for k, tr in rules_1s.items():
        days_1s_tr = [d for d in days_1s if int(d[:4]) <= 2022]
        days_1s_oos = [d for d in days_1s if int(d[:4]) >= 2023]
        out_1s[k] = dict(
            full_2020_2026=summarize_trades(days_1s, tr),
            train_2020_2022=summarize_trades(days_1s_tr, tr),
            oos_2023_2026=summarize_trades(days_1s_oos, tr),
        )
    return dict(es_1m_2010_2026=out_1m, es_1s_2020_2026=out_1s)


def run_catch_grid_and_walkforward(sessions: list[dict]) -> dict:
    # Pre-registered 72-cell grid on Exact 1-Second Path (2020-2026, s_fill='s1_2') AND 1-Minute (2010-2026)
    s_1s = [s for s in sessions if s["es_1s"] is not None]
    days_1s = [s["date"] for s in s_1s]
    idx_train = np.array([s["year"] <= 2022 for s in s_1s], dtype=bool)
    idx_oos = np.array([s["year"] >= 2023 for s in s_1s], dtype=bool)
    days_tr = [d for d, m in zip(days_1s, idx_train) if m]
    days_oo = [d for d, m in zip(days_1s, idx_oos) if m]

    tiers = [
        ("T1_broad", 1.0, 1.0),
        ("T2_med", 1.5, 1.5),
        ("T3_strict", 2.0, 2.5),
    ]
    modes = [("Follow", 1), ("Fade", -1)]
    catches = [0.25, 0.50, 0.80, math.inf]
    stops = [0.50, 0.80, 1.20]

    # Evaluate 72 cells on Family S1 (09:29 Vol + Strength + CLV) and also 72 cells on Family S4 (09:30:00 First-Sec Spike)
    grid_s1_rows = []
    daily_mat_s1 = []  # shape (72, N_1s) for sign-flip permutation luck bar!
    trades_by_cell_s1: dict[str, dict] = {}

    for m_name, m_sign in modes:
        for t_name, v_thr, s_thr in tiers:
            for ck in catches:
                for sk in stops:
                    cid = f"S1_{m_name}_{t_name}_catch{ck}_stop{sk}"
                    tr: dict[str, tuple[int, float, float, str]] = {}
                    d_vec = np.zeros(len(s_1s), dtype=np.float64)
                    for idx, s in enumerate(s_1s):
                        cond = (
                            s["v29"] >= v_thr * s["vmed_29"]
                            and abs(s["body29"]) >= s_thr * s["smed_29"]
                            and abs(s["clv29"]) >= 0.20
                            and (s["body29"] * s["clv29"] > 0)
                        )
                        if not cond:
                            continue
                        raw_dir = 1 if s["body29"] > 0 else -1
                        side = m_sign * raw_dir
                        c_pts = ck * s["sig5"] if math.isfinite(ck) else math.inf
                        st_pts = min(sk * s["sig5"], 25.0)
                        gpt, rsn, _ = sim_1s_exact(side, s["es_1s"], "s1_2", 300, c_pts, st_pts)
                        if gpt is not None:
                            tr[s["date"]] = (side, gpt, st_pts, rsn)
                            d_vec[idx] = (gpt - BASE_COST_ES) * USD_ES
                    trades_by_cell_s1[cid] = tr
                    daily_mat_s1.append(d_vec)
                    sum_tr = summarize_trades(days_tr, tr)
                    sum_oo = summarize_trades(days_oo, tr)
                    sum_full = summarize_trades(days_1s, tr)
                    grid_s1_rows.append(
                        dict(
                            cell_id=cid,
                            mode=m_name,
                            tier=t_name,
                            catch_k="inf" if not math.isfinite(ck) else ck,
                            stop_k=sk,
                            train_2020_2022=sum_tr,
                            oos_2023_2026=sum_oo,
                            full_2020_2026=sum_full,
                        )
                    )

    # 2,000-trial session-level sign-flip permutation luck bar across all 72 S1 cells
    mat = np.array(daily_mat_s1)  # (72, N)
    rng = np.random.default_rng(20261203)
    flips = rng.choice([-1.0, 1.0], size=(2000, mat.shape[1]))
    # Under sign-flip on daily net P&L: mean_p = (flips @ mat.T) / N, std_p approx std of column
    # Compute exact t-stat per permutation
    n_s = mat.shape[1]
    sums = flips @ mat.T  # (2000, 72)
    sum_sq = np.sum(mat * mat, axis=1)[None, :]  # invariant under +/-1 flip!
    means = sums / n_s
    vars_p = np.maximum((sum_sq - n_s * means * means) / (n_s - 1), 1e-12)
    t_perm = np.abs(means / np.sqrt(vars_p / n_s))
    max_t_per_trial = np.max(t_perm, axis=1)
    luck_95 = float(np.percentile(max_t_per_trial, 95))
    luck_99 = float(np.percentile(max_t_per_trial, 99))

    # Strict Train (2020-2022) selection per RULES.md Section 6:
    # trades >= 15/yr, long_net > 0, short_net > 0, worst_day >= -2000 -> maximize train daily_t
    eligible = [
        r
        for r in grid_s1_rows
        if r["train_2020_2022"]["trades_per_yr"] >= 15.0
        and r["train_2020_2022"]["long_net_pt"] > 0
        and r["train_2020_2022"]["short_net_pt"] > 0
        and r["train_2020_2022"]["worst_day_usd"] >= -2000
    ]
    if eligible:
        train_winner = max(eligible, key=lambda r: r["train_2020_2022"]["daily_t"])
        selection_note = f"{len(eligible)}/72 cells passed strict both-legs train filter"
    else:
        # Fallback diagnostic: highest train daily_t with trades >= 15/yr and worst_day >= -2000
        elig2 = [
            r
            for r in grid_s1_rows
            if r["train_2020_2022"]["trades_per_yr"] >= 15.0 and r["train_2020_2022"]["worst_day_usd"] >= -2000
        ]
        train_winner = max(elig2, key=lambda r: r["train_2020_2022"]["daily_t"]) if elig2 else max(grid_s1_rows, key=lambda r: r["train_2020_2022"]["daily_t"])
        selection_note = "0/72 cells had both long_net>0 and short_net>0 in Train 2020-2022; best unrestricted train cell shown"

    # Expanding Walk-Forward on ES_1s (annual OOS folds 2021..2026)
    wf_trades: dict[str, tuple[int, float, float, str]] = {}
    wf_picks = {}
    for oos_yr in range(2021, 2027):
        tr_days_f = [d for d in days_1s if int(d[:4]) < oos_yr]
        oo_days_f = [d for d in days_1s if int(d[:4]) == oos_yr]
        best_cid, best_t = None, -1e9
        for cid, tr_map in trades_by_cell_s1.items():
            st = summarize_trades(tr_days_f, tr_map)
            if st["trades_per_yr"] >= 15.0 and st["worst_day_usd"] >= -2000 and st["long_net_pt"] > 0 and st["short_net_pt"] > 0:
                if st["daily_t"] > best_t:
                    best_t = st["daily_t"]
                    best_cid = cid
        if best_cid is None:
            for cid, tr_map in trades_by_cell_s1.items():
                st = summarize_trades(tr_days_f, tr_map)
                if st["trades_per_yr"] >= 15.0 and st["worst_day_usd"] >= -2000 and st["daily_t"] > best_t:
                    best_t = st["daily_t"]
                    best_cid = cid
        wf_picks[str(oos_yr)] = dict(picked_cell=best_cid, train_t=round(best_t, 2))
        if best_cid is not None:
            for d in oo_days_f:
                if d in trades_by_cell_s1[best_cid]:
                    wf_trades[d] = trades_by_cell_s1[best_cid][d]
    wf_days = [d for d in days_1s if int(d[:4]) >= 2021]
    wf_summary = summarize_trades(wf_days, wf_trades)

    # Also test Family S4 (First-Second 09:30:00 Spike Follow vs Fade across Catch Grid)
    s4_rows = []
    for m_name, m_sign in modes:
        for ck in catches:
            for sk in (0.50, 0.80):
                cid = f"S4_first1s_{m_name}_catch{ck}_stop{sk}"
                tr = {}
                for s in s_1s:
                    r1 = s["es_1s"]
                    if not (np.isfinite(r1["open"][0]) and np.isfinite(r1["close"][0]) and np.isfinite(s["vmed_s0"])):
                        continue
                    m_s0 = float(r1["close"][0] - r1["open"][0])
                    v_s0 = float(r1["vol"][0])
                    if abs(m_s0) >= 0.15 * s["sig5"] and v_s0 >= 1.5 * s["vmed_s0"] and m_s0 != 0:
                        side = m_sign * (1 if m_s0 > 0 else -1)
                        c_pts = ck * s["sig5"] if math.isfinite(ck) else math.inf
                        st_pts = min(sk * s["sig5"], 25.0)
                        gpt, rsn, _ = sim_1s_exact(side, r1, "s1_2", 300, c_pts, st_pts)
                        if gpt is not None:
                            tr[s["date"]] = (side, gpt, st_pts, rsn)
                s4_rows.append(
                    dict(
                        cell_id=cid,
                        mode=m_name,
                        catch_k="inf" if not math.isfinite(ck) else ck,
                        stop_k=sk,
                        train_2020_2022=summarize_trades(days_tr, tr),
                        oos_2023_2026=summarize_trades(days_oo, tr),
                        full_2020_2026=summarize_trades(days_1s, tr),
                    )
                )

    # Hold-horizon profile (1m, 2m, 3m, 5m) and latency sensitivity (o0 vs s1_2 vs s2_5) on T2_med Follow & Fade
    horizon_latency_profile = {}
    for m_name, m_sign in modes:
        for lat in ("o0", "s1_2", "s2_5"):
            for h_sec in (60, 120, 180, 300):
                key = f"S1_{m_name}_T2_lat_{lat}_hold_{h_sec}s"
                tr = {}
                for s in s_1s:
                    cond = (
                        s["v29"] >= 1.5 * s["vmed_29"]
                        and abs(s["body29"]) >= 1.5 * s["smed_29"]
                        and abs(s["clv29"]) >= 0.20
                        and (s["body29"] * s["clv29"] > 0)
                    )
                    if not cond:
                        continue
                    side = m_sign * (1 if s["body29"] > 0 else -1)
                    st_pts = min(0.80 * s["sig5"], 25.0)
                    gpt, rsn, _ = sim_1s_exact(side, s["es_1s"], lat, h_sec, 0.50 * s["sig5"], st_pts)
                    if gpt is not None:
                        tr[s["date"]] = (side, gpt, st_pts, rsn)
                horizon_latency_profile[key] = summarize_trades(days_1s, tr)

    return dict(
        luck_bar_72_cells=dict(p95_max_t=round(luck_95, 2), p99_max_t=round(luck_99, 2), n_cells=len(grid_s1_rows)),
        selection_note=selection_note,
        train_selected_winner=train_winner,
        walk_forward_2021_2026=dict(summary=wf_summary, fold_picks=wf_picks),
        top5_full_period_s1=sorted(grid_s1_rows, key=lambda x: x["full_2020_2026"]["daily_t"], reverse=True)[:5],
        owner_follow_catch_curve_T2=[
            r for r in grid_s1_rows if r["mode"] == "Follow" and r["tier"] == "T2_med" and r["stop_k"] == 0.8
        ],
        fade_catch_curve_T2=[
            r for r in grid_s1_rows if r["mode"] == "Fade" and r["tier"] == "T2_med" and r["stop_k"] == 0.8
        ],
        s4_first_second_spike_grid=sorted(s4_rows, key=lambda x: x["full_2020_2026"]["daily_t"], reverse=True),
        horizon_and_latency_profile=horizon_latency_profile,
        all_72_s1_cells=grid_s1_rows,
    )


def run_cross_instrument_and_subbar(sessions: list[dict]) -> dict:
    # 1. Cross-Instrument comparison on T2_med (Follow & Fade, catch=0.50*sig5 or 5m hold):
    #    ES (1s exact) vs SPY (IEX 1m, 2 bps & 4 bps cost) vs SPXW 0DTE ATM Call/Put (book1s ask->bid + $1.30 comm)
    spy_sessions = [s for s in sessions if s["spy_1m"] is not None]
    spy_days = [s["date"] for s in spy_sessions]
    spy_res = {}
    for m_name, m_sign in [("Follow", 1), ("Fade", -1)]:
        for cost_bps in (2.0, 4.0):
            daily_bps = np.zeros(len(spy_sessions))
            tr_bps = []
            for idx, s in enumerate(spy_sessions):
                cond = (
                    s["v29"] >= 1.5 * s["vmed_29"]
                    and abs(s["body29"]) >= 1.5 * s["smed_29"]
                    and abs(s["clv29"]) >= 0.20
                    and (s["body29"] * s["clv29"] > 0)
                )
                if not cond:
                    continue
                sp = s["spy_1m"]
                if not (np.isfinite(sp["open"][0]) and np.isfinite(sp["close"][4]) and sp["open"][0] > 0):
                    continue
                side = m_sign * (1 if s["body29"] > 0 else -1)
                o0 = float(sp["open"][0])
                # Convert sig5 ES pts to SPY fraction (~ sig5 / ES_open)
                sig_frac = s["sig5"] / float(s["es_1m"]["open"][90])
                tp_px = o0 * (1.0 + side * 0.50 * sig_frac)
                st_px = o0 * (1.0 - side * 0.80 * sig_frac)
                gross_frac = None
                for m in range(0, 5):
                    hk, lk, ck = float(sp["high"][m]), float(sp["low"][m]), float(sp["close"][m])
                    if not np.isfinite(ck):
                        continue
                    hs = (lk <= st_px) if side > 0 else (hk >= st_px)
                    ht = (hk >= tp_px) if side > 0 else (lk <= tp_px)
                    if hs:
                        gross_frac = side * (st_px / o0 - 1.0)
                        break
                    if ht:
                        gross_frac = side * (tp_px / o0 - 1.0)
                        break
                if gross_frac is None:
                    gross_frac = side * (float(sp["close"][4]) / o0 - 1.0)
                net_b = gross_frac * 1e4 - cost_bps
                daily_bps[idx] = net_b
                tr_bps.append(net_b)
            sd = float(np.std(daily_bps, ddof=1))
            dt = float(np.mean(daily_bps) / (sd / math.sqrt(len(daily_bps)))) if sd > 1e-12 else 0.0
            spy_res[f"SPY_{m_name}_T2_{int(cost_bps)}bps"] = dict(
                sessions=len(spy_days),
                trades=len(tr_bps),
                win_pct=round(100.0 * float(np.mean(np.array(tr_bps) > 0)), 1) if tr_bps else 0.0,
                mean_net_bps=round(float(np.mean(tr_bps)), 2) if tr_bps else 0.0,
                daily_t=round(dt, 2),
                sharpe=round(dt / math.sqrt(len(spy_days) / 252.0), 2),
            )

    # 2. SPXW 0DTE 1-contract ATM option execution (buy ask at s_ent=5s, sell bid at target/stop/s=300s + $1.30 comm)
    spxw_sessions = [s for s in sessions if s["spxw"] is not None]
    spxw_res = {}
    for m_name, m_sign in [("Follow", 1), ("Fade", -1)]:
        for catch_opt_k in (0.50, math.inf):
            daily_usd = np.zeros(len(spxw_sessions))
            tr_usd, spreads_paid = [], []
            for idx, s in enumerate(spxw_sessions):
                cond = (
                    s["v29"] >= 1.5 * s["vmed_29"]
                    and abs(s["body29"]) >= 1.5 * s["smed_29"]
                    and abs(s["clv29"]) >= 0.20
                    and (s["body29"] * s["clv29"] > 0)
                )
                if not cond:
                    continue
                side = m_sign * (1 if s["body29"] > 0 else -1)
                bk = s["spxw"]
                s_ent = max(5, int(bk["s_first"]))
                if s_ent > 15:
                    continue
                bid_arr = bk["call_bid"] if side > 0 else bk["put_bid"]
                ask_arr = bk["call_ask"] if side > 0 else bk["put_ask"]
                entry_ask = float(ask_arr[s_ent])
                entry_bid = float(bid_arr[s_ent])
                if not (np.isfinite(entry_ask) and np.isfinite(entry_bid) and entry_bid > 0 and entry_ask >= entry_bid):
                    continue
                spreads_paid.append(entry_ask - entry_bid)
                # Delta ~ 0.50 -> option move ~ 0.50 * underlying move
                tp_opt = entry_ask + 0.50 * catch_opt_k * s["sig5"] if math.isfinite(catch_opt_k) else math.inf
                st_opt = max(0.05, entry_ask - 0.50 * 0.80 * s["sig5"])
                exit_bid = None
                last_b = entry_bid
                for st in range(s_ent + 1, 301):
                    b_t = float(bid_arr[st])
                    if not (np.isfinite(b_t) and b_t > 0):
                        continue
                    last_b = b_t
                    if b_t <= st_opt:
                        exit_bid = b_t
                        break
                    if math.isfinite(tp_opt) and b_t >= tp_opt:
                        exit_bid = b_t
                        break
                if exit_bid is None:
                    exit_bid = last_b
                pnl_usd = (exit_bid - entry_ask) * 100.0 - 1.30
                daily_usd[idx] = pnl_usd
                tr_usd.append(pnl_usd)
            sd = float(np.std(daily_usd, ddof=1))
            dt = float(np.mean(daily_usd) / (sd / math.sqrt(len(daily_usd)))) if sd > 1e-12 else 0.0
            ck_lbl = "hold5m" if not math.isfinite(catch_opt_k) else f"catch{catch_opt_k}"
            cum = np.cumsum(daily_usd)
            dd = float(np.min(cum - np.maximum.accumulate(np.maximum(cum, 0.0))))
            spxw_res[f"SPXW_0DTE_{m_name}_T2_{ck_lbl}"] = dict(
                sessions=len(spxw_sessions),
                trades=len(tr_usd),
                max_dd_usd=round(dd),
                worst_day_usd=round(float(np.min(daily_usd))),
                win_pct=round(100.0 * float(np.mean(np.array(tr_usd) > 0)), 1) if tr_usd else 0.0,
                mean_usd_per_contract=round(float(np.mean(tr_usd)), 2) if tr_usd else 0.0,
                med_entry_spread_usd=round(100.0 * float(np.median(spreads_paid)), 1) if spreads_paid else 0.0,
                daily_t=round(dt, 2),
                usd_per_yr=round(float(np.sum(daily_usd) / (len(spxw_sessions) / 252.0))),
            )

    # 3. Family S2: IBKR 2024-2026 WAP late-push inside 09:29
    ib_sess = [s for s in sessions if np.isfinite(s["wap_push29"]) and s["es_1s"] is not None]
    ib_days = [s["date"] for s in ib_sess]
    s2_res = {}
    for m_name, m_sign in [("Follow", 1), ("Fade", -1)]:
        tr = {}
        for s in ib_sess:
            cond = (
                s["v29"] >= 1.25 * s["vmed_29"]
                and abs(s["body29"]) >= 1.25 * s["smed_29"]
                and (s["body29"] * s["wap_push29"] > 0)
            )
            if not cond:
                continue
            side = m_sign * (1 if s["body29"] > 0 else -1)
            st_pts = min(0.80 * s["sig5"], 25.0)
            gpt, rsn, _ = sim_1s_exact(side, s["es_1s"], "s1_2", 300, 0.50 * s["sig5"], st_pts)
            if gpt is not None:
                tr[s["date"]] = (side, gpt, st_pts, rsn)
        s2_res[f"S2_IBKR_WAP_{m_name}"] = summarize_trades(ib_days, tr)

    # 4. Family S3: IBKR 55-session literal last-5s (09:29:55..59) and last-10s (09:29:50..59) diagnostic
    ib1s_files = sorted(IB1S_DIR.glob("*.csv.gz"))
    ib1s_rows = []
    for p in ib1s_files:
        dstr = p.name.split(".")[0]
        df = pd.read_csv(p)
        if not len(df):
            continue
        ts = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("America/New_York")
        df["sec"] = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
        df = df.drop_duplicates("sec", keep="last").set_index("sec").sort_index()
        if -10 in df.index and -5 in df.index and -1 in df.index and 1 in df.index and 299 in df.index:
            ib1s_rows.append((dstr, df))
    s3_res = {}
    if len(ib1s_rows) >= 20:
        v5_all = [float(df.loc[-5:-1, "volume"].sum()) for _, df in ib1s_rows]
        m5_all = [abs(float(df.loc[-1, "close"] - df.loc[-5, "open"])) for _, df in ib1s_rows]
        v5_med = float(np.median(v5_all))
        m5_med = max(float(np.median(m5_all)), 0.25)
        d_list = [d for d, _ in ib1s_rows]
        for m_name, m_sign in [("Follow", 1), ("Fade", -1)]:
            for catch_pt in (2.5, 5.0, math.inf):
                tr = {}
                for d, df in ib1s_rows:
                    v5 = float(df.loc[-5:-1, "volume"].sum())
                    mv5 = float(df.loc[-1, "close"] - df.loc[-5, "open"])
                    if v5 >= 1.25 * v5_med and abs(mv5) >= 1.25 * m5_med and mv5 != 0:
                        side = m_sign * (1 if mv5 > 0 else -1)
                        fill = float(df.loc[1:2, "close"].mean())
                        sp = rtick(fill - side * 8.0)
                        tp = rtick(fill + side * catch_pt) if math.isfinite(catch_pt) else math.inf
                        gpt, rsn = None, "time"
                        for st in range(3, 300):
                            if st not in df.index:
                                continue
                            hk, lk, ok = float(df.loc[st, "high"]), float(df.loc[st, "low"]), float(df.loc[st, "open"])
                            hs = (lk <= sp) if side > 0 else (hk >= sp)
                            ht = ((hk >= tp) if side > 0 else (lk <= tp)) if math.isfinite(tp) else False
                            if hs:
                                gpt, rsn = side * ((min(sp, ok) if side > 0 else max(sp, ok)) - fill), "stop"
                                break
                            if ht:
                                gpt, rsn = side * (tp - fill), "target"
                                break
                        if gpt is None:
                            gpt = side * (float(df.loc[299, "close"]) - fill)
                        tr[d] = (side, gpt, 8.0, rsn)
                ck_lbl = "hold5m" if not math.isfinite(catch_pt) else f"catch{catch_pt}pt"
                s3_res[f"S3_last5s_{m_name}_{ck_lbl}"] = summarize_trades(d_list, tr)

    return dict(spy_execution=spy_res, spxw_0dte_execution=spxw_res, s2_ibkr_wap=s2_res, s3_ibkr_last5s_55d=s3_res)


def main() -> None:
    t0 = time.time()
    with open(G2_CACHE / "es_multi.pkl", "rb") as f:
        es_multi = pickle.load(f)
    with open(G2_CACHE / "iex_1m.pkl", "rb") as f:
        iex_1m = pickle.load(f)
    with open(CACHE / "open_panel.pkl", "rb") as f:
        op = pickle.load(f)

    sessions = build_feature_table(es_multi, op["es_1s"], op["ibkr_1m"], iex_1m["SPY"], op["spxw_open"])
    print(f"[study] {len(sessions)} causal sessions built ({sessions[0]['date']}..{sessions[-1]['date']})")

    baselines = run_baselines(sessions)
    with open(OUT_DIR / "baselines.json", "w") as f:
        json.dump(baselines, f, indent=2)
    print(f"[study] Wrote baselines.json in {time.time() - t0:.1f}s")

    t1 = time.time()
    catch_grid = run_catch_grid_and_walkforward(sessions)
    cross_inst = run_cross_instrument_and_subbar(sessions)
    full_res = dict(catch_tuning_and_walkforward=catch_grid, cross_instrument_and_subbar=cross_inst)
    with open(OUT_DIR / "catch_study_results.json", "w") as f:
        json.dump(full_res, f, indent=2)
    print(f"[study] Wrote catch_study_results.json in {time.time() - t1:.1f}s")


if __name__ == "__main__":
    main()
