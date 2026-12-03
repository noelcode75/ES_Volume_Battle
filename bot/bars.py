"""1-second OHLCV bars from IBKR tick-by-tick trades (09:30:00 .. 15:00:00 ET, END_SEC = 19,800).
A second is final once the wall clock is past it by `grace` seconds; late ticks for already-finalized
seconds are counted (`late_ticks`) and ignored so past 1-minute bars and decisions are immutable."""
from __future__ import annotations

import pandas as pd

ET = "America/New_York"
DEFAULT_END_SEC = 19800  # 09:30:00 .. 15:00:00 ET (330 minutes)


class TickBars:
    def __init__(self, day: str, end_sec: int = DEFAULT_END_SEC):
        self.t0 = pd.Timestamp(f"{day} 09:30:00", tz=ET)
        self.end_sec = int(end_sec)
        self.open: dict[int, list] = {}          # sec -> [o, h, l, c, v]
        self.final_through = -1                  # every sec <= this is final
        self.all: list[tuple] = []               # finalized (sec, o, h, l, c, v) in chronological order
        self.late_ticks = 0
        self.n_ticks = 0

    def sec_of(self, t) -> int:
        ts = pd.Timestamp(t)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
        return int((ts - self.t0).total_seconds() // 1)

    def add_tick(self, t, price: float, size: float) -> None:
        s = self.sec_of(t)
        if s < 0 or s >= self.end_sec:
            return
        if s <= self.final_through:
            self.late_ticks += 1
            return
        self.n_ticks += 1
        b = self.open.get(s)
        if b is None:
            self.open[s] = [float(price), float(price), float(price), float(price), float(size)]
        else:
            if price > b[1]:
                b[1] = float(price)
            if price < b[2]:
                b[2] = float(price)
            b[3] = float(price)
            b[4] += float(size)

    def add_backfill_bar(self, sec: int, o: float, h: float, l: float, c: float, v: float) -> None:
        """Insert a historical 1s (or 1m-representative) OHLCV bar before `sec` is finalized."""
        s = int(sec)
        if s < 0 or s >= self.end_sec or s <= self.final_through:
            return
        b = self.open.get(s)
        if b is None:
            self.open[s] = [float(o), float(h), float(l), float(c), float(v)]
        else:
            b[1] = max(b[1], float(h))
            b[2] = min(b[2], float(l))
            b[3] = float(c)
            b[4] += float(v)

    def finalize_before(self, sec: int) -> list[tuple]:
        """Mark every second < sec final and return newly finalized (sec, o, h, l, c, v) tuples in order."""
        out = []
        for s in sorted(k for k in self.open if k < sec):
            o, h, l, c, v = self.open.pop(s)
            out.append((s, o, h, l, c, v))
        self.final_through = max(self.final_through, int(sec) - 1)
        self.all.extend(out)
        return out

    def last_price(self) -> float | None:
        if self.open:
            return self.open[max(self.open)][3]
        return self.all[-1][4] if self.all else None
