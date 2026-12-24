#!/usr/bin/env python3
"""Run one frozen 1H-trend/15m-reclaim hypothesis on a locked OOS window."""
import argparse
import os

import numpy as np
import pandas as pd

import backtest_stage1 as bt


TRAIN_START = pd.Timestamp("2023-12-24T00:00:00Z")
OOS_START = pd.Timestamp("2025-12-23T00:00:00Z")
OOS_END = pd.Timestamp("2026-12-23T00:00:00Z")


def align_hourly_state(hourly_state, candle_close_times):
    closed_state = hourly_state.copy()
    closed_state.index = closed_state.index + pd.Timedelta(hours=1)
    return closed_state.reindex(candle_close_times, method="ffill").fillna(False).to_numpy(dtype=bool)


def reclaim_signals(df, events, cfg):
    cal = bt.Cal(df, 900, events, cfg)
    hourly = bt.resample(df, "1h")
    trend_state = bt.ema(hourly.close, 50) > bt.ema(hourly.close, 200)
    close_times = df.index + pd.Timedelta(minutes=15)
    trend_ok = align_hourly_state(trend_state, close_times)

    e21 = bt.ema(df.close, 21)
    crossed_up = ((df.close > e21) & (df.close.shift() <= e21.shift())).to_numpy()
    touched_ema = (df.low <= e21)
    recent_pullback = touched_ema.shift(1).rolling(4, min_periods=1).max().fillna(0).to_numpy(dtype=bool)
    stop = np.maximum(df.low.rolling(4).min(), df.close - 1.5 * bt.atr(df, 14)).to_numpy()
    entry_ok = trend_ok & crossed_up & recent_pullback & cal.in_hours & cal.weekday_ok & ~cal.black
    return entry_ok, stop, cal.day, cal.flat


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

    df = bt.fetch_candles(900, TRAIN_START, OOS_END, args.cache, args.refresh)
    df = df[(df.index >= TRAIN_START) & (df.index < OOS_END)]
    if df.empty or df.index.min() > TRAIN_START or df.index.max() < OOS_END - pd.Timedelta(minutes=15):
        raise SystemExit("STOP: cached candles do not cover the frozen train/OOS window.")

    cfg = bt.Cfg()
    signals, stop, day, flat = reclaim_signals(df, events, cfg)
    in_oos = np.asarray(df.index >= OOS_START)
    trades, info = bt.run_strategy(
        "1HTrend_15mReclaim_OOS",
        df,
        900,
        signals & in_oos,
        stop,
        np.zeros(len(df), dtype=bool),
        flat,
        cfg,
        False,
        True,
        day,
    )
    metrics = bt.metrics(trades, cfg)
    gates, passed = bt.verdict(metrics, cfg)
    result = pd.DataFrame([{
        "hypothesis": "1H EMA50>EMA200; 15m EMA21 pullback/reclaim; 1.5 ATR stop; fixed 2R target",
        "train_start_utc": TRAIN_START.isoformat(),
        "oos_start_utc": OOS_START.isoformat(),
        "oos_end_exclusive_utc": OOS_END.isoformat(),
        "signals": info["signals"],
        "fee_drag_skips": info["fee_skips"],
        "trades": metrics["trades"],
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
    }])

    os.makedirs(args.out, exist_ok=True)
    result.to_csv(bt.safe_output_path(args.out, "hypothesis_1h_trend_15m_reclaim_oos.csv"), index=False)
    if not trades.empty:
        trades.to_csv(bt.safe_output_path(args.out, "trades_1h_trend_15m_reclaim_oos.csv"), index=False)
    print(result.to_string(index=False))


if __name__ == "__main__":
    main()
