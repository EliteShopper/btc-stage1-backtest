# BTC Stage 1 Backtest Desk

Rules-based spot BTC research and backtesting pipeline aligned with Desk Ruleset v1 (Coinbase Advanced reference venue, long-only, 1.0x).

- Current Stage: Stage 1 - Research & Backtest (FAIL - do not advance to Stage 2)
- Capital Scope: $1.50 starting equity (Tier 0) to $3,000 cap; simulated at $1,000 in backtest
- Fee & Cost Model: 0.40% maker / 0.60% taker, 5 bps slippage per market fill (capped at 15 bps), 1.0% round-trip fee-drag filter
- Stage 1 Gates: trades >= 50, net_pf > 1.25, max_dd_pct < 10%
- Summary diagnostic: `fee_sensitivity_flag` compares gross and net PF against the unchanged 1.25 threshold; it does not affect `STAGE1`.

## Latest Results (Coinbase OHLCV)

| Run | Signals | Fee-Drag Skips | Trades | Win Rate % | Gross PF | Net PF | Max DD % | Net Return % | Stage 1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| 1_ORB_15m | 1643 | 1599 | 44 | 18.18 | 1.34 | 0.16 | 8.94 | -8.94 | FAIL |
| 2a_EMA_15m_intraday | 120 | 92 | 28 | 10.71 | 1.65 | 0.05 | 5.71 | -5.71 | FAIL |
| 2b_EMA_1H_swing | 36 | 3 | 33 | 21.21 | 0.89 | 0.24 | 3.75 | -3.75 | FAIL |
| 3a_Pullback_RSI<35 | 3 | 0 | 3 | 0.00 | 0.00 | 0.00 | 0.75 | -0.75 | FAIL |
| 3b_Pullback_RSI<40 | 16 | 0 | 16 | 25.00 | 0.67 | 0.47 | 1.92 | -1.57 | FAIL |

`fee_sensitivity_flag` reports `GROSS_EDGE_ERASED_BY_FEES` when gross PF exceeds 1.25 but net PF does not, `NET_PF_ABOVE_THRESHOLD` when net PF exceeds 1.25, `NO_GROSS_EDGE` when gross PF does not exceed 1.25, or `NO_TRADES`. The trade-count, net-PF, and drawdown gates remain independent and unchanged.

## Event-date hygiene

`events.csv` contains the historical rows supplied for this audit (through 2026-12-10). `events_future_unverified.csv` holds the 32 supplied 2027 rows; it is not loaded by the backtest. The source and verification status of either file are not established by this repository. Verify future dates against the official calendars before manually promoting them into `events.csv`. The backtest also warns and excludes any event at or after the candle-data end, preventing future rows accidentally added to the active file from affecting that run.

## Audit report

Run `python summarize_results.py` to generate `out/stage1_report.md`; the Markdown table is rendered without the optional `tabulate` package. Trade-level audit findings and unvalidated hypotheses are recorded in `stage1_audit.md`.

## Frozen OOS hypothesis

`python research_reclaim_oos.py --events events.csv` evaluates one separate hypothesis on a fixed OOS window (2025-12-23 through 2026-12-22). It uses the same fees, slippage, fee-drag filter, macro blackout, and Stage 1 gates; `events_future_unverified.csv` is never loaded. The result is written to `out/hypothesis_1h_trend_15m_reclaim_oos.csv`.

`python diagnose_reclaim_gross_oos.py --events events.csv` reports gross outcomes for that same frozen OOS variant. It runs the normal production path and a separately labeled hypothetical path that bypasses only the fee-drag skip for diagnostics; the production default, costs, and gates are unchanged. Hypothetical fills are not executable or gate-passing results.

`python research_daily_breakout_oos.py --events events.csv` tests a separate, frozen daily trend-continuation rule on the same chronological OOS dates. The period is not a pristine holdout because prior strategy research inspected this history; see `stage1_audit.md` for the limitation and outcome.

## Exploratory 15-pair daily portfolio

`python research_multiasset_daily_oos.py --events events.csv` evaluates the frozen daily breakout rule as an exploratory, non-pristine shared portfolio from 2024-01-01 through 2026-12-22. Its fixed universe is BTC-USD, ETH-USD, SOL-USD, AVAX-USD, LINK-USD, ADA-USD, MATIC-USD, RNDR-USD, INJ-USD, LTC-USD, FET-USD, OP-USD, XLM-USD, DOT-USD, and ICP-USD, ranked by the pre-window 2023-10-03 through 2023-12-31 average daily close-times-base-volume proxy recorded in the script. MATIC and RNDR remain in the universe despite their incomplete OOS history.

The rule enters at a daily close above SMA200 and the prior 20-day high while SMA50 is above SMA200. It uses a 1.5 ATR14 stop, a fixed 2R target, and a close below EMA20 exit, with the normal fee-drag filter, 0.40% maker / 0.60% taker fees, 5 bps slippage per market fill, and `events.csv` exclusions. The shared portfolio starts at $1,000, risks 0.5% per trade, caps each asset at 20% and total exposure at 50%, and permits at most two open positions. Same-close signals are prioritized by descending frozen pre-window volume proxy, then ticker. Delisted pairs are force-closed at their final available candle close with taker fees and slippage and do not signal afterward.

The run produced 54 fills, gross PF 1.006, net PF 0.761, net return -3.87%, and closed-trade max drawdown 6.33%. The unchanged trade-count and drawdown gates pass; the net-PF gate fails, so Stage 1 remains FAIL and HOLD remains in force. Results are exploratory, not a clean independent validation. The aggregate output is `out/multiasset_daily_oos_summary.csv`; all 15 pair metrics are in `out/multiasset_daily_oos_per_pair.csv`. Detailed fills are in `out/multiasset_daily_oos_trades.csv`, which is intentionally ignored by Git.
