#!/usr/bin/env python3
"""Exploratory shared-portfolio run of the frozen daily breakout rule."""
import argparse
import os
import time
from collections import defaultdict

import numpy as np
import pandas as pd
import requests

import backtest_stage1 as bt
import research_daily_breakout_oos as frozen


HISTORY_START = pd.Timestamp("2023-01-01T00:00:00Z")
OOS_START = pd.Timestamp("2024-01-01T00:00:00Z")
OOS_END = pd.Timestamp("2026-12-23T00:00:00Z")
UNIVERSE_VOLUME = {
    "BTC-USD": 459245800.0,
    "ETH-USD": 210787900.0,
    "SOL-USD": 121990000.0,
    "AVAX-USD": 43007210.0,
    "LINK-USD": 42340730.0,
    "ADA-USD": 18344320.0,
    "MATIC-USD": 18261120.0,
    "RNDR-USD": 12152670.0,
    "INJ-USD": 11638410.0,
    "LTC-USD": 11277650.0,
    "FET-USD": 9669024.0,
    "OP-USD": 9021127.0,
    "XLM-USD": 8185208.0,
    "DOT-USD": 7834979.0,
    "ICP-USD": 7515935.0,
}
DELISTED_FINAL_DATES = {
    "MATIC-USD": pd.Timestamp("2025-10-14T00:00:00Z"),
    "RNDR-USD": pd.Timestamp("2025-06-26T00:00:00Z"),
}
CHUNK_DAYS = 299


def prioritize_candidates(products, volume_proxy):
    return sorted(products, key=lambda product: (-volume_proxy[product], product))


def _read_cache(path):
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    df = df.drop_duplicates("time").set_index("time").sort_index()
    return df[["open", "high", "low", "close", "volume"]].astype(float)


def fetch_product_candles(product, cache_dir, refresh=False):
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, f"{product}_86400.csv")
    expected_last = DELISTED_FINAL_DATES.get(
        product, OOS_END - pd.Timedelta(days=1)
    )
    if os.path.exists(path) and not refresh:
        cached = _read_cache(path)
        if (
            len(cached)
            and cached.index.min() <= HISTORY_START
            and cached.index.max().normalize() >= expected_last
        ):
            return cached

    end = expected_last + pd.Timedelta(days=1)
    rows = []
    current = HISTORY_START
    session = requests.Session()
    while current < end:
        next_time = min(current + pd.Timedelta(days=CHUNK_DAYS), end)
        for attempt in range(5):
            try:
                response = session.get(
                    f"{bt.API}/products/{product}/candles",
                    timeout=25,
                    params={
                        "granularity": 86400,
                        "start": current.isoformat(),
                        "end": next_time.isoformat(),
                    },
                )
            except requests.RequestException:
                if attempt == 4:
                    raise
                time.sleep(0.5 * (attempt + 1))
                continue
            if response.status_code == 200:
                payload = response.json()
                for candle in payload:
                    candle_time = pd.to_datetime(candle[0], unit="s", utc=True)
                    if current <= candle_time < next_time:
                        rows.append(
                            {
                                "time": candle_time,
                                "low": float(candle[1]),
                                "high": float(candle[2]),
                                "open": float(candle[3]),
                                "close": float(candle[4]),
                                "volume": float(candle[5]),
                            }
                        )
                break
            if response.status_code == 429 or response.status_code >= 500:
                wait = float(response.headers.get("Retry-After", 0) or 0.75 * (attempt + 1))
                time.sleep(min(max(wait, 0.5), 8))
                continue
            raise RuntimeError(
                f"Coinbase candle request failed for {product} at "
                f"{current.isoformat()}: HTTP {response.status_code}"
            )
        else:
            raise RuntimeError(
                f"Coinbase candle request exhausted retries for {product} at "
                f"{current.isoformat()}"
            )
        current = next_time
        time.sleep(0.15)

    if not rows:
        raise RuntimeError(f"No Coinbase daily candles returned for {product}.")
    df = pd.DataFrame(rows).drop_duplicates("time").set_index("time").sort_index()
    df.index.name = "time"
    df.to_csv(path)
    return df[["open", "high", "low", "close", "volume"]]


def validate_candle_coverage(frames):
    warmup_days = pd.date_range(
        HISTORY_START, OOS_START - pd.Timedelta(days=1), freq="1D", tz="UTC"
    )
    oos_days = pd.date_range(
        OOS_START, OOS_END - pd.Timedelta(days=1), freq="1D", tz="UTC"
    )
    for product, df in frames.items():
        days = pd.DatetimeIndex(df.index).normalize().unique()
        observed = set(days)
        missing_warmup = [day for day in warmup_days if day not in observed]
        if missing_warmup:
            raise RuntimeError(
                f"{product} is missing {len(missing_warmup)} pre-OOS warm-up "
                f"candles; first missing date {missing_warmup[0].date()}."
            )

        final_day = DELISTED_FINAL_DATES.get(product)
        expected = (
            pd.date_range(OOS_START, final_day, freq="1D", tz="UTC")
            if final_day is not None
            else oos_days
        )
        missing = [day for day in expected if day not in observed]
        if missing:
            raise RuntimeError(
                f"{product} is missing {len(missing)} expected OOS candles; "
                f"first missing date {missing[0].date()}."
            )
        actual_last = days.max()
        expected_last = final_day if final_day is not None else oos_days[-1]
        if actual_last != expected_last:
            raise RuntimeError(
                f"{product} last candle is {actual_last.date()}, expected "
                f"{expected_last.date()}."
            )


def _profit_factor(values):
    values = np.asarray(values, dtype=float)
    gains = values[values > 0].sum()
    losses = -values[values < 0].sum()
    if losses > 0:
        return gains / losses
    return np.inf if gains > 0 else np.nan


def _max_drawdown(equity_curve):
    curve = np.asarray(equity_curve, dtype=float)
    peaks = np.maximum.accumulate(curve)
    return float(((peaks - curve) / peaks).max() * 100) if len(curve) else 0.0


def _position_exit(position, frame, signal, index, is_delisted_final, is_oos_final, cfg):
    if index <= position["entry_index"]:
        return None
    row = frame.iloc[index]
    if is_delisted_final:
        return row.close, "forced_delist", cfg.taker
    if row.low <= position["stop"]:
        return min(position["stop"], row.open), "stop", cfg.taker
    if row.high >= position["target"]:
        return position["target"], "target", cfg.maker
    if signal["exit_sig"][index]:
        return row.close, "signal", cfg.taker
    if is_oos_final:
        return row.close, "data_end", cfg.taker
    return None


def simulate_portfolio(
    frames,
    signal_map,
    volume_proxy=UNIVERSE_VOLUME,
    cfg=None,
    start=OOS_START,
    end=OOS_END,
    delisted_final_dates=DELISTED_FINAL_DATES,
    max_positions=2,
    max_total_exposure=0.50,
):
    cfg = cfg or bt.Cfg()
    products = list(frames)
    if set(products) != set(signal_map):
        raise ValueError("Every product must have exactly one frozen signal series.")
    if not set(products).issubset(volume_proxy):
        raise ValueError("Every product needs its frozen pre-window volume proxy.")

    indexes = {
        product: {day.normalize(): i for i, day in enumerate(frames[product].index)}
        for product in products
    }
    last_index = {product: len(frames[product]) - 1 for product in products}
    for product, final_day in delisted_final_dates.items():
        if product in frames:
            actual = frames[product].index[-1].normalize()
            if actual != final_day.normalize():
                raise ValueError(
                    f"{product} final candle {actual.date()} does not match "
                    f"the verified delisting candle {final_day.date()}."
                )

    stats = {
        product: {
            "signals": 0,
            "fee_skips": 0,
            "capacity_skips": 0,
            "fills": 0,
        }
        for product in products
    }
    open_positions = {}
    last_exit_index = {product: -1 for product in products}
    trades = []
    pnl_by_pair_day = defaultdict(float)
    equity = cfg.start_equity
    equity_curve = [equity]
    dates = pd.date_range(start, end - pd.Timedelta(days=1), freq="1D", tz="UTC")
    ordered_products = prioritize_candidates(products, volume_proxy)

    for day in dates:
        bars = {
            product: indexes[product][day]
            for product in products
            if day in indexes[product]
        }
        for product, position in open_positions.items():
            if product in bars:
                position["mark_price"] = float(
                    frames[product].close.iloc[bars[product]]
                )

        exited_today = set()
        day_pnls = []
        for product in ordered_products:
            position = open_positions.get(product)
            if position is None or product not in bars:
                continue
            index = bars[product]
            is_delisted_final = (
                product in delisted_final_dates
                and frames[product].index[index].normalize()
                == delisted_final_dates[product].normalize()
            )
            is_oos_final = day == dates[-1] and index == last_index[product]
            exit_data = _position_exit(
                position,
                frames[product],
                signal_map[product],
                index,
                is_delisted_final,
                is_oos_final,
                cfg,
            )
            if exit_data is None:
                continue

            raw_exit, reason, exit_fee_rate = exit_data
            exit_fill = raw_exit if reason == "target" else raw_exit * (1 - cfg.slip)
            quantity = position["quantity"]
            net_return = (
                exit_fill * (1 - exit_fee_rate)
                / (position["entry_fill"] * (1 + cfg.taker))
                - 1
            )
            gross_return = raw_exit / position["entry_close"] - 1
            net_pnl = position["capital"] * net_return
            gross_pnl = position["capital"] * gross_return
            entry_fee = quantity * position["entry_fill"] * cfg.taker
            exit_fee = quantity * exit_fill * exit_fee_rate
            slippage_cost = quantity * (
                position["entry_fill"] - position["entry_close"]
                + raw_exit - exit_fill
            )
            trade = {
                "product": product,
                "entry_time": position["entry_time"],
                "exit_time": frames[product].index[index],
                "entry_close": position["entry_close"],
                "entry_fill": position["entry_fill"],
                "stop": position["stop"],
                "target": position["target"],
                "exit_raw": raw_exit,
                "exit_fill": exit_fill,
                "reason": reason,
                "bars": index - position["entry_index"],
                "size_frac": position["size_frac"],
                "equity_at_entry": position["equity_at_entry"],
                "allocated_capital": position["capital"],
                "quantity": quantity,
                "gross_return_pct": gross_return * 100,
                "net_return_pct": net_return * 100,
                "gross_pnl_usd": gross_pnl,
                "net_pnl_usd": net_pnl,
                "entry_fee_usd": entry_fee,
                "exit_fee_usd": exit_fee,
                "total_fee_usd": entry_fee + exit_fee,
                "slippage_cost_usd": slippage_cost,
            }
            trades.append(trade)
            day_pnls.append(net_pnl)
            pnl_by_pair_day[(product, day)] += net_pnl
            last_exit_index[product] = index
            exited_today.add(product)
            del open_positions[product]

        if day_pnls:
            equity += sum(day_pnls)
        equity_curve.append(equity)

        candidates = []
        for product in ordered_products:
            index = bars.get(product)
            if (
                index is None
                or index >= last_index[product]
                or product in open_positions
                or product in exited_today
                or index <= last_exit_index[product]
            ):
                continue
            signal = signal_map[product]
            if not signal["entry_ok"][index]:
                continue
            close = float(frames[product].close.iloc[index])
            stop = float(signal["stop"][index])
            if not np.isfinite(stop) or stop >= close:
                continue
            stats[product]["signals"] += 1
            target = close + cfg.rr * (close - stop)
            if cfg.maker + cfg.taker > 0.5 * (target / close - 1):
                stats[product]["fee_skips"] += 1
                continue
            candidates.append((product, index, close, stop, target))

        for product, index, close, stop, target in candidates:
            if len(open_positions) >= max_positions or equity <= 0:
                stats[product]["capacity_skips"] += 1
                continue
            entry_fill = close * (1 + cfg.slip)
            loss_at_stop = 1 - (
                stop * (1 - cfg.slip) * (1 - cfg.taker)
                / (entry_fill * (1 + cfg.taker))
            )
            if not np.isfinite(loss_at_stop) or loss_at_stop <= 0:
                raise ValueError(f"Invalid stop-risk calculation for {product}.")
            risk_fraction = cfg.risk_pct / loss_at_stop
            open_exposure = sum(
                position["quantity"] * position["mark_price"]
                for position in open_positions.values()
            )
            remaining_exposure = max(
                0.0, equity * max_total_exposure - open_exposure
            )
            total_cap_fraction = (
                remaining_exposure * (1 + cfg.taker) / equity
            )
            size_fraction = min(
                risk_fraction, cfg.max_single, total_cap_fraction
            )
            if size_fraction <= 0:
                stats[product]["capacity_skips"] += 1
                continue

            capital = equity * size_fraction
            quantity = capital / (entry_fill * (1 + cfg.taker))
            open_positions[product] = {
                "entry_index": index,
                "entry_time": frames[product].index[index],
                "entry_close": close,
                "entry_fill": entry_fill,
                "stop": stop,
                "target": target,
                "equity_at_entry": equity,
                "size_frac": size_fraction,
                "capital": capital,
                "quantity": quantity,
                "mark_price": close,
            }
            stats[product]["fills"] += 1

    if open_positions:
        raise RuntimeError(
            "Portfolio ended with open positions: "
            + ", ".join(sorted(open_positions))
        )

    trade_df = pd.DataFrame(trades)
    exit_reasons = ("stop", "target", "signal", "forced_delist", "data_end")
    total_net = trade_df.net_pnl_usd.to_numpy() if len(trade_df) else np.array([])
    total_gross = trade_df.gross_pnl_usd.to_numpy() if len(trade_df) else np.array([])
    aggregate = {
        "window_start_utc": start.isoformat(),
        "window_end_inclusive_utc": (end - pd.Timedelta(days=1)).isoformat(),
        "starting_equity_usd": cfg.start_equity,
        "risk_per_trade_pct": cfg.risk_pct * 100,
        "max_asset_exposure_pct": cfg.max_single * 100,
        "max_total_exposure_pct": max_total_exposure * 100,
        "max_open_positions": max_positions,
        "signals": sum(row["signals"] for row in stats.values()),
        "fee_skips": sum(row["fee_skips"] for row in stats.values()),
        "capacity_skips": sum(row["capacity_skips"] for row in stats.values()),
        "fills": len(trade_df),
        "trades": len(trade_df),
        "win_rate_pct": (
            float((trade_df.net_pnl_usd > 0).mean() * 100)
            if len(trade_df)
            else np.nan
        ),
        "gross_pf": _profit_factor(total_gross),
        "net_pf": _profit_factor(total_net),
        "gross_return_pct": (
            float(total_gross.sum() / cfg.start_equity * 100)
            if len(total_gross)
            else 0.0
        ),
        "net_return_pct": (equity / cfg.start_equity - 1) * 100,
        "max_dd_pct": _max_drawdown(equity_curve),
        "fees_usd": (
            float(trade_df.total_fee_usd.sum()) if len(trade_df) else 0.0
        ),
        "slippage_cost_usd": (
            float(trade_df.slippage_cost_usd.sum()) if len(trade_df) else 0.0
        ),
        "ending_equity_usd": equity,
    }
    for reason in exit_reasons:
        aggregate[f"exit_{reason}"] = (
            int((trade_df.reason == reason).sum()) if len(trade_df) else 0
        )

    per_pair = []
    for product in ordered_products:
        pair_trades = (
            trade_df[trade_df["product"] == product]
            if len(trade_df)
            else trade_df
        )
        pair_net = (
            pair_trades.net_pnl_usd.to_numpy()
            if len(pair_trades)
            else np.array([])
        )
        pair_gross = (
            pair_trades.gross_pnl_usd.to_numpy()
            if len(pair_trades)
            else np.array([])
        )
        pair_curve = [cfg.start_equity]
        pair_equity = cfg.start_equity
        for day in dates:
            pair_equity += pnl_by_pair_day[(product, day)]
            pair_curve.append(pair_equity)
        row = {
            "product": product,
            "prewindow_avg_daily_usd_volume_proxy": volume_proxy[product],
            **stats[product],
            "trades": len(pair_trades),
            "gross_pf": _profit_factor(pair_gross),
            "net_pf": _profit_factor(pair_net),
            "gross_return_pct": (
                float(pair_gross.sum() / cfg.start_equity * 100)
                if len(pair_gross)
                else 0.0
            ),
            "net_return_pct_contribution": (
                float(pair_net.sum() / cfg.start_equity * 100)
                if len(pair_net)
                else 0.0
            ),
            "max_dd_pct_contribution": _max_drawdown(pair_curve),
            "fees_usd": (
                float(pair_trades.total_fee_usd.sum())
                if len(pair_trades)
                else 0.0
            ),
        }
        for reason in exit_reasons:
            row[f"exit_{reason}"] = (
                int((pair_trades.reason == reason).sum())
                if len(pair_trades)
                else 0
            )
        per_pair.append(row)

    return aggregate, pd.DataFrame(per_pair), trade_df


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", default="events.csv")
    parser.add_argument("--cache", default=os.path.join("cache", "multiasset_daily"))
    parser.add_argument("--out", default="out")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    cfg = bt.Cfg()
    cfg.start_equity = 1000.0
    cfg.risk_pct = 0.005
    cfg.max_single = 0.20
    cfg.allow_friday_swing = False

    events = bt.load_events(args.events, before=OOS_END)
    if events is None or events.empty:
        raise SystemExit("STOP: verified-in-window events.csv data is required.")

    frames = {}
    for product in UNIVERSE_VOLUME:
        frames[product] = fetch_product_candles(product, args.cache, args.refresh)
        print(
            f"{product}: {len(frames[product])} daily candles, "
            f"{frames[product].index.min().date()}.."
            f"{frames[product].index.max().date()}"
        )
    validate_candle_coverage(frames)

    signals = {
        product: dict(
            zip(
                ("entry_ok", "stop", "exit_sig", "flat", "day"),
                frozen.daily_breakout_signals(frame, events, cfg),
            )
        )
        for product, frame in frames.items()
    }
    aggregate, per_pair, trades = simulate_portfolio(
        frames, signals, cfg=cfg
    )
    aggregate["oos_event_rows"] = int(
        ((events >= OOS_START) & (events < OOS_END)).sum()
    )
    aggregate["portfolio_label"] = "exploratory / non-pristine"
    aggregate["hold_disposition"] = "HOLD"
    gates, passed = bt.verdict(
        {
            "trades": aggregate["trades"],
            "pf_net": aggregate["net_pf"],
            "mdd": aggregate["max_dd_pct"],
        },
        cfg,
    )
    aggregate["gate_trades"] = "PASS" if gates["trades"] else "FAIL"
    aggregate["gate_net_pf"] = "PASS" if gates["pf"] else "FAIL"
    aggregate["gate_max_dd"] = "PASS" if gates["mdd"] else "FAIL"
    aggregate["stage1_gates"] = "PASS" if passed else "FAIL"

    os.makedirs(args.out, exist_ok=True)
    pd.DataFrame([aggregate]).to_csv(
        bt.safe_output_path(args.out, "multiasset_daily_oos_summary.csv"),
        index=False,
    )
    per_pair.to_csv(
        bt.safe_output_path(args.out, "multiasset_daily_oos_per_pair.csv"),
        index=False,
    )
    trades.to_csv(
        bt.safe_output_path(args.out, "multiasset_daily_oos_trades.csv"),
        index=False,
    )
    print("\nAggregate portfolio metrics")
    print(pd.DataFrame([aggregate]).to_string(index=False))
    print("\nPer-pair metrics")
    print(per_pair.to_string(index=False))


if __name__ == "__main__":
    main()
