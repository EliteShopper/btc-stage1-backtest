# Stage 1 trade audit

Audit of the supplied `out/trades_1_ORB_15m.csv`, `out/trades_2a_EMA_15m_intraday.csv`, and candle/event files. These are exploratory findings, not evidence that either strategy is ready for Stage 2.

## Trade-level findings

| Strategy | Trades | Gross PF | Net PF | Net-positive trades | Outlier check |
|---|---:|---:|---:|---:|---|
| 1_ORB_15m | 44 | 1.34 | 0.16 | 8/44 | Gross PF falls to 0.98 after removing the three largest gross dollar winners. |
| 2a_EMA_15m_intraday | 28 | 1.65 | 0.05 | 3/28 | Gross PF falls to 0.99 after removing the three largest gross dollar winners. |

ORB had 20 flat exits, 17 stops, and 7 targets. EMA had no target exits; 22 were flat, 3 signal exits, and 3 stops. Thus the apparent gross profitability is not robust to a few large outcomes and is largely erased by the modeled fees and slippage.

Session buckets are small and concentrated. ORB entries in the 9:00 CT hour accounted for 19 trades and about $7.07 gross P&L, while the 10:00 hour had 12 trades and about -$2.83. EMA's 11:00 hour had 6 trades and about +$9.92, while its 9:00 hour had 5 trades and about -$3.18. This is descriptive only; the bucket sizes are too small to establish a repeatable session effect.

Both runs remain below the 50-trade gate and fail the net PF > 1.25 gate. The reported drawdowns remain below 10%, but passing that gate alone does not advance either strategy.

## Event-date coverage

The cached intraday candles span 2023-12-24 through the exclusive 2026-12-23 data end. The active event file contains 94 dates within that interval, with at least one event in each month from January 2024 through December 2026. The supplied 32 dates in 2027 were moved to `events_future_unverified.csv` and are not loaded by default. No duplicate event timestamps were found. The CSV alone does not establish that the remaining historical dates or the separated 2027 schedule are complete or sourced from official calendars.

## Unvalidated research hypotheses

- **ORB breakout retest:** retain the opening-range and existing schedule/event exclusions, but require a breakout close followed by a retest/reclaim. Compare a volatility-scaled trailing exit against a wider R-multiple target, preserving the existing fee-drag filter and 14:30 CT flat.
- **EMA trend pullback:** replace the isolated 15-minute EMA cross with a higher-timeframe trend condition and 15-minute pullback/reclaim; compare a rule-based ATR trail or target with the current signal/time exit. Keep long-only spot sizing, all modeled costs, and the same Stage 1 gates.

These are candidates for pre-registered, out-of-sample walk-forward tests only. Do not select or advance a variant unless the untouched test period still yields at least 50 trades, net PF > 1.25, and max drawdown < 10%.

## Frozen OOS experiment

One separate hypothesis was frozen before evaluation: 1-hour EMA50 above EMA200, followed by a 15-minute EMA21 pullback/reclaim; use the existing 1.5 ATR stop, 2R target, 14:30 CT flat, and unchanged cost/fee-drag logic. Hourly state is aligned at the completed hourly candle close to avoid look-ahead. Indicators are causal and may use prior training candles, while entries are restricted to the untouched 2025-12-23 through 2026-12-22 OOS interval.

| OOS result | Value |
|---|---:|
| Signals | 148 |
| Fee-drag skips | 146 |
| Trades | 2 |
| Net PF | 0.79 |
| Max drawdown | 0.26% |
| Trades gate | FAIL |
| Net PF gate | FAIL |
| Drawdown gate | PASS |
| Overall Stage 1 | FAIL |

This single frozen evaluation does not pass: the OOS trade count is far below 50 and net PF is below 1.25. No parameter tuning was performed after observing the result. The result file is `out/hypothesis_1h_trend_15m_reclaim_oos.csv`; the detailed fills are in the ignored `out/trades_1h_trend_15m_reclaim_oos.csv`.
