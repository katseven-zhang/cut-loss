import math
import pathlib
import sys
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ashare_core as ac  # noqa: E402
import backtest as bt  # noqa: E402


def run(rows, **overrides):
    options = {
        "profile": "balanced",
        "fee_bps": 0.0,
        "slippage_bps": 0.0,
        "stop_atr": 1.2,
        "target_r": 2.0,
        "max_hold": 20,
        "min_hold": 1,
    }
    options.update(overrides)
    return bt.run(rows, **options)


class ValidationTests(unittest.TestCase):
    def test_rejects_non_finite_impossible_ohlc_time_and_limit_data(self):
        valid = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100},
            {"timestamp": "t1", "open": 100, "high": 101, "low": 99, "close": 100},
            {"timestamp": "t2", "open": 100, "high": 101, "low": 99, "close": 100},
        ]
        bad_nan = [dict(row) for row in valid]
        bad_nan[1]["close"] = math.inf
        with self.assertRaisesRegex(ValueError, "有限数字"):
            run(bad_nan)

        bad_ohlc = [dict(row) for row in valid]
        bad_ohlc[1].update({"open": 100, "high": 99, "low": 98, "close": 100})
        with self.assertRaisesRegex(ValueError, "high"):
            run(bad_ohlc)

        bad_time = [dict(row) for row in valid]
        bad_time[2]["timestamp"] = "t1"
        with self.assertRaisesRegex(ValueError, "严格递增"):
            run(bad_time)

        bad_limit = [dict(row) for row in valid]
        bad_limit[1]["up_limit"] = 100.5
        with self.assertRaisesRegex(ValueError, "up_limit"):
            run(bad_limit)

    def test_rejects_invalid_parameters_and_enforces_t_plus_one_minimum(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100},
            {"timestamp": "t1", "open": 100, "high": 101, "low": 99, "close": 100},
            {"timestamp": "t2", "open": 100, "high": 101, "low": 99, "close": 100},
        ]
        with self.assertRaisesRegex(ValueError, "slippage_bps"):
            run(rows, slippage_bps=-1)
        with self.assertRaisesRegex(ValueError, r"T\+1"):
            run(rows, min_hold=0)


class ExecutionTests(unittest.TestCase):
    def test_t_plus_one_defers_entry_bar_stop_to_following_bar(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100,
             "side": 1, "signal_score": 3, "stop": 95, "target": 120},
            {"timestamp": "t1", "open": 100, "high": 101, "low": 90, "close": 91},
            {"timestamp": "t2", "open": 92, "high": 94, "low": 90, "close": 93},
        ]
        trade = run(rows)["trades"][0]
        self.assertEqual(trade["entry_at"], "t1")
        self.assertEqual(trade["exit_at"], "t2")
        self.assertEqual(trade["reason"], "stop_gap")
        self.assertEqual(trade["exit_reference_price"], 92)

    def test_entry_is_cancelled_when_next_open_is_beyond_user_stop(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100,
             "side": 1, "signal_score": 3, "stop": 95, "target": 120},
            {"timestamp": "t1", "open": 90, "high": 92, "low": 89, "close": 91},
            {"timestamp": "t2", "open": 91, "high": 92, "low": 90, "close": 91},
        ]
        result = run(rows)
        self.assertEqual(result["trades"], [])
        self.assertEqual(result["skipped_entries"][0]["reason"], "open_beyond_user_stop")

    def test_limit_up_open_blocks_entry(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100,
             "side": 1, "signal_score": 3, "stop": 95, "target": 120},
            {"timestamp": "t1", "open": 110, "high": 110, "low": 110, "close": 110, "up_limit": 110, "down_limit": 90},
            {"timestamp": "t2", "open": 109, "high": 110, "low": 108, "close": 109, "up_limit": 121, "down_limit": 99},
        ]
        result = run(rows)
        self.assertEqual(result["trades"], [])
        self.assertEqual(result["skipped_entries"][0]["reason"], "entry_blocked_limit_up")

    def test_locked_limit_down_blocks_exit_and_end_does_not_force_fill(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100,
             "side": 1, "signal_score": 3, "stop": 95, "target": 120},
            {"timestamp": "t1", "open": 100, "high": 101, "low": 99, "close": 100, "up_limit": 110, "down_limit": 90},
            {"timestamp": "t2", "open": 90, "high": 90, "low": 90, "close": 90, "up_limit": 110, "down_limit": 90},
            {"timestamp": "t3", "open": 90, "high": 90, "low": 90, "close": 90, "up_limit": 99, "down_limit": 90},
        ]
        result = run(rows)
        self.assertEqual(result["trades"], [])
        self.assertEqual(result["blocked_limit_down_exits"], 2)
        self.assertIsNotNone(result["open_position"])
        self.assertEqual(result["open_position"]["exit_status"], "not_forced_at_end_of_data")

    def test_mark_to_market_drawdown_and_open_position_excursions(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100,
             "side": 1, "signal_score": 3, "stop": 1, "target": 200},
            {"timestamp": "t1", "open": 100, "high": 101, "low": 99, "close": 100},
            {"timestamp": "t2", "open": 100, "high": 101, "low": 10, "close": 20},
            {"timestamp": "t3", "open": 20, "high": 106, "low": 19, "close": 105},
        ]
        result = run(rows)
        self.assertAlmostEqual(result["summary"]["mark_to_market_max_drawdown_pct"], 80.0)
        self.assertAlmostEqual(result["summary"]["closed_trade_max_drawdown_pct"], 0.0)
        self.assertEqual(result["trades"], [])
        self.assertAlmostEqual(result["open_position"]["mae_pct"], -90.0)
        self.assertAlmostEqual(result["open_position"]["mfe_pct"], 6.0)

    def test_fees_use_entry_and_exit_notional_and_cost_is_split(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100,
             "side": 1, "signal_score": 3, "stop": 90, "target": 110},
            {"timestamp": "t1", "open": 100, "high": 105, "low": 99, "close": 100, "funding_rate": 0.001},
            {"timestamp": "t2", "open": 100, "high": 111, "low": 99, "close": 110},
        ]
        trade = run(rows, fee_bps=100)["trades"][0]
        self.assertAlmostEqual(trade["entry_fee_return"], 0.01)
        self.assertAlmostEqual(trade["exit_fee_return"], 0.011)
        self.assertAlmostEqual(trade["funding_cost_return"], 0.001)
        self.assertAlmostEqual(trade["cost_return"], 0.022)

    def test_signal_on_exit_bar_can_enter_after_t_plus_one_exit(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100,
             "side": 1, "signal_score": 3, "stop": 95, "target": 105},
            {"timestamp": "t1", "open": 100, "high": 106, "low": 99, "close": 104},
            {"timestamp": "t2", "open": 104, "high": 106, "low": 103, "close": 105,
             "side": 1, "signal_score": 3, "stop": 100, "target": 110},
            {"timestamp": "t3", "open": 105, "high": 106, "low": 104, "close": 105},
            {"timestamp": "t4", "open": 105, "high": 111, "low": 104, "close": 110},
        ]
        result = run(rows)
        self.assertEqual(len(result["trades"]), 2)
        self.assertEqual(result["trades"][1]["entry_at"], "t3")
        self.assertEqual(result["trades"][1]["exit_at"], "t4")

    def test_result_echoes_live_profile_and_a_share_execution_rules(self):
        rows = [
            {"timestamp": "t0", "open": 100, "high": 101, "low": 99, "close": 100},
            {"timestamp": "t1", "open": 100, "high": 101, "low": 99, "close": 100},
            {"timestamp": "t2", "open": 100, "high": 101, "low": 99, "close": 100},
        ]
        result = run(rows, profile="active", fee_bps=4, slippage_bps=2, max_hold=12)
        self.assertEqual(result["config"]["profile_mapping"], ac.profile_config("active"))
        self.assertEqual(result["config"]["min_signal_score"], ac.profile_config("active")["min_signal_score"])
        self.assertEqual(result["config"]["min_hold_bars_before_exit"], 1)
        self.assertIn("never force", result["config"]["end_of_data"])


if __name__ == "__main__":
    unittest.main()
