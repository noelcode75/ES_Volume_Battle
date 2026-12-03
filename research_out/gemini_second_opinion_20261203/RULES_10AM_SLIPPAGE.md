# Pre-Registered Rules — 10:00 ET & Morning `ES_1s` Execution-Latency Audit

Date: 2026-12-03 (locked before inspecting `ticks/ES_1s` fill prices on G6B signals).
Triggered by: `research_out/claude_review_20261203/REVIEW_OF_AMENDMENTS.md §3` and session 1 (`2026-12-03 10:00:03 ET`) +4.00 pt fill slip (`7380.75 -> 7384.75`).
Zero bot/ops files touched. Single-core `nice -n 19` execution only.

---

## 1. Realistic Fill Model Using Owned `ticks/ES_1s` (2020-06 .. 2026-11-10 + Unseen 2026-11-12 .. 12-02)

In live operation (`bot/run.py`), a decision at `s_t = m_dec * 60` fires after `GRACE = 1.5 s` plus `funds_ok` what-if margin check (`~1.0–1.5 s`), so the market order arrives at CME around **`s_t + 3 s`** (today: `10:00:03.2 ET`).
- For every G6B trade whose decision time falls within `ES_1s` coverage (`10:00 .. 11:05 ET`, `s_t in [1800, 5700]`):
  - **Realistic Delayed Fill (`fill_3s`):** Volume-weighted average close of `ES_1s` bars in **`[s_t + 2, s_t + 5]`** (fallback: first available `ES_1s` bar in `[s_t, s_t + 15]`, else `op[m_dec]`).
  - **Double-conservative cost:** We charge **BOTH** the full adverse/favorable price movement from `cl[m_dec - 1]` to `fill_3s` **AND** the full `0.35 pt` ($17.50) round-trip bid-ask + commission cost!
  - **Re-anchored path:** Hard stop is re-anchored to `rtick(fill_3s - side * stop_pts, 0.25)` and simulated across `m_dec .. 329` (using `ES_1s` for `[s_t+3 .. (m_dec+1)*60)` and 1-min bars thereafter so intrabar first-minute stop-outs after `s_t+3` are exact).
- Trades after `11:05 ET` (`11:10 .. 13:30 ET`, outside owned `ES_1s` window) use next-1m-bar `open[m_dec]` + `0.35 pt` cost.

## 2. Scheduled 10:00 ET US Macro Release Calendar Proxy (Pre-Stated)

Major recurring `10:00 ET` US macro releases on NYSE trading days:
1. **ISM Manufacturing PMI:** 1st NYSE trading day of each month (or 2nd if Jan 2 holiday edge).
2. **ISM Services PMI:** 3rd NYSE trading day of each month.
3. **JOLTS Job Openings:** 1st Tuesday of each month (when a trading day).
4. **Conference Board Consumer Confidence:** Last Tuesday of each month.
5. **Prelim / Final UMich Consumer Sentiment:** 2nd and 4th Friday of each month.

We report `10:00 ET` slippage and net P&L separately on **Scheduled 10:00 Macro Days** vs **Non-Macro Days**, and **`10:00 ET` entries** vs **`10:05–13:30 ET` entries**.

## 3. Pre-Stated Pass / Fail Thresholds (Locked Before Running)

1. **Overall Strategy Fill-Artefact Gate:**
   - If `ES_1s` `[t+2..t+5s]` realistic fills reduce full-sample (`2020-06..2026-11`) net P&L **below `+0.50 pt/trade`** OR reduce **`daily t` below `1.50`**, G6B's backtest edge is declared a **FILL-MODEL ARTEFACT (`FAIL`)**.
2. **10:00 ET Decision Slot Gate:**
   - If `10:00 ET` entries suffer mean adverse drift `(fill_3s - decision_px) * side >= +0.50 pt` OR their realistic-fill net return drops below `+0.25 pt/trade`, we will recommend an owner-approved amendment (applied strictly outside `09:20–15:30 ET`, resetting or tagging the forward record) to skip `10:00 ET` (`start checks at 10:05 ET`).
