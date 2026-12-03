"""ONC pilot: download ES 1-minute TRADES bars, 24 hours (useRTH=False), from IBKR, READ-ONLY.

One request per (contract, CME session): the session dated D runs 18:00 ET on D-1 to 17:00 ET on D. The front
contract for D is the first quarterly contract whose roll date (8 calendar days before its 3rd Friday, the usual
ES roll Thursday) is after D. Within 3 sessions of a roll both contracts are fetched, for stitching later.

Safety (shared IBKR accounts; other bots have priority):
- connects with readonly=True on a clientId nobody else uses (default 62); never imports or sends orders;
- refuses port 7496 (LIVE gateway) unless --allow-live-readonly is given (owner decision);
- only runs outside 07:30-16:30 ET on weekdays; checks the clock before every request and stops on its own;
- paced (default 4 s between requests); stops for the night on Error 101/10197, a second pacing violation,
  3 consecutive timeouts or a lost connection. Nothing is retried in a loop.
- resumable: one CSV per (contract, session) in --out; existing files are skipped; 'no data' is recorded too.
Output: <out>/<localSymbol>/<YYYYMMDD>.csv (ts UTC, open, high, low, close, volume, wap, count), log <out>/fetch.log.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import pandas as pd

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]
QUARTERS = (3, 6, 9, 12)
log = logging.getLogger("onc.fetch")


def third_friday(y: int, m: int) -> date:
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def roll_date(y: int, m: int) -> date:
    return third_friday(y, m) - timedelta(days=8)


def contracts_between(start: date, end: date) -> list[tuple[int, int]]:
    out, y, m = [], start.year, start.month
    while True:
        for q in QUARTERS:
            if (y, q) >= (start.year, start.month) or roll_date(y, q) > start:
                if roll_date(y, q) > start - timedelta(days=100):
                    out.append((y, q))
        if y > end.year:
            break
        y += 1
    return sorted(set(c for c in out if roll_date(*c) > start and roll_date(*c) - timedelta(days=100) < end + timedelta(days=100)))


def front(d: date, cons: list[tuple[int, int]]) -> tuple[int, int]:
    return next(c for c in cons if roll_date(*c) > d)


def plan(start: date, end: date) -> list[tuple[tuple[int, int], date]]:
    cal = xcals.get_calendar("XNYS")
    days = [s.date() for s in cal.sessions_in_range(start.isoformat(), end.isoformat())]
    cons = contracts_between(start, end)
    jobs = []
    for i, d in enumerate(days):
        c = front(d, cons)
        jobs.append((c, d))
        # near a roll: fetch the neighbouring contract too (stitching window)
        nxt = cons[cons.index(c) + 1] if cons.index(c) + 1 < len(cons) else None
        prv = cons[cons.index(c) - 1] if cons.index(c) > 0 else None
        if nxt and 0 <= (roll_date(*c) - d).days <= 5:
            jobs.append((nxt, d))
        if prv and 0 <= (d - roll_date(*prv)).days <= 5:
            jobs.append((prv, d))
    return jobs


def allowed_now() -> bool:
    now = datetime.now(ET)
    if now.weekday() >= 5:
        return True
    return not (dtime(7, 30) <= now.time() < dtime(16, 30))


async def run(a) -> int:
    from ib_async import IB, Future

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(out / "fetch.log")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(fh)

    jobs = plan(date.fromisoformat(a.start), date.fromisoformat(a.end))
    todo = [(c, d) for c, d in jobs if not any((out / f"ES{c[0]}{c[1]:02d}").glob(f"{d:%Y%m%d}.*"))]
    log.info("plan: %d requests, %d already done, %d to do", len(jobs), len(jobs) - len(todo), len(todo))
    if not todo:
        return 0
    if not allowed_now():
        log.error("inside 07:30-16:30 ET on a weekday: not starting"); return 2

    ib = IB()
    errors: list[tuple[int, str]] = []
    ib.errorEvent += lambda reqId, code, msg, *_: errors.append((code, msg))
    try:
        await ib.connectAsync(a.host, a.port, clientId=a.client_id, timeout=15, readonly=True)
    except Exception as e:
        log.error("connect failed: %r", e); return 4
    log.info("connected %s:%s clientId %s (read-only)", a.host, a.port, a.client_id)

    cons: dict[tuple[int, int], object] = {}
    pacing = timeouts = 0
    rc = 0
    try:
        for n, (c, d) in enumerate(todo, 1):
            if not allowed_now():
                log.warning("07:30 ET reached: stopping for the day (resume later)"); rc = 1; break
            if not ib.isConnected():
                log.error("connection lost: stopping"); rc = 9; break
            if c not in cons:
                f = Future(symbol="ES", exchange="CME", currency="USD", lastTradeDateOrContractMonth=f"{c[0]}{c[1]:02d}",
                           includeExpired=True)
                det = await ib.reqContractDetailsAsync(f)
                if not det:
                    log.error("no contract details for ES %s%02d (expired beyond IBKR's 2 years?)", *c)
                    cons[c] = None
                else:
                    cons[c] = det[0].contract
                    head = await ib.reqHeadTimeStampAsync(cons[c], whatToShow="TRADES", useRTH=False, formatDate=2)
                    log.info("contract %s conId %s, history starts %s", cons[c].localSymbol, cons[c].conId, head)
                await asyncio.sleep(a.pace)
            con = cons[c]
            folder = out / f"ES{c[0]}{c[1]:02d}"
            folder.mkdir(exist_ok=True)
            if con is None:
                (folder / f"{d:%Y%m%d}.nocontract").touch(); continue
            errors.clear()
            end = datetime.combine(d, dtime(17, 0), ET).astimezone(ZoneInfo("UTC")).strftime("%Y%m%d-%H:%M:%S")
            try:
                bars = await ib.reqHistoricalDataAsync(con, endDateTime=end, durationStr="1 D", barSizeSetting="1 min",
                                                       whatToShow="TRADES", useRTH=False, formatDate=2, timeout=90)
            except Exception as e:
                bars = None; errors.append((-1, repr(e)))
            codes = {e[0] for e in errors}
            if codes & {101, 10197}:
                log.error("error %s: another session owns market data; standing down", errors); rc = 3; break
            if any("pacing" in m.lower() for _, m in errors):
                pacing += 1
                log.warning("pacing violation #%d at %s %s", pacing, con.localSymbol, d)
                if pacing >= 2:
                    rc = 5; break
                await asyncio.sleep(600); continue
            if bars is None or (not bars and not errors):
                timeouts += 1 if bars is None else 0
                if timeouts >= 3:
                    log.error("3 consecutive timeouts: stopping"); rc = 5; break
            else:
                timeouts = 0
            if bars:
                df = pd.DataFrame([(b.date, b.open, b.high, b.low, b.close, b.volume, b.average, b.barCount) for b in bars],
                                  columns=["ts", "open", "high", "low", "close", "volume", "wap", "count"])
                df.to_csv(folder / f"{d:%Y%m%d}.csv", index=False)
                msg = f"{len(df)} bars {df.ts.iloc[0]} .. {df.ts.iloc[-1]}"
            elif bars is not None:
                (folder / f"{d:%Y%m%d}.nodata").write_text(repr(errors)); msg = f"no data {errors}"
            else:
                msg = f"timeout/err {errors}"
            log.info("[%d/%d] %s %s: %s", n, len(todo), con.localSymbol, d, msg)
            await asyncio.sleep(a.pace)
    finally:
        ib.disconnect()
    log.info("done, rc %s", rc)
    return rc


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=7497)
    p.add_argument("--client-id", type=int, default=62)
    p.add_argument("--allow-live-readonly", action="store_true")
    p.add_argument("--start", default="2024-09-03")
    p.add_argument("--end", default=(date.today() - timedelta(days=1)).isoformat())
    p.add_argument("--pace", type=float, default=4.0)
    p.add_argument("--out", default=str(ROOT / "data" / "ES_1m_ibkr"))
    p.add_argument("--plan-only", action="store_true")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if a.port == 7496 and not a.allow_live_readonly:
        print("REFUSED: 7496 is the LIVE gateway; pass --allow-live-readonly only with the owner's OK"); return 6
    if a.client_id in {1, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 31, 32, 33, 34, 50, 51, 61, 88, 98,
                       99, 701, 702, 703, 704}:
        print(f"REFUSED: clientId {a.client_id} belongs to another bot"); return 6
    if a.plan_only:
        jobs = plan(date.fromisoformat(a.start), date.fromisoformat(a.end))
        cons = sorted({c for c, _ in jobs})
        print(f"{len(jobs)} requests over {len({d for _, d in jobs})} sessions; contracts:",
              ", ".join(f"ES{y}{m:02d} (roll {roll_date(y, m)})" for y, m in cons))
        return 0
    return asyncio.run(run(a))


if __name__ == "__main__":
    sys.exit(main())
