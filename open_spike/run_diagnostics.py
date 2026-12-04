"""Run pre-registered opening-bell diagnostics D1-D4 (RULES.md Section 3)."""
from __future__ import annotations

import glob
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "research_out" / "open_spike_5m_20261203"
CACHE = OUT_DIR / "cache"
G2_CACHE = ROOT / "research_out" / "gemini_second_opinion_20261203" / "cache"
IB1S_DIR = CACHE / "ibkr_es_1s_open"


def load_ibkr_1s_sample() -> dict[str, pd.DataFrame]:
    out = {}
    for p in sorted(IB1S_DIR.glob("*.csv.gz")):
        dstr = p.name.split(".")[0]
        df = pd.read_csv(p)
        if not len(df):
            continue
        ts = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("America/New_York")
        df["sec"] = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
        df = df.drop_duplicates(subset=["sec"], keep="last").set_index("sec").sort_index()
        out[dstr] = df
    return out


def run_d1_spike_anatomy(es_1s: dict, es_trades: dict, ib_1s: dict) -> dict:
    # 1. Second-by-second profile across 09:28:00 (-120) .. 09:34:59 (+299) on IBKR 1s sample
    buckets_ib = [
        ("09:28:00..59 (per 1s)", range(-120, -60)),
        ("09:29:00..49 (per 1s)", range(-60, -10)),
        ("09:29:50..54 (per 1s)", range(-10, -5)),
        ("09:29:55..58 (per 1s)", range(-5, -1)),
        ("09:29:59 (last pre-open 1s)", [-1]),
        ("09:30:00 (OPEN 1st sec!)", [0]),
        ("09:30:01 (2nd sec)", [1]),
        ("09:30:02 (3rd sec)", [2]),
        ("09:30:03..05 (per 1s)", range(3, 6)),
        ("09:30:06..59 (per 1s)", range(6, 60)),
        ("09:31:00..09:34:59 (per 1s)", range(60, 300)),
    ]
    ib_prof = {}
    for label, rng in buckets_ib:
        vols, hl, absmv, cnts = [], [], [], []
        for df in ib_1s.values():
            sub = df.reindex(list(rng))
            v = sub["volume"].fillna(0.0).to_numpy()
            h = (sub["high"] - sub["low"]).dropna().to_numpy()
            m = (sub["close"] - sub["open"]).abs().dropna().to_numpy()
            c = sub["count"].fillna(0.0).to_numpy()
            vols.extend(v.tolist())
            hl.extend(h.tolist())
            absmv.extend(m.tolist())
            cnts.extend(c.tolist())
        ib_prof[label] = dict(
            med_vol=round(float(np.median(vols)), 1) if vols else 0.0,
            p90_vol=round(float(np.percentile(vols, 90)), 1) if vols else 0.0,
            mean_vol=round(float(np.mean(vols)), 1) if vols else 0.0,
            med_hl_pt=round(float(np.median(hl)), 3) if hl else 0.0,
            p90_hl_pt=round(float(np.percentile(hl, 90)), 3) if hl else 0.0,
            med_abs_ret_pt=round(float(np.median(absmv)), 3) if absmv else 0.0,
            med_trades=round(float(np.median(cnts)), 1) if cnts else 0.0,
        )

    # 2. Full 2020-2026 Databento ES_1s profile (09:30:00..09:34:59)
    dbn_buckets = [
        ("09:30:00 (s=0)", [0]),
        ("09:30:01 (s=1)", [1]),
        ("09:30:02 (s=2)", [2]),
        ("09:30:03..05 (s=3..5)", list(range(3, 6))),
        ("09:30:06..15 (s=6..15)", list(range(6, 16))),
        ("09:30:16..59 (s=16..59)", list(range(16, 60))),
        ("09:31:00..09:34:59 (s=60..299)", list(range(60, 300))),
    ]
    dbn_prof = {}
    for label, idxs in dbn_buckets:
        vols, hl, absmv = [], [], []
        for r in es_1s.values():
            v = r["vol"][idxs]
            h = r["high"][idxs] - r["low"][idxs]
            m = np.abs(r["close"][idxs] - r["open"][idxs])
            vols.append(v)
            hl.append(h[np.isfinite(h)])
            absmv.append(m[np.isfinite(m)])
        va = np.concatenate(vols)
        ha = np.concatenate(hl)
        ma = np.concatenate(absmv)
        dbn_prof[label] = dict(
            med_vol=round(float(np.median(va)), 1),
            mean_vol=round(float(np.mean(va)), 1),
            p90_vol=round(float(np.percentile(va, 90)), 1),
            med_hl_pt=round(float(np.median(ha)), 3),
            p90_hl_pt=round(float(np.percentile(ha, 90)), 3),
            med_abs_ret_pt=round(float(np.median(ma)), 3),
            p90_abs_ret_pt=round(float(np.percentile(ma, 90)), 3),
        )

    # 3. CME ES_trades 29-day aggressor imbalance at s=0 vs s=1..59
    imb_s0, imb_rest, vol_s0, vol_rest = [], [], [], []
    for r in es_trades.values():
        bv, sv = r["buy_vol"], r["sell_vol"]
        tot0 = float(bv[0] + sv[0])
        if tot0 > 0:
            imb_s0.append(abs(float(bv[0] - sv[0])) / tot0)
            vol_s0.append(tot0)
        tot_r = bv[1:60] + sv[1:60]
        ok = tot_r > 0
        if ok.any():
            imb_rest.extend((np.abs(bv[1:60][ok] - sv[1:60][ok]) / tot_r[ok]).tolist())
            vol_rest.extend(tot_r[ok].tolist())

    return dict(
        ibkr_1s_sessions=len(ib_1s),
        ibkr_1s_profile=ib_prof,
        dbn_es1s_sessions=len(es_1s),
        dbn_es1s_profile=dbn_prof,
        es_trades_29d=dict(
            s0_med_vol=round(float(np.median(vol_s0)), 1),
            s1_59_med_vol=round(float(np.median(vol_rest)), 1),
            s0_med_abs_ofi_frac=round(float(np.median(imb_s0)), 3),
            s1_59_med_abs_ofi_frac=round(float(np.median(imb_rest)), 3),
        ),
    )


def run_d2_lead_lag(es_multi: list[dict], spy_1m: dict, es_1s: dict, ib_1s: dict) -> dict:
    # Build causal rolling sigma_5m and vol_med_0929 across es_multi (2010-2026)
    rows = []
    n = len(es_multi)
    rng_5m = np.array([float(np.nanmax(r["high"][90:95]) - np.nanmin(r["low"][90:95])) for r in es_multi])
    v_0929 = np.array([float(r["vol"][89]) for r in es_multi])
    m_0929 = np.array([float(r["close"][89] - r["open"][89]) for r in es_multi])

    for i in range(25, n):
        r = es_multi[i]
        d = r["date"]
        sig5 = float(np.nanmedian(rng_5m[i - 20 : i]))
        vmed = float(np.nanmedian(v_0929[i - 20 : i]))
        smed = float(np.nanmedian(np.abs(m_0929[i - 20 : i])))
        if not (np.isfinite(sig5) and sig5 > 0 and np.isfinite(r["close"][89]) and np.isfinite(r["open"][90]) and np.isfinite(r["close"][94])):
            continue
        prev_r = es_multi[i - 1]
        prev_es_c = float(prev_r["close"][419]) if r["inst_open"] == prev_r["inst_close"] else np.nan

        ret_0929 = float(r["close"][89] - r["open"][89]) / sig5
        ret_0925_29 = float(r["close"][89] - r["open"][85]) / sig5 if np.isfinite(r["open"][85]) else np.nan
        es_post_1m = float(r["close"][90] - r["open"][90]) / sig5
        es_post_5m = float(r["close"][94] - r["open"][90]) / sig5
        vrel = float(r["vol"][89]) / max(vmed, 1.0)
        srel = abs(float(r["close"][89] - r["open"][89])) / max(smed, 0.25)

        # Exact 1s decomposition if available
        r1s = es_1s.get(d)
        s0_gap = s0_move = s1_to_5 = s1_to_60 = s1_to_300 = np.nan
        if r1s is not None and np.isfinite(r1s["open"][0]) and np.isfinite(r1s["close"][0]):
            o0 = float(r1s["open"][0])
            c0 = float(r1s["close"][0])
            # Fill at [s=1..2] VWAP
            w12 = np.isfinite(r1s["close"][1:3])
            f12 = float(np.average(r1s["close"][1:3][w12], weights=np.maximum(r1s["vol"][1:3][w12], 1.0))) if w12.any() else c0
            c5 = float(pd.Series(r1s["close"][:6]).ffill().iloc[-1])
            c60 = float(pd.Series(r1s["close"][:61]).ffill().iloc[-1])
            c300 = float(pd.Series(r1s["close"][:301]).ffill().iloc[-1])
            s0_gap = (o0 - float(r["close"][89])) / sig5
            s0_move = (c0 - o0) / sig5
            s1_to_5 = (c5 - f12) / sig5
            s1_to_60 = (c60 - f12) / sig5
            s1_to_300 = (c300 - f12) / sig5

        # SPY check
        spy_d = spy_1m.get(d)
        spy_prev = spy_1m.get(prev_r["date"])
        spy_gap_bps = es_gap_bps = spy_post_1m_bps = spy_post_5m_bps = np.nan
        if spy_d is not None and np.isfinite(spy_d["open"][0]) and np.isfinite(spy_d["close"][4]):
            so0 = float(spy_d["open"][0])
            spy_post_1m_bps = (float(spy_d["close"][0]) / so0 - 1.0) * 1e4
            spy_post_5m_bps = (float(spy_d["close"][4]) / so0 - 1.0) * 1e4
            if spy_prev is not None and np.isfinite(spy_prev["close"][299]) and np.isfinite(prev_es_c):
                # Compare from prior day 14:29 ET (idx 299 in SPY 09:30-based = 14:29; idx 329 = 14:59 ET!)
                if np.isfinite(spy_prev["close"][329]):
                    spy_gap_bps = (so0 / float(spy_prev["close"][329]) - 1.0) * 1e4
                    es_gap_bps = (float(r["open"][90]) / prev_es_c - 1.0) * 1e4

        rows.append(
            dict(
                date=d,
                year=int(d[:4]),
                sig5=sig5,
                vrel=vrel,
                srel=srel,
                ret_0929=ret_0929,
                ret_0925_29=ret_0925_29,
                es_post_1m=es_post_1m,
                es_post_5m=es_post_5m,
                s0_gap=s0_gap,
                s0_move=s0_move,
                s1_to_5=s1_to_5,
                s1_to_60=s1_to_60,
                s1_to_300=s1_to_300,
                spy_gap_bps=spy_gap_bps,
                es_gap_bps=es_gap_bps,
                spy_post_1m_bps=spy_post_1m_bps,
                spy_post_5m_bps=spy_post_5m_bps,
            )
        )

    df = pd.DataFrame(rows)

    def corr_pair(a: str, b: str, mask=None) -> dict:
        sub = df if mask is None else df[mask]
        x = sub[[a, b]].dropna()
        if len(x) < 20:
            return dict(n=len(x), corr=np.nan, sign_agree=np.nan)
        c = float(x[a].corr(x[b]))
        nz = (x[a] != 0) & (x[b] != 0)
        sa = float((np.sign(x.loc[nz, a]) == np.sign(x.loc[nz, b])).mean()) if nz.any() else np.nan
        # t-stat of directional follow return: sign(a) * b
        fol = np.sign(x[a]) * x[b]
        fol = fol[x[a] != 0]
        t_fol = float(fol.mean() / (fol.std(ddof=1) / np.sqrt(len(fol)))) if len(fol) > 5 and fol.std(ddof=1) > 0 else 0.0
        return dict(
            n=int(len(x)),
            corr=round(c, 4),
            sign_agree=round(sa, 4),
            follow_mean_unit=round(float(fol.mean()), 4),
            follow_t=round(t_fol, 2),
        )

    hi_vol_mask = (df["vrel"] >= 1.5) & (df["srel"] >= 1.5)

    # Also check IBKR 1s literal last-5s (-5..-1) and last-1s (-1) -> post-open
    ib_rows = []
    for d, b1s in ib_1s.items():
        if -60 in b1s.index and -5 in b1s.index and -1 in b1s.index and 0 in b1s.index and 1 in b1s.index and 299 in b1s.index:
            m_60s = float(b1s.loc[-1, "close"] - b1s.loc[-60, "open"])
            m_10s = float(b1s.loc[-1, "close"] - b1s.loc[-10, "open"]) if -10 in b1s.index else np.nan
            m_5s = float(b1s.loc[-1, "close"] - b1s.loc[-5, "open"])
            m_1s = float(b1s.loc[-1, "close"] - b1s.loc[-1, "open"])
            s0 = float(b1s.loc[0, "close"] - b1s.loc[0, "open"])
            f12 = float(b1s.loc[1:2, "close"].mean())
            post_60 = float(b1s.loc[60, "close"] - f12) if 60 in b1s.index else np.nan
            post_300 = float(b1s.loc[299, "close"] - f12)
            ib_rows.append(dict(d=d, m_60s=m_60s, m_10s=m_10s, m_5s=m_5s, m_1s=m_1s, s0=s0, post_60=post_60, post_300=post_300))
    ib_df = pd.DataFrame(ib_rows)
    ib_corrs = {}
    if len(ib_df) >= 15:
        for col in ("m_60s", "m_10s", "m_5s", "m_1s", "s0"):
            ib_corrs[f"{col}_vs_s0"] = round(float(ib_df[col].corr(ib_df["s0"])), 4) if col != "s0" else 1.0
            ib_corrs[f"{col}_vs_post60s_pt"] = round(float((np.sign(ib_df[col]) * ib_df["post_60"])[ib_df[col] != 0].mean()), 3)
            ib_corrs[f"{col}_vs_post300s_pt"] = round(float((np.sign(ib_df[col]) * ib_df["post_300"])[ib_df[col] != 0].mean()), 3)

    return dict(
        spy_overnight_arbitrage_lock=corr_pair("es_gap_bps", "spy_gap_bps"),
        unconditional_0929_lead_lag=dict(
            es_0929_to_es_post1m=corr_pair("ret_0929", "es_post_1m"),
            es_0929_to_es_post5m=corr_pair("ret_0929", "es_post_5m"),
            es_0929_to_s0_first_sec=corr_pair("ret_0929", "s0_move"),
            es_0929_to_s1_300_after_1s_latency=corr_pair("ret_0929", "s1_to_300"),
            es_0929_to_spy_post1m=corr_pair("ret_0929", "spy_post_1m_bps"),
            es_0929_to_spy_post5m=corr_pair("ret_0929", "spy_post_5m_bps"),
        ),
        high_vol_strength_0929_subset=dict(
            es_0929_to_es_post1m=corr_pair("ret_0929", "es_post_1m", hi_vol_mask),
            es_0929_to_es_post5m=corr_pair("ret_0929", "es_post_5m", hi_vol_mask),
            es_0929_to_s0_first_sec=corr_pair("ret_0929", "s0_move", hi_vol_mask),
            es_0929_to_s1_60_after_1s_latency=corr_pair("ret_0929", "s1_to_60", hi_vol_mask),
            es_0929_to_s1_300_after_1s_latency=corr_pair("ret_0929", "s1_to_300", hi_vol_mask),
            es_0929_to_spy_post1m=corr_pair("ret_0929", "spy_post_1m_bps", hi_vol_mask),
            es_0929_to_spy_post5m=corr_pair("ret_0929", "spy_post_5m_bps", hi_vol_mask),
        ),
        first_second_s0_spike_to_subsequent=dict(
            s0_to_s1_5=corr_pair("s0_move", "s1_to_5"),
            s0_to_s1_60=corr_pair("s0_move", "s1_to_60"),
            s0_to_s1_300=corr_pair("s0_move", "s1_to_300"),
        ),
        ibkr_1s_last_seconds_lead_lag=ib_corrs,
    )


def run_d3_execution_friction(es_multi: list[dict], es_1s: dict, spy_tape: dict, spxw_open: dict) -> dict:
    # 1. ES latency slippage from Open_0930 (o0) to c0 (s=0 close), f12 ([s=1..2] VWAP), f25 ([s=2..5] VWAP)
    es_map = {r["date"]: r for r in es_multi}
    adv_c0, adv_f12, adv_f25 = [], [], []
    abs_o0_f12 = []
    for d, r1s in es_1s.items():
        rm = es_map.get(d)
        if rm is None or not (np.isfinite(rm["close"][89]) and np.isfinite(rm["open"][89]) and np.isfinite(r1s["open"][0])):
            continue
        sig = np.sign(rm["close"][89] - rm["open"][89])
        if sig == 0:
            continue
        o0 = float(r1s["open"][0])
        c0 = float(r1s["close"][0]) if np.isfinite(r1s["close"][0]) else o0
        w12 = np.isfinite(r1s["close"][1:3])
        f12 = float(np.average(r1s["close"][1:3][w12], weights=np.maximum(r1s["vol"][1:3][w12], 1.0))) if w12.any() else c0
        w25 = np.isfinite(r1s["close"][2:6])
        f25 = float(np.average(r1s["close"][2:6][w25], weights=np.maximum(r1s["vol"][2:6][w25], 1.0))) if w25.any() else f12
        # Adverse fill slip if following 09:29 direction: side * (fill - o0)
        adv_c0.append(sig * (c0 - o0))
        adv_f12.append(sig * (f12 - o0))
        adv_f25.append(sig * (f25 - o0))
        abs_o0_f12.append(abs(f12 - o0))

    # 2. SPY NBBO spread from live tape
    spy_sp = {}
    for st in (0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 30.0, 60.0, 300.0):
        dlr, bps = [], []
        for r in spy_tape.values():
            if st in r["snaps"]:
                _, _, sp_d, sp_b = r["snaps"][st]
                dlr.append(sp_d)
                bps.append(sp_b)
        if dlr:
            spy_sp[f"t+{st}s"] = dict(
                n=len(dlr),
                med_spread_usd=round(float(np.median(dlr)), 3),
                p90_spread_usd=round(float(np.percentile(dlr, 90)), 3),
                med_spread_bps=round(float(np.median(bps)), 2),
                p90_spread_bps=round(float(np.percentile(bps, 90)), 2),
            )

    # 3. SPXW 0DTE ATM quote availability and bid-ask spread across s = 0..300
    s_firsts = [r["s_first"] for r in spxw_open.values()]
    spxw_sp = {}
    for st in (0, 1, 2, 3, 5, 10, 30, 60, 300):
        c_sp, c_pct, live_cnt = [], [], 0
        for r in spxw_open.values():
            cb, ca = float(r["call_bid"][st]), float(r["call_ask"][st])
            pb, pa = float(r["put_bid"][st]), float(r["put_ask"][st])
            if np.isfinite(cb) and np.isfinite(ca) and cb > 0 and ca >= cb and np.isfinite(pb) and np.isfinite(pa) and pb > 0 and pa >= pb:
                live_cnt += 1
                sp_avg = 0.5 * ((ca - cb) + (pa - pb))
                mid_avg = 0.25 * (ca + cb + pa + pb)
                c_sp.append(sp_avg)
                if mid_avg > 0.1:
                    c_pct.append(sp_avg / mid_avg * 100.0)
        spxw_sp[f"s={st}s"] = dict(
            two_sided_live_pct=round(100.0 * live_cnt / max(len(spxw_open), 1), 1),
            med_bid_ask_pts=round(float(np.median(c_sp)), 3) if c_sp else np.nan,
            p90_bid_ask_pts=round(float(np.percentile(c_sp, 90)), 3) if c_sp else np.nan,
            med_bid_ask_pct_of_mid=round(float(np.median(c_pct)), 2) if c_pct else np.nan,
        )

    return dict(
        es_1s_latency_slip_following_0929=dict(
            n=len(adv_f12),
            mean_slip_to_s0_close_pt=round(float(np.mean(adv_c0)), 4),
            mean_slip_to_s1_2_vwap_pt=round(float(np.mean(adv_f12)), 4),
            mean_slip_to_s2_5_vwap_pt=round(float(np.mean(adv_f25)), 4),
            med_abs_move_o0_to_s1_2_pt=round(float(np.median(abs_o0_f12)), 3),
            p90_abs_move_o0_to_s1_2_pt=round(float(np.percentile(abs_o0_f12, 90)), 3),
        ),
        spy_nbbo_spread_profile=spy_sp,
        spxw_0dte_atm_opening_book=dict(
            sessions=len(spxw_open),
            med_first_live_spot_sec=float(np.median(s_firsts)),
            p90_first_live_spot_sec=float(np.percentile(s_firsts, 90)),
            by_second=spxw_sp,
        ),
    )


def run_d4_proxy_validation(ib_1s: dict) -> dict:
    # Compare 1-minute 09:29 metrics vs literal last-10s (-10..-1) and last-5s (-5..-1) on IBKR 1s
    rows = []
    for d, df in ib_1s.items():
        sub = df.loc[-60:-1]
        if len(sub) < 45 or -5 not in df.index or -1 not in df.index:
            continue
        o_m = float(sub["open"].iloc[0])
        c_m = float(sub["close"].iloc[-1])
        h_m = float(sub["high"].max())
        l_m = float(sub["low"].min())
        v_m = float(sub["volume"].sum())
        wap_m = float(np.sum(sub["wap"] * sub["volume"]) / max(v_m, 1.0))
        clv = (c_m - l_m) / max(h_m - l_m, 0.25) - 0.5
        wap_push = c_m - wap_m
        last5 = float(df.loc[-1, "close"] - df.loc[-5, "open"])
        last10 = float(df.loc[-1, "close"] - df.loc[-10, "open"]) if -10 in df.index else np.nan
        v_last5 = float(df.loc[-5:-1, "volume"].sum())
        rows.append(dict(d=d, body=c_m - o_m, clv=clv, wap_push=wap_push, v_m=v_m, last5=last5, last10=last10, v_last5_share=v_last5 / max(v_m, 1.0)))
    pdf = pd.DataFrame(rows)
    if len(pdf) < 10:
        return dict(n=len(pdf))
    v_med = pdf["v_m"].median()
    s_med = pdf["body"].abs().median()
    fired = pdf[(pdf["v_m"] >= 1.25 * v_med) & (pdf["body"].abs() >= 1.25 * s_med) & (pdf["clv"].abs() >= 0.20)]
    nz_all = (pdf["body"] != 0) & (pdf["last5"] != 0)
    nz_fir = (fired["body"] != 0) & (fired["last5"] != 0)
    nz_wap = (pdf["wap_push"] != 0) & (pdf["last5"] != 0)
    return dict(
        n_sessions=len(pdf),
        med_last5s_share_of_0929_vol=round(float(pdf["v_last5_share"].median()), 3),
        all_days_body_vs_last5s_sign_agree=round(float((np.sign(pdf.loc[nz_all, "body"]) == np.sign(pdf.loc[nz_all, "last5"])).mean()), 3),
        all_days_wap_push_vs_last5s_sign_agree=round(float((np.sign(pdf.loc[nz_wap, "wap_push"]) == np.sign(pdf.loc[nz_wap, "last5"])).mean()), 3),
        fired_days_n=int(len(fired)),
        fired_days_body_vs_last5s_sign_agree=round(float((np.sign(fired.loc[nz_fir, "body"]) == np.sign(fired.loc[nz_fir, "last5"])).mean()), 3) if nz_fir.any() else np.nan,
        fired_days_corr_body_last10s=round(float(fired["body"].corr(fired["last10"])), 3) if len(fired) >= 5 else np.nan,
    )


def main() -> None:
    with open(G2_CACHE / "es_multi.pkl", "rb") as f:
        es_multi = pickle.load(f)
    with open(G2_CACHE / "iex_1m.pkl", "rb") as f:
        iex_1m = pickle.load(f)
    with open(CACHE / "open_panel.pkl", "rb") as f:
        op = pickle.load(f)
    ib_1s = load_ibkr_1s_sample()

    res = dict(
        D1_spike_anatomy=run_d1_spike_anatomy(op["es_1s"], op["es_trades"], ib_1s),
        D2_lead_lag_and_arbitrage=run_d2_lead_lag(es_multi, iex_1m["SPY"], op["es_1s"], ib_1s),
        D3_execution_friction=run_d3_execution_friction(es_multi, op["es_1s"], op["spy_tape"], op["spxw_open"]),
        D4_proxy_validation=run_d4_proxy_validation(ib_1s),
    )
    out_p = OUT_DIR / "diagnostics.json"
    with open(out_p, "w") as f:
        json.dump(res, f, indent=2)
    print(f"[diagnostics] Wrote {out_p}")


if __name__ == "__main__":
    main()
