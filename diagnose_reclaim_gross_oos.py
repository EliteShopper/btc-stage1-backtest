#!/usr/bin/env python3
"""Diagnostic-only fee-filter bypass for the frozen reclaim OOS hypothesis."""
import argparse
import os

import numpy as np
import pandas as pd

import backtest_stage1 as bt
import research_reclaim_oos as reclaim_oos


def gross_pnl_contributions(trades, start_equity):
    equity = start_equity
    contributions = []
    records = list(trades.itertuples())
    for row in records:
        contributions.append(equity * row.size_frac * row.gross_ret)
        equity += equity * row.size_frac * row.net_ret
    return records, np.asarray(contributions, dtype=float)


def profit_factor(values):
    values = np.asarray(values, dtype=float)
    wins = values[values > 0].sum()
    losses = -values[values < 0].sum()
    return wins / losses if losses else (np.inf if wins else np.nan)


def gross_pf_without_top_winners(trades, cfg, contributions, count):
    winners = np.flatnonzero(contributions > 0)
    removed = set(winners[np.argsort(contributions[winners])[-count:]]) if len(winners) else set()
    if not removed or len(removed) == len(trades):
        return np.nan

    equity = cfg.start_equity
    retained = []
    for index, row in enumerate(trades.itertuples()):
        if index in removed:
            continue
        retained.append(equity * row.size_frac * row.gross_ret)
        equity += equity * row.size_frac * row.net_ret
    return profit_factor(retained)


def equal_weight_gross_pf_without_top_winners(trades, count):
    gross_returns = trades.gross_ret.to_numpy(dtype=float)
    winners = np.flatnonzero(gross_returns > 0)
    removed = set(winners[np.argsort(gross_returns[winners])[-count:]]) if len(winners) else set()
    if not removed or len(removed) == len(trades):
        return np.nan
    return profit_factor(np.delete(gross_returns, list(removed)))


def execute(df, signals, stop, day, flat, cfg, diagnostic):
    return bt.run_strategy(
        "1HTrend_15mReclaim_OOS",
        df,
        900,
        signals,
        stop,
        np.zeros(len(df), dtype=bool),
        flat,
        cfg,
        False,
        True,
        day,
        diagnostic_include_fee_skips=diagnostic,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", default="events.csv")
    parser.add_argument("--cache", default="cache")
    parser.add_argument("--out", default="out")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    events = bt.load_events(args.events, before=reclaim_oos.OOS_END)
    if events is None or events.empty:
        raise SystemExit("STOP: verified-in-window event data is required for this OOS diagnostic.")

    df = bt.fetch_candles(
        900, reclaim_oos.TRAIN_START, reclaim_oos.OOS_END, args.cache, args.refresh
    )
    df = df[(df.index >= reclaim_oos.TRAIN_START) & (df.index < reclaim_oos.OOS_END)]
    if (
        df.empty
        or df.index.min() > reclaim_oos.TRAIN_START
        or df.index.max() < reclaim_oos.OOS_END - pd.Timedelta(minutes=15)
    ):
        raise SystemExit("STOP: cached candles do not cover the frozen train/OOS window.")

    cfg = bt.Cfg()
    entry_ok, stop, day, flat = reclaim_oos.reclaim_signals(df, events, cfg)
    in_oos = np.asarray(df.index >= reclaim_oos.OOS_START)
    signals = entry_ok & in_oos

    production_trades, production_info = execute(df, signals, stop, day, flat, cfg, False)
    hypothetical_trades, diagnostic_info = execute(df, signals, stop, day, flat, cfg, True)

    production_metrics = bt.metrics(production_trades, cfg)
    production_gates, production_passed = bt.verdict(production_metrics, cfg)
    hypothetical_metrics = bt.metrics(hypothetical_trades, cfg)
    _, gross_contributions = gross_pnl_contributions(hypothetical_trades, cfg.start_equity)
    positive = gross_contributions[gross_contributions > 0]
    top3_share = (
        positive[np.argsort(positive)[-3:]].sum() / positive.sum() * 100
        if positive.sum() > 0
        else np.nan
    )

    row = {
        "diagnostic_only": True,
        "tradable_under_fee_filter": False,
        "hypothesis": "Frozen 1H EMA50>EMA200 + 15m EMA21 reclaim; unchanged 1.5 ATR stop / 2R target",
        "oos_start_utc": reclaim_oos.OOS_START.isoformat(),
        "oos_end_exclusive_utc": reclaim_oos.OOS_END.isoformat(),
        "production_signals": production_info["signals"],
        "production_fee_skips": production_info["fee_skips"],
        "production_executable_fills": len(production_trades),
        "production_gross_pf": production_metrics["pf_gross"],
        "production_net_pf": production_metrics["pf_net"],
        "production_mdd_pct": production_metrics["mdd"],
        "production_gate_trades": "PASS" if production_gates["trades"] else "FAIL",
        "production_gate_pf": "PASS" if production_gates["pf"] else "FAIL",
        "production_gate_mdd": "PASS" if production_gates["mdd"] else "FAIL",
        "production_stage1": "PASS" if production_passed else "FAIL",
        "diagnostic_considered_signals": diagnostic_info["signals"],
        "diagnostic_signals_not_considered_due_to_position_occupancy": max(
            0, production_info["signals"] - diagnostic_info["signals"]
        ),
        "diagnostic_hypothetical_fills": len(hypothetical_trades),
        "diagnostic_gross_wins": int((hypothetical_trades.gross_ret > 0).sum())
        if not hypothetical_trades.empty else 0,
        "diagnostic_gross_losses": int((hypothetical_trades.gross_ret < 0).sum())
        if not hypothetical_trades.empty else 0,
        "diagnostic_gross_pf": hypothetical_metrics["pf_gross"],
        "diagnostic_equal_weight_gross_pf": profit_factor(hypothetical_trades.gross_ret)
        if not hypothetical_trades.empty else np.nan,
        "diagnostic_net_pf_with_full_cost_model": hypothetical_metrics["pf_net"],
        "diagnostic_net_return_pct_with_full_cost_model": hypothetical_metrics["net_ret_pct"],
        "diagnostic_max_dd_pct_with_full_cost_model": hypothetical_metrics["mdd"],
        "gross_pf_excluding_top_1_winner": gross_pf_without_top_winners(
            hypothetical_trades, cfg, gross_contributions, 1
        ),
        "gross_pf_excluding_top_3_winners": gross_pf_without_top_winners(
            hypothetical_trades, cfg, gross_contributions, 3
        ),
        "equal_weight_gross_pf_excluding_top_1_winner": equal_weight_gross_pf_without_top_winners(
            hypothetical_trades, 1
        ),
        "equal_weight_gross_pf_excluding_top_3_winners": equal_weight_gross_pf_without_top_winners(
            hypothetical_trades, 3
        ),
        "top_3_share_of_positive_gross_pnl_pct": top3_share,
        "top_3_share_of_positive_gross_returns_pct": (
            hypothetical_trades.gross_ret.nlargest(3).sum()
            / hypothetical_trades.loc[hypothetical_trades.gross_ret > 0, "gross_ret"].sum()
            * 100
        ) if not hypothetical_trades.empty and positive.sum() > 0 else np.nan,
        "fee_filter_bypassed_for_diagnostic_only": True,
        "maker_fee": cfg.maker,
        "taker_fee": cfg.taker,
        "slippage_per_market_fill": cfg.slip,
        "round_trip_fee_drag_filter_retained_for_production": True,
    }
    if not hypothetical_trades.empty:
        for reason, count in hypothetical_trades.reason.value_counts().items():
            row[f"hypothetical_exit_{reason}"] = int(count)
    else:
        row["hypothetical_exit_reasons"] = "none"

    os.makedirs(args.out, exist_ok=True)
    report_path = bt.safe_output_path(
        args.out, "fee_diagnostic_1h_trend_15m_reclaim_oos.csv"
    )
    pd.DataFrame([row]).to_csv(report_path, index=False)
    if not hypothetical_trades.empty:
        hypothetical_trades.to_csv(
            bt.safe_output_path(args.out, "trades_1h_trend_15m_reclaim_fee_diag.csv"),
            index=False,
        )

    print("DIAGNOSTIC ONLY: fee-filter-bypassed trades are hypothetical, not executable.")
    print(pd.DataFrame([row]).to_string(index=False))
    print(f"Wrote {report_path}")


if __name__ == "__main__":
    main()
