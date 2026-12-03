"""Sessions the G6B bot trades: full NYSE trading days only.
NYSE holidays AND 13:00 ET early-close half-days (day after Thanksgiving, Jul 3, Dec 24) are skipped so the
15:00 ET time-exit window never lands on a closed equity/options market. Extend each year."""
from __future__ import annotations
from datetime import date

NYSE_HOLIDAYS = {
    # 2026
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07",
    "2026-11-26", "2026-12-25",
    # 2027
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06",
    "2027-11-25", "2027-12-24",
}

NYSE_EARLY_CLOSES = {
    # 2026
    "2026-11-27", "2026-12-24",
    # 2027
    "2027-11-26",
}

KNOWN_THROUGH = 2027


def is_trading_day(day: str | date) -> tuple[bool, str]:
    d = date.fromisoformat(day) if isinstance(day, str) else day
    if d.weekday() >= 5:
        return False, "weekend"
    iso = d.isoformat()
    if iso in NYSE_HOLIDAYS:
        return False, "NYSE holiday"
    if iso in NYSE_EARLY_CLOSES:
        return False, "NYSE 13:00 early-close half-day (skipped for 15:00 ET bot)"
    if d.year > KNOWN_THROUGH:
        return False, f"holiday list in bot/sessions.py only covers up to {KNOWN_THROUGH}: extend it"
    return True, ""
