import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

import backtest_stage1 as backtest
import numpy as np
import pandas as pd
import summarize_results
import research_reclaim_oos as reclaim_oos
import research_daily_breakout_oos as daily_breakout_oos
import research_multiasset_daily_oos as multiasset_daily_oos


class FeeSensitivityTests(unittest.TestCase):
    def test_flag_distinguishes_fee_erased_gross_edge_from_net_edge(self):
        cfg = backtest.Cfg()
        self.assertEqual(
            backtest.fee_sensitivity_flag({"trades": 10, "pf_gross": 1.5, "pf_net": 1.1}, cfg),
            "GROSS_EDGE_ERASED_BY_FEES",
        )
        self.assertEqual(
            backtest.fee_sensitivity_flag({"trades": 10, "pf_gross": 1.5, "pf_net": 1.3}, cfg),
            "NET_PF_ABOVE_THRESHOLD",
        )

    def test_flag_handles_no_edge_and_no_trades(self):
        cfg = backtest.Cfg()
        self.assertEqual(
            backtest.fee_sensitivity_flag({"trades": 10, "pf_gross": 1.0, "pf_net": 0.5}, cfg),
            "NO_GROSS_EDGE",
        )
        self.assertEqual(
            backtest.fee_sensitivity_flag({"trades": 0, "pf_gross": float("nan"), "pf_net": float("nan")}, cfg),
            "NO_TRADES",
        )


class OutputFilenameTests(unittest.TestCase):
    def test_sanitizes_strategy_labels_and_preserves_existing_names(self):
        self.assertEqual(
            backtest.safe_output_path("out", "trades_3a_Pullback_RSI<35.csv"),
            os.path.join("out", "trades_3a_Pullback_RSIlt35.csv"),
        )

    def test_strips_path_components_and_windows_invalid_characters(self):
        path = backtest.safe_output_path("out", r"..\evil:name?.csv")
        self.assertEqual(path, os.path.join("out", "evil_name.csv"))
        self.assertEqual(os.path.dirname(path), "out")


class EventDataTests(unittest.TestCase):
    def test_future_events_are_warned_and_excluded_at_data_end(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "events.csv")
            pd.DataFrame(
                {"datetime_utc": ["2026-12-22T13:30:00Z", "2026-12-24T13:30:00Z"]}
            ).to_csv(path, index=False)
            output = StringIO()
            with redirect_stdout(output):
                events = backtest.load_events(path, before="2026-12-23T00:00:00Z")
        self.assertEqual(events.tolist(), [pd.Timestamp("2026-12-22T13:30:00Z")])
        self.assertIn("ignoring 1 event(s)", output.getvalue())

    def test_future_only_event_file_has_no_usable_dates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "events.csv")
            pd.DataFrame(
                {"datetime_utc": ["2026-12-24T13:30:00Z"]}
            ).to_csv(path, index=False)
            output = StringIO()
            with redirect_stdout(output):
                events = backtest.load_events(path, before="2026-12-23T00:00:00Z")
        self.assertTrue(events.empty)
        self.assertIn("ignoring 1 event(s)", output.getvalue())


class MarkdownReportTests(unittest.TestCase):
    def test_pipe_table_escapes_pipes_and_renders_missing_cells(self):
        table = summarize_results.markdown_table(
            pd.DataFrame({"run": ["a|b"], "value": [float("nan")]})
        )
        self.assertEqual(
            table,
            "| run | value |\n| --- | --- |\n| a\\|b |  |",
        )


class ReclaimOosTests(unittest.TestCase):
    def test_hourly_state_is_only_available_after_its_close(self):
        hourly_index = pd.date_range("2026-01-01T09:00:00Z", periods=2, freq="1h")
        closes = pd.date_range("2026-01-01T09:15:00Z", periods=3, freq="45min")
        state = pd.Series([True, False], index=hourly_index)
        self.assertEqual(
            reclaim_oos.align_hourly_state(state, closes).tolist(),
            [False, True, True],
        )

    def test_fee_filter_is_enforced_by_default_and_bypass_is_explicitly_diagnostic(self):
        index = pd.date_range("2026-01-05T15:00:00Z", periods=3, freq="15min")
        candles = pd.DataFrame(
            {
                "open": [100.0, 100.0, 100.0],
                "high": [100.2, 100.2, 101.1],
                "low": [99.9, 99.8, 100.4],
                "close": [100.0, 100.0, 101.0],
            },
            index=index,
        )
        inputs = (
            "fee-check",
            candles,
            900,
            np.array([True, False, False]),
            np.array([99.5, 99.5, 99.5]),
            np.zeros(3, dtype=bool),
            np.zeros(3, dtype=bool),
            backtest.Cfg(),
            False,
            True,
            np.array(index.date),
        )
        production_trades, production_info = backtest.run_strategy(*inputs)
        diagnostic_trades, diagnostic_info = backtest.run_strategy(
            *inputs, diagnostic_include_fee_skips=True
        )
        self.assertTrue(production_trades.empty)
        self.assertEqual(production_info["fee_skips"], 1)
        self.assertEqual(len(diagnostic_trades), 1)
        self.assertEqual(diagnostic_trades.iloc[0]["reason"], "target")
        self.assertEqual(diagnostic_info["fee_skips"], 1)


class DailyBreakoutOosTests(unittest.TestCase):
    def test_daily_breakout_uses_prior_completed_twenty_day_high(self):
        index = pd.date_range("2023-12-24T00:00:00Z", periods=229, freq="1D")
        close = np.arange(100.0, 100.0 + len(index))
        candles = pd.DataFrame(
            {
                "open": close - 0.2,
                "high": close + 0.2,
                "low": close - 0.5,
                "close": close,
                "volume": np.ones(len(close)),
            },
            index=index,
        )
        entry_ok, stop, exit_sig, flat, _ = daily_breakout_oos.daily_breakout_signals(
            candles, None, backtest.Cfg()
        )
        self.assertTrue(entry_ok[-1])
        self.assertLess(stop[-1], candles.close.iloc[-1])
        self.assertFalse(exit_sig[-1])
        self.assertFalse(flat[-1])


class MultiAssetDailyOosTests(unittest.TestCase):
    def test_candidate_priority_uses_volume_then_alphabetical_ticker(self):
        self.assertEqual(
            multiasset_daily_oos.prioritize_candidates(
                ["B-USD", "C-USD", "A-USD"],
                {"A-USD": 10.0, "B-USD": 10.0, "C-USD": 20.0},
            ),
            ["C-USD", "A-USD", "B-USD"],
        )

    def test_delisted_position_closes_at_final_candle_and_stops_signaling(self):
        index = pd.date_range("2024-01-01T00:00:00Z", periods=3, freq="1D")
        candles = pd.DataFrame(
            {
                "open": [100.0, 100.0, 100.0],
                "high": [101.0, 101.0, 125.0],
                "low": [99.0, 99.0, 80.0],
                "close": [100.0, 100.0, 100.0],
                "volume": [1.0, 1.0, 1.0],
            },
            index=index,
        )
        signals = {
            "A-USD": {
                "entry_ok": np.array([True, True, True]),
                "stop": np.array([90.0, 90.0, 90.0]),
                "exit_sig": np.array([False, False, False]),
            }
        }
        cfg = backtest.Cfg()
        cfg.start_equity = 1000.0
        cfg.risk_pct = 0.005
        aggregate, per_pair, trades = multiasset_daily_oos.simulate_portfolio(
            {"A-USD": candles},
            signals,
            volume_proxy={"A-USD": 1.0},
            cfg=cfg,
            start=index[0],
            end=index[-1] + pd.Timedelta(days=1),
            delisted_final_dates={"A-USD": index[-1]},
        )
        self.assertEqual(aggregate["fills"], 1)
        self.assertEqual(aggregate["exit_forced_delist"], 1)
        self.assertEqual(per_pair.iloc[0]["signals"], 1)
        self.assertEqual(trades.iloc[0]["reason"], "forced_delist")
        self.assertGreater(trades.iloc[0]["total_fee_usd"], 0)
        self.assertEqual(trades.iloc[0]["exit_time"], index[-1])
        self.assertEqual(trades.iloc[0]["exit_raw"], candles.close.iloc[-1])
        self.assertAlmostEqual(
            trades.iloc[0]["exit_fill"],
            candles.close.iloc[-1] * (1 - cfg.slip),
        )
        self.assertAlmostEqual(
            trades.iloc[0]["exit_fee_usd"],
            trades.iloc[0]["quantity"]
            * trades.iloc[0]["exit_fill"]
            * cfg.taker,
        )

    def test_same_close_collision_uses_volume_priority_with_one_open_slot(self):
        index = pd.date_range("2024-01-01T00:00:00Z", periods=3, freq="1D")
        candles = pd.DataFrame(
            {
                "open": [100.0, 100.0, 100.0],
                "high": [101.0, 101.0, 101.0],
                "low": [99.0, 99.0, 99.0],
                "close": [100.0, 100.0, 100.0],
                "volume": [1.0, 1.0, 1.0],
            },
            index=index,
        )
        frames = {"A-USD": candles.copy(), "B-USD": candles.copy()}
        signals = {
            product: {
                "entry_ok": np.array([True, False, False]),
                "stop": np.array([90.0, 90.0, 90.0]),
                "exit_sig": np.array([False, False, False]),
            }
            for product in frames
        }
        cfg = backtest.Cfg()
        cfg.start_equity = 1000.0
        aggregate, per_pair, _ = multiasset_daily_oos.simulate_portfolio(
            frames,
            signals,
            volume_proxy={"A-USD": 10.0, "B-USD": 20.0},
            cfg=cfg,
            start=index[0],
            end=index[-1] + pd.Timedelta(days=1),
            delisted_final_dates={},
            max_positions=1,
        )
        self.assertEqual(aggregate["fills"], 1)
        self.assertEqual(
            per_pair.loc[per_pair["product"] == "B-USD", "fills"].iloc[0], 1
        )
        self.assertEqual(
            per_pair.loc[per_pair["product"] == "A-USD", "capacity_skips"].iloc[0],
            1,
        )

    def test_fee_drag_filter_skips_unviable_entry(self):
        index = pd.date_range("2024-01-01T00:00:00Z", periods=3, freq="1D")
        candles = pd.DataFrame(
            {
                "open": [100.0, 100.0, 100.0],
                "high": [100.1, 100.1, 100.1],
                "low": [99.9, 99.9, 99.9],
                "close": [100.0, 100.0, 100.0],
                "volume": [1.0, 1.0, 1.0],
            },
            index=index,
        )
        signals = {
            "A-USD": {
                "entry_ok": np.array([True, False, False]),
                "stop": np.array([99.5, 99.5, 99.5]),
                "exit_sig": np.array([False, False, False]),
            }
        }
        aggregate, _, trades = multiasset_daily_oos.simulate_portfolio(
            {"A-USD": candles},
            signals,
            volume_proxy={"A-USD": 1.0},
            start=index[0],
            end=index[-1] + pd.Timedelta(days=1),
            delisted_final_dates={},
        )
        self.assertEqual(aggregate["signals"], 1)
        self.assertEqual(aggregate["fee_skips"], 1)
        self.assertEqual(aggregate["fills"], 0)
        self.assertTrue(trades.empty)


if __name__ == "__main__":
    unittest.main()
