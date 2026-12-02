from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.exchange_engine import AutomationNotConfiguredError, ExchangeEngine, RedemptionFlowError
from core.result_manager import ResultManager, ResultStatus
from core.visual_locator import ScreenRegion


class FakeDevice:
    def __init__(self) -> None:
        self.actions: list[tuple[object, ...]] = []

    def screenshot(self, path: str) -> None:
        Path(path).write_bytes(b"fake screenshot")

    def click(self, x: int, y: int) -> None:
        self.actions.append(("click", x, y))

    def set_fastinput_ime(self, enabled: bool) -> None:
        self.actions.append(("ime", enabled))

    def send_keys(self, code: str, clear: bool) -> None:
        self.actions.append(("send", code, clear))

    def press(self, key: str) -> None:
        self.actions.append(("press", key))


class FakeLocator:
    def inspect(self, screenshot, templates, regions, selected_templates=None):
        if selected_templates:
            return SimpleNamespace(matches=())
        return SimpleNamespace(
            resolved_regions={
                "input_box": ScreenRegion(10, 20, 20, 10),
                "redeem_button": ScreenRegion(40, 50, 20, 10),
                "reinput_button": ScreenRegion(70, 80, 20, 10),
            },
            unresolved_regions={},
        )


class ExchangeEngineTests(unittest.TestCase):
    def test_dry_run_only_returns_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            engine = ExchangeEngine({}, ResultManager(Path(temp_dir) / "results.csv"))
            summary = engine.run(["CODE-1", "CODE-2"], account_tag="manual", dry_run=True)

        self.assertTrue(summary.dry_run)
        self.assertEqual(summary.planned_count, 2)

    def test_real_run_is_explicitly_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            engine = ExchangeEngine({}, ResultManager(Path(temp_dir) / "results.csv"))
            with self.assertRaises(AutomationNotConfiguredError):
                engine.run(["CODE-1"], account_tag="manual", dry_run=False)

    def test_real_run_inputs_confirms_waits_and_reinputs(self) -> None:
        config = {
            "automation": {
                "locator_strategy": "visual_template",
                "response_wait_seconds": 0.001,
                "page_ready_timeout_seconds": 0.1,
                "poll_interval_seconds": 0.001,
                "max_consecutive_failed": 4,
                "result_templates": {},
            },
            "visual": {
                "templates": {"dialog": {"file": "dialog.png"}},
                "regions": {
                    "input_box": {"anchor": "dialog", "relative": [0, 0, 1, 1]},
                    "redeem_button": {"anchor": "dialog", "relative": [0, 0, 1, 1]},
                    "reinput_button": {"anchor": "dialog", "relative": [0, 0, 1, 1]},
                },
            },
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            device = FakeDevice()
            manager = ResultManager(Path(temp_dir) / "results.csv")
            engine = ExchangeEngine(config, manager, device, FakeLocator(), Path(temp_dir) / "artifacts")
            summary = engine.run(["CODE-1"], account_tag="manual", dry_run=False)

            records = manager.query(account_tag="manual")

        self.assertFalse(summary.dry_run)
        self.assertEqual(summary.completed_count, 1)
        self.assertEqual(records[0].status, ResultStatus.UNKNOWN)
        self.assertEqual(
            device.actions,
            [
                ("click", 20, 25),
                ("ime", True),
                ("send", "CODE-1", True),
                ("click", 50, 55),
                ("click", 80, 85),
            ],
        )

    def test_real_run_records_unknown_and_continues_after_flow_error(self) -> None:
        config = {
            "automation": {
                "locator_strategy": "visual_template",
                "response_wait_seconds": 0.001,
                "page_ready_timeout_seconds": 0.1,
                "poll_interval_seconds": 0.001,
                "max_consecutive_failed": 4,
                "result_templates": {},
            },
            "visual": {
                "templates": {"dialog": {"file": "dialog.png"}},
                "regions": {
                    "input_box": {"anchor": "dialog", "relative": [0, 0, 1, 1]},
                    "redeem_button": {"anchor": "dialog", "relative": [0, 0, 1, 1]},
                    "reinput_button": {"anchor": "dialog", "relative": [0, 0, 1, 1]},
                },
            },
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = ResultManager(Path(temp_dir) / "results.csv")
            engine = ExchangeEngine(config, manager, FakeDevice(), FakeLocator(), Path(temp_dir) / "artifacts")
            with patch.object(
                engine,
                "_redeem_one",
                side_effect=[RedemptionFlowError("network unavailable"), (ResultStatus.UNKNOWN, "")],
            ):
                summary = engine.run(["CODE-1", "CODE-2"], account_tag="manual", dry_run=False)

            records = manager.query(account_tag="manual")

        self.assertFalse(summary.stopped_early)
        self.assertEqual(summary.completed_count, 2)
        self.assertEqual([record.status for record in records], [ResultStatus.UNKNOWN, ResultStatus.UNKNOWN])


if __name__ == "__main__":
    unittest.main()
