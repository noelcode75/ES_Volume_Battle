"""ES battle bot: version B with the look-ahead removed (bot/rule.py), on the IBKR PAPER account.

    .venv/bin/python -m bot.run                         # shadow: decisions and rule P&L, no orders
    ESVB_ALLOW_PAPER_ORDERS=yes .venv/bin/python -m bot.run --orders      # PAPER orders, 1 ES

Timeline (ET): start any time before 11:10 (systemd timer 09:20). Live tick-by-tick ES trades -> 1-second bars.
Decisions every 5 min 09:45..11:05 (the first that can fire is 10:05), each made 1.5 s after its time from the
bars before it. First signal of the day only: follow the 30-min move, 1 ES, stop 6 / target 12 / time exit
11:10:00 as one OCA group at IBKR. A decision already past when the bot gets to it (late start, reconnect) is
replayed and logged but never traded; if it was the day's signal, the day is "missed".
Contract: of the two nearest ES futures, the one with more volume in the previous session (Databento ES.v.0 rule).
Safety: paper port 7497 and paper account only; clientId 61; orderRef ESVB; own orders only; funds floor;
KILL file in the repo root flattens and halts; Error 101/10197 -> flatten and stand down (exit 3).
Output: live_out/{<date>.jsonl, bars_<date>.csv, ledger.csv, state.json, position.json, troubleshoot_<date>.log}
"""
from __future__ import annotations
import argparse
import asyncio
import csv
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
GRACE = 1.5            # seconds after a decision time before the bars before it are final
LIVE_WINDOW = 30       # a decision computed later than this after its time is a replay (never traded)
END_GRACE = 15         # the bot's own 11:10 check runs at 11:10:15 (IBKR's time-exit order fires at 11:10:00)
BENIGN = {2103, 2104, 2106, 2107, 2108, 2119, 2158}
CONNECTIVITY = {1100, 1101, 1102, 1300}
LEDGER_COLS = ["date", "contract", "complete", "late_start", "data_gaps", "late_ticks", "ticks", "bars", "signal_time", "side",
               "score", "level", "missed", "rule_entry", "rule_exit", "rule_exit_time", "rule_pnl_pt", "rule_usd", "orders",
               "qty", "real_entry", "real_exit", "real_exit_reason", "real_usd", "commission", "real_net_usd", "slip_entry_pt",
               "halted", "exit_code", "db_signal_time", "db_side", "db_pnl_pt", "db_usd", "db_same_trade", "db_vol_ratio",
               "db_close_match_pct"]


# --------------------------------------------------------------------------- small helpers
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
        tmp = self.state_path.with_suffix(".tmp"); tmp.write_text(json.dumps(self.state, default=str)); tmp.replace(self.state_path)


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
        w = csv.DictWriter(f, fieldnames=LEDGER_COLS, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    tmp.replace(path)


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
    """Of the two nearest ES futures, the one with the larger volume in the last session before today."""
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
        await asyncio.sleep(0.5)
    best = max(futs, key=lambda c: (vols.get(c.localSymbol, 0.0), -int(c.lastTradeDateOrContractMonth)))
    j.log("contract", chosen=best.localSymbol, conId=best.conId, prev_volume=vols)
    return best


async def backfill(ib, con, tb: TickBars, from_sec: int, to_sec: int, j: Journal) -> int:
    """IBKR historical trade ticks for [from_sec, to_sec), whole seconds only, paged 1,000 at a time."""
    if to_sec <= from_sec:
        return 0
    cur = tb.t0 + pd.Timedelta(seconds=from_sec); end = tb.t0 + pd.Timedelta(seconds=to_sec)
    n = 0
    while cur < end:
        tk = None
        for attempt in range(3):
            try:
                tk = await ib.reqHistoricalTicksAsync(con, cur.tz_convert("UTC").to_pydatetime(), None, 1000, "TRADES", useRth=False)
                break
            except Exception as e:  # noqa: BLE001
                log.warning("historical ticks failed (%d): %r", attempt + 1, e); await asyncio.sleep(5 * (attempt + 1))
        if not tk:
            break
        ts = [pd.Timestamp(x.time) for x in tk]
        last = ts[-1].floor("s")
        if last <= cur:
            last = cur + pd.Timedelta(seconds=1)
        for t, x in zip(ts, tk):
            if t < last and t < end:
                tb.add_tick(t, float(x.price), float(x.size)); n += 1
        cur = last.tz_convert(ET)
        await asyncio.sleep(0.25)
    j.log("backfill", from_sec=from_sec, to_sec=to_sec, ticks=n)
    return n


async def close_stale(ib, saved: dict, j: Journal):
    """Close at most the saved quantity, in the saved direction, of an earlier day's position that IBKR still shows."""
    from ib_async import Future, MarketOrder
    from bot.broker import REF
    old = Future(conId=int(saved["conId"])); await ib.qualifyContractsAsync(old)
    ibpos = int(sum(p.position for p in ib.positions() if p.contract.conId == old.conId))
    want = int(saved["position"])
    j.log("stale_position", saved=saved, ib_position=ibpos)
    if ibpos == 0 or np.sign(ibpos) != np.sign(want):
        j.log("stale_position_gone", why="IBKR shows no matching position"); return
    q = min(abs(ibpos), abs(want))
    tr = ib.placeOrder(old, MarketOrder("SELL" if want > 0 else "BUY", q, tif="DAY", orderRef=REF))
    for _ in range(80):
        if tr.orderStatus.status in ("Filled", "Cancelled", "ApiCancelled", "Inactive"):
            break
        await asyncio.sleep(0.25)
    j.log("fill", kind="stale_close", filled=tr.orderStatus.filled, avg=tr.orderStatus.avgFillPrice, status=tr.orderStatus.status)
    if tr.orderStatus.status != "Filled":
        j.log("manual_action", why=f"stale ES position {want} on {saved.get('localSymbol')} not closed")


# --------------------------------------------------------------------------- the session
class Session:
    def __init__(self, today: str, j: Journal, broker=None, now=None):
        self.today, self.j, self.broker = today, j, broker
        self.tb = TickBars(today)
        self.day = R.Day("sofar")
        self.now = now or (lambda: pd.Timestamp.now(tz=ET))
        self.next_j = 0
        self.signal: dict | None = None     # the rule's trade of the day (first signal)
        self.missed = False
        self.late_start = False
        self.data_gaps = 0
        self.live_from = 0                  # live ticks for seconds before this are ignored (historical covers them)
        self.bars_path = DIR / f"bars_{today}.csv"
        self.tasks: list = []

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
            self.day.add(s, h, l, c, v)

    def due(self) -> bool:
        return self.next_j < R.ND and self.sec_now() >= R.dec_sec(self.next_j) + GRACE

    def decide(self) -> dict | None:
        """Make the next decision. Returns the decision when it is a LIVE signal to trade now."""
        j = self.next_j; self.next_j += 1
        s_t = R.dec_sec(j)
        self._take(s_t)
        r = self.day.decide(j)
        live = self.sec_now() - s_t <= LIVE_WINDOW
        first = bool(r["signal"]) and self.signal is None          # the rule trades only its first signal
        if first:
            self.signal = dict(r, live=live)
            self.missed = not live
        self.j.log("decision", **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()}, live=live,
                   day_signal=first, acted=first and live, missed=first and not live)
        return r if first and live else None

    def rule_result(self) -> dict | None:
        """The rule's simulated result on the bot's own bars (11:10 exit on the last bar before 11:10)."""
        if not self.signal:
            return None
        b = [x for x in self.tb.all if x[0] >= R.dec_sec(self.signal["j"])]
        if not b:
            return None
        _, _, h, l, c, _ = map(np.array, zip(*b))
        res = R.simulate(self.signal["signal"], self.signal["price"], h, l, c)
        return dict(res, exit_time=R.clock(b[res["at"]][0]), pnl_pt=round(res["gross"] - R.COST, 4))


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
    end_t = now0.normalize() + pd.Timedelta(hours=11, minutes=10, seconds=END_GRACE)
    if test_t0 is not None:
        end_t = test_t0 + pd.Timedelta(seconds=min(R.END_SEC, a.test_minutes * 60) + END_GRACE)
    if now0 >= end_t + pd.Timedelta(minutes=2) and not (DIR / "position.json").exists():
        print("after 11:12 ET: nothing to do"); return 0
    setup_logging(today)
    j = Journal(today)
    stop = asyncio.Event(); loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, stop.set)
    link = Link(a.host, a.port, a.client_id, j)
    deadline = (end_t + pd.Timedelta(minutes=2)).timestamp()
    if not await link.connect(stop, deadline):
        j.log("fatal", why=link.fatal or "Gateway not reachable before 11:12 ET"); return 4 if link.fatal else 8
    ib = link.ib
    try:
        con = await pick_contract(ib, today, j)
    except Exception as e:  # noqa: BLE001
        log.error("contract: %r", e, exc_info=True); j.log("fatal", why=f"contract: {e!r}"); ib.disconnect(); return 6
    broker = None
    if a.orders:
        from bot.broker import Broker
        broker = Broker(ib, con, j, DIR / "position.json", today, qty=a.qty, funds_floor=a.funds_floor)
        try:
            await broker.verify_account()
        except Exception as e:  # noqa: BLE001
            j.log("fatal", why=f"broker: {e!r}"); ib.disconnect(); return 7
        saved = broker.load_saved()
        if saved.get("position") and saved.get("date") != today:
            await close_stale(ib, saved, j)               # an earlier day's ES left open: close it now
        pos = broker.position()
        if pos:
            broker.entry_px = saved.get("entry_px"); broker.oca = saved.get("oca")
            j.log("adopted", position=pos, entry_px=broker.entry_px, broker_position=broker.broker_position())
    ses = Session(today, j, broker)
    end_sec = R.END_SEC
    if test_t0 is not None:
        ses.tb.t0 = test_t0
        end_sec = min(R.END_SEC, a.test_minutes * 60)
    if ses.bars_path.exists():
        ses.bars_path.unlink()                        # rebuilt below (our own log file, not a dataset)

    ticker = None

    def subscribe():
        nonlocal ticker
        ticker = ib.reqTickByTickData(con, "AllLast", 0, False)

        def on_upd(t):
            for x in t.tickByTicks:
                ses.on_live_tick(x.time, float(x.price), float(x.size))
        ticker.updateEvent += on_upd

    async def catch_up(from_sec: int):
        """Live ticks only count from the next whole second; history fills everything before that."""
        ses.live_from = int(max(0, ses.sec_now())) + 1
        await backfill(ib, con, ses.tb, max(from_sec, 0), min(ses.live_from, 6000), j)

    subscribe()
    if ses.sec_now() > 0:
        ses.late_start = ses.sec_now() > R.dec_sec(3)   # 10:00: the first decision that can see a full window
        await catch_up(0)
    j.log("start", contract=con.localSymbol, conId=con.conId, orders=bool(broker), qty=a.qty, port=a.port, client_id=a.client_id,
          late_start=ses.late_start)
    log.info("ready: %s orders=%s qty=%s", con.localSymbol, bool(broker), a.qty)

    code, last_state = 0, 0.0
    time_exit = pd.Timestamp(f"{today} 11:10:00", tz=ET).tz_convert("UTC").strftime("%Y%m%d-%H:%M:%S")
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
            j.log("disconnected"); log.warning("disconnected; reconnecting (IBKR keeps our stop/target/time-exit orders)")
            gap_from = ses.tb.final_through + 1
            if not await link.connect(stop, deadline):
                code = 9; break
            ses.data_gaps += 1
            subscribe()
            await catch_up(gap_from)
            continue
        if broker and not broker.halted and (ROOT / "KILL").exists():
            broker.halted = "KILL file present"; j.log("halt", why=broker.halted); await broker.flatten(broker.halted)
        while ses.due():
            r = ses.decide()
            if r is not None:
                log.info("SIGNAL %s at %s: %s, score %.2f, level %.1f", r["time"], r["price"], "LONG" if r["signal"] > 0 else "SHORT",
                         r["score"], r["level"])
                if broker:
                    t = asyncio.ensure_future(broker.enter(r["signal"], f"decision {r['time']} score {r['score']:.2f}", time_exit))
                    ses.tasks.append(t)
        last = ses.tb.last_price()
        if broker and last and broker.position() and broker.mark_usd(last) <= -a.max_loss and not broker.halted:
            broker.halted = f"loss limit {broker.mark_usd(last):.0f} <= -{a.max_loss:.0f}"; j.log("halt", why=broker.halted)
            await broker.flatten(broker.halted)
        if time.time() - last_state > 1.0:
            last_state = time.time()
            sig = ses.signal or {}
            j.set_state(date=today, contract=con.localSymbol, connected=ib.isConnected(), heartbeat=time.time(), last=last,
                        bars=len(ses.tb.all), ticks=ses.tb.n_ticks, decisions=ses.next_j, orders=bool(broker), ib_errors=link.err,
                        signal=({k: sig.get(k) for k in ("time", "signal", "price", "score", "level", "live")} if sig else None),
                        missed=ses.missed, position=broker.position() if broker else 0, entry_px=broker.entry_px if broker else None,
                        mark_usd=round(broker.mark_usd(last), 2) if broker and last else 0, halted=broker.halted if broker else None,
                        session_over=False)
        if s_now >= end_sec + END_GRACE:
            break
        await asyncio.sleep(0.25)

    if ses.tasks:
        await asyncio.gather(*ses.tasks, return_exceptions=True)
    ses._take(end_sec)
    if broker and ib.isConnected():
        if broker.position():
            await broker.flatten("11:10 time exit (bot check)")
        else:
            await broker.cancel_mine("session end")
        await asyncio.sleep(2)                      # commission reports
    elif broker and broker.position():
        j.log("manual_action", why="ES position open and the Gateway is not reachable (IBKR time-exit order should close it)")
    try:
        ib.cancelTickByTickData(con, "AllLast")
    except Exception:  # noqa: BLE001
        pass
    rr = ses.rule_result()
    sig = ses.signal or {}
    row = dict(date=today, contract=con.localSymbol, late_start=ses.late_start, data_gaps=ses.data_gaps, late_ticks=ses.tb.late_ticks,
               ticks=ses.tb.n_ticks, bars=len(ses.tb.all), signal_time=sig.get("time", "")[:5] if sig else "",
               side=sig.get("signal", 0), score=round(sig["score"], 3) if sig else "", level=sig.get("level", ""), missed=ses.missed,
               rule_entry=sig.get("price", ""), rule_exit=rr["exit"] if rr else "", rule_exit_time=rr["exit_time"] if rr else "",
               rule_pnl_pt=rr["pnl_pt"] if rr else (0 if not sig else ""), rule_usd=round(rr["pnl_pt"] * 50, 2) if rr else (0 if not sig else ""),
               orders=bool(broker), qty=a.qty if broker else "", halted=(broker.halted or "") if broker else "", exit_code=code)
    if broker:
        kind, px = broker.classify_exit()
        real = broker.realized_usd()
        comm = broker.commission()
        row.update(real_entry=broker.entry_px or "", real_exit=px or "", real_exit_reason=kind or "",
                   real_usd=round(real, 2) if real is not None else "", commission=round(comm, 2),
                   real_net_usd=round(real - comm, 2) if real is not None else "",
                   slip_entry_pt=round((broker.entry_px - sig["price"]) * sig["signal"], 2) if broker.entry_px and sig else "")
        broker.save()
    row["complete"] = bool(code == 0 and not ses.late_start and ses.data_gaps == 0)
    write_ledger(row)
    j.log("session", **row)
    j.set_state(session_over=True, position=broker.position() if broker and ib.isConnected() else 0)
    log.info("session: %s", row)
    ib.disconnect()
    return code


async def selftest(a) -> int:
    """PAPER plumbing check outside the window: buy 1 ES, place the real OCA exit group with the time exit 90 s
    ahead, and confirm IBKR's time exit closes it. Owner-authorised paper trading; run only when no bot window is open."""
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
    print("contract", con.localSymbol, "| time exit at", gat)
    ok = await b.enter(1, "selftest", gat)
    print("entered:", ok, "fill", b.entry_px, "| open ESVB orders:", [(t.order.orderType, t.order.auxPrice or t.order.lmtPrice, t.orderStatus.status) for t in b.my_open_trades()])
    for _ in range(150):
        await asyncio.sleep(1)
        if b.position() == 0:
            break
    kind, px = b.classify_exit()
    print("position now", b.position(), "| exit", kind, px, "| open ESVB orders left:", len(b.my_open_trades()),
          "| P&L $", b.realized_usd(), "commission", round(b.commission(), 2))
    if b.position() != 0:
        print("time exit did not fire: flattening"); await b.flatten("selftest cleanup")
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
    p.add_argument("--funds-floor", type=float, default=100_000.0, help="AvailableFunds that must remain for the other bots")
    p.add_argument("--selftest", action="store_true", help="paper round trip to check the OCA time exit (outside the window)")
    p.add_argument("--test-start", help="SHADOW dry run: treat this ET clock time (HH:MM[:SS]) as 09:30; output in live_out/test/")
    p.add_argument("--test-minutes", type=int, default=100, help="dry run length in minutes (max 100)")
    a = p.parse_args()
    sys.exit(asyncio.run(selftest(a) if a.selftest else amain(a)))


if __name__ == "__main__":
    main()
