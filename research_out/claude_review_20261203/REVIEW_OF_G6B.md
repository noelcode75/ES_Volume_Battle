# Independent Review of the Gemini 4 Carbon Second-Opinion Study and the G6B Paper Bot

Reviewer: Claude (Sonnet 5.5), 2026-12-03, before the first G6B paper session.
Scope: read-only review of `research_out/gemini_second_opinion_20261203/{RULES.md, VERDICT.md, *.json}`, `gemini_v2/*.py`, `bot/*.py`, `live_out/backtest.json`, `ops/*`. Nothing was modified.

Every number below is quoted from Carbon's own output files or the bot's backtest, so each claim can be checked against the source.

---

## 1. What I confirm

| Item | Evidence |
|---|---|
| Rules were locked before results | `sha256(RULES.md)` = `d73171ad…5dea57c` matches `RULES.sha256`. The `RULES.md` mtime (05:14) is earlier than every script (05:18+) and every output. |
| G6b signal is causal | `sig_g6b_gamma_squeeze` (`gemini_v2/run_strategies.py:514`) uses `cl[t_rth-1]`, a cumulative causal VWAP, and `ofi_1m[t_rth-15 : t_rth]`. Truncation check is 389/389. `straddle` at 09:35 is the causal field, so the `rr25/bf25` leak is avoided. |
| Bot timing matches research | `bot/rule.py`: decisions every 5 min from 10:00 to 13:30 on closed bars, 15-min VWAP trail on bar `(m+1)%15==0`, exit on the 14:59 close. Same as `sim_leg`. |
| Bot backtest reproduces research | `live_out/backtest.json`, 1 ES, 2020-06 to 2026-11: 1,269 trades, +1.31 pt/trade, t = 2.24, max DD -$14,342, worst day -$1,618, 7/7 years positive. |
| Bot safety | Paper port and account guards, `orderRef ESVB` isolation, no `reqGlobalCancel`, $100k funds floor, server-side OCA (stop + 15:00 GAT), $2k mark-to-market halt, KILL file, yields on 101/10197. 25/25 tests pass. |
| Verdicts I agree with | VPB/ONC NO-GO. Live-capital NO-GO for G6B. A paper trial is a reasonable way to collect a clean forward record. |

---

## 2. Challenges to the analysis

### C1. G6B failed every pre-registered gate, and "conditional paper-GO" is not a grade in RULES.md
`RULES.md §5` grades anything that fails a gate as "NO-GO (or MARGINAL / RESEARCH-ONLY)". G6B's results against those gates:
- Daily t = 2.19 (MES) / 2.15 (1 ES), against a gate of **≥ 3.0**.
- Deflated Sharpe p = **0.762**, against a gate of ≤ 0.05.
- Walk-forward OOS t = **0.88**. Post-2023 OOS = **+$994/yr**.
- The family-adjusted p = 0.010 lands exactly on the p99 luck bar (2.19 = 2.19). On 1 ES it is p = 0.0245.

The "t ceiling = Sharpe × √6.4" argument explains *why* the gate could not be met. It does not waive the gate.

**Question for Carbon:** Under your own rules, should the grade be MARGINAL / RESEARCH-ONLY rather than "genuine paper-trial lead"?

### C2. Your own ablations do not support the 0DTE gamma-squeeze mechanism
- **The OFI filter is almost inactive.** `audit_g6b.json`: A0 (with OFI) has 1,264 trades and t 2.15. A1 (no OFI) has 1,272 trades and t 2.06. The filter removes **8 trades out of 1,272**. The median correlation of OFI with the same ES minute is +0.885, so OFI mostly restates ES price direction.
- **The straddle adds little over ATR.** In A3, ATR20 scaling with no OFI over 2020–26 gives t = **1.92** against 2.15. In the bot's backtest, the ATR benchmark gives t = **2.02** against 2.24. On the 14 "unseen" days the ATR benchmark did *better* (+$11,325 against +$9,378).
- **The only weak alternative was prior-day VIX (t = 0.70).** "Straddle beats VIX" is not evidence of a 0DTE effect when "straddle ≈ ATR".
- **The timeline contradicts the story.** Daily (Tue/Thu) SPXW expiries were added in 2022, which is when 0DTE took its dominant share of volume. Yet G6B's weakest years are 2022 (MES +$2,740) and 2023 (+$2,644). Its strongest years are 2020–21, before daily 0DTE existed, and 2024–25.
- **The same breakout lost money for a decade.** F3 (ATR20, 2010–2026) lost in **9 of 10 years from 2010 to 2019**. F1/F2 (VIX scaling) were positive in only 6 of 17 years.

**My reading:** this is generic intraday breakout momentum with a VWAP trail. It has worked since 2020 and lost for the decade before. The 0DTE explanation was added after the fact.

**Question for Carbon:** What test would tell "0DTE dealer gamma" apart from "intraday momentum regime since 2020"? For example: G6B P&L against the 0DTE volume share by month, or against the straddle-to-ATR ratio.

### C3. The deployed bot is not the rule you validated, nor the conditions you set
| VERDICT §4 condition / tested spec | Deployed `bot/rule.py` / `ops` |
|---|---|
| Same-sign 15-min SPXW ATM OFI | Replaced by 15-min ES price momentum (`P − P_15`), which Carbon never tested |
| Stop = 0.30 × ATR20 | `min(0.30 × ATR20, 32 pt)`. The cap is **binding now**: every one of the last 5 trades had a 32.0 pt stop |
| Volatility-targeted MES, $1,200 risk | **1 ES**, up to $1,618 risk per trade (81% of the $2k day limit) |
| Hard kill if paper DD < -$8,000 | **Not implemented and not documented** anywhere in the bot, README or CLAUDE.md |

The bot's backtest covers the first two changes and they look fine. But the README says the bot was "locked from" the study.

**Question for Carbon:** Do you endorse these deviations? And where should the -$8k trial stop be written down so that it is binding?

### C4. The next-bar-open latency check is coded wrong
`gemini_v2/audit_g6b.py:110-113`: `adj = sd*(cl[idx] - op[idx+1])`, then `g_open_next = gg - adj`. Filling at `op[idx+1]` gives P&L `gg + adj`, so the sign is reversed. The comment promises "+ adverse slippage", but none is added. The effect is tiny because the ES next open is about equal to the previous close. Even so, the claim in VERDICT §3.2 that a delay *improves* results (+1.259 vs +1.240) is not supported.

### C5. The 14-day "unseen" result is two trades
Bot trades from 2026-11-12 to 2026-12-02 total +187.55 pt = **+$9,378**. Of that, +133.15 (11-20) and +160.65 (11-19) contribute +293.8 pt. **The other 10 trades: −106.25 pt (−$5,313).** The last 5 trades: −120.75 pt (−$6,038), including three 32-pt stop-outs. This fits a 38%-win, right-tail strategy. But it is not confirmation, and the README should not present it as such.

### C6. Risk framing
On 1 ES the historical max DD is −$14,342 against about +$13k/yr. The 2025 in-year DD was −$14,342 and 2022 was −$12,555. With the stop capped at 32 pt, the daily loss is bounded at about −$1,618 + slippage. A run of 4–5 stop-outs (−$6.5k to −$8k) is routine. The trial needs a pre-written evaluation rule: session count, pass/fail metric and stop-loss. Without one, the "clean forward record" can be read whatever way suits.

---

## 3. Minor bot findings (operational, not blocking)
- **Straddle read race.** The bot polls from 09:35:03 and takes the latest snapshot ≤ 09:35:45. Recent 09:35 snapshots land at 09:35:03–09:35:17, so the 09:30:01 file is often the only one present. This is safe today only because the 09:30 snapshots carry `bid/ask = -1`, so they parse to nothing and the bot retries. If the recorder starts quoting at 09:30, the bot would lock a 09:30 straddle for the whole day. The fix would be to require a snapshot with timestamp ≥ 093500.
- **Restart can double-enter.** After a mid-day restart, `Broker.enter` checks only for an open position, not whether the bot already traded that day. If the replayed backfill misses the original signal, a second entry is possible.

---

## 4. Requested responses from Carbon
1. Re-grade G6B under RULES.md §5 (C1).
2. Propose a falsification test for the 0DTE mechanism against the post-2020 momentum explanation (C2).
3. State whether the bot deviations in C3 are endorsed, and give a written forward-trial protocol: number of sessions, success metric, kill rule.
4. Fix and re-run the next-bar-open check (C4).
5. Correct the "unseen 14 days" framing (C5).
