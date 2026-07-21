import importlib.util
import json
import os
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))
sys.path.insert(0, str(ROOT / "vendor" / "ashare-analysis" / "scripts"))

import app
import data_fetch
import research_utils
import watchlist as watchlist_store


def load_module(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sector = load_module("sector_main", "skills/stock-sector-recommend/scripts/main.py")
quant = load_module("quant_main", "skills/stock-quant-validation/scripts/main.py")
theme = load_module("theme_main", "skills/stock-theme-analysis/scripts/main.py")


class ValidationTests(unittest.TestCase):
    def test_code_normalization_and_validation(self):
        self.assertEqual(data_fetch.normalize_code("SH600519"), "600519")
        self.assertEqual(data_fetch.normalize_code("000001.SZ"), "000001")
        self.assertTrue(data_fetch.is_valid_code("920001"))
        self.assertFalse(data_fetch.is_valid_code("abc"))

    def test_live_report_rejects_historical_label(self):
        with self.assertRaises(ValueError):
            research_utils.require_live_date("2000-01-01")

    def test_partial_data_cannot_rank(self):
        quality = research_utils.quality_status(3, 10)
        self.assertEqual(quality["status"], "CAUTION")
        self.assertFalse(quality["can_rank"])


class EastmoneyFieldTests(unittest.TestCase):
    @patch("ashare_core.get")
    def test_sector_uses_money_flow_fields_not_up_down_counts(self, get):
        get.return_value = ({"data": {"diff": [{
            "f12": "BK0001", "f14": "测试板块", "f3": 123,
            "f62": 250_000_000, "f184": 456,
            "f128": "测试股", "f140": "600000",
            "f104": 99, "f105": 88,
        }]}}, None)
        row = sector.fetch_eastmoney_sectors(top_n=1)[0]
        self.assertAlmostEqual(row["change_pct"], 1.23)
        self.assertAlmostEqual(row["main_inflow_yi"], 2.5)
        self.assertAlmostEqual(row["main_inflow_pct"], 4.56)

    @patch("ashare_core.get")
    def test_constituent_price_and_flow_units(self, get):
        get.return_value = ({"data": {"diff": [{
            "f12": "600000", "f14": "测试股", "f2": 1234,
            "f3": -50, "f62": -50_000_000,
        }]}}, None)
        row = sector.fetch_sector_constituents("BK0001", top_n=1)[0]
        self.assertAlmostEqual(row["price"], 12.34)
        self.assertAlmostEqual(row["change_pct"], -0.5)
        self.assertAlmostEqual(row["main_inflow_yi"], -0.5)


class QuantTests(unittest.TestCase):
    def test_custom_pool_is_not_replaced_by_watchlist(self):
        pool = quant.load_pool(Namespace(codes="600519,abc", pool=None))
        self.assertEqual([item["code"] for item in pool], ["600519"])

    def test_missing_indicators_have_zero_available_points(self):
        scores = [quant.score_technical({}, {}), quant.score_fund_flow({}, {}), quant.score_valuation({})]
        self.assertEqual(quant.available_points(*scores), 0)


class WatchlistStoreTests(unittest.TestCase):
    def sample(self):
        return {
            "meta": {"source": "sample.md"},
            "sectors": {
                "板块A": {"description": "A", "stocks": [{"code": "600000", "name": "浦发银行", "tag": ""}]},
                "板块B": {"description": "B", "stocks": []},
            },
            "watchlist": ["600000"],
            "totals": {"sectors_count": 2, "stocks_count": 1},
        }

    def test_atomic_save_rebuilds_indexes_and_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "watchlist.json"
            path.write_text(json.dumps(self.sample(), ensure_ascii=False), encoding="utf-8")
            data = self.sample()
            data["sectors"]["板块B"]["stocks"].append({"code": "000001", "name": "平安银行", "tag": "观察"})
            saved = watchlist_store.save_watchlist_atomic(data, str(path))
            self.assertEqual(saved["watchlist"], ["600000", "000001"])
            self.assertEqual(saved["totals"]["stocks_count"], 2)
            self.assertTrue(Path(str(path) + ".bak").exists())
            self.assertEqual(watchlist_store.validate_watchlist(saved)["status"], "READY")

    def test_duplicate_stock_is_rejected(self):
        data = self.sample()
        data["sectors"]["板块B"]["stocks"].append({"code": "600000", "name": "重复", "tag": ""})
        with self.assertRaises(watchlist_store.WatchlistValidationError):
            watchlist_store.canonicalize_watchlist(data)

    def test_app_crud_updates_sector_and_stock(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "watchlist.json"
            path.write_text(json.dumps(self.sample(), ensure_ascii=False), encoding="utf-8")
            with patch.object(app, "WATCHLIST_PATH", path):
                app.add_sector({"name": "板块C", "description": "C"})
                added = app.add_stock({"code": "000001", "name": "平安银行", "sector": "板块C", "tag": "新"})
                self.assertEqual(added["stocks"], 2)
                updated = app.update_stock("000001", {"code": "000001", "name": "平安银行", "sector": "板块B", "tag": "移动"})
                target = next(item for item in updated["sector_list"] if item["name"] == "板块B")
                self.assertEqual(target["stocks"][0]["tag"], "移动")
                app.delete_stock("000001")
                final = app.delete_sector("板块C", {})
                self.assertEqual(final["sectors"], 2)

    def test_clear_watchlist_removes_all_groups_and_creates_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "watchlist.json"
            path.write_text(json.dumps(self.sample(), ensure_ascii=False), encoding="utf-8")
            with patch.object(app, "WATCHLIST_PATH", path):
                cleared = app.clear_watchlist()
            self.assertEqual(cleared["stocks"], 0)
            self.assertEqual(cleared["sectors"], 0)
            self.assertEqual(cleared["validation"]["status"], "READY")
            backup = json.loads(Path(str(path) + ".bak").read_text(encoding="utf-8"))
            self.assertEqual(backup["watchlist"], ["600000"])

    def test_report_quick_add_is_idempotent_and_creates_default_group(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "watchlist.json"
            path.write_text(json.dumps({
                "meta": {"source": "test"}, "sectors": {}, "watchlist": [],
                "totals": {"sectors_count": 0, "stocks_count": 0},
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(app, "WATCHLIST_PATH", path):
                first = app.quick_add_report_stock({"code": "600519", "name": "贵州茅台"})
                second = app.quick_add_report_stock({"code": "600519", "name": "重复名称"})
                saved = watchlist_store.load_watchlist(str(path))
            self.assertTrue(first["added"])
            self.assertFalse(first["duplicate"])
            self.assertFalse(second["added"])
            self.assertTrue(second["duplicate"])
            self.assertEqual(first["sector"], "报告加入")
            self.assertEqual(saved["watchlist"], ["600519"])
            self.assertEqual(len(saved["sectors"]["报告加入"]["stocks"]), 1)


class PresentationTests(unittest.TestCase):
    def test_sector_summary_exposes_lead_stock_for_report_actions(self):
        body = sector.render_body_html({
            "data_quality": {"status": "READY", "label": "完整", "valid": 1, "total": 1},
            "generated_at": "2026-07-21 15:00:00 +0800",
            "total_scanned": 1,
            "strong_sectors": [{
                "name": "测试板块",
                "change_pct": 1.0,
                "main_inflow_yi": 2.0,
                "main_inflow_pct": 3.0,
                "lead_stock_name": "测试股份",
                "lead_stock_code": "600000",
                "leaders": [],
            }],
        })
        self.assertIn('data-stock-code="600000"', body)
        self.assertIn('data-stock-name="测试股份"', body)
        self.assertIn('<td data-stock-name>测试股份</td>', body)

    def test_report_actions_are_injected_once(self):
        source = "<html><body>report</body></html>"
        injected = app.inject_report_actions(source)
        self.assertIn("report-actions.js", injected)
        self.assertEqual(app.inject_report_actions(injected).count("report-actions.js"), 1)

    def test_watchlist_status_exposes_source_and_visible_lists(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "watchlist.json"
            path.write_text(json.dumps({
                "meta": {"source": "sample.md"},
                "sectors": {"示例": {"description": "test", "stocks": [
                    {"code": "600000", "name": "浦发银行", "tag": ""},
                ]}},
                "watchlist": ["600000"],
                "totals": {"sectors_count": 1, "stocks_count": 1},
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(app, "WATCHLIST_PATH", path):
                status = app.watchlist_status()
        self.assertEqual(status["stocks"], 1)
        self.assertEqual(status["sectors"], len(status["sector_list"]))
        self.assertTrue(status["source_report"].endswith(".md"))
        self.assertEqual(sum(item["count"] for item in status["sector_list"]), 1)

    def test_theme_marks_static_cutoff_and_escapes_content(self):
        body = theme.render_body_html({
            "theme": {"name": "<script>x</script>", "data_cutoff": "2026-01-01"},
        })
        self.assertIn("静态专题资料", body)
        self.assertIn("2026-01-01", body)
        self.assertNotIn("<script>x</script>", body)

    def test_dashboard_command_allowlist(self):
        command = app.build_commands("deep", {"code": "600519", "profile": "conservative"})
        self.assertIn("-u", command[0])
        self.assertTrue(any("deep_analysis.py" in part for part in command[0]))
        with self.assertRaises(ValueError):
            app.build_commands("shell", {})

    def test_empty_watchlist_skips_quant_in_all_and_rejects_full_pool_quant(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "watchlist.json"
            path.write_text(json.dumps({
                "meta": {"source": "test"}, "sectors": {}, "watchlist": [],
                "totals": {"sectors_count": 0, "stocks_count": 0},
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(app, "WATCHLIST_PATH", path):
                commands = app.build_commands("all", {})
                self.assertEqual(len(commands), 2)
                self.assertTrue(any("stock-daily-review" in part for part in commands[0]))
                self.assertTrue(any("stock-sector-recommend" in part for part in commands[1]))
                with self.assertRaisesRegex(ValueError, "股票池为空"):
                    app.build_commands("quant", {})

    def test_quant_with_explicit_codes_does_not_require_watchlist(self):
        command = app.build_commands("quant", {"codes": "600519"})
        self.assertIn("--codes", command[0])

    def test_completed_job_cancellation_is_idempotent(self):
        job_id = "test-completed"
        with app.JOBS_LOCK:
            app.JOBS[job_id] = {"id": job_id, "status": "done", "progress": 100}
        try:
            job, status = app.cancel_job(job_id)
            self.assertEqual(status, 200)
            self.assertEqual(job["status"], "done")
        finally:
            with app.JOBS_LOCK:
                app.JOBS.pop(job_id, None)


if __name__ == "__main__":
    unittest.main()
