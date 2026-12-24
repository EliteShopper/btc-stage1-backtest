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

### Gross-edge diagnostic (not a Stage 1 run)

To inspect the 146 production fee-drag skips without changing the frozen signals or exits, a separate diagnostic path allowed hypothetical fills past the fee-drag filter while retaining the same 0.40% maker / 0.60% taker fees, 5 bps market-fill slippage, risk sizing, and exit simulation. The production path still applies the fee filter by default; only the diagnostic script opts into the explicit bypass. These fills are not executable and do not qualify for Stage 1 gates. The engine-weighted gross PF uses the engine's cost-aware sizing and net-equity compounding; the equal-weight gross PF is an additional return-ratio cross-check.

| Measurement | Diagnostic result |
|---|---:|
| Production signals / fee skips / executable fills | 148 / 146 / 2 |
| Production gross PF / net PF | inf / 0.790 |
| Hypothetical fills after single-position constraints | 117 |
| Production-eligible signals not considered while hypothetical positions were open | 31 |
| Hypothetical gross wins / losses | 50 / 67 |
| Hypothetical engine-weighted gross PF | 1.213 |
| Hypothetical equal-weight gross PF | 1.197 |
| Exit reasons: stop / flat / target | 55 / 41 / 21 |
| Engine-weighted gross PF excluding top 1 / top 3 winners | 1.129 / 1.004 |
| Equal-weight gross PF excluding top 1 / top 3 winners | 1.121 / 1.005 |
| Top 3 share of positive gross returns | 16.1% |
| Hypothetical net PF with all costs / net return / max DD | 0.022 / -24.54% / 24.54% |

This indicates a weak positive pre-fee payoff ratio in the hypothetical sample (gross PF about 1.20), below the 1.25 PF threshold and nearly flat after removing the three best winners. Full modeled costs make the hypothetical net outcome materially negative. The production result remains only 2 fills, net PF 0.790, with the trade-count and net-PF gates failed; this diagnostic does not change HOLD. Results are saved in `out/fee_diagnostic_1h_trend_15m_reclaim_oos.csv` and ignored per-trade diagnostic fills in `out/trades_1h_trend_15m_reclaim_fee_diag.csv`.

## Frozen daily trend-continuation experiment

Before evaluating this variant, the following rules were fixed: on a UTC daily close, enter long when close is above SMA200, SMA50 is above SMA200, and close exceeds the previous 20 completed daily candles' highest high. Use a 1.5 ATR14 initial stop, fixed 2R target, and exit on a daily close below EMA20; hold overnight with the existing 0.5x swing size. Keep the existing fee-drag screen, Coinbase maker/taker fees, slippage, long-only spot sizing, weekday/federal-holiday and Friday-swing exclusions, 15-minute macro blackout, and Stage 1 gates.

The chronological split is fixed at training/history 2023-12-24 through 2025-12-22 and OOS 2025-12-23 through 2026-12-22 (end exclusive 2026-12-23). Use only `events.csv`; do not load `events_future_unverified.csv`. This is not a pristine holdout: the available 2023-2026 history and final-year market period were already inspected in prior strategy research. Therefore any result is exploratory and cannot establish a clean independent validation; truly untouched evidence would require future data.

The frozen rules are recorded before the one-time OOS run. OOS measurements and each unchanged gate are appended below after evaluation.

### Frozen daily breakout OOS result

| Measurement | Result |
|---|---:|
| Daily candles: history / OOS | 730 / 365 |
| `events.csv` rows: history / OOS | 62 / 32 |
| Signals / fee-drag skips / executable fills | 1 / 0 / 1 |
| Exit | 1 stop |
| Gross PF / net PF | 0.00 / 0.00 |
| Net return / max drawdown | -0.25% / 0.25% |
| Trades gate (`>=50`) | FAIL |
| Net PF gate (`>1.25`) | FAIL |
| Max drawdown gate (`<10%`) | PASS |
| Overall Stage 1 | FAIL |

This is a chronological test of the frozen rule, not a pristine independent holdout because this final-year period was previously inspected in broader strategy research. It also produces only one fill, so no inference of durable edge is justified. The run used the production fee-drag filter and all modeled costs; no fee-bypass diagnostic was used. HOLD remains in force. Results are saved in `out/daily_trend_breakout_oos_summary.csv`; the single fill is in the ignored `out/trades_daily_trend_breakout_oos.csv`.

## Exploratory 15-pair daily portfolio

The frozen daily rule was run from 2024-01-01 through 2026-12-22 on the full pre-window volume-ranked universe: BTC-USD, ETH-USD, SOL-USD, AVAX-USD, LINK-USD, ADA-USD, MATIC-USD, RNDR-USD, INJ-USD, LTC-USD, FET-USD, OP-USD, XLM-USD, DOT-USD, and ICP-USD. The ranking uses the 2023-10-03 through 2023-12-31 average daily close-times-base-volume proxy recorded in `research_multiasset_daily_oos.py`. The period is exploratory and non-pristine because prior BTC work inspected the same broader history.

The portfolio used $1,000 starting equity, 0.5% risk per trade, 20% per-asset exposure, 50% total exposure, and at most two open positions. Same-close signal collisions use descending pre-window volume proxy, then alphabetical ticker. The frozen SMA50/SMA200 and prior-20-day-high entry, 1.5 ATR14 stop, 2R target, EMA20 close exit, maker/taker fees, market slippage, fee-drag filter, and `events.csv` exclusions were retained. No rows from `events_future_unverified.csv` were loaded. MATIC-USD and RNDR-USD were retained; at each final candle any open position would be force-closed at that candle's close with taker fees and slippage, after which that pair stops signaling.

| Aggregate result | Value |
|---|---:|
| Signals / fee skips / capacity skips | 125 / 0 / 71 |
| Fills / closed trades | 54 / 54 |
| Exits: stop / target / EMA20 / forced delisting / data end | 29 / 16 / 9 / 0 / 0 |
| Gross PF / net PF | 1.006 / 0.761 |
| Gross return / net return | +0.085% / -3.871% |
| Fees / modeled slippage | $36.88 / $2.68 |
| Closed-trade max drawdown | 6.325% |
| Trades gate (`>=50`) | PASS |
| Net PF gate (`>1.25`) | FAIL |
| Max drawdown gate (`<10%`) | PASS |
| Overall Stage 1 | FAIL — HOLD |

No position was open at the final MATIC or RNDR candle, so the forced-delisting exit count was zero. The unchanged net-PF gate fails; this exploratory result does not advance the project beyond HOLD. The exact aggregate row is saved in `out/multiasset_daily_oos_summary.csv`; all 15 per-pair metrics, including signals, fee/capacity skips, fills, exit counts, fees, gross/net PF, return contributions, and drawdown contributions, are in `out/multiasset_daily_oos_per_pair.csv`. Detailed fills are in `out/multiasset_daily_oos_trades.csv` and are intentionally excluded from version control.
