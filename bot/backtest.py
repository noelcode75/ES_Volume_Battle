"""Backtest of the G6B live bot rule (0DTE Straddle Gamma-Squeeze + Developing VWAP Trail) on:
1. Library sessions 2020-06-01 .. 2026-11-10 (1,609 sessions, Databento ES 1m + SPXW 09:35 straddle).
2. Unseen forward archive 2026-11-12 .. 2026-12-02 (14 sessions after tickfeat/v1 ended, IBKR ES 1m + SPX 09:35 recorder).
3. Benchmark comparison: ATR-scaled breakout (0.35 * ATR20, no 0DTE option straddle) on the same sessions.

   .venv/bin/python -m bot.backtest
"""
from __future__ import annotations

import glob
import json
import multiprocessing as mp
import os
import sys
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot import rule as R  # noqa: E402

DBN_ES = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars/ES")
TICKFEAT_CS = Path("/srv/ticks2tb/tickfeat/v1/chain_surface")
IBKR_ES = ROOT / "data" / "ES_1m_ibkr"
OUT = ROOT / "live_out"
USD = 50.0


def _load_dbn_1m(dstr: str):
    fp = DBN_ES / f"{dstr}.csv.gz"
    if not fp.exists():
        return None
    df = pd.read_csv(fp)
    if not len(df):
        return None
    ts = pd.to_datetime(df.ts_event, utc=True).dt.tz_convert("America/New_York")
    m = (ts.dt.hour * 60 + ts.dt.minute - 570).to_numpy()
    k = (m >= 0) & (m < R.N_RTH_MIN)
    if k.sum() < 300:
        return None
    op = np.full(R.N_RTH_MIN, np.nan); hi = np.full(R.N_RTH_MIN, np.nan)
    lo = np.full(R.N_RTH_MIN, np.nan); cl = np.full(R.N_RTH_MIN, np.nan); vo = np.zeros(R.N_RTH_MIN)
    mm = m[k]
    op[mm] = df.open.to_numpy()[k]; hi[mm] = df.high.to_numpy()[k]
    lo[mm] = df.low.to_numpy()[k]; cl[mm] = df.close.to_numpy()[k]; vo[mm] = df.volume.to_numpy()[k]
    return dstr, op, hi, lo, cl, vo


def _load_tickfeat_straddle(dstr: str) -> float | None:
    cp = TICKFEAT_CS / f"{dstr}.npz"
    if not cp.exists():
        return None
    cs = np.load(cp)
    idx = np.searchsorted(cs["t_sec"], 300, side="right") - 1
    if idx < 0:
        return None
    st = cs["straddle"][: idx + 1]
    fin = np.where(np.isfinite(st))[0]
    return float(st[fin[-1]]) if len(fin) else None


def stats(days: list[str], trades: dict, label: str) -> dict:
    p = pd.Series({d: (trades[d]["pnl_pt"] * USD if trades.get(d) else 0.0) for d in days})
    t = np.array([trades[d]["pnl_pt"] * USD for d in days if trades.get(d)])
    if len(t) == 0:
        return dict(label=label, sessions=len(days), trades=0)
    cum = p.cumsum()
    dd = (cum - cum.cummax().clip(lower=0)).min()
    yrs = max(len(days) / 252.0, 1e-6)
    w, l = t[t > 0], t[t <= 0]
    sides = np.array([trades[d]["side"] for d in days if trades.get(d)])
    daily_sd = p.std(ddof=1)
    daily_t = float(p.mean() / (daily_sd / np.sqrt(len(p)))) if daily_sd > 1e-9 else 0.0
    return dict(
        label=label,
        start=f"{days[0][:4]}-{days[0][4:6]}-{days[0][6:]}",
        end=f"{days[-1][:4]}-{days[-1][4:6]}-{days[-1][6:]}",
        sessions=len(days),
        net=round(float(t.sum())),
        per_year=round(float(t.sum() / yrs)),
        max_dd=round(float(dd)),
        worst_day=round(float(p.min())),
        best_day=round(float(p.max())),
        trades=len(t),
        trades_per_year=round(len(t) / yrs, 1),
        win_rate=round(100 * len(w) / len(t), 1),
        avg_win=round(float(w.mean())) if len(w) else 0,
        avg_loss=round(float(l.mean())) if len(l) else 0,
        profit_factor=round(float(w.sum() / -l.sum()), 2) if (len(l) and l.sum() < 0) else 0.0,
        avg_trade=round(float(t.mean()), 1),
        avg_pt=round(float(t.mean() / USD), 3),
        t_stat=round(daily_t, 2),
        sharpe=round(daily_t / np.sqrt(yrs), 2),
        long_net=round(float(t[sides > 0].sum())),
        short_net=round(float(t[sides < 0].sum())),
        years_positive=f"{sum(p.groupby(p.index.str[:4]).sum() > 0)}/{p.index.str[:4].nunique()}",
    )


def main():
    cal = xc.get_calendar("XNYS")
    # Load from 2020-04-15 so 2020-06-01 has a full 20-day ATR20 burn-in
    all_days = [d.strftime("%Y%m%d") for d in cal.sessions_in_range("2020-04-15", "2026-11-10")]
    ncpu = min(32, len(os.sched_getaffinity(0)))
    with mp.get_context("fork").Pool(ncpu) as pool:
        loaded = [x for x in pool.map(_load_dbn_1m, all_days, chunksize=16) if x is not None]
        strads = dict(zip([x[0] for x in loaded], pool.map(_load_tickfeat_straddle, [x[0] for x in loaded], chunksize=16)))

    ranges = [float(np.nanmax(hi) - np.nanmin(lo)) for _, _, hi, lo, _, _ in loaded]
    days = []
    bot_tr, bench_tr = {}, {}
    for i, (dstr, op, hi, lo, cl, vo) in enumerate(loaded):
        if i < 20 or dstr < "20200601":
            continue
        atr = float(np.mean(ranges[i - 20 : i]))
        st = strads.get(dstr)
        days.append(dstr)
        r_bot = R.run_day_1m(op, hi, lo, cl, vo, straddle=st, atr20=atr)
        # Benchmark: replace 0.55 * straddle with equivalent ATR-only breakout (straddle_equiv = 0.35 / 0.55 * atr)
        r_ben = R.run_day_1m(op, hi, lo, cl, vo, straddle=(0.35 / R.BRK_MULT) * atr, atr20=atr)
        bot_tr[dstr] = None if not r_bot["side"] else dict(
            time=r_bot["decision"]["time"][:5],
            side=int(r_bot["side"]),
            entry=float(r_bot["entry"]),
            stop_px=float(r_bot["stop_px"]),
            stop_pts=float(r_bot["stop_pts"]),
            straddle=round(float(st), 2) if st else None,
            band=r_bot["decision"]["band"],
            vwap=r_bot["decision"]["vwap"],
            exit=r_bot["exit"],
            exit_px=round(float(r_bot["exit_px"]), 2),
            exit_time=r_bot["exit_time"][:5],
            pnl_pt=float(r_bot["pnl_pt"]),
        )
        bench_tr[dstr] = None if not r_ben["side"] else dict(
            time=r_ben["decision"]["time"][:5],
            side=int(r_ben["side"]),
            entry=float(r_ben["entry"]),
            exit=r_ben["exit"],
            exit_time=r_ben["exit_time"][:5],
            pnl_pt=float(r_ben["pnl_pt"]),
        )

    periods = [("full", days), ("y2020_22", [d for d in days if d < "2023"]), ("y2023_26", [d for d in days if d >= "2023"])]
    p = pd.Series({d: (bot_tr[d]["pnl_pt"] * USD if bot_tr[d] else 0.0) for d in days})
    pb = pd.Series({d: (bench_tr[d]["pnl_pt"] * USD if bench_tr[d] else 0.0) for d in days})
    iso = [f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in days]

    yearly = []
    for y, g in p.groupby(p.index.str[:4]):
        tr = [bot_tr[d] for d in g.index if bot_tr[d]]
        c = g.cumsum()
        yearly.append({
            "year": y,
            "pnl": round(float(g.sum())),
            "bench_pnl": round(float(pb[g.index].sum())),
            "trades": len(tr),
            "win%": round(100 * np.mean([t["pnl_pt"] > 0 for t in tr]), 1) if tr else 0,
            "maxDD": round(float((c - c.cummax().clip(lower=0)).min())),
        })

    # Unseen forward sessions 2026-11-12 .. 2026-12-02 (after tickfeat/v1 ended!)
    from onc.pilot import load_contract_sessions, front_name, mins
    cs = load_contract_sessions()
    ib_dates = sorted({d for _, d in cs})
    ib_loaded = []
    for d in ib_dates:
        fn = front_name(d)
        if (fn, d) not in cs:
            continue
        b = mins(cs[(fn, d)], d).loc[930 : 930 + R.N_RTH_MIN - 1]
        if len(b) < 300:
            continue
        idx = b.index.to_numpy() - 930
        op = np.full(R.N_RTH_MIN, np.nan); hi = np.full(R.N_RTH_MIN, np.nan)
        lo = np.full(R.N_RTH_MIN, np.nan); cl = np.full(R.N_RTH_MIN, np.nan); vo = np.zeros(R.N_RTH_MIN)
        op[idx] = b.open.to_numpy(); hi[idx] = b.high.to_numpy()
        lo[idx] = b.low.to_numpy(); cl[idx] = b.close.to_numpy(); vo[idx] = b.volume.to_numpy()
        ib_loaded.append((d.strftime("%Y%m%d"), op, hi, lo, cl, vo))

    ib_rng = [float(np.nanmax(h) - np.nanmin(l)) for _, _, h, l, _, _ in ib_loaded]
    fdays, fbot, fbench = [], {}, {}
    for i, (dstr, op, hi, lo, cl, vo) in enumerate(ib_loaded):
        if i < 20 or dstr < "20261112" or dstr > "20261202":
            continue
        st, _ = R.read_recorded_straddle_0935(dstr)
        if st is None:
            continue
        atr = float(np.mean(ib_rng[i - 20 : i]))
        fdays.append(dstr)
        rb = R.run_day_1m(op, hi, lo, cl, vo, straddle=st, atr20=atr)
        rn = R.run_day_1m(op, hi, lo, cl, vo, straddle=(0.35 / R.BRK_MULT) * atr, atr20=atr)
        fbot[dstr] = None if not rb["side"] else dict(
            time=rb["decision"]["time"][:5], side=int(rb["side"]), entry=float(rb["entry"]),
            straddle=round(st, 2), band=rb["decision"]["band"], stop_pts=rb["stop_pts"],
            exit=rb["exit"], exit_time=rb["exit_time"][:5], pnl_pt=float(rb["pnl_pt"]),
        )
        fbench[dstr] = None if not rn["side"] else dict(
            time=rn["decision"]["time"][:5], side=int(rn["side"]), pnl_pt=float(rn["pnl_pt"]),
        )

    out = dict(
        rule=(
            "G6B 0DTE Straddle Gamma-Squeeze: break >= 0.55 x (09:35 SPXW ATM straddle) from 09:30 open "
            "(5-min checks 10:00-13:30 ET) with 15-min ES momentum & price beyond Developing VWAP; "
            "15-min Developing VWAP trailing exit + hard stop min(0.30*ATR20, 32 pt), time exit 15:00 ET, 1 ES ($50/pt), 0.35 pt cost"
        ),
        sessions=len(days),
        bot={k: stats(v, bot_tr, k) for k, v in periods},
        bench={k: stats(v, bench_tr, k) for k, v in periods},
        equity=[dict(date=i, bot=round(float(a)), bench=round(float(b))) for i, a, b in zip(iso, p.cumsum(), pb.cumsum())],
        yearly=yearly,
        last_trades=[dict(date=i, **bot_tr[d]) for i, d in list(zip(iso, days))[-60:] if bot_tr[d]][::-1],
        fresh=dict(
            note=(
                "14 completely unseen sessions (2026-11-12 .. 2026-12-02) occurring AFTER the tickfeat/v1 research archive ended "
                "(2026-11-11), evaluated with live SPX 09:35 recorder snapshots + IBKR ES 1-minute bars."
            ),
            bot=stats(fdays, fbot, "fresh") if any(fbot.values()) else None,
            bench=stats(fdays, fbench, "fresh") if any(fbench.values()) else None,
            trades=[dict(date=f"{d[:4]}-{d[4:6]}-{d[6:]}", bot=fbot[d], bench=fbench[d]) for d in fdays][::-1],
        ),
    )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "backtest.json").write_text(json.dumps(out, indent=1))
    for k in ("full", "y2020_22", "y2023_26"):
        b = out["bot"][k]
        print(f"{k:9s} G6B: {b['avg_pt']:+.3f} pt/tr | daily t {b['t_stat']:+.2f} (Sharpe {b['sharpe']:.2f}) | "
              f"${b['per_year']:,}/yr | DD ${b['max_dd']:,} | worst ${b['worst_day']:,} | n={b['trades']} | yrs+ {b['years_positive']}")
    fb = out["fresh"]["bot"]
    if fb:
        print(f"UNSEEN 14d G6B: {fb['trades']} trades | net ${fb['net']:,} ({fb['avg_pt']:+.2f} pt/tr) | win {fb['win_rate']}% | worst ${fb['worst_day']:,}")


if __name__ == "__main__":
    main()
