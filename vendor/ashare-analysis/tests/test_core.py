import pathlib
import io
import json
import runpy
import sys
import unittest
from datetime import datetime
from contextlib import redirect_stdout
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ashare_core as ac  # noqa: E402


class MultiTimeframeSummaryTests(unittest.TestCase):
    def test_missing_period_blocks_high_confidence_and_sets_no_trade(self):
        state = ac.summarize_mtf([
            ("60分", None, None),
            ("日", 1, 55.0),
            ("周", 1, 54.0),
            ("月", 1, 52.0),
        ])

        self.assertTrue(state["no_trade"])
        self.assertEqual(state["data_quality"]["status"], "NO_TRADE")
        self.assertEqual(state["data_quality"]["missing_timeframes"], ["60分"])
        self.assertNotIn("高信心", state["resonance"])

    def test_complete_same_direction_can_describe_resonance(self):
        state = ac.summarize_mtf([
            ("60分", 1, 55.0),
            ("日", 1, 55.0),
            ("周", 1, 55.0),
            ("月", 1, 55.0),
        ])

        self.assertFalse(state["no_trade"])
        self.assertTrue(state["data_quality"]["trade_ready"])
        self.assertIn("多头共振", state["resonance"])

    def test_forming_raw_bar_uses_previous_close_and_marks_caution(self):
        state = ac.summarize_mtf([
            {"tf": label, "dir": 1, "rsi": 55.0, "raw_last_bar_closed": label != "月"}
            for label in ("60分", "日", "周", "月")
        ])

        self.assertFalse(state["no_trade"])
        self.assertEqual(state["data_quality"]["status"], "CAUTION")
        self.assertEqual(state["data_quality"]["unclosed_timeframes"], ["月"])
        self.assertIn("上一已收盘K", state["resonance"])


class ProfileTests(unittest.TestCase):
    def test_profiles_are_available_and_copied(self):
        config = ac.profile_config("balanced")
        self.assertEqual(config["label"], "均衡")
        config["label"] = "mutated"
        self.assertEqual(ac.profile_config("balanced")["label"], "均衡")

    def test_profiles_have_executable_numeric_semantics(self):
        conservative = ac.profile_config("conservative")
        balanced = ac.profile_config("balanced")
        active = ac.profile_config("active")

        self.assertEqual(conservative["confirmed_closes"], 2)
        self.assertEqual(conservative["risk_fraction"], 0.5)
        self.assertEqual(conservative["min_signal_score"], 3.0)
        self.assertEqual(balanced["confirmed_closes"], 1)
        self.assertEqual(active["risk_fraction"], 1.0)

    def test_unknown_profile_is_rejected(self):
        with self.assertRaises(ValueError):
            ac.profile_config("unknown")


class CoreDataTests(unittest.TestCase):
    def test_non_finite_numbers_and_missing_flow_are_not_treated_as_signals(self):
        self.assertIsNone(ac.num(float("nan")))
        self.assertIsNone(ac.num(float("inf")))
        label, score = ac._t_mainflow5([{"main": None}] * 5)
        self.assertIn("缺", label)
        self.assertEqual(score, 0)

    def test_beijing_920_code_uses_zero_market_prefix(self):
        self.assertEqual(ac.secid("920027"), ("0.920027", "920027"))
        self.assertEqual(ac.tencent_sym("920027"), "bj920027")

    def test_swing_windows_require_their_full_lookback(self):
        def fixture(count):
            closes = [float(index + 1) for index in range(count)]
            return {
                "close": closes,
                "high": [value + 1 for value in closes],
                "low": [max(value - 1, 0.1) for value in closes],
            }

        short = ac.build_tech(fixture(19))
        medium = ac.build_tech(fixture(20))
        long = ac.build_tech(fixture(60))

        self.assertIsNone(short["swing_high_20"])
        self.assertIsNotNone(medium["swing_high_20"])
        self.assertIsNone(medium["swing_high_60"])
        self.assertIsNotNone(long["swing_high_60"])

    def test_eastmoney_kline_skips_short_and_non_numeric_rows(self):
        response = {"data": {"klines": [
            "2026-07-10,10,11,12,9,100,1000,1",
            "short,row",
            "2026-07-11,10,—,12,9,100,1000,1",
        ]}}
        with mock.patch.object(ac, "get", return_value=(response, None)):
            kline, error = ac._em_kline("000001", 101, 10)

        self.assertIsNone(error)
        self.assertEqual(kline["close"], [11.0])
        self.assertEqual(kline["malformed_rows"], 2)

    def test_tencent_minute_kline_is_supported_and_normalizes_timestamp(self):
        response = {"data": {"sh600438": {"m60": [
            ["202607211130", "10.00", "10.50", "10.60", "9.90", "1000"],
        ]}}}
        with mock.patch.object(ac, "get", return_value=(response, None)):
            kline, error = ac._tc_kline("600438", 60, 60)

        self.assertIsNone(error)
        self.assertEqual(kline["source"], "腾讯")
        self.assertEqual(kline["date"], ["2026-07-21 11:30:00"])
        self.assertEqual(kline["close"], [10.5])

    def test_sohu_daily_rows_can_be_aggregated_into_weekly_kline(self):
        document = [{"status": 0, "hq": [
            ["2026-07-13", "11.0", "12.0", "1", "9%", "10.5", "12.5", "300", "400", "1.2%"],
            ["2026-07-10", "10.5", "11.0", "1", "10%", "10.0", "11.5", "200", "300", "1.0%"],
            ["2026-07-09", "10.0", "10.5", "0.5", "5%", "9.5", "11.0", "100", "200", "0.8%"],
        ]}]
        payload = "historySearchHandler(" + json.dumps(document) + ")"
        with mock.patch.object(ac, "get_text", return_value=(payload, None)):
            kline, error = ac._sohu_kline("600438", 102, 60)

        self.assertIsNone(error)
        self.assertEqual(kline["source"], "搜狐日线聚合周线")
        self.assertEqual(kline["date"], ["2026-07-10", "2026-07-13"])
        self.assertEqual(kline["open"], [10.0, 11.0])
        self.assertEqual(kline["close"], [11.0, 12.0])
        self.assertEqual(kline["high"], [11.5, 12.5])

    def test_kline_fallback_records_the_actual_upstream_error(self):
        fallback = {
            "date": ["2026-07-20"], "open": [10.0], "close": [10.5],
            "high": [10.6], "low": [9.9], "vol": [100.0],
            "amount": [None], "turnover": [None], "source": "腾讯",
            "malformed_rows": 0,
        }
        errors = []
        with mock.patch.object(ac, "_em_kline", return_value=(None, "RemoteDisconnected")), \
             mock.patch.object(ac, "_tc_kline", return_value=(fallback, None)):
            result = ac.kline("600438", 102, 60, errors)

        self.assertEqual(result["source"], "腾讯")
        self.assertEqual(errors, ["K线102: 东财=RemoteDisconnected→腾讯"])

    def test_sina_realtime_is_available_as_third_quote_source(self):
        quote = ('var hq_str_sh600438="通威股份,10.61,10.60,10.59,10.74,10.52,10.58,10.59,'
                 '34762105,368751208,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,'
                 '2026-07-21,11:30:00,00,";')
        with mock.patch.object(ac, "get_text", return_value=(quote, None)):
            realtime, error = ac._sina_realtime("600438")

        self.assertIsNone(error)
        self.assertEqual(realtime["name"], "通威股份")
        self.assertEqual(realtime["source"], "新浪")
        self.assertAlmostEqual(realtime["chg_pct"], -0.0943396, places=5)

    def test_build_tech_ignores_none_rows(self):
        values = [float(index + 1) for index in range(60)]
        data = {
            "close": values + [None],
            "high": [value + 1 for value in values] + [None],
            "low": [max(value - 1, 0.1) for value in values] + [None],
        }
        self.assertEqual(ac.build_tech(data)["n"], 60)

    def test_open_daily_bar_can_be_trimmed_from_analysis(self):
        raw = ac.annotate_kline({
            "date": ["2026-07-10", "2026-07-13"],
            "open": [10.0, 11.0], "close": [11.0, 11.5],
            "high": [12.0, 12.0], "low": [9.0, 10.5], "source": "fixture",
        }, 101, now=datetime(2026, 7, 13, 10, 0))
        closed = ac.closed_kline(raw)

        self.assertFalse(raw["last_bar_closed"])
        self.assertEqual(closed["date"], ["2026-07-10"])
        self.assertEqual(closed["raw_last_bar_time"], "2026-07-13")
        self.assertTrue(closed["last_bar_closed"])


class AnalyzeOutputTests(unittest.TestCase):
    def test_missing_timeframe_prints_no_trade_not_a_primary_strategy(self):
        closes = [100.0 + index for index in range(120)]
        kline = {
            "date": [f"2026-01-{(index % 28) + 1:02d}" for index in range(120)],
            "open": closes,
            "close": closes,
            "high": [value + 1 for value in closes],
            "low": [value - 1 for value in closes],
            "vol": [1000.0] * len(closes),
            "amount": [100000.0] * len(closes),
            "turnover": [1.0] * len(closes),
            "source": "fixture",
        }
        realtime = {
            "code": "000001", "name": "测试股", "source": "fixture", "price": 220.0,
            "high": 221.0, "low": 218.0, "open": 219.0, "prevclose": 219.0,
            "vol": 1000.0, "amount": 1000000.0, "vol_ratio": 1.0,
            "up_limit": 240.0, "down_limit": 198.0, "pe": 10.0, "pb": 1.0,
            "turnover": 2.0, "chg": 1.0, "chg_pct": 0.5,
        }

        def fake_kline(_code, klt, _lmt, _errors):
            return None if klt == 60 else kline

        output = io.StringIO()
        old_argv = sys.argv
        try:
            sys.argv = ["analyze.py", "000001", "--profile", "active"]
            with mock.patch.object(ac, "realtime", return_value=realtime), \
                 mock.patch.object(ac, "kline", side_effect=fake_kline), \
                 mock.patch.object(ac, "fflow", return_value=None), \
                 mock.patch.object(ac, "lhb", return_value={"on_list": False}), \
                 redirect_stdout(output):
                runpy.run_path(str(ROOT / "scripts" / "analyze.py"), run_name="__main__")
        finally:
            sys.argv = old_argv

        text = output.getvalue()
        payload = json.loads(text.split("----- JSON -----", 1)[1].strip())
        self.assertIn("**数据质量：NO_TRADE", text)
        self.assertIn("**NO_TRADE：是**", text)
        self.assertIn("候选情景", text)
        self.assertNotIn("🟢回踩观察", text)
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertEqual(payload["asset_class"], "china_a_share")
        self.assertEqual(payload["profile"]["name"], "active")
        self.assertFalse(payload["can_form_direction"])
        self.assertFalse(payload["can_size"])
        self.assertEqual(payload["candidates"], [])
        self.assertIsNone(payload["bias"])
        self.assertTrue(payload["reference_levels"])

    def test_core_failure_emits_json_then_exits_nonzero(self):
        output = io.StringIO()
        old_argv = sys.argv
        try:
            sys.argv = ["analyze.py", "920027"]
            with mock.patch.object(ac, "realtime", return_value=None), \
                 mock.patch.object(ac, "kline", return_value=None), \
                 mock.patch.object(ac, "fflow", return_value=None), \
                 mock.patch.object(ac, "lhb", return_value=None), \
                 redirect_stdout(output), self.assertRaises(SystemExit) as raised:
                runpy.run_path(str(ROOT / "scripts" / "analyze.py"), run_name="__main__")
        finally:
            sys.argv = old_argv

        self.assertEqual(raised.exception.code, 1)
        payload = json.loads(output.getvalue().split("----- JSON -----", 1)[1].strip())
        self.assertEqual(payload["instrument"]["code"], "920027")
        self.assertEqual(payload["instrument"]["market"], "BJ")
        self.assertEqual(payload["data_quality"]["status"], "NO_TRADE")
        self.assertTrue(payload["no_trade"])
        self.assertEqual(payload["candidates"], [])

    def test_conservative_profile_changes_candidate_confirmation_and_risk(self):
        closes = [100.0 + index for index in range(120)]
        kline = {
            "date": [f"2025-{(index // 28) + 1:02d}-{(index % 28) + 1:02d}" for index in range(120)],
            "open": closes, "close": closes,
            "high": [value + 1 for value in closes], "low": [value - 1 for value in closes],
            "vol": [1000.0] * 120, "amount": [100000.0] * 120,
            "turnover": [1.0] * 120, "source": "fixture",
            "last_bar_time": "2025-05-08", "last_bar_closed": True,
        }
        realtime = {
            "code": "000001", "name": "测试股", "source": "fixture", "price": 239.9,
            "high": 240.0, "low": 235.0, "open": 236.0, "prevclose": 235.0,
            "vol": 1000.0, "amount": 1000000.0, "vol_ratio": 1.5,
            "up_limit": 240.0, "down_limit": 216.0, "pe": 10.0, "pb": 1.0,
            "turnover": 5.0, "chg": 4.9, "chg_pct": 2.0,
        }
        flow = [{"date": f"2025-05-0{index + 1}", "main": 200000.0, "small": 0.0,
                 "mid": 0.0, "big": 100000.0, "xbig": 100000.0, "source": "fixture"}
                for index in range(6)]
        output = io.StringIO()
        old_argv = sys.argv
        try:
            sys.argv = ["analyze.py", "000001", "--profile", "conservative"]
            with mock.patch.object(ac, "realtime", return_value=realtime), \
                 mock.patch.object(ac, "kline", return_value=kline), \
                 mock.patch.object(ac, "fflow", return_value=flow), \
                 mock.patch.object(ac, "lhb", return_value={"on_list": False}), \
                 redirect_stdout(output):
                runpy.run_path(str(ROOT / "scripts" / "analyze.py"), run_name="__main__")
        finally:
            sys.argv = old_argv

        payload = json.loads(output.getvalue().split("----- JSON -----", 1)[1].strip())
        self.assertTrue(payload["can_form_direction"])
        self.assertTrue(payload["can_size"])
        self.assertTrue(payload["candidates"])
        self.assertTrue(all(item["confirmed_closes"] == 2 for item in payload["candidates"]))
        self.assertTrue(all(item["profile_risk_fraction"] == 0.5 for item in payload["candidates"]))
        self.assertTrue(all("2根日线" in item["trigger"] for item in payload["candidates"]))


if __name__ == "__main__":
    unittest.main()
