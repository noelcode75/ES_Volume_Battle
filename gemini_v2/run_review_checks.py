"""Run exact C2 falsification tests and C4 fixed next-bar-open latency audit (single-core friendly)."""
from __future__ import annotations

import json
import pickle
import numpy as np
import pandas as pd

from gemini_v2.run_strategies import (
    CACHE, COST_ES_BASE, OUT_DIR, precompute_session_features, sim_leg, sig_g6b_gamma_squeeze
)
from gemini_v2.audit_g6b import sim_leg_gap_exact
from bot import rule as R


def main():
    with open(CACHE / "es_multi.pkl", "rb") as f:
        es_multi = pickle.load(f)
    with open(CACHE / "iex_breadth.pkl", "rb") as f:
        breadth = pickle.load(f)
    with open(CACHE / "cboe_spxw_ibkr.pkl", "rb") as f:
        aux = pickle.load(f)

    sessions = precompute_session_features(es_multi, aux, breadth)

    # 1. C4 Fixed next-bar-open latency audit
    g_close, g_open_adj_only, g_open_resim, g_open_plus_1tick = [], [], [], []
    for s in sessions:
        if s["date"] < "20200601":
            continue
        sig = sig_g6b_gamma_squeeze(s, brk_mult=0.55)
        if sig is None:
            continue
        idx, sd, stop_d, _, tr_vw, cad = sig
        gc = sim_leg(s["hi"], s["lo"], s["cl"], s["vwap"], idx, sd, stop_d, trail_vwap=tr_vw, trail_cadence=cad)
        gg = sim_leg_gap_exact(s["hi"], s["lo"], s["cl"], s["op"], s["vwap"], idx, sd, stop_d, trail_vwap=tr_vw, trail_cadence=cad)
        e_open = s["op"][idx + 1]
        adj = sd * (s["cl"][idx] - e_open)
        g_close.append(gc - COST_ES_BASE)
        g_open_adj_only.append(gg + adj - COST_ES_BASE)

        sp_o = e_open - sd * stop_d
        res_o = None
        last_c = e_open
        for k in range(idx + 1, len(s["cl"])):
            ok, hk, lk, ck = s["op"][k], s["hi"][k], s["lo"][k], s["cl"][k]
            if not np.isfinite(ck):
                continue
            last_c = ck
            if sd > 0 and lk <= sp_o:
                res_o = min(sp_o, ok) - e_open
                break
            if sd < 0 and hk >= sp_o:
                res_o = e_open - max(sp_o, ok)
                break
            if tr_vw and ((k + 1) % cad == 0) and k < len(s["cl"]) - 1 and sd * (ck - s["vwap"][k]) < 0:
                res_o = sd * (ck - e_open)
                break
        if res_o is None:
            res_o = sd * (last_c - e_open)
        g_open_resim.append(res_o - COST_ES_BASE)
        g_open_plus_1tick.append(res_o - COST_ES_BASE - 0.25)

    c4 = dict(
        trades=len(g_close),
        base_close_entry_net_pt=round(float(np.mean(g_close)), 4),
        same_exit_next_open_gg_plus_adj_pt=round(float(np.mean(g_open_adj_only)), 4),
        full_resim_next_open_net_pt=round(float(np.mean(g_open_resim)), 4),
        full_resim_next_open_plus_1tick_pt=round(float(np.mean(g_open_plus_1tick)), 4),
    )

    # 2. C2 Falsification A: Weekday counts in tickfeat pre-daily-0DTE + DiD natural experiment (Mon/Wed/Fri vs Tue/Thu)
    has_spxw_dow_pre22 = {0: 0, 1: 0, 2: 0, 3: 0, 4: 0}
    has_spxw_dow_post22 = {0: 0, 1: 0, 2: 0, 3: 0, 4: 0}
    for s in sessions:
        d = s["date"]
        dow = pd.Timestamp(d).dayofweek
        if "20200601" <= d <= "20220418" and s["spxw"] is not None:
            has_spxw_dow_pre22[dow] += 1
        elif d >= "20220516" and s["spxw"] is not None:
            has_spxw_dow_post22[dow] += 1

    # Run options-free 0.35 * ATR20 breakout across 2016-06..2022-04 vs 2022-05..2026-11 by Mon/Wed/Fri vs Tue/Thu
    eras_dow = {}
    for era_lbl, d0, d1 in [
        ("pre_daily_0dte_201606_202204", "20160601", "20220418"),
        ("pre_daily_0dte_202006_202204", "20200601", "20220418"),
        ("post_daily_0dte_202205_202611", "20220516", "20261110"),
    ]:
        mwf, tt = [], []
        for s in sessions:
            d = s["date"]
            if not (d0 <= d <= d1):
                continue
            dow = pd.Timestamp(d).dayofweek
            rb = R.run_day_1m(s["op"], s["hi"], s["lo"], s["cl"], s["vo"], straddle=(0.35 / 0.55) * s["atr"], atr20=s["atr"])
            pnl = rb["pnl_pt"] if rb["side"] else 0.0
            (mwf if dow in (0, 2, 4) else tt).append(pnl)
        mwf_a, tt_a = np.array(mwf), np.array(tt)
        eras_dow[era_lbl] = dict(
            mwf_days=len(mwf_a),
            mwf_mean_pt_per_day=round(float(mwf_a.mean()), 3),
            mwf_t=round(float(mwf_a.mean() / (mwf_a.std(ddof=1) / np.sqrt(len(mwf_a)))), 2),
            tuethu_days=len(tt_a),
            tuethu_mean_pt_per_day=round(float(tt_a.mean()), 3),
            tuethu_t=round(float(tt_a.mean() / (tt_a.std(ddof=1) / np.sqrt(len(tt_a)))), 2),
        )

    # 3. C2 Falsification B: Paired G6B (straddle) vs ATR20 on exact same SPXW sessions + straddle/ATR terciles + 0DTE vol correlation
    sd_df = pd.read_parquet("/srv/ticks2tb/tickfeat/v1/session_daily.parquet")
    sd_df["dstr"] = sd_df["date"].astype(str)
    opt_vol_map = dict(zip(sd_df["dstr"], (sd_df["volume_call"] + sd_df["volume_put"]).to_numpy(dtype=float)))

    bg, ba, rat, ovol_share, months = [], [], [], [], []
    for s in sessions:
        d = s["date"]
        if d < "20200601" or s["spxw"] is None or not np.isfinite(s["spxw"]["strad_0935"]):
            continue
        st = s["spxw"]["strad_0935"]
        atr = s["atr"]
        rg = R.run_day_1m(s["op"], s["hi"], s["lo"], s["cl"], s["vo"], straddle=st, atr20=atr)
        ra = R.run_day_1m(s["op"], s["hi"], s["lo"], s["cl"], s["vo"], straddle=(0.35 / 0.55) * atr, atr20=atr)
        bg.append(rg["pnl_pt"] if rg["side"] else 0.0)
        ba.append(ra["pnl_pt"] if ra["side"] else 0.0)
        rat.append(st / atr)
        es_v = float(s["vo"].sum())
        ov = opt_vol_map.get(d, np.nan)
        ovol_share.append(ov / max(es_v, 1.0) if np.isfinite(ov) else np.nan)
        months.append(d[:6])

    bg, ba, rat, ovs = map(np.array, (bg, ba, rat, ovol_share))
    diff = bg - ba
    q1, q3 = np.percentile(rat, [33.33, 66.67])
    terciles = {}
    for lbl, msk in [("low_strad_over_atr", rat <= q1), ("mid_strad_over_atr", (rat > q1) & (rat <= q3)), ("high_strad_over_atr", rat > q3)]:
        terciles[lbl] = dict(
            days=int(msk.sum()),
            g6b_pt_per_day=round(float(bg[msk].mean()), 3),
            atr_pt_per_day=round(float(ba[msk].mean()), 3),
            diff_pt_per_day=round(float((bg[msk] - ba[msk]).mean()), 3),
        )

    # Monthly correlation of G6B P&L with SPXW 0DTE / ES volume ratio
    mdf = pd.DataFrame(dict(ym=months, g6b=bg, ovs=ovs)).dropna()
    m_agg = mdf.groupby("ym").agg(g6b_sum=("g6b", "mean"), ovs_mean=("ovs", "mean"))
    vol_corr = round(float(np.corrcoef(m_agg["g6b_sum"], m_agg["ovs_mean"])[0, 1]), 3)

    out = dict(
        C4_fixed_latency_audit=c4,
        C2_spxw_archive_weekday_counts=dict(pre_20220418=has_spxw_dow_pre22, post_20220516=has_spxw_dow_post22),
        C2_did_weekday_natural_experiment=eras_dow,
        C2_paired_straddle_vs_atr_same_sessions=dict(
            sessions=len(bg),
            g6b_pt_per_day=round(float(bg.mean()), 3),
            atr_pt_per_day=round(float(ba.mean()), 3),
            paired_diff_pt_per_day=round(float(diff.mean()), 3),
            paired_t=round(float(diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff)))), 2),
            disagree_sessions=int((bg != ba).sum()),
            ratio_cutoffs=[round(float(q1), 3), round(float(q3), 3)],
            by_strad_atr_tercile=terciles,
            monthly_corr_g6b_vs_0dte_es_vol_ratio=vol_corr,
        ),
    )
    (OUT_DIR / "review_checks.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
