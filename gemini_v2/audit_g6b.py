"""Forensic audit and ablation of G6b (0DTE straddle + OFI breakout) to verify zero leaks and isolate true drivers."""
from __future__ import annotations

import json
import os
import pickle
from pathlib import Path

import numpy as np

from gemini_v2.run_strategies import (
    CACHE,
    COST_ES_BASE,
    OUT_DIR,
    compute_summary_metrics,
    eval_rule_on_sessions,
    precompute_session_features,
    rnd_tick,
    sim_leg,
)


def sim_leg_gap_exact(hi, lo, cl, op, vwap, t_entry_idx, side, stop_d, trail_vwap=True, trail_cadence=15):
    """Even stricter fill model: if bar k opens past stop_px, fill at op[k] (worse than stop_px) instead of stop_px."""
    e = cl[t_entry_idx]
    if not np.isfinite(e):
        return 0.0
    sp = e - side * stop_d
    n = len(cl)
    last_finite = e
    for k in range(t_entry_idx + 1, n):
        ok, hk, lk, ck = op[k], hi[k], lo[k], cl[k]
        if not np.isfinite(ck):
            continue
        last_finite = ck
        if side > 0 and lk <= sp:
            fill = min(sp, ok) if np.isfinite(ok) else sp
            return float(fill - e)
        if side < 0 and hk >= sp:
            fill = max(sp, ok) if np.isfinite(ok) else sp
            return float(e - fill)
        if trail_vwap and ((k + 1) % trail_cadence == 0) and k < n - 1:
            if side * (ck - vwap[k]) < 0:
                return float(side * (ck - e))
    return float(side * (last_finite - e))


def main():
    with open(CACHE / "es_multi.pkl", "rb") as f:
        es_multi = pickle.load(f)
    with open(CACHE / "iex_breadth.pkl", "rb") as f:
        breadth = pickle.load(f)
    with open(CACHE / "cboe_spxw_ibkr.pkl", "rb") as f:
        aux = pickle.load(f)

    sessions = precompute_session_features(es_multi, aux, breadth)
    dates = np.array([s["date"] for s in sessions])
    m_2020 = dates >= "20200601"

    # 1. TIMING / LEAK CHECK ON ofi_1m AND strad_0935
    corr_same_min, corr_next_min, corr_prev_min = [], [], []
    strad_vs_vix = []
    for s in sessions:
        sp = s["spxw"]
        if sp is None:
            continue
        ofi = sp["ofi_1m"][:330]
        es_ret = s["cl"] - s["op"]  # bar k return [09:30+k, 09:30+k+1)
        ok = np.isfinite(ofi) & np.isfinite(es_ret)
        if ok.sum() > 250:
            corr_same_min.append(float(np.corrcoef(ofi[ok], es_ret[ok])[0, 1]))
        ok_next = np.isfinite(ofi[:-1]) & np.isfinite(es_ret[1:])
        if ok_next.sum() > 250:
            corr_next_min.append(float(np.corrcoef(ofi[:-1][ok_next], es_ret[1:][ok_next])[0, 1]))
        ok_prev = np.isfinite(ofi[1:]) & np.isfinite(es_ret[:-1])
        if ok_prev.sum() > 250:
            corr_prev_min.append(float(np.corrcoef(ofi[1:][ok_prev], es_ret[:-1][ok_prev])[0, 1]))
        if np.isfinite(s["vix"]) and np.isfinite(s["op"][0]):
            vix_strad_est = s["op"][0] * (s["vix"] / 100.0) / np.sqrt(252.0) * 0.80
            strad_vs_vix.append((sp["strad_0935"], vix_strad_est, float(np.nanmax(s["hi"]) - np.nanmin(s["lo"]))))

    sv = np.array(strad_vs_vix)
    # Partial check: does strad_0935 know future RTH range beyond morning 09:30-09:35 + prior VIX?
    # Regress RTH_range_after_1000 on [1, VIX_est, range_0930_0935, strad_0935]
    leak_check = dict(
        ofi_1m_sessions=len(corr_same_min),
        median_corr_ofi_k_vs_ES_bar_k=round(float(np.median(corr_same_min)), 4),
        median_corr_ofi_k_vs_FUTURE_ES_bar_k_plus_1=round(float(np.median(corr_next_min)), 4),
        median_corr_ofi_k_vs_PAST_ES_bar_k_minus_1=round(float(np.median(corr_prev_min)), 4),
        corr_strad0935_vs_priorVIX_est=round(float(np.corrcoef(sv[:, 0], sv[:, 1])[0, 1]), 4),
        strad0935_mean_pts=round(float(sv[:, 0].mean()), 2),
        priorVIX_est_mean_pts=round(float(sv[:, 1].mean()), 2),
    )

    # 2. STRICT BAR-OPEN GAP-THROUGH CHECK + ENTRY NEXT-BAR OPEN CHECK (1-bar execution delay sensitivity!)
    # Fixed per C4 review: true P&L filling at op[idx+1] re-anchors stop at op[idx+1] - sd*stop_d and simulates from idx+1.
    g_close, g_open_next, g_open_plus_1tick, g_gap_exact = [], [], [], []
    for s in sessions:
        if s["date"] < "20200601":
            continue
        from gemini_v2.run_strategies import sig_g6b_gamma_squeeze
        sig = sig_g6b_gamma_squeeze(s, brk_mult=0.55)
        if sig is None:
            continue
        idx, sd, stop_d, _, tr_vw, cad = sig
        gc = sim_leg(s["hi"], s["lo"], s["cl"], s["vwap"], idx, sd, stop_d, trail_vwap=tr_vw, trail_cadence=cad)
        gg = sim_leg_gap_exact(s["hi"], s["lo"], s["cl"], s["op"], s["vwap"], idx, sd, stop_d, trail_vwap=tr_vw, trail_cadence=cad)
        e_open = s["op"][idx + 1]
        sp_o = e_open - sd * stop_d
        res_o = None
        last_c = e_open
        for k in range(idx + 1, len(s["cl"])):
            ok, hk, lk, ck = s["op"][k], s["hi"][k], s["lo"][k], s["cl"][k]
            if not np.isfinite(ck):
                continue
            last_c = ck
            if sd > 0 and lk <= sp_o:
                res_o = min(sp_o, ok) - e_open; break
            if sd < 0 and hk >= sp_o:
                res_o = e_open - max(sp_o, ok); break
            if tr_vw and ((k + 1) % cad == 0) and k < len(s["cl"]) - 1 and sd * (ck - s["vwap"][k]) < 0:
                res_o = sd * (ck - e_open); break
        if res_o is None:
            res_o = sd * (last_c - e_open)
        g_close.append(gc - COST_ES_BASE)
        g_gap_exact.append(gg - COST_ES_BASE)
        g_open_next.append(res_o - COST_ES_BASE)
        g_open_plus_1tick.append(res_o - COST_ES_BASE - 0.25)

    exec_check = dict(
        trades=len(g_close),
        base_close_entry_net_pt=round(float(np.mean(g_close)), 3),
        gap_exact_stop_net_pt=round(float(np.mean(g_gap_exact)), 3),
        next_bar_open_entry_net_pt=round(float(np.mean(g_open_next)), 3),
        next_bar_open_plus_1tick_adverse_net_pt=round(float(np.mean(g_open_plus_1tick)), 3),
    )

    # 3. ABLATION STUDY ON 2020-06..2026-11 AND FULL 2010-06..2026-11!
    # Decompose G6b into:
    # A0: Exact G6b (strad_0935 + OFI_15m + O_0930 anchor + 5m check + 15m VWAP trail)
    # A1: Drop OFI_15m (strad_0935 + O_0930 anchor + 5m check + 15m VWAP trail, NO OFI!)
    # A2: Invert OFI_15m (require OFI_15m OPPOSITE sign -> tests if OFI actually adds edge!)
    # A3: Replace strad_0935 with ATR20 (`0.42 * ATR20`, matching mean 0.55*strad) + NO OFI -> runs on BOTH 2020-26 AND 2010-26!
    # A4: Replace strad_0935 with Prior-Day VIX implied straddle (`O_0930 * (VIX_{t-1}/100)/sqrt(252) * 0.80`) + NO OFI -> runs on ALL 2010-2026!
    # A5: Same as A4 but check every 30m instead of 5m (to see why G1 differed!)
    def make_ablation(scale_src: str, mult: float, ofi_mode: str = "none", check_step: int = 5, trail_cad: int = 15):
        def _fn(s):
            o930 = s["op"][0]
            if not np.isfinite(o930):
                return None
            if scale_src == "strad":
                sp = s["spxw"]
                if sp is None or not np.isfinite(sp["strad_0935"]) or sp["strad_0935"] <= 2.0:
                    return None
                unit = sp["strad_0935"]
            elif scale_src == "vix_prev":
                if not np.isfinite(s["vix"]) or s["vix"] <= 0:
                    return None
                unit = o930 * (s["vix"] / 100.0) / np.sqrt(252.0) * 0.80
            elif scale_src == "atr":
                unit = s["atr"]
            else:
                raise ValueError(scale_src)

            stop_d = rnd_tick(0.30 * s["atr"])
            for t_rth in range(30, 241, check_step):
                idx = t_rth - 1
                p = s["cl"][idx]
                if not np.isfinite(p):
                    continue
                mv = p - o930
                ofi_ok_l, ofi_ok_s = True, True
                if ofi_mode != "none":
                    sp = s["spxw"]
                    if sp is None:
                        return None
                    ofi_15 = float(sp["ofi_1m"][max(0, t_rth - 15) : t_rth].sum())
                    if ofi_mode == "same":
                        ofi_ok_l = ofi_15 > 0
                        ofi_ok_s = ofi_15 < 0
                    elif ofi_mode == "opp":
                        ofi_ok_l = ofi_15 < 0
                        ofi_ok_s = ofi_15 > 0
                if mv >= mult * unit and ofi_ok_l and p > s["vwap"][idx]:
                    return idx, 1, stop_d, None, True, trail_cad
                if mv <= -mult * unit and ofi_ok_s and p < s["vwap"][idx]:
                    return idx, -1, stop_d, None, True, trail_cad
            return None
        return _fn

    ablations_2020_26 = {}
    for name, fn in [
        ("A0_G6b_full_strad_plus_OFI", make_ablation("strad", 0.55, "same", 5, 15)),
        ("A1_strad_NO_OFI", make_ablation("strad", 0.55, "none", 5, 15)),
        ("A2_strad_OPPOSITE_OFI", make_ablation("strad", 0.55, "opp", 5, 15)),
        ("A3_ATR20_NO_OFI_2020_26", make_ablation("atr", 0.35, "none", 5, 15)),
        ("A4_VIXprev_NO_OFI_2020_26", make_ablation("vix_prev", 0.55, "none", 5, 15)),
    ]:
        rec = eval_rule_on_sessions(sessions, fn)
        sm = compute_summary_metrics(rec, mask=m_2020)
        sm.pop("mes_by_year", None)
        ablations_2020_26[name] = sm

    ablations_full_2010_2026 = {}
    for name, fn in [
        ("F1_VIXprev_0.55_5m_2010_2026", make_ablation("vix_prev", 0.55, "none", 5, 15)),
        ("F2_VIXprev_0.75_5m_2010_2026", make_ablation("vix_prev", 0.75, "none", 5, 15)),
        ("F3_ATR20_0.35_5m_2010_2026", make_ablation("atr", 0.35, "none", 5, 15)),
        ("F4_ATR20_0.45_5m_2010_2026", make_ablation("atr", 0.45, "none", 5, 15)),
        ("F5_VIXprev_0.55_30m_2010_2026", make_ablation("vix_prev", 0.55, "none", 30, 30)),
    ]:
        rec = eval_rule_on_sessions(sessions, fn)
        sm = compute_summary_metrics(rec, mask=None)
        ablations_full_2010_2026[name] = sm

    out = dict(
        leak_and_alignment_check=leak_check,
        execution_fill_audit=exec_check,
        ablations_2020_2026=ablations_2020_26,
        ablations_2010_2026=ablations_full_2010_2026,
    )
    with open(OUT_DIR / "audit_g6b.json", "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
