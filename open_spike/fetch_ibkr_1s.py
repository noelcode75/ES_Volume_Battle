"""Read-only fetch of recent ESZ6 1-second bars (09:26:00..09:35:59 ET) from IBKR paper port 7497.

Strictly read-only (clientId 64, port 7497 only, outside 08:00-16:20 ET weekdays), <= 55 requests paced at 2.6s
so we never approach IBKR's 60-requests/10-min small-bar historical limit.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

import exchange_calendars as xc
import pandas as pd

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "research_out" / "open_spike_5m_20261203" / "cache" / "ibkr_es_1s_open"


def allowed_now() -> bool:
    now = datetime.now(ET)
    if now.weekday() >= 5:
        return True
    return not (dtime(8, 0) <= now.time() < dtime(16, 20))


async def main() -> int:
    from ib_async import IB, Future

    OUT.mkdir(parents=True, exist_ok=True)
    if not allowed_now():
        print("Inside trading window; aborting.")
        return 2

    cal = xc.get_calendar("XNYS")
    sessions = [s.strftime("%Y-%m-%d") for s in cal.sessions_in_range("2026-09-14", "2026-12-03")]
    # Keep at most 55 sessions (strictly under IBKR 60 req / 10 min small-bar window)
    sessions = sessions[-55:]
    todo = [d for d in sessions if not (OUT / f"{d.replace('-', '')}.csv.gz").exists()]
    print(f"[ibkr_1s] {len(sessions)} target sessions, {len(todo)} to fetch")
    if not todo:
        return 0

    ib = IB()
    errors: list[tuple[int, str]] = []
    ib.errorEvent += lambda reqId, code, msg, *_: errors.append((code, msg))
    await ib.connectAsync("127.0.0.1", 7497, clientId=64, timeout=15, readonly=True)
    try:
        cds = await ib.reqContractDetailsAsync(Future(localSymbol="ESZ6", exchange="CME", includeExpired=True))
        if not cds:
            print("ESZ6 not found")
            return 3
        con = cds[0].contract
        for idx, d in enumerate(todo, 1):
            if not allowed_now() or not ib.isConnected():
                break
            if any(c in (101, 10197, 162) and "pacing" in m.lower() for c, m in errors):
                print("Pacing / priority warning, stopping cleanly:", errors[-3:])
                break
            end = pd.Timestamp(f"{d} 09:36:00", tz=ET).tz_convert("UTC").strftime("%Y%m%d-%H:%M:%S")
            try:
                bars = await asyncio.wait_for(
                    ib.reqHistoricalDataAsync(con, end, "600 S", "1 secs", "TRADES", useRTH=False, formatDate=2),
                    25,
                )
            except Exception as e:
                print(f"[{idx}/{len(todo)}] {d} err: {e!r}")
                await asyncio.sleep(3.0)
                continue
            if bars:
                df = pd.DataFrame(
                    dict(
                        ts=[
                            pd.Timestamp(b.date).tz_convert("UTC")
                            if pd.Timestamp(b.date).tzinfo
                            else pd.Timestamp(b.date, tz="UTC")
                            for b in bars
                        ],
                        open=[float(b.open) for b in bars],
                        high=[float(b.high) for b in bars],
                        low=[float(b.low) for b in bars],
                        close=[float(b.close) for b in bars],
                        volume=[float(b.volume) for b in bars],
                        wap=[float(b.average) for b in bars],
                        count=[int(b.barCount) for b in bars],
                    )
                )
                df.to_csv(OUT / f"{d.replace('-', '')}.csv.gz", index=False, compression="gzip")
                if idx % 10 == 0 or idx == len(todo):
                    print(f"[{idx}/{len(todo)}] {d}: {len(df)} 1s bars saved")
            await asyncio.sleep(2.6)
    finally:
        ib.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
