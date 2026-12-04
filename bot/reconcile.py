"""After the close: pull the day's IBKR historical 1-minute TRADES bars (09:30-14:59 ET) for the contract the bot
traded, replay the G6B rule (using the day's logged 09:35 straddle and ATR20), and compare against what the live
paper bot saw and traded. Fills the `db_*` columns of `live_out/ledger.csv` (Amendment B4: `db_*` now means the
IBKR historical-bar replay; Databento is no longer used, no paid data).

    .venv/bin/python -m bot.reconcile               # today (after 15:05 ET) + last 10 ledger sessions lacking db_side
    .venv/bin/python -m bot.reconcile YYYY-MM-DD    # one session

Safety (shared paper account, other bots have priority): readonly=True connection, paper port 7497 only,
clientId 63, never imports or sends orders, one historical request per session, refuses to run
08:00-16:20 ET on weekdays (Vertical_3Bag trading day). Bars are cached in data/ES_1m_ibkr_forward/<YYYYMMDD>.csv.
Exit 75 = something still pending (bars not ready, gateway down, inside the quiet window); the timer retries."""
from __future__ import annotations

import argparse
import asyncio
import csv
import os
import sys
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from bot import rule as R
from bot.run import DIR, ET, LIVE_PORTS, local_fallback_atr20, write_ledger
from bot.sessions import is_trading_day

ROOT = Path(__file__).resolve().parents[1]
FWD = ROOT / "data" / "ES_1m_ibkr_forward"
CLIENT_ID = 63
PENDING = 75
MIN_BARS = 325                      # of 330 RTH minutes 09:30-14:59; fewer = not ready / gap, retry later
TZ = ZoneInfo(ET)


def quiet_window_now() -> bool:
    """True inside the Vertical_3Bag trading day (weekdays 08:00-16:20 ET): do not touch the gateway."""
    now = datetime.now(TZ)
    return now.weekday() < 5 and dtime(8, 0) <= now.time() < dtime(16, 20)


def ledger_rows() -> list[dict]:
    led = DIR / "ledger.csv"
    return list(csv.DictReader(led.open())) if led.exists() else []


def days_to_do(rows: list[dict]) -> list[str]:
    now = datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    out = [r["date"] for r in rows[-10:] if r["date"] < today and r.get("db_side", "") == ""]
    if now.time() >= dtime(15, 5) and is_trading_day(today)[0]:
        if not any(r["date"] == today and r.get("db_side", "") != "" for r in rows):
            out.append(today)
    return sorted(set(out))


async def pick_contract(ib, day: str, local_symbol: str | None):
    from ib_async import Future
    if local_symbol:
        cds = await ib.reqContractDetailsAsync(Future(localSymbol=local_symbol, exchange="CME", includeExpired=True))
        if cds:
            return cds[0].contract
    # no ledger contract: front month, rolling 8 calendar days before expiry (the usual ES roll Thursday)
    cds = await ib.reqContractDetailsAsync(Future("ES", exchange="CME", includeExpired=True))
    d = pd.Timestamp(day)
    futs = sorted((cd.contract for cd in cds), key=lambda c: c.lastTradeDateOrContractMonth)
    for c in futs:
        if (pd.Timestamp(c.lastTradeDateOrContractMonth) - d).days > 8:
            return c
    return None


async def pull_1m(ib, errors: list, day: str, local_symbol: str | None) -> tuple[Path | None, str]:
    """Return (cached csv path, contract) or (None, reason)."""
    p = FWD / f"{day.replace('-', '')}.csv"
    if p.exists():
        return p, "cache"
    con = await pick_contract(ib, day, local_symbol)
    if con is None:
        return None, "no contract"
    end = pd.Timestamp(f"{day} 15:00", tz=ET).tz_convert("UTC").strftime("%Y%m%d-%H:%M:%S")
    errors.clear()
    try:
        bars = await asyncio.wait_for(
            ib.reqHistoricalDataAsync(con, end, "19800 S", "1 min", "TRADES", useRTH=False, formatDate=2), 90)
    except Exception as e:  # noqa: BLE001
        return None, f"historical request failed: {e!r} {errors[-3:]}"
    if not bars:
        return None, f"no bars returned {errors[-3:]}"
    df = pd.DataFrame(dict(
        ts=[pd.Timestamp(b.date).tz_convert("UTC") if pd.Timestamp(b.date).tzinfo else pd.Timestamp(b.date, tz="UTC")
            for b in bars],
        open=[float(b.open) for b in bars], high=[float(b.high) for b in bars],
        low=[float(b.low) for b in bars], close=[float(b.close) for b in bars],
        volume=[float(b.volume) for b in bars]))
    t = df.ts.dt.tz_convert(ET)
    m = t.dt.hour * 60 + t.dt.minute - 570
    df = df[(m >= 0) & (m < R.N_RTH_MIN) & (t.dt.strftime("%Y-%m-%d") == day)]
    if len(df) < MIN_BARS:
        return None, f"only {len(df)} of {R.N_RTH_MIN} RTH bars from {con.localSymbol}: not ready"
    FWD.mkdir(parents=True, exist_ok=True)
    df.assign(contract=con.localSymbol).to_csv(str(p) + ".tmp", index=False)
    os.replace(str(p) + ".tmp", p)
    return p, con.localSymbol


def load_1m_arrays(p: Path):
    df = pd.read_csv(p)
    ts = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(ET)
    m = (ts.dt.hour * 60 + ts.dt.minute - 570).to_numpy()
    k = (m >= 0) & (m < R.N_RTH_MIN)
    op = np.full(R.N_RTH_MIN, np.nan); hi = np.full(R.N_RTH_MIN, np.nan)
    lo = np.full(R.N_RTH_MIN, np.nan); cl = np.full(R.N_RTH_MIN, np.nan); vo = np.zeros(R.N_RTH_MIN)
    mm = m[k]
    op[mm] = df.open.to_numpy()[k]; hi[mm] = df.high.to_numpy()[k]
    lo[mm] = df.low.to_numpy()[k]; cl[mm] = df.close.to_numpy()[k]; vo[mm] = df.volume.to_numpy()[k]
    return op, hi, lo, cl, vo


def replay(day: str, p: Path, mine: dict | None) -> dict:
    op, hi, lo, cl, vo = load_1m_arrays(p)
    strad = float(mine["straddle"]) if (mine and mine.get("straddle") not in ("", None)) else R.read_recorded_straddle_0935(day)[0]
    atr20 = float(mine["atr20"]) if (mine and mine.get("atr20") not in ("", None)) else local_fallback_atr20(day)[0]

    r = R.run_day_1m(op, hi, lo, cl, vo, straddle=strad, atr20=atr20)
    row = dict(
        date=day,
        db_signal_time=r["decision"]["time"][:5] if r["side"] else "",
        db_side=int(r["side"]),
        db_pnl_pt=r.get("pnl_pt", 0) if r["side"] else 0,
        db_usd=round(r.get("pnl_pt", 0) * 50, 2) if r["side"] else 0,
    )

    bp = DIR / f"bars_{day}.csv"
    if bp.exists():
        b = pd.read_csv(bp)
        if len(b):
            b["m"] = b.sec // 60
            bm = b.groupby("m").agg(close=("close", "last"), volume=("volume", "sum"))
            ref = pd.DataFrame(dict(close_db=cl, volume_db=vo), index=np.arange(R.N_RTH_MIN)).dropna()
            both = bm.join(ref, how="inner")
            if len(both) and both.volume_db.sum() > 0:
                row["db_vol_ratio"] = round(float(both.volume.sum() / both.volume_db.sum()), 4)
                row["db_close_match_pct"] = round(100 * float((np.abs(both.close - both.close_db) <= 0.25).mean()), 1)

    if mine and mine.get("signal_time") is not None:
        row["db_same_trade"] = (mine.get("signal_time", "") == row["db_signal_time"] and str(mine.get("side", "0")) == str(row["db_side"]))
    return row


async def amain(a) -> int:
    if a.port in LIVE_PORTS or a.port != 7497:
        print(f"REFUSED: reconcile only reads from the paper Gateway (port 7497), not {a.port}"); return 5
    rows = ledger_rows()
    if a.day:
        ok, why = is_trading_day(a.day)
        if not ok:
            print(f"{a.day}: {why}"); return 0
        days = [a.day]
    else:
        days = days_to_do(rows)
    # sessions already cached need no gateway at all
    need_ib = [d for d in days if not (FWD / f"{d.replace('-', '')}.csv").exists()]
    if not days:
        print("nothing to reconcile"); return 0
    if need_ib and quiet_window_now():
        print("inside 08:00-16:20 ET on a weekday (Vertical_3Bag trading day): not touching the gateway"); return PENDING

    ib = None
    errors: list = []
    if need_ib:
        from ib_async import IB
        ib = IB()
        ib.errorEvent += lambda req_id, code, msg, *_: errors.append((code, str(msg)[:120]))
        try:
            await ib.connectAsync(a.host, a.port, clientId=CLIENT_ID, timeout=15, readonly=True)
        except Exception as e:  # noqa: BLE001
            print(f"connect {a.host}:{a.port} clientId {CLIENT_ID} failed: {e!r}"); return PENDING
        accts = ib.managedAccounts()
        if not accts or not all(x.startswith(("DU", "DF", "DI")) for x in accts):
            ib.disconnect(); print(f"REFUSED: not a paper account {accts}"); return 5

    rc = 0
    try:
        for day in days:
            mine = next((x for x in rows if x["date"] == day), None)
            if ib is not None:
                p, why = await pull_1m(ib, errors, day, (mine or {}).get("contract") or None)
                await asyncio.sleep(2)               # gentle pacing, other bots have priority
            else:
                p, why = FWD / f"{day.replace('-', '')}.csv", "cache"
            if p is None:
                print(f"{day}: {why}"); rc = PENDING
                if any(c in (101, 10197, 162, 1100) for c, _ in errors):
                    print("gateway refused or pacing: stopping for now"); break
                continue
            row = replay(day, p, mine)
            DIR.mkdir(parents=True, exist_ok=True)
            write_ledger(row)
            print(day, why, row)
    finally:
        if ib is not None:
            ib.disconnect()
    return rc


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("day", nargs="?", help="YYYY-MM-DD (default: today + pending recent sessions)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=7497)
    return asyncio.run(amain(p.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
