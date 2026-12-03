"""10,000-draw stationary block bootstrap (block=5d, N=120 sessions) over 2020-2026 G6B 1-ES daily P&L
under H1 (backtest edge) and H0 (zero gross edge, paying 0.35 pt cost + extra slippage scenarios)."""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BT = ROOT / "live_out" / "backtest.json"
OUT = ROOT / "research_out" / "gemini_second_opinion_20261203" / "trial_power_bootstrap.json"


def sim_paths(daily_usd: np.ndarray, trd_mask: np.ndarray, n_sess: int = 120, block: int = 5, draws: int = 10000, seed: int = 20261203):
    rng = np.random.default_rng(seed)
    T = len(daily_usd)
    n_blocks = (n_sess + block - 1) // block
    starts = rng.integers(0, T - block + 1, size=(draws, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(draws, -1)[:, :n_sess]

    pnl = daily_usd[idx]      # [draws, n_sess]
    trd = trd_mask[idx]       # [draws, n_sess]
    n_tr = np.maximum(trd.sum(axis=1), 1)
    tot = pnl.sum(axis=1)
    mean_pt = (tot / n_tr) / 50.0

    cum = np.cumsum(pnl, axis=1)
    peaks = np.maximum.accumulate(np.maximum(0.0, cum), axis=1)
    max_dd = (cum - peaks).min(axis=1)

    res = {}
    for kill in (8000.0, 12000.0, 15000.0):
        killed = max_dd <= -kill
        pass_0 = (~killed) & (tot > 0.0)
        pass_05 = (~killed) & (tot > 0.0) & (mean_pt >= 0.50)
        fail = (~killed) & (~pass_05)
        res[f"kill_{int(kill)}"] = dict(
            prob_killed_pct=round(100.0 * float(killed.mean()), 1),
            prob_pass_mean_ge_050pt_pct=round(100.0 * float(pass_05.mean()), 1),
            prob_pass_net_gt_0_pct=round(100.0 * float(pass_0.mean()), 1),
            prob_survive_but_fail_pct=round(100.0 * float(fail.mean()), 1),
        )
    res["unstopped_120d_summary"] = dict(
        median_net_usd=round(float(np.median(tot)), 0),
        p10_net_usd=round(float(np.percentile(tot, 10)), 0),
        p90_net_usd=round(float(np.percentile(tot, 90)), 0),
        median_max_dd_usd=round(float(np.median(max_dd)), 0),
        p90_worst_dd_usd=round(float(np.percentile(max_dd, 10)), 0),
        p95_worst_dd_usd=round(float(np.percentile(max_dd, 5)), 0),
        mean_trades_in_120d=round(float(n_tr.mean()), 1),
    )
    return res


def main():
    bt = json.loads(BT.read_text())
    eq = bt["equity"]
    cum_bot = np.array([x["bot"] for x in eq], dtype=float)
    daily_h1 = np.diff(np.concatenate([[0.0], cum_bot]))
    trd_mask = daily_h1 != 0.0

    # H0 (zero gross edge): subtract mean gross trade P&L on traded days so expected gross = 0, net = -0.35 pt (-$17.50) per trade
    gross_on_trd = daily_h1[trd_mask] + 0.35 * 50.0
    daily_h0_cost035 = daily_h1.copy()
    daily_h0_cost035[trd_mask] = (gross_on_trd - gross_on_trd.mean()) - 0.35 * 50.0

    # H1 with +0.50 pt extra live slippage (total 0.85 pt = $42.50 round trip)
    daily_h1_slip085 = daily_h1.copy()
    daily_h1_slip085[trd_mask] = daily_h1[trd_mask] - 0.50 * 50.0

    out = dict(
        sessions_in_pool=len(daily_h1),
        trades_in_pool=int(trd_mask.sum()),
        H1_backtest_edge_plus131pt=sim_paths(daily_h1, trd_mask),
        H1_with_extra_050pt_live_slip_net081pt=sim_paths(daily_h1_slip085, trd_mask),
        H0_zero_gross_edge_net_minus035pt=sim_paths(daily_h0_cost035, trd_mask),
    )
    OUT.write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
