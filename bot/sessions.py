"""Sessions the bot trades: NYSE trading days (the research library has no NYSE-holiday sessions, so the bot skips
them too, even though CME ES trades on some of them). Half days (day after Thanksgiving, 24 Dec) close at 13:00,
after the 09:30-11:10 window, so they are traded, as in the library. Extend the list each year."""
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
KNOWN_THROUGH = 2027


def is_trading_day(day: str | date) -> tuple[bool, str]:
    d = date.fromisoformat(day) if isinstance(day, str) else day
    if d.weekday() >= 5:
        return False, "weekend"
    if d.isoformat() in NYSE_HOLIDAYS:
        return False, "NYSE holiday"
    if d.year > KNOWN_THROUGH:
        return False, f"holiday list in bot/calendar.py only covers up to {KNOWN_THROUGH}: extend it"
    return True, ""
