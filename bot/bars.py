"""1-second OHLCV bars from IBKR tick-by-tick trades, the way Databento's ohlcv-1s is built (one bar per second
that has trades; verified 2026-12-02: same volume and highs/lows second by second over a 3-minute sample).
A second is final once the wall clock is past it by `grace` seconds; ticks that arrive for a final second are
counted (late_ticks) and dropped, so decisions never change after they are made."""
from __future__ import annotations
import pandas as pd

ET = "America/New_York"


class TickBars:
    def __init__(self, day: str):
        self.t0 = pd.Timestamp(f"{day} 09:30:00", tz=ET)
        self.open: dict[int, list] = {}          # sec -> [o, h, l, c, v]
        self.final_through = -1                  # every sec <= this is final
        self.done: list[tuple] = []              # final bars (sec, o, h, l, c, v), in order, not yet taken
        self.all: list[tuple] = []
        self.late_ticks = 0
        self.n_ticks = 0

    def sec_of(self, t) -> int:
        ts = pd.Timestamp(t)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
        return int((ts - self.t0).total_seconds() // 1)

    def add_tick(self, t, price: float, size: float) -> None:
        s = self.sec_of(t)
        if s < 0 or s >= 6000:
            return
        if s <= self.final_through:
            self.late_ticks += 1
            return
        self.n_ticks += 1
        b = self.open.get(s)
        if b is None:
            self.open[s] = [price, price, price, price, float(size)]
        else:
            b[1] = max(b[1], price); b[2] = min(b[2], price); b[3] = price; b[4] += float(size)

    def finalize_before(self, sec: int) -> list[tuple]:
        """Make every second < sec final and return the newly final bars in order."""
        out = []
        for s in sorted(k for k in self.open if k < sec):
            o, h, l, c, v = self.open.pop(s)
            out.append((s, o, h, l, c, v))
        self.final_through = max(self.final_through, sec - 1)
        self.all.extend(out)
        return out

    def last_price(self):
        if self.open:
            return self.open[max(self.open)][3]
        return self.all[-1][4] if self.all else None
