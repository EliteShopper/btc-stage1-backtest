#!/usr/bin/env python3
"""Evaluate one frozen daily trend-continuation rule on a fixed OOS window."""
import argparse
import os

import numpy as np
import pandas as pd

import backtest_stage1 as bt


TRAIN_START = pd.Timestamp("2023-12-24T00:00:00Z")
OOS_START = pd.Timestamp("2025-12-23T00:00:00Z")
OOS_END = pd.Timestamp("2026-12-23T00:00:00Z")


def daily_breakout_signals(df, events, cfg):
    cal = bt.Cal(df, 86400, events, cfg)
    close = df.close
    sma50 = close.rolling(50).mean()
    sma200 = close.rolling(200).mean()
    prior_20d_high = df.high.rolling(20).max().shift(1)

    entry_ok = (
        (close > sma200)
        & (sma50 > sma200)
        & (close > prior_20d_high)
        & cal.weekday_ok
        & ~cal.black
    ).to_numpy(copy=True)
    if not cfg.allow_friday_swing:
        entry_ok &= cal.wd != 4

    stop = (close - 1.5 * bt.atr(df, 14)).to_numpy()
    exit_sig = (close < bt.ema(close, 20)).to_numpy()
    return entry_ok, stop, exit_sig, np.zeros(len(df), dtype=bool), cal.day


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", default="events.csv")
    parser.add_argument("--cache", default="cache")
    parser.add_argument("--out", default="out")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    events = bt.load_events(args.events, before=OOS_END)
    if events is None or events.empty:
        raise SystemExit("STOP: verified-in-window event data is required for this OOS run.")

    df = bt.fetch_candles(86400, TRAIN_START, OOS_END, args.cache, args.refresh)
    df = df[(df.index >= TRAIN_START) & (df.index < OOS_END)]
    if df.empty or df.index.min() > TRAIN_START or df.index.max() < OOS_END - pd.Timedelta(days=1):
        raise SystemExit("STOP: daily candles do not cover the frozen train/OOS window.")

    cfg = bt.Cfg()
    entry_ok, stop, exit_sig, flat, day = daily_breakout_signals(df, events, cfg)
    in_oos = np.asarray(df.index >= OOS_START)
    trades, info = bt.run_strategy(
        "DailyTrend_20dBreakout_OOS",
        df,
        86400,
        entry_ok & in_oos,
        stop,
        exit_sig,
        flat,
        cfg,
        True,
        False,
        day,
        once_per_day=True,
    )
    metrics = bt.metrics(trades, cfg)
    gates, passed = bt.verdict(metrics, cfg)
    result = {
        "strategy": "Daily close>SMA200 and SMA50>SMA200; close breaks prior 20d high",
        "entry": "UTC daily close; long-only",
        "exit": "1.5 ATR14 stop; fixed 2R target; daily close below EMA20",
        "train_start_utc": TRAIN_START.isoformat(),
        "oos_start_utc": OOS_START.isoformat(),
        "oos_end_exclusive_utc": OOS_END.isoformat(),
        "oos_event_rows": int(((events >= OOS_START) & (events < OOS_END)).sum()),
        "signals": info["signals"],
        "fee_drag_skips": info["fee_skips"],
        "trades": metrics["trades"],
        "win_rate_pct": metrics["win_rate"],
        "pf_gross": metrics["pf_gross"],
        "pf_net": metrics["pf_net"],
        "max_dd_pct": metrics["mdd"],
        "net_return_pct": metrics["net_ret_pct"],
        "gate_trades": "PASS" if gates["trades"] else "FAIL",
        "gate_pf": "PASS" if gates["pf"] else "FAIL",
        "gate_mdd": "PASS" if gates["mdd"] else "FAIL",
        "STAGE1": "PASS" if passed else "FAIL",
        "maker_fee": cfg.maker,
        "taker_fee": cfg.taker,
        "slippage_per_market_fill": cfg.slip,
        "swing_size_multiplier": cfg.swing_mult,
    }
    for reason, count in trades.reason.value_counts().items():
        result[f"exit_{reason}"] = int(count)

    os.makedirs(args.out, exist_ok=True)
    pd.DataFrame([result]).to_csv(
        bt.safe_output_path(args.out, "daily_trend_breakout_oos_summary.csv"),
        index=False,
    )
    if not trades.empty:
        trades.to_csv(
            bt.safe_output_path(args.out, "trades_daily_trend_breakout_oos.csv"),
            index=False,
        )
    print(pd.DataFrame([result]).to_string(index=False))


if __name__ == "__main__":
    main()
