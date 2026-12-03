"""Compute exact one-sided positive luck bars (fixing abs(-t) cost drag) and check G6b on IBKR 15:59."""
from __future__ import annotations

import json
import pickle
import numpy as np

from gemini_v2.run_strategies import (
    CACHE, COST_ES_BASE, COST_MES_BASE, MES_MAX_CONTRACTS, MES_RISK_BUDGET, OUT_DIR,
    build_structured_grid, causal_vwap_arrays, eval_rule_on_sessions,
    precompute_session_features, rnd_tick, sig_g1, sig_g2_regime, sig_g3a_macro_cont,
    sig_g3b_macro_trap, sig_g4a_breadth_thrust, sig_g4b_breadth_div, sig_g5a_va80,
    sig_g5b_ib_excess, sig_g5c_ib_init, sig_g6a_pin_fade, sig_g6b_gamma_squeeze,
    sim_leg,
)


def main():
    with open(CACHE / "es_multi.pkl", "rb") as f:
        es_multi = pickle.load(f)
    with open(CACHE / "iex_breadth.pkl", "rb") as f:
        breadth = pickle.load(f)
    with open(CACHE / "cboe_spxw_ibkr.pkl", "rb") as f:
        aux = pickle.load(f)

    sessions = precompute_session_features(es_multi, aux, breadth)
    dates = np.array([s["date"] for s in sessions])
    T = len(dates)

    canonical_11 = {
        "G1_canon": (lambda s: sig_g1(s, 1.0, 30, True, 0.30), None),
        "G2_canon": (lambda s: sig_g2_regime(s, 2.0, 1.00, 0.25, "both"), dates >= "20110110"),
        "G3a_canon": (lambda s: sig_g3a_macro_cont(s, 0.20, 0.25, 2.0), None),
        "G3b_canon": (lambda s: sig_g3b_macro_trap(s, 0.20, 0.25, 2.0), None),
        "G4a_canon": (lambda s: sig_g4a_breadth_thrust(s, 0.80, False, False), dates >= "20161020"),
        "G4b_canon": (lambda s: sig_g4b_breadth_div(s, 0.50, 1.5), dates >= "20161020"),
        "G5a_canon": (lambda s: sig_g5a_va80(s, False), None),
        "G5b_canon": (lambda s: sig_g5b_ib_excess(s, 0.05), None),
        "G5c_canon": (lambda s: sig_g5c_ib_init(s, 1.5, False), None),
        "G6a_canon": (lambda s: sig_g6a_pin_fade(s, 0.40, 0.35), dates >= "20200601"),
        "G6b_canon": (lambda s: sig_g6b_gamma_squeeze(s, 0.55), dates >= "20200601"),
    }

    recs = {}
    for k, (fn, msk) in canonical_11.items():
        r = eval_rule_on_sessions(sessions, fn)
        recs[k] = (r, msk)

    rng = np.random.default_rng(20261203)
    max_pos_t_mes = np.zeros(2000)
    max_pos_t_es = np.zeros(2000)
    g6b_null_t = np.zeros(2000)

    # Prebuild per-rule arrays on their active window
    rule_arrays = []
    for k, (r, msk) in recs.items():
        sl = slice(None) if msk is None else msk
        tm = r["side"][sl] != 0
        n_mes = np.where(tm, np.clip(np.floor(MES_RISK_BUDGET / np.maximum(r["stop_d"][sl] * 5.0, 1.0)), 1.0, MES_MAX_CONTRACTS), 0.0)
        pm = np.where(tm, (r["gross"][sl] - COST_MES_BASE) * 5.0 * n_mes, 0.0)
        om = np.where(tm, (r["opp_gross"][sl] - COST_MES_BASE) * 5.0 * n_mes, 0.0)
        pe = np.where(tm, (r["gross"][sl] - COST_ES_BASE) * 50.0, 0.0)
        oe = np.where(tm, (r["opp_gross"][sl] - COST_ES_BASE) * 50.0, 0.0)
        rule_arrays.append((k, sl, pm, om, pe, oe))

    for di in range(2000):
        fl_all = rng.integers(0, 2, size=T) == 1
        t_m_list, t_e_list = [], []
        for k, sl, pm, om, pe, oe in rule_arrays:
            fl = fl_all[sl]
            xm = np.where(fl, om, pm)
            xe = np.where(fl, oe, pe)
            sdm = xm.std(ddof=1); sde = xe.std(ddof=1)
            tm_val = float(xm.mean() / (sdm / np.sqrt(len(xm)))) if sdm > 1e-12 else -99.0
            te_val = float(xe.mean() / (sde / np.sqrt(len(xe)))) if sde > 1e-12 else -99.0
            t_m_list.append(tm_val); t_e_list.append(te_val)
            if k == "G6b_canon":
                g6b_null_t[di] = tm_val
        max_pos_t_mes[di] = max(t_m_list)
        max_pos_t_es[di] = max(t_e_list)

    # Check G6b_canon on IBKR ES 2024-10..2026-11 exiting at 14:59 vs 15:59!
    ibkr = aux["ibkr"]
    spxw = aux["spxw"]
    ib_days = sorted(ibkr.keys())
    ib_rng = [float(np.nanmax(ibkr[d]["high"]) - np.nanmin(ibkr[d]["low"])) for d in ib_days]
    ib_g6b = {}
    for label, exit_idx in [("IBKR_G6b_canon_exit_1459", 329), ("IBKR_G6b_canon_exit_1559", 389)]:
        pts = []
        for i in range(20, len(ib_days)):
            d = ib_days[i]
            if d not in spxw:
                continue
            sp = spxw[d]
            cur = ibkr[d]
            atr = float(np.mean(ib_rng[i - 20 : i]))
            o930 = cur["open"][0]
            m_imp = sp["strad_0935"]
            if not (np.isfinite(o930) and np.isfinite(m_imp) and m_imp > 2.0):
                continue
            hi, lo, cl, vo = cur["high"][: exit_idx + 1], cur["low"][: exit_idx + 1], cur["close"][: exit_idx + 1], cur["vol"][: exit_idx + 1]
            vwap, _ = causal_vwap_arrays(hi, lo, cl, vo)
            stop_d = rnd_tick(0.30 * atr)
            day_pt = 0.0
            for t_rth in range(30, 241, 5):
                idx = t_rth - 1
                p = cl[idx]
                if not np.isfinite(p):
                    continue
                mv = p - o930
                ofi_15 = float(sp["ofi_1m"][max(0, t_rth - 15) : t_rth].sum())
                if mv >= 0.55 * m_imp and ofi_15 > 0 and p > vwap[idx]:
                    day_pt = sim_leg(hi, lo, cl, vwap, idx, 1, stop_d, trail_vwap=True, trail_cadence=15) - COST_ES_BASE
                    break
                if mv <= -0.55 * m_imp and ofi_15 < 0 and p < vwap[idx]:
                    day_pt = sim_leg(hi, lo, cl, vwap, idx, -1, stop_d, trail_vwap=True, trail_cadence=15) - COST_ES_BASE
                    break
            pts.append(day_pt)
        arr = np.array(pts)
        nz = arr[arr != 0]
        ib_g6b[label] = dict(
            days=len(arr),
            trades=len(nz),
            pt_per_trade=round(float(nz.mean()), 3),
            daily_t=round(float(arr.mean() / (arr.std(ddof=1) / np.sqrt(len(arr)))), 2),
            usd_per_yr_1ES=round(float(arr.sum() * 50.0 / (len(arr) / 252.0)), 0),
        )

    out = dict(
        one_sided_positive_family_luck_MES=dict(
            mean_max_t=round(float(max_pos_t_mes.mean()), 2),
            p95_max_t=round(float(np.percentile(max_pos_t_mes, 95)), 2),
            p99_max_t=round(float(np.percentile(max_pos_t_mes, 99)), 2),
            G6b_canon_obs_t=2.19,
            G6b_canon_family_adjusted_p=round(float((max_pos_t_mes >= 2.19).mean()), 4),
            G6b_canon_single_rule_perm_p=round(float((g6b_null_t >= 2.19).mean()), 4),
        ),
        one_sided_positive_family_luck_1ES=dict(
            p95_max_t=round(float(np.percentile(max_pos_t_es, 95)), 2),
            p99_max_t=round(float(np.percentile(max_pos_t_es, 99)), 2),
            G6b_canon_obs_t=2.15,
            G6b_canon_family_adjusted_p=round(float((max_pos_t_es >= 2.15).mean()), 4),
        ),
        ibkr_2024_2026_G6b_1459_vs_1559=ib_g6b,
    )
    with open(OUT_DIR / "final_checks.json", "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
