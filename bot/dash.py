"""ES battle bot dashboard (read-only: files only, never connects to IBKR). Port 8804, bound to 127.0.0.1 and the
Tailscale address only (never 0.0.0.0).   .venv/bin/python -m bot.dash"""
from __future__ import annotations
import asyncio
import csv
import json
import os
import subprocess
import time
from pathlib import Path

import pandas as pd
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
LIVE = Path(os.environ.get("ESVB_LIVE_DIR", ROOT / "live_out"))
DASH = ROOT / "dash"
ET = "America/New_York"
PORT = int(os.environ.get("ESVB_PORT", 8804))
SHOW = ("start", "contract", "decision", "funds", "order", "fill", "bracket", "cancel", "order_skipped", "halt", "manual_action",
        "standdown", "disconnected", "fatal", "stale_position", "stale_position_gone", "adopted", "backfill", "session", "ib_error",
        "exception", "stopped")


def _t(day: str, sec: float) -> int:
    """ET wall clock rendered as UTC seconds (what Lightweight Charts shows on its axis)."""
    return int((pd.Timestamp(day + " 09:30") + pd.Timedelta(seconds=float(sec))).tz_localize("UTC").timestamp())


def _clock(ts: float) -> str:
    return pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(ET).strftime("%H:%M:%S")


async def _probe(port: int) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1.5)
        w.close()
        return True
    except Exception:  # noqa: BLE001
        return False


def _timer(name: str) -> str:
    try:
        out = subprocess.run(["systemctl", "show", name, "-p", "NextElapseUSecRealtime", "--value"], capture_output=True, text=True,
                             timeout=3).stdout.strip()
        return out or "–"
    except Exception:  # noqa: BLE001
        return "–"


async def api_state(req):
    st = {}
    sp = LIVE / "state.json"
    if sp.exists():
        st = json.loads(sp.read_text()); st["age_sec"] = time.time() - st.get("updated", 0)
    gw = await asyncio.gather(_probe(7497), _probe(7496))
    return web.json_response({"state": st, "gateway": {"paper_7497": gw[0], "live_7496": gw[1]},
                              "kill_file": (ROOT / "KILL").exists(),
                              "timers": {"bot": _timer("esvb-bot.timer"), "reconcile": _timer("esvb-reconcile.timer")}})


async def api_day(req):
    files = sorted(LIVE.glob("????-??-??.jsonl"))
    day = req.query.get("date") or (files[-1].stem if files else None)
    out = {"date": day, "dates": [f.stem for f in files][-120:], "candles": [], "events": [], "decisions": [], "lines": {}, "markers": []}
    if not day:
        return web.json_response(out)
    bp = LIVE / f"bars_{day}.csv"
    if bp.exists():
        b = pd.read_csv(bp)
        if len(b):
            b["m"] = b.sec // 60
            g = b.groupby("m").agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"),
                                   volume=("volume", "sum"))
            out["candles"] = [dict(time=_t(day, m * 60), open=r.open, high=r.high, low=r.low, close=r.close) for m, r in g.iterrows()]
            out["volume"] = [dict(time=_t(day, m * 60), value=float(r.volume)) for m, r in g.iterrows()]
    jp = LIVE / f"{day}.jsonl"
    if jp.exists():
        for line in jp.read_text().splitlines():
            e = json.loads(line)
            if e["type"] not in SHOW:
                continue
            e["clock"] = _clock(e["ts"])
            if e["type"] == "decision":
                out["decisions"].append(e)
                if e.get("day_signal"):
                    s_t = 900 + 300 * int(e["j"])
                    out["lines"].update(level=e.get("level"), rule_entry=e.get("price"),
                                        rule_stop=e["price"] - 6 * e["signal"], rule_target=e["price"] + 12 * e["signal"])
                    out["markers"].append(dict(time=_t(day, s_t - 60), kind="signal", side=e["signal"], px=e["price"], live=e.get("live")))
                continue
            if e["type"] == "bracket":
                out["lines"].update(stop=e.get("stop"), target=e.get("target"))
            if e["type"] == "fill" and e.get("filled"):
                sec = (pd.Timestamp(e["ts"], unit="s", tz="UTC").tz_convert(ET) - pd.Timestamp(day + " 09:30", tz=ET)).total_seconds()
                if 0 <= sec <= 6100:
                    out["markers"].append(dict(time=_t(day, sec // 60 * 60), kind=e.get("kind", "fill"), px=e.get("avg")))
            out["events"].append(e)
    return web.json_response(out)


async def api_ledger(req):
    p = LIVE / "ledger.csv"
    rows = list(csv.DictReader(p.open())) if p.exists() else []
    cr = cp = cd = 0.0
    for r in rows:
        f = lambda k: float(r.get(k) or 0)          # noqa: E731
        cr += f("rule_usd"); cp += f("real_net_usd"); cd += f("db_usd")
        r["cum_rule"], r["cum_paper"], r["cum_db"] = round(cr, 2), round(cp, 2), round(cd, 2)
    return web.json_response({"rows": rows, "complete_sessions": sum(r.get("complete") == "True" for r in rows)})


async def api_backtest(req):
    p = LIVE / "backtest.json"
    if not p.exists():
        return web.json_response({"missing": "run: .venv/bin/python -m bot.backtest"})
    return web.Response(text=p.read_text(), content_type="application/json")


async def index(req):
    return web.FileResponse(DASH / "index.html", headers={"Cache-Control": "no-store"})


async def health(req):
    return web.json_response({"ok": True})


def build_app():
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    app.router.add_get("/api/state", api_state)
    app.router.add_get("/api/day", api_day)
    app.router.add_get("/api/ledger", api_ledger)
    app.router.add_get("/api/backtest", api_backtest)
    app.router.add_static("/static/", DASH, show_index=False)
    return app


def hosts():
    env = os.environ.get("ESVB_HOSTS")
    if env:
        return [h.strip() for h in env.split(",") if h.strip()]
    hs = ["127.0.0.1"]
    try:
        hs.append(subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.split()[0])
    except Exception:  # noqa: BLE001
        pass
    return hs


if __name__ == "__main__":
    web.run_app(build_app(), host=hosts(), port=PORT)
