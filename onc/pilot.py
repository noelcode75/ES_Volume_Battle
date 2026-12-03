"""ONC pilot (RULES.md, amendment P): IBKR 24-h ES 1-minute bars, 2024-09-09..2026-12-02.

  .venv/bin/python -m onc.pilot check     # data check vs owned Databento bars (must pass before 'run')
  .venv/bin/python -m onc.pilot run       # H1-H7 as registered; refuses unless the check passed

Bar convention: a bar is labelled by its START minute (ET); "close 09:29" = close of the 09:29 bar; "at 09:35" = entry at
the close of the 09:34 bar (the decision is made when it closes at 09:35). Session D = bars 18:00 (D-1) .. 16:59 (D).
Interpretations fixed here, before any result: H2 enters at the close of the 09:30 bar; if that price is already at or
past C0 (gap filled in the first minute) there is no trade. H7 has no direction to flip; its luck bar uses random
hourly starts (18:00..07:00) of the 2-hour hold, so it exists for H7b only; H7a is judged by the paired test alone.
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from onc.ibkr_fetch import roll_date

ROOT = Path(__file__).resolve().parents[1]
IB = ROOT / "data" / "ES_1m_ibkr"
DBN = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars")
CBOE = Path("/srv/ticks2tb/external_free/cboe/indices")
OUT = ROOT / "research_out" / "overnight_context_20261203"
CHECK = OUT / "pilot_check.json"
COST, PV, TICK = 0.35, 50.0, 0.25
H6_SPLIT = date(2025, 9, 1)
RNG = np.random.default_rng(20261203)
NLUCK = 2000


# ---------------------------------------------------------------- loading
def load_contract_sessions() -> dict[tuple[str, date], pd.DataFrame]:
    out = {}
    for f in sorted(IB.glob("ES2*/*.csv")):
        df = pd.read_csv(f)
        ts = pd.to_datetime(df.ts, utc=True).dt.tz_convert("America/New_York")
        df.index = ts.dt.tz_localize(None)
        out[(f.parent.name, date(int(f.stem[:4]), int(f.stem[4:6]), int(f.stem[6:])))] = df.drop(columns="ts")
    return out


def front_name(d: date) -> str:
    y, m = d.year, d.month
    for yy in (y, y + 1):
        for q in (3, 6, 9, 12):
            if roll_date(yy, q) > d:
                return f"ES{yy}{q:02d}"
    raise ValueError(d)


def mins(df: pd.DataFrame, d: date) -> pd.DataFrame:
    """Re-index a session's bars by minute-of-session: 0 = 18:00 on D-1 ... 1379 = 16:59 on D."""
    start = pd.Timestamp(d) - pd.Timedelta(hours=6)
    k = ((df.index - start) / pd.Timedelta(minutes=1)).astype(int)
    df = df.copy(); df.index = k
    return df[(df.index >= 0) & (df.index < 1380)]


def m(hh: int, mm: int) -> int:
    """minute-of-session of an ET clock time."""
    return (hh - 18) * 60 + mm if hh >= 18 else (hh + 6) * 60 + mm


def rnd(x: float) -> float:
    return max(1.0, round(x / TICK) * TICK)


# ---------------------------------------------------------------- data check
def check() -> int:
    cs = load_contract_sessions()
    rows, miss, tot = [], 0, 0
    days = sorted({d for _, d in cs})
    for d in days:
        if d > date(2026, 11, 10):
            continue
        fn = front_name(d)
        rolls = [roll_date(int(fn[2:6]), int(fn[6:]))]
        prev_roll = roll_date(int(fn[2:6]) - (1 if fn[6:] == "03" else 0), {3: 12, 6: 3, 9: 6, 12: 9}[int(fn[6:])])
        if min(abs((d - r).days) for r in rolls + [prev_roll]) <= 7:
            continue  # Databento ES.v.0 (volume roll) may hold the other contract here
        f = DBN / "ES" / f"{d:%Y%m%d}.csv.gz"
        if (fn, d) not in cs or not f.exists():
            continue
        db = pd.read_csv(f)
        db.index = pd.to_datetime(db.ts_event, utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
        ib = cs[(fn, d)]
        j = db[["close"]].join(ib[["close"]].rename(columns={"close": "close_ib"}), how="left")
        tot += len(j); miss += int(j.close_ib.isna().sum())
        dd = (j.close - j.close_ib).abs().dropna()
        rows.append((d.isoformat(), float(dd.median()), float(dd.max()), float((dd > 0).mean())))
    allabs = np.array([r[1] for r in rows])
    res = {"sessions_compared": len(rows), "bars_compared": tot, "missing_ib_share": miss / max(tot, 1),
           "median_of_session_median_absdiff": float(np.median(allabs)) if len(rows) else None,
           "max_session_median_absdiff": float(allabs.max()) if len(rows) else None,
           "share_bars_any_diff_mean": float(np.mean([r[3] for r in rows])) if rows else None,
           "worst_sessions": sorted(rows, key=lambda r: -r[1])[:5]}
    res["pass"] = bool(rows) and res["median_of_session_median_absdiff"] <= 0.25 and res["missing_ib_share"] <= 0.01
    CHECK.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return 0 if res["pass"] else 1


# ---------------------------------------------------------------- sessions + features
def cboe(name: str) -> pd.Series:
    s = pd.read_csv(CBOE / f"{name}_History.csv")
    s.index = pd.to_datetime(s.DATE, format="%m/%d/%Y").dt.date
    return s.CLOSE.astype(float)


def prev_val(s: pd.Series, d: date, k: int = 1) -> float:
    v = s[s.index < d]
    return float(v.iloc[-k]) if len(v) >= k else np.nan


def side_ret(sym: str, d: date) -> float:
    f = DBN / sym / f"{d:%Y%m%d}.csv.gz"
    if not f.exists():
        return np.nan
    b = pd.read_csv(f)
    b.index = pd.to_datetime(b.ts_event, utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    b = b[(b.index.hour >= 8) & (b.index.hour < 10)]
    return float(np.log(b.close.iloc[-1] / b.open.iloc[0])) if len(b) > 30 else np.nan


def build():
    cs = load_contract_sessions()
    days = sorted({d for _, d in cs})
    S = []  # per-session dicts
    for i, d in enumerate(days):
        fn = front_name(d)
        if (fn, d) not in cs:
            continue
        b = mins(cs[(fn, d)], d)
        prev = [p for p in days[:i]][-1:] if i else []
        if not prev or (fn, prev[0]) not in cs:
            continue
        pb = mins(cs[(fn, prev[0])], prev[0])
        if m(15, 59) not in pb.index or m(9, 30) not in b.index or m(15, 59) not in b.index:
            continue  # half day / missing close
        S.append(dict(d=d, fn=fn, b=b, pb=pb))
    vix, v9, v3 = cboe("VIX"), cboe("VIX9D"), cboe("VIX3M")
    rth_rng, on_vol, f30_vol = [], [], []
    for s in S:
        b, pb = s["b"], s["pb"]
        rth = b.loc[m(9, 30):m(15, 59)]
        s["rth_range"] = rth.high.max() - rth.low.min()
        s["on_vol"] = b.loc[0:m(9, 29)].volume.sum()
        s["f30_vol"] = b.loc[m(9, 30):m(9, 59)].volume.sum()
    for i, s in enumerate(S):
        if i < 20:
            s["ok"] = False; continue
        s["ok"] = True
        b, pb, d = s["b"], s["pb"], s["d"]
        atr = np.mean([S[j]["rth_range"] for j in range(i - 20, i)])
        s["atr"] = atr
        C0 = pb.close[m(15, 59)]
        prth = pb.loc[m(9, 30):m(15, 59)]
        on = b.loc[0:m(9, 29)]
        c = lambda hh, mm: b.close.get(m(hh, mm), np.nan)
        o930 = b.open[m(9, 30)]
        s.update(C0=C0, o930=o930, ONH=on.high.max(), ONL=on.low.min(),
                 ON=(c(9, 29) - C0) / atr, ASIA=(c(2, 59) - C0) / atr, EU=(c(9, 29) - c(2, 59)) / atr,
                 GAP=(o930 - C0) / atr)
        f30 = b.loc[m(9, 30):m(9, 59)]
        s["X"] = dict(
            ON=s["ON"], ASIA=s["ASIA"], EU=s["EU"], ON_RANGE=(s["ONH"] - s["ONL"]) / atr,
            ON_VOL=s["on_vol"] / np.mean([S[j]["on_vol"] for j in range(i - 20, i)]), GAP=s["GAP"],
            OPEN_IN_PRTH=np.clip((o930 - prth.low.min()) / max(prth.high.max() - prth.low.min(), TICK), -1, 2),
            OPEN_IN_ON=np.clip((o930 - s["ONL"]) / max(s["ONH"] - s["ONL"], TICK), -1, 2),
            F30_RET=(c(9, 59) - o930) / atr, F30_RANGE=(f30.high.max() - f30.low.min()) / atr,
            F30_VOL=s["f30_vol"] / np.mean([S[j]["f30_vol"] for j in range(i - 20, i)]),
            PRTH_RET=(C0 - pb.open[m(9, 30)]) / atr,
            LOG_VIX=np.log(prev_val(vix, d)), VIX9D_VIX=prev_val(v9, d) / prev_val(vix, d),
            VIX3M_VIX=prev_val(v3, d) / prev_val(vix, d), VIX_CHG=np.log(prev_val(vix, d) / prev_val(vix, d, 2)),
            ZN=side_ret("ZN", d), CL=side_ret("CL", d))
        s["y6"] = np.sign(c(15, 59) - c(9, 59))
    return [s for s in S if s["ok"]]


# ---------------------------------------------------------------- trade simulation
def sim(b: pd.DataFrame, k_entry: int, side: int, stop_d: float | None, tgt_d: float | None,
        k_exit: int | None = None, stop_px=None, tgt_px=None) -> float | None:
    """Points after cost; entry at close of bar k_entry; exit at stop/target (both in a bar = stop) or close of k_exit."""
    k_exit = m(15, 59) if k_exit is None else k_exit
    if k_entry not in b.index:
        return None
    e = b.close[k_entry]
    sp = stop_px if stop_px is not None else (e - side * stop_d if stop_d else None)
    tp = tgt_px if tgt_px is not None else (e + side * tgt_d if tgt_d else None)
    path = b.loc[k_entry + 1:k_exit]
    for _, r in path.iterrows():
        hit_s = sp is not None and ((r.low <= sp) if side > 0 else (r.high >= sp))
        hit_t = tp is not None and ((r.high >= tp) if side > 0 else (r.low <= tp))
        if hit_s:
            return side * (sp - e) - COST
        if hit_t:
            return side * (tp - e) - COST
    last = path.close.iloc[-1] if len(path) else e
    return side * (last - e) - COST


def both(fn):
    """returns (side, pnl_side, pnl_opposite) or None."""
    def g(s):
        r = fn(s)
        if r is None:
            return None
        side, kw = r
        a = sim(s["b"], side=side, **kw(side)); o = sim(s["b"], side=-side, **kw(-side))
        return None if a is None or o is None else (side, a, o)
    return g


def r_h1(s):
    if abs(s["ON"]) < 0.15: return None
    a = s["atr"]; return int(np.sign(s["ON"])), lambda sd: dict(k_entry=m(9, 34), stop_d=rnd(.25 * a), tgt_d=rnd(.5 * a))


def r_h2_clean(s):
    """H2 as registered: target = C0, stop = entry -+ |gap| (1:1). Opposite side mirrors (target = that stop)."""
    g = s["GAP"]
    if not (0.05 <= abs(g) <= 0.40): return None
    b = s["b"]; e = b.close.get(m(9, 30)); C0 = s["C0"]
    if e is None: return None
    side = -int(np.sign(g))
    if side * (C0 - e) <= 0: return None
    gap = max(TICK, round(abs(s["o930"] - C0) / TICK) * TICK)
    up, dn = (C0, e - side * gap) if side > 0 else (e - side * gap, C0)  # price levels above/below entry
    hi, lo = max(up, dn), min(up, dn)
    return side, lambda sd: dict(k_entry=m(9, 30), stop_d=None, tgt_d=None,
                                 tgt_px=hi if sd > 0 else lo, stop_px=lo if sd > 0 else hi)


def r_h3(s):
    if abs(s["EU"]) < 0.10: return None
    a = s["atr"]; return int(np.sign(s["EU"])), lambda sd: dict(k_entry=m(9, 34), stop_d=rnd(.25 * a), tgt_d=rnd(.5 * a))


def r_h4(s):
    b = s["b"]
    if not (s["ONL"] <= s["o930"] <= s["ONH"]): return None
    w = b.loc[m(9, 31):m(11, 29)]
    up = w.index[w.close > s["ONH"]]; dn = w.index[w.close < s["ONL"]]
    ku = up[0] if len(up) else 10 ** 9; kd = dn[0] if len(dn) else 10 ** 9
    if ku == kd: return None
    k, side = (ku, 1) if ku < kd else (kd, -1)
    a = s["atr"]; return side, lambda sd: dict(k_entry=int(k), stop_d=rnd(.25 * a), tgt_d=rnd(.5 * a))


def r_h5(s):
    c = s["b"].close.get(m(9, 59))
    if c is None or c == s["C0"]: return None
    return int(np.sign(c - s["C0"])), lambda sd: dict(k_entry=m(15, 29), stop_d=None, tgt_d=None)


def fit_logit(X, y, C=1.0, it=50):
    X1 = np.c_[np.ones(len(X)), X]; w = np.zeros(X1.shape[1]); R = np.eye(len(w)) / C; R[0, 0] = 0
    for _ in range(it):
        p = 1 / (1 + np.exp(-X1 @ w)); g = X1.T @ (p - y) + R @ w
        H = X1.T @ (X1 * (p * (1 - p))[:, None]) + R
        step = np.linalg.solve(H, g); w -= step
        if np.abs(step).max() < 1e-9: break
    return w


def h6_predict(S):
    keys = list(S[0]["X"])
    tr = [s for s in S if s["d"] < H6_SPLIT and s["y6"] != 0]
    Xtr = np.array([[s["X"][k] for k in keys] for s in tr], float)
    med = np.nanmedian(Xtr, axis=0)
    Xtr = np.where(np.isnan(Xtr), med, Xtr); mu, sd = Xtr.mean(0), Xtr.std(0); sd[sd == 0] = 1
    w = fit_logit((Xtr - mu) / sd, (np.array([s["y6"] for s in tr]) > 0).astype(float))
    for s in S:
        x = np.array([s["X"][k] for k in keys], float); x = np.where(np.isnan(x), med, x)
        s["p6"] = float(1 / (1 + np.exp(-(w[0] + ((x - mu) / sd) @ w[1:]))))
    return dict(zip(["intercept"] + keys, map(float, w))), len(tr)


def r_h6(s):
    if s["d"] < H6_SPLIT or abs(s["p6"] - 0.5) < 0.05: return None
    a = s["atr"]; return (1 if s["p6"] > 0.5 else -1), lambda sd: dict(k_entry=m(9, 59), stop_d=rnd(.35 * a), tgt_d=rnd(.7 * a))


# ---------------------------------------------------------------- statistics
def stats(dates, pnl, sides=None):
    pnl = np.asarray(pnl, float); n = len(pnl)
    if n < 2:
        return dict(trades=n)
    usd = pnl * PV; cum = np.cumsum(usd); dd = float((cum - np.maximum.accumulate(np.r_[0, cum])[1:]).min())
    yrs = pd.Series(usd, index=[d.year for d in dates]).groupby(level=0).sum()
    w, l = pnl[pnl > 0], pnl[pnl <= 0]
    span = (dates[-1] - dates[0]).days / 365.25 or 1
    out = dict(trades=n, max_dd_usd=round(dd), worst_day_usd=round(float(usd.min())),
               years_pos=f"{int((yrs > 0).sum())}/{len(yrs)}", by_year={int(k): round(float(v)) for k, v in yrs.items()},
               trades_per_yr=round(n / span, 1), win_pct=round(100 * len(w) / n, 1),
               rr=round(float(w.mean() / -l.mean()), 2) if len(w) and len(l) and l.mean() < 0 else None,
               pt_per_trade=round(float(pnl.mean()), 3), t=round(float(pnl.mean() / pnl.std(ddof=1) * np.sqrt(n)), 2),
               usd_per_yr=round(float(usd.sum() / span)), stress_pt=round(float(pnl.mean() - 0.5), 3))
    if sides is not None:
        sides = np.asarray(sides); g = pnl + COST
        for nm, msk in (("long", sides > 0), ("short", sides < 0)):
            out[f"{nm}_n"] = int(msk.sum())
            out[f"{nm}_pt_before_cost"] = round(float(g[msk].mean()), 3) if msk.any() else None
    return out


def tval(x):
    x = np.asarray(x, float); return float(x.mean() / x.std(ddof=1) * np.sqrt(len(x))) if len(x) > 1 else np.nan


def run() -> int:
    if not CHECK.exists() or not json.loads(CHECK.read_text()).get("pass"):
        print("REFUSED: run 'check' first and it must pass"); return 2
    S = build()
    coefs, ntr = h6_predict(S)
    rules = {"H1": r_h1, "H2": r_h2_clean, "H3": r_h3, "H4": r_h4, "H5": r_h5, "H6": r_h6}
    res, mats = {"sessions": len(S), "first": S[0]["d"].isoformat(), "last": S[-1]["d"].isoformat(),
                 "h6_train_sessions": ntr, "h6_coefs": coefs}, {}
    for nm, fn in rules.items():
        g = both(fn); T = [(s["d"], *r) for s in S if (r := g(s)) is not None]
        mats[nm] = T
        res[nm] = stats([t[0] for t in T], [t[2] for t in T], [t[1] for t in T])
        # drift check: long leg vs always-long at the same entries
        res[nm]["always_long_same_entries_pt"] = round(float(np.mean([t[2] if t[1] > 0 else t[3] for t in T])), 3) if T else None
    # luck bar: same flip per day across H1-H6
    days = sorted({s["d"] for s in S}); di = {d: i for i, d in enumerate(days)}
    mx = np.empty(NLUCK)
    for r in range(NLUCK):
        flip = RNG.random(len(days)) < 0.5; ts = []
        for nm, T in mats.items():
            if len(T) > 1:
                ts.append(tval([t[3] if flip[di[t[0]]] else t[2] for t in T]))
        mx[r] = max(ts)
    res["luck_bar_H1_H6"] = round(float(np.quantile(mx, 0.95)), 2)
    # H7
    def hold(s, k0, k1):
        b = s["b"]
        return None if k0 not in b.index or k1 not in b.index else b.close[k1] - b.open[k0] - COST
    rthlong = {s["d"]: s["b"].close[m(15, 59)] - s["b"].open[m(9, 30)] - COST for s in S}
    for nm, (k0, k1) in {"H7a": (m(18, 0), m(9, 29)), "H7b": (m(2, 0), m(3, 59))}.items():
        T = [(s["d"], x) for s in S if (x := hold(s, k0, k1)) is not None]
        res[nm] = stats([t[0] for t in T], [t[1] for t in T])
        diff = [x - rthlong[d] for d, x in T]
        res[nm]["paired_vs_rth_long_pt"] = round(float(np.mean(diff)), 3); res[nm]["paired_t"] = round(tval(diff), 2)
    hb = []
    for h in [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5, 6, 7]:
        k0 = m(h, 0); hb.append(tval([x for s in S if (x := hold(s, k0, k0 + 119)) is not None]))
    res["H7_hour_ts"] = [round(x, 2) for x in hb]
    res["luck_bar_H7b"] = round(float(np.quantile(RNG.choice(hb, NLUCK), 0.95)), 2)
    res["rth_long"] = stats(sorted(rthlong), [rthlong[d] for d in sorted(rthlong)])
    # flags (amendment P)
    fl = {}
    for nm in rules:
        r = res[nm]
        fl[nm] = bool(r.get("t", -9) >= 2.0 and r["t"] > res["luck_bar_H1_H6"] and (r.get("long_pt_before_cost") or -1) > 0
                      and (r.get("short_pt_before_cost") or -1) > 0)
    for nm in ("H7a", "H7b"):
        fl[nm] = bool(res[nm].get("t", -9) >= 2.0 and res[nm]["paired_t"] >= 2.0
                      and (nm == "H7a" or res[nm]["t"] > res["luck_bar_H7b"]))
    res["flagged"] = fl
    # report-only: correlations of session pieces with the RTH move
    rth = np.array([(s["b"].close[m(15, 59)] - s["o930"]) / s["atr"] for s in S])
    res["corr_with_rth_move"] = {k: round(float(np.corrcoef([s[k] for s in S], rth)[0, 1]), 3) for k in ("ASIA", "EU", "ON", "GAP")}
    (OUT / "pilot_results.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit({"check": check, "run": run}[sys.argv[1]]())
