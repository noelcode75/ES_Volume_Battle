"""The live code path (ticks -> TickBars -> Session decisions on a clock) must take exactly the trade the offline
backtest (bot.rule.run_day, edges = range so far) takes. Run: .venv/bin/python -m pytest -q tests"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import rule as R                      # noqa: E402
from bot import run as RUN                     # noqa: E402
from bot.backtest import load, ES              # noqa: E402
from bot.bars import TickBars                  # noqa: E402
from bot.sessions import is_trading_day        # noqa: E402

FILES = sorted(glob.glob(ES + "/*.csv.gz"))[::75]       # ~20 library sessions across 2020-26


class Clock:
    def __init__(self, t0):
        self.t = t0

    def __call__(self):
        return self.t


def feed_bars(ses, sec, hi, lo, cl, vol, upto):
    for s, h, l, c, v in zip(sec, hi, lo, cl, vol):
        if s >= upto:
            break
        t = ses.tb.t0 + pd.Timedelta(seconds=int(s))
        # three ticks rebuild high, low, close and volume exactly (the rule does not use the open)
        ses.on_live_tick(t, float(h), float(v))
        ses.on_live_tick(t, float(l), 0.0)
        ses.on_live_tick(t, float(c), 0.0)


@pytest.mark.parametrize("path", FILES)
def test_live_path_matches_backtest(path, tmp_path, monkeypatch):
    monkeypatch.setattr(RUN, "DIR", tmp_path)
    sec, hi, lo, cl, vol = load(path)
    if len(cl) < 3000:
        pytest.skip("short session (excluded by the test too)")
    day = "{}-{}-{}".format(*(os.path.basename(path)[i:j] for i, j in ((0, 4), (4, 6), (6, 8))))
    t0 = pd.Timestamp(day + " 09:30", tz=RUN.ET)
    clk = Clock(t0)
    ses = RUN.Session(day, RUN.Journal(day, tmp_path), None, now=clk)
    fed = 0
    live_signal = None
    for j in range(R.ND):
        s_t = R.dec_sec(j)
        k = np.searchsorted(sec, s_t)
        feed_bars(ses, sec[fed:k], hi[fed:k], lo[fed:k], cl[fed:k], vol[fed:k], s_t)
        fed = k
        clk.t = t0 + pd.Timedelta(seconds=s_t + RUN.GRACE)
        while ses.due():
            r = ses.decide()
            if r and live_signal is None:
                live_signal = r
    feed_bars(ses, sec[fed:], hi[fed:], lo[fed:], cl[fed:], vol[fed:], R.END_SEC)
    ses._take(R.END_SEC)
    ref = R.run_day(sec, hi, lo, cl, vol, "sofar")
    if not ref["side"]:
        assert live_signal is None or len(sec[sec >= R.dec_sec(live_signal["j"])]) < 30
        return
    assert live_signal is not None
    assert live_signal["time"] == ref["decision"]["time"] and live_signal["signal"] == ref["side"]
    assert live_signal["price"] == ref["entry"]
    rr = ses.rule_result()
    assert abs(rr["pnl_pt"] - ref["pnl_pt"]) < 1e-9 and rr["exit"] == ref["exit"]
    # the bars the bot wrote are the library bars
    b = pd.read_csv(tmp_path / f"bars_{day}.csv")
    assert len(b) == len(sec) and np.allclose(b.volume, vol) and np.allclose(b.high, hi) and np.allclose(b.low, lo)


def test_late_decision_is_never_traded(tmp_path, monkeypatch):
    """A bot that reaches a signal decision > 30 s late logs it as missed and does not trade later signals."""
    monkeypatch.setattr(RUN, "DIR", tmp_path)
    for path in FILES:
        sec, hi, lo, cl, vol = load(path)
        ref = R.run_day(sec, hi, lo, cl, vol, "sofar")
        if ref["side"]:
            break
    day = "{}-{}-{}".format(*(os.path.basename(path)[i:j] for i, j in ((0, 4), (4, 6), (6, 8))))
    t0 = pd.Timestamp(day + " 09:30", tz=RUN.ET)
    clk = Clock(t0 + pd.Timedelta(seconds=6000 - 1))       # start at 11:09:59, everything already happened
    ses = RUN.Session(day, RUN.Journal(day, tmp_path), None, now=clk)
    feed_bars(ses, sec, hi, lo, cl, vol, R.END_SEC)
    acted = [r for r in iter(lambda: ses.decide() if ses.due() else "stop", "stop") if r]
    assert acted == [] and ses.missed and ses.signal["time"] == ref["decision"]["time"]


def test_tickbars_late_ticks_dropped():
    tb = TickBars("2026-12-03")
    t = tb.t0 + pd.Timedelta(seconds=10)
    tb.add_tick(t, 7000.0, 2); tb.add_tick(t, 7001.0, 1)
    assert tb.finalize_before(11) == [(10, 7000.0, 7001.0, 7000.0, 7001.0, 3.0)]
    tb.add_tick(t, 6999.0, 5)
    assert tb.late_ticks == 1 and tb.finalize_before(12) == []


def test_calendar():
    assert is_trading_day("2026-12-03")[0] and not is_trading_day("2026-12-25")[0] and not is_trading_day("2026-12-05")[0]
    assert is_trading_day("2026-11-27")[0]          # half day: 09:30-11:10 is open


def test_ledger_merge_keeps_reconcile_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(RUN, "DIR", tmp_path)
    RUN.write_ledger(dict(date="2026-12-03", rule_usd=10, exit_code=0))
    RUN.write_ledger(dict(date="2026-12-03", db_usd=12))
    import csv
    rows = list(csv.DictReader((tmp_path / "ledger.csv").open()))
    assert len(rows) == 1 and rows[0]["rule_usd"] == "10" and rows[0]["db_usd"] == "12"
