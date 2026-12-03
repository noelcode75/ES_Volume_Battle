"""Backtest of the bot's rule on the library sessions (2020-01 .. 2026-11-11, all already used in research).

  .venv/bin/python -m bot.backtest

1. Equivalence: bot.rule with the test's whole-day edges must give exactly the trades of vpb/forward.trade()
   on the A3 cache (tune_sessions.pkl). Any mismatch aborts.
2. The bot's causal rule (edges = range so far) is backtested and written to live_out/backtest.json for the
   dashboard, next to the test's numbers, with how often the two disagree.
"""
from __future__ import annotations
import glob
import json
import os
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "vpb"))
from bot.rule import run_day                     # noqa: E402

ES = "/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/ticks/ES_1s"
FRESH = os.path.join(ROOT, "data", "ES_1s_forward")
FRESH_RANGE = ("20261112", "20261202")   # downloaded 2026-12-02, never used in research; later days belong to the forward record
OUT = os.path.join(ROOT, "live_out")
USD = 50.0


def load(path):
    d = pd.read_csv(path, usecols=["ts_event", "high", "low", "close", "volume"])
    ts = pd.to_datetime(d.ts_event, utc=True).dt.tz_convert("America/New_York")
    sec = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second - 34200).to_numpy()
    k = (sec >= 0) & (sec < 6000)
    return sec[k], d.high.to_numpy()[k], d.low.to_numpy()[k], d.close.to_numpy()[k], d.volume.to_numpy()[k]


def one(path):
    sec, hi, lo, cl, vol = load(path)
    date = os.path.basename(path)[:8]
    if len(cl) < 3000:                            # the test's session filter
        return date, None, None
    res = []
    for edges in ((lo.min(), hi.max()), "sofar"):
        r = run_day(sec, hi, lo, cl, vol, edges)
        res.append(None if not r["side"] else dict(time=r["decision"]["time"][:5], side=int(r["side"]), entry=float(r["entry"]),
                                                   exit=r["exit"], exit_time=r["exit_time"], pnl_pt=float(r["pnl_pt"]),
                                                   score=round(r["decision"]["score"], 2), level=r["decision"]["level"]))
    return date, res[0], res[1]


def stats(days: list[str], trades: dict, label: str) -> dict:
    p = pd.Series({d: (trades[d]["pnl_pt"] * USD if trades.get(d) else 0.0) for d in days})
    t = np.array([trades[d]["pnl_pt"] * USD for d in days if trades.get(d)])
    cum = p.cumsum(); dd = (cum - cum.cummax().clip(lower=0)).min()
    yrs = len(days) / 252
    w, l = t[t > 0], t[t <= 0]
    sides = np.array([trades[d]["side"] for d in days if trades.get(d)])
    return dict(label=label, start=f"{days[0][:4]}-{days[0][4:6]}-{days[0][6:]}", end=f"{days[-1][:4]}-{days[-1][4:6]}-{days[-1][6:]}",
                sessions=len(days), net=round(float(t.sum())), per_year=round(float(t.sum() / yrs)), max_dd=round(float(dd)),
                worst_day=round(float(t.min())), best_day=round(float(t.max())), trades=len(t), trades_per_year=round(len(t) / yrs, 1),
                win_rate=round(100 * len(w) / len(t), 1), avg_win=round(float(w.mean())), avg_loss=round(float(l.mean())),
                profit_factor=round(float(w.sum() / -l.sum()), 2), avg_trade=round(float(t.mean()), 1),
                avg_pt=round(float(t.mean() / USD), 3), t_stat=round(float(t.mean() / t.std(ddof=1) * np.sqrt(len(t))), 2),
                long_net=round(float(t[sides > 0].sum())), short_net=round(float(t[sides < 0].sum())),
                years_positive=f"{sum(p.groupby(p.index.str[:4]).sum() > 0)}/{p.index.str[:4].nunique()}")


def main():
    files = sorted(glob.glob(ES + "/*.csv.gz"))
    with Pool(24) as pool:
        rows = pool.map(one, files, chunksize=8)
    # 1. equivalence with the research code
    from forward import trade
    cache = {r["date"]: r for r in pd.read_pickle(os.path.join(ROOT, "research_out/volprofile_battle_20261202/tune_sessions.pkl"))}
    bad = []
    days = []
    test, bot = {}, {}
    for date, a, b in rows:
        if date not in cache:
            continue
        days.append(date)
        ref = trade(cache[date])
        test[date], bot[date] = a, b
        if (ref is None) != (a is None) or (ref and (ref["decision"] != a["time"] or ref["side"] != a["side"]
                                                    or abs(ref["pnl_pt"] - a["pnl_pt"]) > 0.011)):
            bad.append((date, ref, a))
    print(f"equivalence vs tune.session()+forward.trade(): {len(days)} sessions, {len(bad)} mismatches")
    for x in bad[:10]:
        print("  MISMATCH", x)
    if bad:
        sys.exit(1)
    # 2. the causal rule
    same = sum(1 for d in days if (test[d] is None and bot[d] is None) or
               (test[d] and bot[d] and test[d]["time"] == bot[d]["time"] and test[d]["side"] == bot[d]["side"]))
    print(f"causal (range so far) vs test: same trade on {same}/{len(days)} sessions ({100 * same / len(days):.1f}%)")
    periods = [("full", days), ("y2020_22", [d for d in days if d < "2023"]), ("y2023_26", [d for d in days if d >= "2023"])]
    out = dict(rule="Version B, one trade a day: strong two-sided battle (k=3) within +-8 pts, follow the 30-min move, "
                    "stop 6 / target 12, out by 11:10 ET, 1 ES contract ($50/pt), cost 0.35 pt round trip",
               agree_pct=round(100 * same / len(days), 1), sessions=len(days),
               bot={k: stats(v, bot, k) for k, v in periods}, test={k: stats(v, test, k) for k, v in periods})
    p = pd.Series({d: (bot[d]["pnl_pt"] * USD if bot[d] else 0.0) for d in days})
    pt = pd.Series({d: (test[d]["pnl_pt"] * USD if test[d] else 0.0) for d in days})
    iso = [f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in days]
    out["equity"] = [dict(date=i, bot=round(float(a)), test=round(float(b))) for i, a, b in zip(iso, p.cumsum(), pt.cumsum())]
    yearly = []
    for y, g in p.groupby(p.index.str[:4]):
        tr = [bot[d] for d in g.index if bot[d]]
        c = g.cumsum()
        yearly.append({"year": y, "pnl": round(float(g.sum())), "test_pnl": round(float(pt[g.index].sum())), "trades": len(tr),
                       "win%": round(100 * np.mean([t["pnl_pt"] > 0 for t in tr]), 1) if tr else 0,
                       "maxDD": round(float((c - c.cummax().clip(lower=0)).min()))})
    out["yearly"] = yearly
    out["last_trades"] = [dict(date=i, **bot[d]) for i, d in list(zip(iso, days))[-60:] if bot[d]][::-1]
    # 3. the sessions downloaded on 2026-12-02 that no research had seen
    ff = sorted(f for f in glob.glob(FRESH + "/*.csv.gz") if FRESH_RANGE[0] <= os.path.basename(f)[:8] <= FRESH_RANGE[1])
    fr = [one(f) for f in ff]
    fdays = [d for d, a, b in fr]
    fbot = {d: b for d, a, b in fr}; ftest = {d: a for d, a, b in fr}
    out["fresh"] = dict(note="Databento sessions 2026-11-12..2026-12-02 (Thanksgiving excluded), downloaded 2026-12-02, not used in any research. "
                             "14 sessions cannot show an edge either way.",
                        bot=stats(fdays, fbot, "fresh") if any(fbot.values()) else None,
                        test=stats(fdays, ftest, "fresh") if sum(1 for v in ftest.values() if v) > 1 else None,
                        trades=[dict(date=f"{d[:4]}-{d[4:6]}-{d[6:]}", bot=fbot[d], test=ftest[d]) for d in fdays][::-1])
    os.makedirs(OUT, exist_ok=True)
    json.dump(out, open(os.path.join(OUT, "backtest.json"), "w"), indent=1)
    for k in ("full", "y2020_22", "y2023_26"):
        b, t = out["bot"][k], out["test"][k]
        print(f"{k:9s} bot: {b['avg_pt']:+.3f} pt/tr t {b['t_stat']:+.2f} ${b['per_year']:,}/yr DD ${b['max_dd']:,} n {b['trades']} yrs+ {b['years_positive']}"
              f" | test: {t['avg_pt']:+.3f} pt/tr t {t['t_stat']:+.2f} ${t['per_year']:,}/yr DD ${t['max_dd']:,} n {t['trades']}")
    fb = out["fresh"]["bot"]
    print(f"fresh     bot: {fb['trades']} trades, net ${fb['net']:,}, win {fb['win_rate']}%, DD ${fb['max_dd']:,}")


if __name__ == "__main__":
    main()
