"""Evaluate G6B bot rule with realistic [t+2s..t+5s] fills from owned ticks/ES_1s (locked in RULES_10AM_SLIPPAGE.md)."""
from __future__ import annotations

import json
import os
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from bot import rule as R
from gemini_v2.run_strategies import CACHE, OUT_DIR

ES1S_DIR = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_1s")
FWD1S_DIR = Path(__file__).resolve().parents[1] / "data" / "ES_1s_forward"
USD = 50.0


def build_10am_macro_set(dates: list[str]) -> set[str]:
    """Recurring 10:00 ET US macro calendar proxy on sorted NYSE session dates (YYYYMMDD)."""
    by_ym: dict[str, list[str]] = {}
    for d in sorted(dates):
        by_ym.setdefault(d[:6], []).append(d)
    macro = set()
    for ym, ds in by_ym.items():
        if len(ds) >= 1:
            macro.add(ds[0])  # 1st business day: ISM Manufacturing
        if len(ds) >= 3:
            macro.add(ds[2])  # 3rd business day: ISM Services
        tuesdays = [d for d in ds if pd.Timestamp(d).day_of_week == 1]
        fridays = [d for d in ds if pd.Timestamp(d).day_of_week == 4]
        if tuesdays:
            macro.add(tuesdays[0])   # 1st Tuesday: JOLTS
            macro.add(tuesdays[-1])  # Last Tuesday: Conf Board Consumer Confidence
        if len(fridays) >= 2:
            macro.add(fridays[1])    # 2nd Friday: Prelim UMich Sentiment
        if len(fridays) >= 4:
            macro.add(fridays[3])    # 4th Friday: Final UMich Sentiment
    return macro


def read_1s_fill_and_min_hl(dstr: str, m_dec: int) -> tuple[float | None, float | None, float | None]:
    """Return (fill_3s, post_entry_min_hi, post_entry_min_lo) from ES_1s for minute m_dec (s_t = m_dec*60)."""
    p = ES1S_DIR / f"{dstr}.csv.gz"
    if not p.exists():
        p = FWD1S_DIR / f"{dstr}.csv.gz"
    if not p.exists():
        return None, None, None
    df = pd.read_csv(p, usecols=["ts_event", "high", "low", "close", "volume"])
    if not len(df):
        return None, None, None
    ts = pd.to_datetime(df.ts_event, utc=True).dt.tz_convert("America/New_York")
    sec = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
    s_t = m_dec * 60
    # Entry window [s_t + 2, s_t + 5]
    w = (sec >= s_t + 2) & (sec <= s_t + 5)
    if w.any():
        cl_w = df.close.to_numpy(dtype=float)[w]
        vo_w = np.maximum(df.volume.to_numpy(dtype=float)[w], 1.0)
        fill = float(np.sum(cl_w * vo_w) / np.sum(vo_w))
        s_after = s_t + 3
    else:
        w2 = (sec >= s_t) & (sec <= s_t + 15)
        if not w2.any():
            return None, None, None
        idx0 = int(np.where(w2)[0][0])
        fill = float(df.close.iloc[idx0])
        s_after = int(sec[idx0]) + 1

    rem = (sec >= s_after) & (sec < s_t + 60)
    if rem.any():
        r_hi = float(df.high.to_numpy(dtype=float)[rem].max())
        r_lo = float(df.low.to_numpy(dtype=float)[rem].min())
    else:
        r_hi, r_lo = fill, fill
    return fill, r_hi, r_lo


def sim_with_delayed_fill(
    side: int,
    fill_px: float,
    stop_pts: float,
    m_dec: int,
    rem_hi: float | None,
    rem_lo: float | None,
    op: np.ndarray,
    hi: np.ndarray,
    lo: np.ndarray,
    cl: np.ndarray,
    vwap: np.ndarray,
) -> float:
    """Return net P&L in points (after 0.35 pt round-trip cost on top of fill_px!)."""
    sp = R.rtick(fill_px - side * stop_pts, 0.25)
    # 1. Remainder of minute m_dec after entry
    ck0 = cl[m_dec]
    h0 = rem_hi if rem_hi is not None else hi[m_dec]
    l0 = rem_lo if rem_lo is not None else lo[m_dec]
    if np.isfinite(ck0):
        if (side > 0 and l0 <= sp) or (side < 0 and h0 >= sp):
            return float(side * (sp - fill_px) - R.COST)
        if ((m_dec + 1) % R.TRAIL_CADENCE_MIN == 0) and m_dec < R.N_RTH_MIN - 1:
            if side * (ck0 - vwap[m_dec]) < 0:
                return float(side * (ck0 - fill_px) - R.COST)

    # 2. Subsequent full minutes m_dec + 1 .. 329
    last_c = float(ck0) if np.isfinite(ck0) else fill_px
    for k in range(m_dec + 1, R.N_RTH_MIN):
        ok, hk, lk, ck = op[k], hi[k], lo[k], cl[k]
        if not np.isfinite(ck):
            continue
        last_c = float(ck)
        if side > 0 and lk <= sp:
            fill_s = min(sp, float(ok)) if np.isfinite(ok) else sp
            return float((fill_s - fill_px) - R.COST)
        if side < 0 and hk >= sp:
            fill_s = max(sp, float(ok)) if np.isfinite(ok) else sp
            return float((fill_px - fill_s) - R.COST)
        if ((k + 1) % R.TRAIL_CADENCE_MIN == 0) and k < R.N_RTH_MIN - 1:
            if side * (ck - vwap[k]) < 0:
                return float(side * (ck - fill_px) - R.COST)
    return float(side * (last_c - fill_px) - R.COST)


def summarize(days: list[str], pnl_by_day: dict[str, float]) -> dict:
    p = pd.Series({d: pnl_by_day.get(d, 0.0) * USD for d in days})
    tr = np.array([pnl_by_day[d] for d in days if d in pnl_by_day])
    cum = p.cumsum()
    dd = float((cum - cum.cummax().clip(lower=0)).min())
    yrs = max(len(days) / 252.0, 1e-6)
    sd = p.std(ddof=1)
    dt = float(p.mean() / (sd / np.sqrt(len(p)))) if sd > 1e-9 else 0.0
    return dict(
        sessions=len(days),
        trades=len(tr),
        pt_per_trade=round(float(tr.mean()), 3) if len(tr) else 0.0,
        daily_t=round(dt, 2),
        sharpe=round(dt / np.sqrt(yrs), 2),
        usd_per_yr=round(float(p.sum() / yrs)),
        max_dd_usd=round(dd),
        worst_day_usd=round(float(p.min())),
        years_positive=f"{sum(p.groupby(p.index.str[:4]).sum() > 0)}/{p.index.str[:4].nunique()}",
    )


def main():
    with open(CACHE / "es_multi.pkl", "rb") as f:
        es_multi = pickle.load(f)
    with open(CACHE / "cboe_spxw_ibkr.pkl", "rb") as f:
        aux = pickle.load(f)

    spxw = aux["spxw"]
    all_dates = [r["date"] for r in es_multi]
    macro_days = build_10am_macro_set(all_dates)
    rth_rng = [float(np.nanmax(r["high"][90:]) - np.nanmin(r["low"][90:])) for r in es_multi]

    days = []
    base_pnl, real_pnl, no10_pnl = {}, {}, {}
    slip_1000_macro, slip_1000_nonmacro, slip_other_morn = [], [], []
    net_1000_base, net_1000_real, net_1000_macro_real, net_1000_nonmacro_real = [], [], [], []
    es1s_matched = 0

    for i, r in enumerate(es_multi):
        dstr = r["date"]
        if i < 20 or dstr < "20200601":
            continue
        days.append(dstr)
        st_rec = spxw.get(dstr)
        st = st_rec["strad_0935"] if st_rec else None
        atr = float(np.mean(rth_rng[i - 20 : i]))
        op, hi, lo, cl, vo = r["open"][90:], r["high"][90:], r["low"][90:], r["close"][90:], r["vol"][90:]

        res = R.run_day_1m(op, hi, lo, cl, vo, straddle=st, atr20=atr)
        if res["side"]:
            base_pnl[dstr] = float(res["pnl_pt"])
            m_dec = int(res["decision"]["m_dec"])
            side = int(res["side"])
            dec_px = float(res["entry"])
            stop_pts = float(res["stop_pts"])

            fill_px, r_hi, r_lo = (read_1s_fill_and_min_hl(dstr, m_dec) if m_dec <= 100 else (None, None, None))
            if fill_px is not None:
                es1s_matched += 1
            else:
                fill_px = float(op[m_dec]) if np.isfinite(op[m_dec]) else dec_px
                r_hi, r_lo = float(hi[m_dec]), float(lo[m_dec])

            adverse_drift = (fill_px - dec_px) * side  # positive = worse fill for trader!
            adj_pt = sim_with_delayed_fill(side, fill_px, stop_pts, m_dec, r_hi, r_lo, op, hi, lo, cl, res["vwap"])
            real_pnl[dstr] = adj_pt

            if m_dec == 30:  # 10:00 ET decision!
                net_1000_base.append(float(res["pnl_pt"]))
                net_1000_real.append(adj_pt)
                if dstr in macro_days:
                    slip_1000_macro.append(adverse_drift)
                    net_1000_macro_real.append(adj_pt)
                else:
                    slip_1000_nonmacro.append(adverse_drift)
                    net_1000_nonmacro_real.append(adj_pt)
            elif m_dec <= 100:
                slip_other_morn.append(adverse_drift)

        # Also test skipping j=0 (10:00 ET) -> start decisions at 10:05 ET!
        day_no10 = R.Day(straddle=st, atr20=atr)
        n = 0
        chosen_no10 = None
        for j in range(1, R.ND):  # skip j=0 (10:00 ET)!
            m_d = R.dec_min(j)
            while n < m_d and n < len(cl):
                if np.isfinite(cl[n]):
                    day_no10.add_1m(n, op[n], hi[n], lo[n], cl[n], vo[n])
                n += 1
            rj = day_no10.decide(j)
            if rj["signal"] and chosen_no10 is None and np.isfinite(cl[m_d:R.N_RTH_MIN]).sum() >= 5:
                chosen_no10 = rj
        while n < len(cl):
            if np.isfinite(cl[n]):
                day_no10.add_1m(n, op[n], hi[n], lo[n], cl[n], vo[n])
            n += 1
        if chosen_no10 is not None:
            vw_n = day_no10.vwap_series(R.N_RTH_MIN)
            md_n = int(chosen_no10["m_dec"])
            sd_n = int(chosen_no10["signal"])
            fp_n, rh_n, rl_n = (read_1s_fill_and_min_hl(dstr, md_n) if md_n <= 100 else (None, None, None))
            if fp_n is None:
                fp_n = float(op[md_n]) if np.isfinite(op[md_n]) else float(chosen_no10["price"])
                rh_n, rl_n = float(hi[md_n]), float(lo[md_n])
            no10_pnl[dstr] = sim_with_delayed_fill(sd_n, fp_n, day_no10.stop_pts, md_n, rh_n, rl_n, op, hi, lo, cl, vw_n)

    def _arr_stat(a):
        arr = np.asarray(a, dtype=float)
        if not len(arr):
            return {}
        return dict(
            n=len(arr),
            mean_pt=round(float(arr.mean()), 4),
            median_pt=round(float(np.median(arr)), 4),
            p90_pt=round(float(np.percentile(arr, 90)), 3),
            max_pt=round(float(arr.max()), 2),
        )

    s_base = summarize(days, base_pnl)
    s_real = summarize(days, real_pnl)
    s_no10 = summarize(days, no10_pnl)

    all_1000_slip = slip_1000_macro + slip_1000_nonmacro
    out = dict(
        es1s_trades_matched=es1s_matched,
        base_0959_close_fill=s_base,
        realistic_es1s_t_plus_3s_fill=s_real,
        skip_1000_start_1005_realistic_fill=s_no10,
        slot_1000_analysis=dict(
            trades_at_1000=len(all_1000_slip),
            share_of_all_trades_pct=round(100.0 * len(all_1000_slip) / max(s_base["trades"], 1), 1),
            adverse_drift_all_1000=_arr_stat(all_1000_slip),
            adverse_drift_1000_macro_days=_arr_stat(slip_1000_macro),
            adverse_drift_1000_nonmacro_days=_arr_stat(slip_1000_nonmacro),
            adverse_drift_1005_1105=_arr_stat(slip_other_morn),
            net_pt_1000_base=round(float(np.mean(net_1000_base)), 3),
            net_pt_1000_realistic=round(float(np.mean(net_1000_real)), 3),
            net_pt_1000_macro_realistic=round(float(np.mean(net_1000_macro_real)), 3),
            net_pt_1000_nonmacro_realistic=round(float(np.mean(net_1000_nonmacro_real)), 3),
        ),
        gates_evaluation=dict(
            overall_passes_not_fill_artefact=bool(s_real["pt_per_trade"] >= 0.50 and s_real["daily_t"] >= 1.50),
            slot_1000_toxic_flag=bool(np.mean(all_1000_slip) >= 0.50 or np.mean(net_1000_real) < 0.25),
        ),
    )
    (OUT_DIR / "es1s_10am_slippage_audit.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
