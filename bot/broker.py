"""PAPER broker for the ES battle bot. Guest on the shared paper account (other bots have priority):
- every order carries orderRef 'ESVB'; only our own orders and fills are ever read or touched; never reqGlobalCancel;
- our position = signed sum of today's fills of ESVB orders on our contract (survives a restart: IBKR returns
  today's executions on connect), cross-checked against position.json;
- entry = market order; once filled, ONE OCA group placed at IBKR: stop (entry -/+ 6), target (entry +/- 12) and a
  market order that only becomes active at 11:10:00 ET (goodAfterTime). Whichever fills first cancels the others,
  so the position is protected and closed on time even if this process dies;
- entries refused unless the paper account keeps at least `funds_floor` of AvailableFunds after the initial
  margin of the order (what-if) - the other bots' room. Exits are never refused.
"""
from __future__ import annotations
import asyncio
import json
import logging
from pathlib import Path

log = logging.getLogger("esvb.broker")
REF = "ESVB"
DONE = ("Filled", "Cancelled", "ApiCancelled", "Inactive")
TICK = 0.25


def rtick(x: float) -> float:
    return round(round(x / TICK) * TICK, 2)


class Broker:
    def __init__(self, ib, contract, journal, state_path: Path, date: str, qty: int = 1, funds_floor: float = 100_000.0):
        self.ib, self.con, self.j, self.path, self.date = ib, contract, journal, Path(state_path), date
        self.qty, self.floor = qty, funds_floor
        self.account = None
        self.halted: str | None = None
        self.entry_px: float | None = None
        self.exit_px: float | None = None
        self.exit_reason: str | None = None
        self.oca: str | None = None
        self.lock = asyncio.Lock()

    def _log(self, t, **kw):
        if self.j:
            self.j.log(t, **kw)

    # ------------------------------------------------------------------ startup
    async def verify_account(self):
        accts = list(self.ib.managedAccounts())
        if not accts or not all(a.startswith(("DU", "DF", "DI")) for a in accts):
            raise RuntimeError(f"accounts {accts} do not look like paper accounts - REFUSING to send orders")
        self.account = accts[0]
        self._log("account", accounts=accts, paper=True)

    def _today(self, f) -> bool:
        import pandas as pd
        t = pd.Timestamp(f.execution.time)
        t = t.tz_localize("UTC") if t.tzinfo is None else t
        return t.tz_convert("America/New_York").strftime("%Y-%m-%d") == self.date

    def my_fills(self):
        fs = [f for f in self.ib.fills() if f.contract.conId == self.con.conId and (f.execution.orderRef or "") == REF and self._today(f)]
        return sorted(fs, key=lambda f: f.execution.time)

    def position(self) -> int:
        pos = 0
        for f in self.my_fills():
            pos += int(f.execution.shares) * (1 if f.execution.side == "BOT" else -1)
        return pos

    def my_open_trades(self):
        return [t for t in self.ib.openTrades() if (t.order.orderRef or "") == REF]

    def broker_position(self):
        """IBKR's position on our contract (all clients). Only for a cross-check log line: no other bot trades ES."""
        return int(sum(p.position for p in self.ib.positions() if p.contract.conId == self.con.conId))

    def save(self, **extra):
        st = dict(date=self.date, conId=self.con.conId, localSymbol=self.con.localSymbol, position=self.position(),
                  entry_px=self.entry_px, oca=self.oca, **extra)
        tmp = self.path.with_suffix(".tmp"); tmp.write_text(json.dumps(st)); tmp.replace(self.path)

    def load_saved(self) -> dict:
        try:
            return json.loads(self.path.read_text()) if self.path.exists() else {}
        except Exception:  # noqa: BLE001
            return {}

    # ------------------------------------------------------------------ checks
    async def funds_ok(self, action: str):
        from ib_async import MarketOrder
        try:
            vals = await asyncio.wait_for(self.ib.accountSummaryAsync(self.account or ""), 15)
            af = [float(v.value) for v in vals if v.tag == "AvailableFunds" and v.currency in ("USD", "BASE", "")]
            if not af:
                return False, "AvailableFunds not reported"
            st = await asyncio.wait_for(self.ib.whatIfOrderAsync(self.con, MarketOrder(action, self.qty, tif="DAY")), 15)
            im = float(st.initMarginChange) if st and st.initMarginChange not in ("", None) and float(st.initMarginChange) < 1e9 else None
            if im is None:
                return False, "what-if margin not reported"
            left = af[0] - im
            return left >= self.floor, f"available {af[0]:,.0f}, initial margin {im:,.0f}, left {left:,.0f}, floor {self.floor:,.0f}"
        except Exception as e:  # noqa: BLE001
            return False, f"funds check failed: {e!r}"

    # ------------------------------------------------------------------ orders
    async def _wait(self, tr, secs: float):
        for _ in range(int(secs / 0.25)):
            if tr.orderStatus.status in DONE:
                return
            await asyncio.sleep(0.25)

    async def enter(self, side: int, why: str, time_exit: str) -> bool:
        """Market entry, then the OCA exit group. time_exit in IBKR's UTC form 'yyyymmdd-hh:mm:ss'
        (the 'yyyymmdd hh:mm:ss US/Eastern' form was rejected by the paper server with Error 337, 2026-12-02)."""
        from ib_async import MarketOrder, StopOrder, LimitOrder
        async with self.lock:
            if self.halted:
                self._log("order_skipped", why=f"halted: {self.halted}"); return False
            if self.position() != 0:
                self._log("order_skipped", why=f"already holding {self.position()}"); return False
            action = "BUY" if side > 0 else "SELL"
            ok, msg = await self.funds_ok(action)
            self._log("funds", ok=ok, msg=msg)
            if not ok:
                self._log("order_skipped", why=f"funds: {msg}"); return False
            o = MarketOrder(action, self.qty, tif="DAY", orderRef=REF)
            self._log("order", action=action, qty=self.qty, kind="entry", why=why)
            tr = self.ib.placeOrder(self.con, o)
            await self._wait(tr, 20)
            if tr.orderStatus.status != "Filled":
                try:
                    self.ib.cancelOrder(o)
                except Exception as e:  # noqa: BLE001
                    log.warning("cancel failed %r", e)
                await self._wait(tr, 5)
            filled = int(tr.orderStatus.filled or 0)
            self.entry_px = float(tr.orderStatus.avgFillPrice or 0) or None
            self._log("fill", kind="entry", action=action, filled=filled, wanted=self.qty, avg=self.entry_px, status=tr.orderStatus.status)
            if filled == 0:
                self.save(); return False
            # exit group, sized to what actually filled
            from bot.rule import STOP, TARGET
            ex = "SELL" if side > 0 else "BUY"
            self.oca = f"ESVB-{self.date}-{tr.order.orderId}"
            stop_px, tgt_px = rtick(self.entry_px - side * STOP), rtick(self.entry_px + side * TARGET)
            kids = [("stop", StopOrder(ex, filled, stop_px)), ("target", LimitOrder(ex, filled, tgt_px)),
                    ("time", MarketOrder(ex, filled))]
            kids[2][1].goodAfterTime = time_exit
            for name, k in kids:
                k.ocaGroup, k.ocaType, k.orderRef, k.tif, k.outsideRth = self.oca, 1, REF, "DAY", True
                self.ib.placeOrder(self.con, k)
            self._log("bracket", oca=self.oca, stop=stop_px, target=tgt_px, time_exit=time_exit, qty=filled)
            self.save(stop=stop_px, target=tgt_px)
            return True

    def classify_exit(self):
        """Which of our exit orders filled (stop / target / time / manual) and at what average price."""
        ex = [f for f in self.my_fills() if self.entry_px is not None]
        if len(ex) < 2:
            return None, None
        last = ex[-1]
        o = next((t.order for t in self.ib.trades() if t.order.orderId == last.execution.orderId), None)
        kind = {"STP": "stop", "LMT": "target", "MKT": "time"}.get(getattr(o, "orderType", ""), "exit")
        if o is not None and o.orderType == "MKT" and not o.goodAfterTime:
            kind = "flatten"
        return kind, float(last.execution.avgPrice or last.execution.price)

    async def cancel_mine(self, why: str):
        for t in self.my_open_trades():
            if t.contract.conId == self.con.conId:
                try:
                    self.ib.cancelOrder(t.order)
                    self._log("cancel", orderId=t.order.orderId, order_type=t.order.orderType, why=why)
                except Exception as e:  # noqa: BLE001
                    log.warning("cancel failed %r", e)
        for _ in range(20):
            if not [t for t in self.my_open_trades() if t.contract.conId == self.con.conId]:
                break
            await asyncio.sleep(0.25)

    async def flatten(self, why: str) -> bool:
        from ib_async import MarketOrder
        async with self.lock:
            await self.cancel_mine(why)
            pos = self.position()
            if pos == 0:
                return True
            for attempt in range(2):
                o = MarketOrder("SELL" if pos > 0 else "BUY", abs(pos), tif="DAY", orderRef=REF)
                self._log("order", action=o.action, qty=abs(pos), kind="flatten", why=why, attempt=attempt + 1)
                tr = self.ib.placeOrder(self.con, o)
                await self._wait(tr, 20)
                self._log("fill", kind="flatten", filled=int(tr.orderStatus.filled or 0), avg=tr.orderStatus.avgFillPrice,
                          status=tr.orderStatus.status)
                pos = self.position()
                if pos == 0:
                    self.save(); return True
            self.save()
            self._log("manual_action", why=f"could not flatten {pos} ES ({why})")
            log.error("MANUAL ACTION REQUIRED: %s ES still open (%s)", pos, why)
            return False

    def commission(self) -> float:
        tot = 0.0
        for f in self.my_fills():
            c = getattr(f.commissionReport, "commission", 0.0) if f.commissionReport else 0.0
            if c and c < 1e6:
                tot += float(c)
        return tot

    def realized_usd(self, mult: float = 50.0) -> float | None:
        """Cash P&L of today's ESVB fills when flat (before commission)."""
        if self.position() != 0:
            return None
        cash = 0.0
        for f in self.my_fills():
            sgn = -1 if f.execution.side == "BOT" else 1
            cash += sgn * float(f.execution.shares) * float(f.execution.price) * mult
        return cash

    def mark_usd(self, last: float, mult: float = 50.0) -> float:
        cash = 0.0
        for f in self.my_fills():
            sgn = -1 if f.execution.side == "BOT" else 1
            cash += sgn * float(f.execution.shares) * float(f.execution.price) * mult
        return cash + self.position() * last * mult
