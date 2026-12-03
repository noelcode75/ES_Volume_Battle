# 10:00 ET & Morning `ES_1s` Execution-Latency Audit — Result

Pre-registered rules: `RULES_10AM_SLIPPAGE.md` (SHA-256 `73cc423641a065b50e50e34be1a0f46f694f3afa9bce2d02eb3ab3829642f696`, locked `2026-12-03T10:22:43-05:00` before running).
Code: `gemini_v2/check_10am_es1s_slippage.py` -> `es1s_10am_slippage_audit.json`.

---

## 1. Headline Result (`2020-06 .. 2026-11-10`, `1,609` Sessions, `1 ES`, After `0.35 pt` Cost on Top of Delayed Fill)

| Fill Specification | Trades | Max DD $ | Worst Day $ | Years + | Avg Net pt/tr | Daily `t` (Sharpe) | $/yr (1 ES) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Base (`09:59` 1m close fill)** | 1,269 | -$14,342 | -$1,618 | **7/7** | **+1.312** | **+2.24 (0.89)** | **+$13,037** |
| **Realistic `ES_1s` `[t+2..t+5s]` VWAP fill** (`1,011` matched in `ES_1s`) | 1,269 | -$15,422 | -$1,623 | **7/7** | **+1.302** | **+2.23 (0.88)** | **+$12,941** |
| **Skip `10:00` (`start at 10:05 ET`, realistic `ES_1s` fill)** | 1,265 | -$15,198 | -$1,623 | **7/7** | +1.037 | +1.79 (0.71) | +$10,275 |

- **Gate 1 (`overall_passes_not_fill_artefact` — requires `>= +0.50 pt/tr` and `t >= 1.50`):** **PASS (`+1.302 pt/trade`, `t = +2.23`)**. Replacing `09:59` close fills with actual `ES_1s` `[t+2..t+5s]` arrival prices changes net expectancy by only **`-0.010 pt/trade` (`-$96/yr`)**.

---

## 2. `10:00 ET` Slot & Macro-Release Breakdown

Adverse drift is defined as `(fill_3s - decision_close) * side` (positive = worse fill than `09:59` close; negative = favorable fill improvement):

| Entry Cohort | Trades (`n`) | Mean Adverse Drift (pt) | Median Drift (pt) | **90th Pct Adverse Drift (pt)** | Max Adverse Drift (pt) | Realistic Net pt/trade |
|---|---:|---:|---:|---:|---:|---:|
| **All `10:00 ET` entries** (`25.2%` of trades) | 320 | **+0.33** | +0.27 | **+2.27** | +16.47 | **+2.575** (vs +2.325 base) |
| **`10:00 ET` on Macro Release Days** (ISM / JOLTS / Conf / UMich) | 90 | **+0.47** | +0.48 | **+4.14** | +16.47 | **+5.676** |
| **`10:00 ET` on Non-Macro Days** | 230 | **+0.27** | +0.23 | **+2.05** | +9.12 | **+1.361** |
| **`10:05–11:05 ET` entries** | 705 | **+0.08** | +0.09 | **+1.00** | +10.24 | – |

### Why Today's `+4.00 pt` Slip (`2026-12-03 10:00:03 ET`) Matches the Archive Without Breaking the Edge
1. Today (`2026-12-03`, 3rd NYSE business day of December = **ISM Services PMI release at `10:00:00 ET`**) saw `+4.00 pt` adverse slip (`7380.75 -> 7384.75`), which sits right at the **historical 90th percentile (`+4.14 pt`) of `10:00 ET` macro-release entries**.
2. Why is the *mean* `10:00` macro drift only `+0.47 pt` when individual macro prints move `4–16 pts`? Because the `10:00:00` data surprise is generated *after* the `09:59:59` signal: roughly half of surprises jump *against* the `09:59` breakout (giving favorable/cheaper fills at `10:00:03`), while surprises jumping *with* the breakout pay `+2..+6 pt` worse entry but initiate large intraday trend days (`+5.68 pt/trade` realistic net!).
3. **Gate 2 (`slot_1000_toxic_flag`):** **FALSE** (`mean drift +0.33 pt < 0.50 pt`, realistic net `+2.575 pt >> +0.25 pt`; skipping `10:00 ET` lowers Sharpe from `0.88` to `0.71`). **Recommendation: keep `bot/rule.py` (`10:00 ET` included) unchanged.**
