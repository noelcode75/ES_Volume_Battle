"""The live G6B code path (ticks -> TickBars -> Session decisions & 15-min VWAP trail checks on a wall clock)
must produce the exact same trade, exit kind, exit time, and P&L as the offline backtest (`bot.rule.run_day_1m`).
Run: .venv/bin/python -m pytest -q tests"""
from __future__ import annotations

import csv
import glob
import os
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bot import rule as R                        # noqa: E402
from bot import run as RUN                       # noqa: E402
from bot.backtest import _load_dbn_1m, _load_tickfeat_straddle, DBN_ES  # noqa: E402
from bot.bars import TickBars                    # noqa: E402
from bot.sessions import is_trading_day          # noqa: E402

ALL_CS = sorted(glob.glob("/srv/ticks2tb/tickfeat/v1/chain_surface/*.npz"))
SAMPLE_DAYS = [os.path.basename(p)[:8] for p in ALL_CS[::75]]  # ~20 sessions spanning 2020-2026


class Clock:
    def __init__(self, t0):
        self.t = t0

    def __call__(self):
        return self.t


def feed_1m_as_ticks(ses, op, hi, lo, cl, vo, from_m: int, upto_m_excl: int):
    """Feed 4 synthetic ticks per 1-minute bar (open @ +0s, high @ +15s, low @ +30s, close @ +45s) so TickBars
    rebuilds exact 1-minute (open, high, low, close, volume) identically to Databento 1-minute bars."""
    for m in range(from_m, min(upto_m_excl, R.N_RTH_MIN)):
        if not np.isfinite(cl[m]):
            continue
        base_s = m * 60
        ses.on_live_tick(ses.tb.t0 + pd.Timedelta(seconds=base_s), float(op[m]), float(vo[m]))
        ses.on_live_tick(ses.tb.t0 + pd.Timedelta(seconds=base_s + 15), float(hi[m]), 0.0)
        ses.on_live_tick(ses.tb.t0 + pd.Timedelta(seconds=base_s + 30), float(lo[m]), 0.0)
        ses.on_live_tick(ses.tb.t0 + pd.Timedelta(seconds=base_s + 45), float(cl[m]), 0.0)


@pytest.mark.parametrize("dstr", SAMPLE_DAYS)
def test_live_path_matches_backtest(dstr, tmp_path, monkeypatch):
    monkeypatch.setattr(RUN, "DIR", tmp_path)
    loaded = _load_dbn_1m(dstr)
    st = _load_tickfeat_straddle(dstr)
    if loaded is None or st is None:
        pytest.skip("short session or missing straddle")
    _, op, hi, lo, cl, vo = loaded
    atr20 = 48.5
    day = f"{dstr[:4]}-{dstr[4:6]}-{dstr[6:]}"
    t0 = pd.Timestamp(day + " 09:30", tz=RUN.ET)
    clk = Clock(t0)
    ses = RUN.Session(day, RUN.Journal(day, tmp_path), None, now=clk, straddle=st, atr20=atr20)

    # Step minute-by-minute across all decision & trail event times
    ev_mins = sorted(set([R.dec_min(j) for j in range(R.ND)] + R.TRAIL_MINS))
    fed_m = 0
    live_sig = None
    live_trail_exit = None
    for m_ev in ev_mins:
        feed_1m_as_ticks(ses, op, hi, lo, cl, vo, fed_m, m_ev)
        fed_m = m_ev
        clk.t = t0 + pd.Timedelta(seconds=m_ev * 60 + RUN.GRACE)
        while True:
            nxt = ses.next_event_due()
            if nxt is None:
                break
            if nxt[0] == "decide":
                r = ses.decide()
                if r and live_sig is None:
                    live_sig = r
            else:
                tr = ses.check_trail()
                if tr and live_trail_exit is None:
                    live_trail_exit = tr

    feed_1m_as_ticks(ses, op, hi, lo, cl, vo, fed_m, R.N_RTH_MIN)
    ses._take(R.END_SEC)

    ref = R.run_day_1m(op, hi, lo, cl, vo, straddle=st, atr20=atr20)
    if not ref["side"]:
        assert live_sig is None
        return
    assert live_sig is not None
    assert live_sig["time"] == ref["decision"]["time"]
    assert live_sig["signal"] == ref["side"]
    assert abs(live_sig["price"] - ref["entry"]) < 1e-9
    rr = ses.rule_result()
    assert rr["exit"] == ref["exit"]
    assert rr["exit_time"] == ref["exit_time"]
    assert abs(rr["pnl_pt"] - ref["pnl_pt"]) < 1e-9


def test_late_decision_is_never_traded(tmp_path, monkeypatch):
    monkeypatch.setattr(RUN, "DIR", tmp_path)
    for dstr in SAMPLE_DAYS:
        loaded = _load_dbn_1m(dstr)
        st = _load_tickfeat_straddle(dstr)
        if loaded is None or st is None:
            continue
        _, op, hi, lo, cl, vo = loaded
        ref = R.run_day_1m(op, hi, lo, cl, vo, straddle=st, atr20=50.0)
        if ref["side"]:
            break
    day = f"{dstr[:4]}-{dstr[4:6]}-{dstr[6:]}"
    t0 = pd.Timestamp(day + " 09:30", tz=RUN.ET)
    clk = Clock(t0 + pd.Timedelta(seconds=R.END_SEC - 5))  # start at 14:59:55, all decisions already past
    ses = RUN.Session(day, RUN.Journal(day, tmp_path), None, now=clk, straddle=st, atr20=50.0)
    feed_1m_as_ticks(ses, op, hi, lo, cl, vo, 0, R.N_RTH_MIN)
    acted = []
    while True:
        nxt = ses.next_event_due()
        if nxt is None:
            break
        if nxt[0] == "decide":
            r = ses.decide()
            if r:
                acted.append(r)
        else:
            ses.check_trail()
    assert acted == [] and ses.missed and ses.signal["time"] == ref["decision"]["time"]


def test_tickbars_late_ticks_dropped():
    tb = TickBars("2026-12-03")
    t = tb.t0 + pd.Timedelta(seconds=10)
    tb.add_tick(t, 7000.0, 2); tb.add_tick(t, 7001.0, 1)
    assert tb.finalize_before(11) == [(10, 7000.0, 7001.0, 7000.0, 7001.0, 3.0)]
    tb.add_tick(t, 6999.0, 5)
    assert tb.late_ticks == 1 and tb.finalize_before(12) == []


def test_recorder_straddle_reader():
    st, src = R.read_recorded_straddle_0935("2026-12-02")
    assert st is not None and 10.0 < st < 150.0 and "recorder" in src


def test_calendar():
    assert is_trading_day("2026-12-03")[0] and not is_trading_day("2026-12-25")[0] and not is_trading_day("2026-12-05")[0]
    assert not is_trading_day("2026-11-27")[0] and not is_trading_day("2026-12-24")[0]  # 13:00 early-close half-days skipped


def test_straddle_ignores_pre_0935_snapshots(tmp_path, monkeypatch):
    d = tmp_path / "20261203"
    d.mkdir()
    snap_930 = {"spot": 7350.0, "options": {"7350_C": {"strike": 7350, "bid": 20.0, "ask": 21.0}, "7350_P": {"strike": 7350, "bid": 20.0, "ask": 21.0}}}
    snap_935 = {"spot": 7350.0, "options": {"7350_C": {"strike": 7350, "bid": 22.0, "ask": 23.0}, "7350_P": {"strike": 7350, "bid": 23.0, "ask": 24.0}}}
    import json
    (d / "snap_0001_093001.json").write_text(json.dumps(snap_930))
    monkeypatch.setattr(R, "REC_SPX", tmp_path)
    monkeypatch.setattr(R, "REC_SPXP", tmp_path / "none")
    assert R.read_recorded_straddle_0935("2026-12-03") == (None, None)
    (d / "snap_0002_093502.json").write_text(json.dumps(snap_935))
    st, src = R.read_recorded_straddle_0935("2026-12-03")
    assert st == 46.0 and "snap_0002_093502.json" in src


def test_trial_drawdown_kill_switch(tmp_path, monkeypatch):
    monkeypatch.setattr(RUN, "DIR", tmp_path)
    for dt, pnl in [("2026-12-03", 1000), ("2026-12-04", -4500), ("2026-12-07", -3600)]:
        RUN.write_ledger(dict(date=dt, orders=True, real_net_usd=pnl, exit_code=0))
    breached_default, dd = RUN.check_trial_drawdown(tmp_path / "ledger.csv")
    assert not breached_default and dd == -8100.0  # default max_dd is 15000.0 (Amendment B3)
    RUN.write_ledger(dict(date="2026-12-08", orders=True, real_net_usd=-7000, exit_code=0))
    breached_15k, dd2 = RUN.check_trial_drawdown(tmp_path / "ledger.csv")
    assert breached_15k and dd2 == -15100.0


def test_trial_dd_halt_runs_after_stale_close_and_flatten(tmp_path, monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace

    monkeypatch.setattr(RUN, "DIR", tmp_path)
    for dt, pnl in [("2026-12-03", -8000), ("2026-12-04", -7500)]:
        RUN.write_ledger(dict(date=dt, orders=True, real_net_usd=pnl, exit_code=0))
    (tmp_path / "position.json").write_text(json.dumps({"date": "2026-12-04", "conId": 999, "localSymbol": "ESZ6", "position": 1}))

    events = []

    async def fake_close_stale(ib, saved, j):
        events.append(("close_stale", saved["date"], saved["position"]))
        return True

    monkeypatch.setattr(RUN, "close_stale", fake_close_stale)

    class FakeIB:
        def managedAccounts(self):
            events.append("verify_account")
            return ["DUP849242"]

        def fills(self):
            return []

        def openTrades(self):
            return []

        def disconnect(self):
            events.append("disconnect")

    a = SimpleNamespace(qty=1, funds_floor=100_000.0, max_trial_dd=15000.0)
    con = SimpleNamespace(conId=999, localSymbol="ESZ6")
    j = RUN.Journal("2026-12-07", tmp_path)
    broker, code = asyncio.run(RUN.setup_broker_and_check_dd(a, FakeIB(), con, "2026-12-07", j))
    assert broker is None and code == 7
    assert events == ["verify_account", ("close_stale", "2026-12-04", 1), "disconnect"]
    assert json.loads((tmp_path / "position.json").read_text())["position"] == 0


def test_ledger_merge_keeps_reconcile_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(RUN, "DIR", tmp_path)
    RUN.write_ledger(dict(date="2026-12-03", straddle=38.5, rule_usd=250, exit_code=0))
    RUN.write_ledger(dict(date="2026-12-03", db_usd=250, db_same_trade=True))
    rows = list(csv.DictReader((tmp_path / "ledger.csv").open()))
    assert len(rows) == 1 and rows[0]["rule_usd"] == "250" and rows[0]["db_usd"] == "250" and rows[0]["straddle"] == "38.5"
