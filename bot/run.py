"""ES G6B Bot: 0DTE Straddle Gamma-Squeeze Breakout + Developing VWAP Trail, on the IBKR PAPER account.

    .venv/bin/python -m bot.run                                             # shadow: decisions and rule P&L, no orders
    ESVB_ALLOW_PAPER_ORDERS=yes .venv/bin/python -m bot.run --orders        # PAPER orders, 1 ES

Timeline (ET):
- Starts at 09:20 ET via `esvb-bot.timer` (re-checked up to 13:20 ET).
- Computes causal `atr20` (previous 20 sessions' 09:30-14:59 range -> hard stop = min(0.30 * atr20, 32.0 pt)).
- Streams live tick-by-tick ES trades -> 1-second bars -> 1-minute RTH bars (`09:30 .. 14:59 ET`).
- At `09:35:03..09:35:45 ET`, reads today's 09:35 SPXW 0DTE ATM straddle from the local read-only SPX snapshot
  recorder (`/srv/SanDisk128GB/pool/live_and_paper_recordings/recordings/SPX/<ymd>/snap_*_0935*.json` or `SPXP`,
  0 extra IBKR streaming lines), with automatic IBKR historical `MIDPOINT` 1-min bar fallback (also 0 streaming lines).
- Entry checks every 5 min `10:00 .. 13:30 ET` (1.5 s grace): first breakout `>= 0.55 * straddle` from `09:30` open
  with confirming 15-min ES momentum and price beyond Developing RTH VWAP enters `1 ES` at market, placing ONE
  server-side OCA group at IBKR (`StopOrder` + `15:00:00 ET` `goodAfterTime` `MarketOrder`).
- Trailing exit checks every 15 min (`10:15, 10:30, ..., 14:45 ET`): if ES closes across Developing RTH VWAP against
  the position, cancels the OCA group and flattens cleanly at market (`vwap_trail`).
Safety: paper port 7497 and DU/DF/DI account only; clientId 61; orderRef ESVB; own orders only; $100k funds floor;
$2,000 daily mark-to-market loss cap; `KILL` file flattens and halts; Error 101/10197 -> flatten and stand down (exit 3).
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import glob
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from bot import rule as R
from bot.bars import TickBars
from bot.sessions import is_trading_day

log = logging.getLogger("esvb")
ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "live_out"
ET = "America/New_York"
ORDERS_ENV = "ESVB_ALLOW_PAPER_ORDERS"
LIVE_PORTS = (7496, 4001)
GRACE = 1.5
LIVE_WINDOW = 30
END_GRACE = 15
BENIGN = {2103, 2104, 2106, 2107, 2108, 2119, 2158}
CONNECTIVITY = {1100, 1101, 1102, 1300}

DBN_ES_DIR = Path("/srv/ticks2tb/databento/converted_futures_bars_btc_ticks__Databento/bars/ES")
IBKR_ES_DIR = ROOT / "data" / "ES_1m_ibkr"

LEDGER_COLS = [
    "date", "contract", "complete", "late_start", "data_gaps", "late_ticks", "ticks", "bars",
    "straddle", "straddle_src", "atr20", "stop_pts", "open_0930",
    "signal_time", "side", "band", "vwap_at_signal", "missed",
    "rule_entry", "rule_exit", "rule_exit_time", "rule_pnl_pt", "rule_usd",
    "orders", "qty", "real_entry", "real_exit", "real_exit_reason", "real_usd", "commission", "real_net_usd",
    "slip_entry_pt", "halted", "exit_code",
    "db_signal_time", "db_side", "db_pnl_pt", "db_usd", "db_same_trade", "db_vol_ratio", "db_close_match_pct",
]


class Journal:
    def __init__(self, date: str, root: Path | None = None):
        root = root or DIR
        root.mkdir(parents=True, exist_ok=True)
        self.path, self.state_path, self.state = root / f"{date}.jsonl", root / "state.json", {}

    def log(self, type_: str, **kw):
        with self.path.open("a") as f:
            f.write(json.dumps({"ts": time.time(), "type": type_, **kw}, default=str) + "\n")

    def set_state(self, **kw):
        self.state.update(kw, updated=time.time())
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, default=str))
        tmp.replace(self.state_path)


def write_ledger(row: dict, path: Path | None = None):
    path = path or DIR / "ledger.csv"
    rows = [r for r in csv.DictReader(path.open())] if path.exists() else []
    old = next((r for r in rows if r["date"] == row["date"]), {})
    rows = [r for r in rows if r["date"] != row["date"]]
    merged = {**old, **{k: ("" if v is None else str(v)) for k, v in row.items()}}
    rows.append({k: merged.get(k, "") for k in LEDGER_COLS})
    rows.sort(key=lambda r: r["date"])
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LEDGER_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def check_trial_drawdown(path: Path | None = None, max_dd: float = 15000.0) -> tuple[bool, float]:
    """Return (breached, current_drawdown_usd) from cumulative paper P&L in ledger.csv."""
    path = path or DIR / "ledger.csv"
    if not path.exists():
        return False, 0.0
    cum = peak = dd = 0.0
    for r in csv.DictReader(path.open()):
        v_str = r.get("real_net_usd") if (r.get("orders") == "True" and r.get("real_net_usd") not in ("", None)) else r.get("rule_usd")
        try:
            v = float(v_str or 0.0)
        except ValueError:
            v = 0.0
        cum += v
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    return (dd <= -abs(max_dd)), round(dd, 2)


def session_closed(today: str) -> bool:
    led, pos = DIR / "ledger.csv", DIR / "position.json"
    if not led.exists() or not any(r["date"] == today and r.get("exit_code") not in ("", None) for r in csv.DictReader(led.open())):
        return False
    try:
        if pos.exists() and json.loads(pos.read_text()).get("position"):
            return False
    except Exception:  # noqa: BLE001
        return False
    return True


def setup_logging(date: str):
    DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    rl = logging.getLogger(); rl.setLevel(logging.DEBUG)
    for h in list(rl.handlers):
        rl.removeHandler(h)
    fh = logging.FileHandler(DIR / f"troubleshoot_{date}.log"); fh.setLevel(logging.DEBUG); fh.setFormatter(fmt)
    ch = logging.StreamHandler(); ch.setLevel(logging.INFO); ch.setFormatter(fmt)
    rl.addHandler(fh); rl.addHandler(ch)
    for n in ("asyncio", "ib_async.wrapper", "ib_async.client", "ib_async.ib"):
        logging.getLogger(n).setLevel(logging.INFO)


class Link:
    """IBKR connection: retry, never switch ports, record every message, stand down on 101/10197."""

    def __init__(self, host, port, client_id, j):
        from ib_async import IB
        self.ib, self.host, self.port, self.cid, self.j = IB(), host, port, client_id, j
        self.err = {"101": 0, "10197": 0, "other": 0}
        self.yield_reason = self.fatal = None
        self.ib.errorEvent += self._on_error

    def _on_error(self, req_id, code, msg, contract):
        log.debug("IBKR [%s] %s (reqId=%s)", code, msg, req_id)
        if code in BENIGN:
            return
        if code == 101:
            self.err["101"] += 1; self.yield_reason = "Error 101 (market-data line limit): the other bots have priority"
        elif code == 10197:
            self.err["10197"] += 1; self.yield_reason = "Error 10197 (competing session, data withheld): the other bots have priority"
        elif code == 326:
            self.fatal = "clientId already in use (326)"
        else:
            self.err["other"] += 1
        log.log(logging.WARNING if code not in CONNECTIVITY else logging.INFO, "IBKR [%s] %s (reqId=%s)", code, msg, req_id)
        if code not in CONNECTIVITY:
            self.j.log("ib_error", code=code, msg=str(msg)[:200], req_id=req_id)

    async def connect(self, stop: asyncio.Event, deadline: float) -> bool:
        delay = 2.0
        while not stop.is_set() and not self.ib.isConnected() and time.time() < deadline:
            try:
                await self.ib.connectAsync(self.host, self.port, clientId=self.cid, timeout=10)
                log.info("connected %s:%s clientId %s", self.host, self.port, self.cid)
                return True
            except Exception as e:  # noqa: BLE001
                if "already in use" in str(e) or self.fatal:
                    self.fatal = self.fatal or f"clientId {self.cid} already in use"; return False
                log.warning("connect failed (%s); retry in %.0fs", e, delay)
                await asyncio.sleep(delay); delay = min(delay * 1.5, 30)
        return self.ib.isConnected()


async def pick_contract(ib, today: str, j: Journal):
    from ib_async import Future
    cds = await ib.reqContractDetailsAsync(Future("ES", exchange="CME"))
    ymd = today.replace("-", "")
    futs = sorted((cd.contract for cd in cds if cd.contract.lastTradeDateOrContractMonth >= ymd),
                  key=lambda c: c.lastTradeDateOrContractMonth)[:2]
    vols = {}
    for c in futs:
        try:
            bars = await ib.reqHistoricalDataAsync(c, "", "5 D", "1 day", "TRADES", useRTH=False, formatDate=1)
            prev = [b for b in bars if str(b.date)[:10] < today]
            vols[c.localSymbol] = float(prev[-1].volume) if prev else 0.0
        except Exception as e:  # noqa: BLE001
            vols[c.localSymbol] = 0.0; log.warning("volume of %s failed: %r", c.localSymbol, e)
        await asyncio.sleep(0.4)
    best = max(futs, key=lambda c: (vols.get(c.localSymbol, 0.0), -int(c.lastTradeDateOrContractMonth)))
    j.log("contract", chosen=best.localSymbol, conId=best.conId, prev_volume=vols)
    return best


def local_fallback_atr20(today: str) -> tuple[float, str]:
    """Compute causal 20-session 09:30-14:59 range from local IBKR/Databento archives if IBKR hist call fails."""
    ymd = today.replace("-", "")
    ranges: dict[str, float] = {}
    for fp in sorted(glob.glob(str(DBN_ES_DIR / "*.csv.gz")))[-40:]:
        d = os.path.basename(fp)[:8]
        if d >= ymd:
            continue
        try:
            df = pd.read_csv(fp, usecols=["ts_event", "high", "low"])
            ts = pd.to_datetime(df.ts_event, utc=True).dt.tz_convert(ET)
            m = ts.dt.hour * 60 + ts.dt.minute - 570
            sub = df[(m >= 0) & (m < 330)]
            if len(sub) >= 250:
                ranges[d] = float(sub.high.max() - sub.low.min())
        except Exception:  # noqa: BLE001
            continue
    for fp in sorted(glob.glob(str(IBKR_ES_DIR / "ES2*/*.csv"))):
        d = Path(fp).stem
        if d >= ymd or d in ranges:
            continue
        try:
            df = pd.read_csv(fp)
            ts = pd.to_datetime(df.ts, utc=True).dt.tz_convert(ET)
            same_day = ts.dt.strftime("%Y%m%d") == d
            m = ts.dt.hour * 60 + ts.dt.minute - 570
            sub = df[same_day & (m >= 0) & (m < 330)]
            if len(sub) >= 250:
                ranges[d] = float(sub.high.max() - sub.low.min())
        except Exception:  # noqa: BLE001
            continue
    vals = [ranges[k] for k in sorted(ranges.keys())[-20:]]
    return (round(float(np.mean(vals)), 2), f"local_archive:{len(vals)}d") if vals else (55.0, "default_55")


async def fetch_atr20(ib, con, today: str, j: Journal) -> tuple[float, str]:
    """Fetch exact causal 20-session 09:30-14:59 ET range from IBKR 15-min historical bars (0 streaming lines)."""
    try:
        bars = await ib.reqHistoricalDataAsync(con, "", "35 D", "15 mins", "TRADES", useRTH=True, formatDate=2)
        if bars:
            by_day: dict[str, list[tuple[float, float]]] = {}
            for b in bars:
                ts = pd.Timestamp(b.date).tz_convert(ET) if pd.Timestamp(b.date).tzinfo else pd.Timestamp(b.date, tz=ET)
                d = ts.strftime("%Y-%m-%d")
                if d >= today:
                    continue
                mins = ts.hour * 60 + ts.minute - 570
                if 0 <= mins < 330:
                    by_day.setdefault(d, []).append((float(b.high), float(b.low)))
            valid_days = [d for d in sorted(by_day.keys()) if len(by_day[d]) >= 18][-20:]
            if len(valid_days) >= 15:
                atr = round(float(np.mean([max(x[0] for x in by_day[d]) - min(x[1] for x in by_day[d]) for d in valid_days])), 2)
                src = f"ibkr_15m:{len(valid_days)}d"
                j.log("atr20", atr20=atr, stop_pts=R.stop_distance(atr), src=src)
                return atr, src
    except Exception as e:  # noqa: BLE001
        log.warning("IBKR ATR20 fetch failed (%r), using local archive fallback", e)
    atr, src = local_fallback_atr20(today)
    j.log("atr20", atr20=atr, stop_pts=R.stop_distance(atr), src=src)
    return atr, src


async def fetch_ibkr_straddle_fallback(ib, today: str, es_ref_px: float | None, j: Journal) -> tuple[float | None, str | None]:
    """Zero-streaming-line fallback: query IBKR 1-min MIDPOINT historical bar at 09:35 ET for ATM SPXW 0DTE Call+Put."""
    from ib_async import Index, Option
    ymd = today.replace("-", "")
    try:
        spx_px = None
        spx = Index("SPX", "CBOE")
        await ib.qualifyContractsAsync(spx)
        end_dt = pd.Timestamp(f"{today} 09:35:05", tz=ET).tz_convert("UTC").strftime("%Y%m%d-%H:%M:%S")
        sbars = await ib.reqHistoricalDataAsync(spx, end_dt, "300 S", "1 min", "TRADES", useRTH=True, formatDate=2)
        if sbars:
            spx_px = float(sbars[-1].close)
        elif es_ref_px:
            spx_px = float(es_ref_px)
        if not spx_px:
            return None, None
        k_atm = int(round(spx_px / 5.0) * 5)
        tot = 0.0
        for right in ("C", "P"):
            cds = await ib.reqContractDetailsAsync(Option("SPX", ymd, strike=k_atm, right=right, exchange="CBOE", tradingClass="SPXW"))
            if not cds:
                return None, None
            obars = await ib.reqHistoricalDataAsync(cds[0].contract, end_dt, "300 S", "1 min", "MIDPOINT", useRTH=True, formatDate=2)
            if not obars:
                return None, None
            tot += float(obars[-1].close)
        if tot > 2.0:
            return round(tot, 4), f"ibkr_hist_midpoint:K{k_atm}"
    except Exception as e:  # noqa: BLE001
        log.warning("IBKR straddle fallback failed: %r", e)
    return None, None


async def backfill(ib, con, tb: TickBars, from_sec: int, to_sec: int, j: Journal) -> int:
    """Fast hybrid backfill: 1-min historical bars for whole prior minutes (when gap > 180 s) + trade ticks for remainder."""
    if to_sec <= from_sec:
        return 0
    n_added = 0
    cur_sec = int(from_sec)
    if to_sec - cur_sec > 180:
        end_min_sec = (int(to_sec) // 60) * 60
        if end_min_sec > cur_sec:
            end_dt = (tb.t0 + pd.Timedelta(seconds=end_min_sec)).tz_convert("UTC").strftime("%Y%m%d-%H:%M:%S")
            dur_s = min(23400, end_min_sec - max(0, (cur_sec // 60) * 60) + 120)
            try:
                bars = await ib.reqHistoricalDataAsync(con, end_dt, f"{dur_s} S", "1 min", "TRADES", useRTH=False, formatDate=2)
                for b in bars or []:
                    ts = pd.Timestamp(b.date).tz_convert(ET) if pd.Timestamp(b.date).tzinfo else pd.Timestamp(b.date, tz=ET)
                    s_bar = int((ts - tb.t0).total_seconds())
                    if cur_sec <= s_bar < end_min_sec and s_bar >= 0:
                        # Place open at s_bar, high/low mid-minute, close at s_bar+59 so 1m rollup is exact
                        tb.add_backfill_bar(s_bar, float(b.open), float(b.high), float(b.low), float(b.close), float(b.volume))
                        n_added += 1
                cur_sec = end_min_sec
            except Exception as e:  # noqa: BLE001
                log.warning("1m backfill failed (%r); falling back to ticks", e)

    cur = tb.t0 + pd.Timedelta(seconds=cur_sec)
    end = tb.t0 + pd.Timedelta(seconds=to_sec)
    while cur < end:
        tk = None
        for attempt in range(3):
            try:
                tk = await ib.reqHistoricalTicksAsync(con, cur.tz_convert("UTC").to_pydatetime(), None, 1000, "TRADES", useRth=False)
                break
            except Exception as e:  # noqa: BLE001
                log.warning("historical ticks failed (%d): %r", attempt + 1, e)
                await asyncio.sleep(3 * (attempt + 1))
        if not tk:
            break
        ts = [pd.Timestamp(x.time) for x in tk]
        last = ts[-1].floor("s")
        if last <= cur:
            last = cur + pd.Timedelta(seconds=1)
        for t, x in zip(ts, tk):
            if t < last and t < end:
                tb.add_tick(t, float(x.price), float(x.size))
                n_added += 1
        cur = last.tz_convert(ET)
        await asyncio.sleep(0.2)
    j.log("backfill", from_sec=from_sec, to_sec=to_sec, items=n_added)
    return n_added


async def close_stale(ib, saved: dict, j: Journal) -> bool:
    from ib_async import Future, MarketOrder
    from bot.broker import REF
    old = Future(conId=int(saved["conId"])); await ib.qualifyContractsAsync(old)
    ibpos = int(sum(p.position for p in ib.positions() if p.contract.conId == old.conId))
    want = int(saved["position"])
    j.log("stale_position", saved=saved, ib_position=ibpos)
    if ibpos == 0 or np.sign(ibpos) != np.sign(want):
        j.log("stale_position_gone", why="IBKR shows no matching position"); return True
    q = min(abs(ibpos), abs(want))
    tr = ib.placeOrder(old, MarketOrder("SELL" if want > 0 else "BUY", q, tif="DAY", orderRef=f"{REF}_STALE"))
    for _ in range(80):
        if tr.orderStatus.status in ("Filled", "Cancelled", "ApiCancelled", "Inactive"):
            break
        await asyncio.sleep(0.25)
    j.log("fill", kind="stale_close", filled=tr.orderStatus.filled, avg=tr.orderStatus.avgFillPrice, status=tr.orderStatus.status)
    if tr.orderStatus.status != "Filled":
        j.log("manual_action", why=f"stale ES position {want} on {saved.get('localSymbol')} not closed")
        return False
    return True


async def setup_broker_and_check_dd(a, ib, con, today: str, j: Journal):
    """Verify paper account, close any stale prior-day ES position, adopt any same-day position,
    and then enforce the cumulative forward-trial drawdown kill switch (Amendments B2 & B3)."""
    from bot.broker import Broker
    broker = Broker(ib, con, j, DIR / "position.json", today, qty=a.qty, funds_floor=a.funds_floor)
    try:
        await broker.verify_account()
    except Exception as e:  # noqa: BLE001
        j.log("fatal", why=f"broker: {e!r}"); ib.disconnect(); return None, 7
    saved = broker.load_saved()
    if saved.get("position") and saved.get("date") != today:
        if await close_stale(ib, saved, j):
            tmp = (DIR / "position.json").with_suffix(".tmp")
            tmp.write_text(json.dumps({**saved, "date": today, "position": 0, "exit_reason": "stale_close"}))
            tmp.replace(DIR / "position.json")
    pos = broker.position()
    if pos:
        broker.entry_px = saved.get("entry_px")
        broker.stop_px = saved.get("stop_px")
        broker.stop_pts = saved.get("stop_pts")
        broker.oca = saved.get("oca")
        j.log("adopted", position=pos, entry_px=broker.entry_px, stop_px=broker.stop_px, broker_position=broker.broker_position())
    breached, cur_dd = check_trial_drawdown(DIR / "ledger.csv", a.max_trial_dd)
    if breached:
        msg = f"Forward trial cumulative drawdown {cur_dd:,.0f} <= -{a.max_trial_dd:,.0f}: halting paper orders"
        broker.halted = "trial_dd_halt"
        if pos:
            await broker.flatten("trial_dd_halt")
        else:
            await broker.cancel_mine("trial_dd_halt")
        log.error(msg); j.log("fatal", why=msg); ib.disconnect(); return None, 7
    return broker, 0


class Session:
    def __init__(self, today: str, j: Journal, broker=None, now=None, straddle: float | None = None, atr20: float | None = None):
        self.today, self.j, self.broker = today, j, broker
        self.tb = TickBars(today, end_sec=R.END_SEC)
        self.day = R.Day(straddle=straddle, atr20=atr20)
        self.straddle_src: str | None = None
        self.now = now or (lambda: pd.Timestamp.now(tz=ET))
        self.next_j = 0
        self.next_trail_idx = 0
        self.signal: dict | None = None
        self.missed = False
        self.late_start = False
        self.data_gaps = 0
        self.live_from = 0
        self.bars_path = DIR / f"bars_{today}.csv"
        self.tasks: list = []

    def set_straddle(self, val: float, src: str):
        self.day.straddle = float(val)
        self.straddle_src = src
        self.j.log("straddle", straddle=round(float(val), 4), band=round(R.BRK_MULT * float(val), 2), src=src)

    def sec_now(self) -> float:
        return (self.now() - self.tb.t0).total_seconds()

    def on_live_tick(self, t, price, size):
        if self.tb.sec_of(t) >= self.live_from:
            self.tb.add_tick(t, price, size)

    def _take(self, upto: int):
        new = self.tb.finalize_before(upto)
        if new:
            first = not self.bars_path.exists()
            with self.bars_path.open("a") as f:
                if first:
                    f.write("sec,open,high,low,close,volume\n")
                for s, o, h, l, c, v in new:
                    f.write(f"{s},{o},{h},{l},{c},{v}\n")
        for s, o, h, l, c, v in new:
            self.day.add_1s(s, o, h, l, c, v)

    def next_event_due(self) -> tuple[str, int] | None:
        """Return the earliest due ('decide', j) or ('trail', trail_idx) in strict chronological order."""
        cand = []
        if self.next_j < R.ND:
            s_d = R.dec_sec(self.next_j)
            if self.sec_now() >= s_d + GRACE:
                cand.append((s_d, 0, "decide", self.next_j))
        if self.next_trail_idx < len(R.TRAIL_MINS):
            s_tr = R.TRAIL_MINS[self.next_trail_idx] * 60
            if self.sec_now() >= s_tr + GRACE:
                cand.append((s_tr, 1, "trail", self.next_trail_idx))
        if not cand:
            return None
        cand.sort()
        return cand[0][2], cand[0][3]

    def decide(self) -> dict | None:
        j = self.next_j; self.next_j += 1
        s_t = R.dec_sec(j)
        self._take(s_t)
        r = self.day.decide(j)
        live = self.sec_now() - s_t <= LIVE_WINDOW
        first = bool(r["signal"]) and self.signal is None
        if first:
            self.signal = dict(r, live=live)
            self.missed = not live
        self.j.log(
            "decision",
            **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()},
            live=live,
            day_signal=first,
            acted=first and live,
            missed=first and not live,
        )
        return r if first and live else None

    def check_trail(self) -> dict | None:
        ti = self.next_trail_idx; self.next_trail_idx += 1
        m_tr = R.TRAIL_MINS[ti]
        s_t = m_tr * 60
        self._take(s_t)
        if not self.signal or m_tr <= self.signal["m_dec"]:
            return None
        res = self.day.check_vwap_trail(m_tr, self.signal["signal"])
        live = self.sec_now() - s_t <= LIVE_WINDOW
        self.j.log("trail_check", **res, live=live)
        return res if (res["exit"] and live) else None

    def rule_result(self) -> dict | None:
        if not self.signal:
            return None
        vwap = self.day.vwap_series(R.N_RTH_MIN)
        res = R.simulate_from_1m(
            self.signal["signal"],
            self.signal["price"],
            self.day.stop_pts,
            self.signal["m_dec"],
            self.day.hi,
            self.day.lo,
            self.day.cl,
            vwap,
        )
        return dict(res, exit_time=R.clock(res["exit_min"] * 60), pnl_pt=round(res["gross"] - R.COST, 4))


async def amain(a) -> int:
    global DIR
    test_t0 = None
    if a.test_start:
        if a.orders:
            print("REFUSED: --test-start is shadow only"); return 5
        DIR = DIR / "test"
        test_t0 = pd.Timestamp(pd.Timestamp.now(tz=ET).strftime("%Y-%m-%d") + " " + a.test_start, tz=ET)
    if a.port in LIVE_PORTS:
        print("REFUSED: this bot only uses the paper Gateway (port 7497)"); return 5
    if a.orders and os.environ.get(ORDERS_ENV) != "yes":
        print(f"REFUSED: --orders needs {ORDERS_ENV}=yes"); return 5
    now0 = pd.Timestamp.now(tz=ET); today = now0.strftime("%Y-%m-%d")
    ok, why = is_trading_day(today)
    if not ok and not test_t0:
        print(f"no session today: {why}"); return 0
    if session_closed(today) and not test_t0:
        print("today's session is already in the ledger; nothing to do"); return 0
    end_t = now0.normalize() + pd.Timedelta(hours=15, minutes=0, seconds=END_GRACE)
    if test_t0 is not None:
        end_t = test_t0 + pd.Timedelta(seconds=min(R.END_SEC, a.test_minutes * 60) + END_GRACE)
    if now0 >= end_t + pd.Timedelta(minutes=2) and not (DIR / "position.json").exists():
        print("after 15:02 ET: nothing to do"); return 0

    setup_logging(today)
    j = Journal(today)
    stop = asyncio.Event(); loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, stop.set)
    link = Link(a.host, a.port, a.client_id, j)
    deadline = (end_t + pd.Timedelta(minutes=2)).timestamp()
    if not await link.connect(stop, deadline):
        j.log("fatal", why=link.fatal or "Gateway not reachable before 15:02 ET"); return 4 if link.fatal else 8
    ib = link.ib
    try:
        con = await pick_contract(ib, today, j)
    except Exception as e:  # noqa: BLE001
        log.error("contract: %r", e, exc_info=True); j.log("fatal", why=f"contract: {e!r}"); ib.disconnect(); return 6

    atr20, atr_src = await fetch_atr20(ib, con, today, j)

    broker = None
    if a.orders:
        broker, err_code = await setup_broker_and_check_dd(a, ib, con, today, j)
        if err_code:
            return err_code

    ses = Session(today, j, broker, atr20=atr20)
    end_sec = R.END_SEC
    if test_t0 is not None:
        ses.tb.t0 = test_t0
        end_sec = min(R.END_SEC, a.test_minutes * 60)
    if ses.bars_path.exists():
        ses.bars_path.unlink()

    ticker = None

    def subscribe():
        nonlocal ticker
        ticker = ib.reqTickByTickData(con, "AllLast", 0, False)

        def on_upd(t):
            for x in t.tickByTicks:
                ses.on_live_tick(x.time, float(x.price), float(x.size))
        ticker.updateEvent += on_upd

    async def catch_up(from_sec: int):
        ses.live_from = int(max(0, ses.sec_now())) + 1
        await backfill(ib, con, ses.tb, max(from_sec, 0), min(ses.live_from, R.END_SEC), j)

    subscribe()
    if ses.sec_now() > 0:
        ses.late_start = ses.sec_now() > R.dec_sec(0)  # started after 10:00 ET
        await catch_up(0)

    j.log("start", contract=con.localSymbol, conId=con.conId, orders=bool(broker), qty=a.qty, port=a.port,
          client_id=a.client_id, atr20=atr20, atr_src=atr_src, stop_pts=ses.day.stop_pts, late_start=ses.late_start)
    log.info("ready: %s orders=%s qty=%s atr20=%.2f stop_pts=%.2f", con.localSymbol, bool(broker), a.qty, atr20, ses.day.stop_pts)

    code, last_state, last_strad_try = 0, 0.0, 0.0
    time_exit = pd.Timestamp(f"{today} 15:00:00", tz=ET).tz_convert("UTC").strftime("%Y%m%d-%H:%M:%S")

    while True:
        s_now = ses.sec_now()
        if stop.is_set():
            code = 2; j.log("stopped", why="signal"); break
        if link.yield_reason:
            j.log("standdown", why=link.yield_reason); log.error("STANDING DOWN: %s", link.yield_reason)
            if broker and broker.position():
                await broker.flatten("stand down: " + link.yield_reason)
            code = 3; break
        if not ib.isConnected():
            j.log("disconnected"); log.warning("disconnected; reconnecting (IBKR keeps our stop/time-exit OCA orders)")
            gap_from = ses.tb.final_through + 1
            if not await link.connect(stop, deadline):
                code = 9; break
            ses.data_gaps += 1
            subscribe()
            await catch_up(gap_from)
            continue
        if broker and not broker.halted and (ROOT / "KILL").exists():
            broker.halted = "KILL file present"; j.log("halt", why=broker.halted); await broker.flatten(broker.halted)

        # Acquire 09:35 ET SPXW 0DTE ATM Straddle once s_now >= 303 s (09:35:03 ET)
        if ses.day.straddle is None and s_now >= 303 and (time.time() - last_strad_try) >= 2.0:
            last_strad_try = time.time()
            st_val, st_src = R.read_recorded_straddle_0935(today)
            if st_val is None and s_now >= 325 and test_t0 is None:
                st_val, st_src = await fetch_ibkr_straddle_fallback(ib, today, ses.tb.last_price(), j)
            if st_val is not None:
                ses.set_straddle(st_val, st_src or "unknown")
                log.info("09:35 SPXW straddle=%.2f (band=+-%.2f) via %s", st_val, R.BRK_MULT * st_val, st_src)

        # Process due decisions and 15-min VWAP trail checks in strict chronological order
        while True:
            nxt = ses.next_event_due()
            if nxt is None:
                break
            kind, _ = nxt
            if kind == "decide":
                r = ses.decide()
                if r is not None:
                    log.info("SIGNAL %s at %s: %s, straddle %.2f, band +-%.2f, vwap %.2f, stop_pts %.2f",
                             r["time"], r["price"], "LONG" if r["signal"] > 0 else "SHORT",
                             r["straddle"] or 0, r["band"] or 0, r["vwap"] or 0, r["stop_pts"])
                    if broker:
                        t = asyncio.ensure_future(
                            broker.enter(r["signal"], r["stop_pts"], f"G6B {r['time']} band {r['band']}", time_exit)
                        )
                        ses.tasks.append(t)
            else:
                tr_res = ses.check_trail()
                if tr_res is not None and broker and broker.position() != 0:
                    if ses.tasks:
                        await asyncio.gather(*ses.tasks, return_exceptions=True)
                        ses.tasks.clear()
                    if broker.position() != 0:
                        log.info("VWAP TRAIL EXIT at %s: price %s crossed vwap %s", tr_res["time"], tr_res["price"], tr_res["vwap"])
                        await broker.flatten("vwap_trail")

        last = ses.tb.last_price()
        if broker and last and broker.position() and broker.mark_usd(last) <= -a.max_loss and not broker.halted:
            broker.halted = f"loss limit {broker.mark_usd(last):.0f} <= -{a.max_loss:.0f}"
            j.log("halt", why=broker.halted)
            await broker.flatten(broker.halted)

        if time.time() - last_state > 1.0:
            last_state = time.time()
            # Keep completed minutes finalized for live chart & VWAP display
            cur_min_sec = int(max(0, (s_now - GRACE) // 60)) * 60
            if cur_min_sec > ses.tb.final_through + 1:
                ses._take(min(cur_min_sec, R.END_SEC))
            sig = ses.signal or {}
            m_done = max(0, int(ses.day.last_sec // 60))
            cur_vwap = ses.day.vwap_at(m_done) if ses.day.last_sec >= 0 else None
            o930 = ses.day.open_0930
            band = round(R.BRK_MULT * ses.day.straddle, 2) if ses.day.straddle else None
            j.set_state(
                date=today,
                contract=con.localSymbol,
                connected=ib.isConnected(),
                heartbeat=time.time(),
                last=last,
                bars=len(ses.tb.all),
                ticks=ses.tb.n_ticks,
                decisions=ses.next_j,
                total_decisions=R.ND,
                straddle=round(ses.day.straddle, 2) if ses.day.straddle else None,
                straddle_src=ses.straddle_src,
                atr20=atr20,
                stop_pts=ses.day.stop_pts,
                open_0930=o930,
                band=band,
                upper_band=round(o930 + band, 2) if (o930 and band) else None,
                lower_band=round(o930 - band, 2) if (o930 and band) else None,
                vwap=round(cur_vwap, 2) if cur_vwap else None,
                orders=bool(broker),
                ib_errors=link.err,
                signal=({k: sig.get(k) for k in ("time", "signal", "price", "band", "vwap", "stop_pts", "live")} if sig else None),
                missed=ses.missed,
                position=broker.position() if broker else 0,
                entry_px=broker.entry_px if broker else None,
                stop_px=broker.stop_px if broker else None,
                mark_usd=round(broker.mark_usd(last), 2) if broker and last else 0,
                halted=broker.halted if broker else None,
                session_over=False,
            )
        if s_now >= end_sec + END_GRACE:
            break
        await asyncio.sleep(0.25)

    if ses.tasks:
        await asyncio.gather(*ses.tasks, return_exceptions=True)
    ses._take(end_sec)
    if broker and ib.isConnected():
        if broker.position():
            await broker.flatten("15:00 time exit (bot check)")
        else:
            await broker.cancel_mine("session end")
        await asyncio.sleep(2)
    elif broker and broker.position():
        j.log("manual_action", why="ES position open and Gateway not reachable (IBKR 15:00 OCA time-exit should close it)")
    try:
        ib.cancelTickByTickData(con, "AllLast")
    except Exception:  # noqa: BLE001
        pass

    rr = ses.rule_result()
    sig = ses.signal or {}
    row = dict(
        date=today,
        contract=con.localSymbol,
        late_start=ses.late_start,
        data_gaps=ses.data_gaps,
        late_ticks=ses.tb.late_ticks,
        ticks=ses.tb.n_ticks,
        bars=len(ses.tb.all),
        straddle=round(ses.day.straddle, 2) if ses.day.straddle else "",
        straddle_src=ses.straddle_src or "",
        atr20=atr20,
        stop_pts=ses.day.stop_pts,
        open_0930=ses.day.open_0930 or "",
        signal_time=sig.get("time", "")[:5] if sig else "",
        side=sig.get("signal", 0),
        band=sig.get("band", "") if sig else (round(R.BRK_MULT * ses.day.straddle, 2) if ses.day.straddle else ""),
        vwap_at_signal=sig.get("vwap", "") if sig else "",
        missed=ses.missed,
        rule_entry=sig.get("price", ""),
        rule_exit=rr["exit"] if rr else "",
        rule_exit_time=rr["exit_time"] if rr else "",
        rule_pnl_pt=rr["pnl_pt"] if rr else (0 if not sig else ""),
        rule_usd=round(rr["pnl_pt"] * 50, 2) if rr else (0 if not sig else ""),
        orders=bool(broker),
        qty=a.qty if broker else "",
        halted=(broker.halted or "") if broker else "",
        exit_code=code,
    )
    if broker:
        kind, px = broker.classify_exit()
        real = broker.realized_usd()
        comm = broker.commission()
        row.update(
            real_entry=broker.entry_px or "",
            real_exit=px or "",
            real_exit_reason=kind or "",
            real_usd=round(real, 2) if real is not None else "",
            commission=round(comm, 2),
            real_net_usd=round(real - comm, 2) if real is not None else "",
            slip_entry_pt=round((broker.entry_px - sig["price"]) * sig["signal"], 2) if broker.entry_px and sig else "",
        )
        broker.save()
    row["complete"] = bool(code == 0 and not ses.late_start and ses.data_gaps == 0 and ses.day.straddle is not None)
    write_ledger(row)
    j.log("session", **row)
    j.set_state(session_over=True, position=broker.position() if broker and ib.isConnected() else 0)
    log.info("session: %s", row)
    ib.disconnect()
    return code


async def selftest(a) -> int:
    """PAPER plumbing check outside trading hours: buy 1 ES, place OCA (stop + 90s time exit), verify clean exit."""
    if a.port in LIVE_PORTS or os.environ.get(ORDERS_ENV) != "yes":
        print(f"REFUSED: paper port and {ORDERS_ENV}=yes required"); return 5
    from bot.broker import Broker
    today = pd.Timestamp.now(tz=ET).strftime("%Y-%m-%d")
    DIR.mkdir(parents=True, exist_ok=True)
    j = Journal("selftest_" + today)
    stop = asyncio.Event()
    link = Link(a.host, a.port, a.client_id, j)
    if not await link.connect(stop, time.time() + 60):
        print("no gateway"); return 8
    ib = link.ib
    con = await pick_contract(ib, today, j)
    b = Broker(ib, con, j, DIR / "position_selftest.json", today, qty=1, funds_floor=a.funds_floor)
    await b.verify_account()
    if b.position() != 0:
        print("an ESVB position already exists today: refusing"); return 7
    t_exit = pd.Timestamp.now(tz=ET) + pd.Timedelta(seconds=90)
    gat = t_exit.tz_convert("UTC").strftime("%Y%m%d-%H:%M:%S")
    ok = await b.enter(1, 15.0, "selftest", gat)
    print("entered:", ok, "fill", b.entry_px, "| open ESVB orders:", len(b.my_open_trades()))
    for _ in range(150):
        await asyncio.sleep(1)
        if b.position() == 0:
            break
    kind, px = b.classify_exit()
    print("position now", b.position(), "| exit", kind, px, "| P&L $", b.realized_usd())
    if b.position() != 0:
        await b.flatten("selftest cleanup")
    ib.disconnect()
    return 0 if kind == "time" else 1


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=7497)
    p.add_argument("--client-id", type=int, default=61)
    p.add_argument("--orders", action="store_true", help=f"send PAPER orders (also needs {ORDERS_ENV}=yes)")
    p.add_argument("--qty", type=int, default=1, help="ES contracts")
    p.add_argument("--max-loss", type=float, default=2000.0, help="mark-to-market loss that flattens and halts")
    p.add_argument("--max-trial-dd", type=float, default=15000.0, help="cumulative forward paper drawdown that halts the trial")
    p.add_argument("--funds-floor", type=float, default=100_000.0, help="AvailableFunds that must remain for other bots")
    p.add_argument("--selftest", action="store_true", help="paper round trip to check OCA time exit (outside window)")
    p.add_argument("--test-start", help="SHADOW dry run: treat this ET clock time (HH:MM[:SS]) as 09:30; output in live_out/test/")
    p.add_argument("--test-minutes", type=int, default=330, help="dry run length in minutes (max 330)")
    a = p.parse_args()
    sys.exit(asyncio.run(selftest(a) if a.selftest else amain(a)))


if __name__ == "__main__":
    main()
