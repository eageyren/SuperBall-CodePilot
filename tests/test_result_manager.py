from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.result_manager import ResultManager, ResultStatus


class ResultManagerTests(unittest.TestCase):
    def test_append_query_and_resume_filter(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = ResultManager(Path(temp_dir) / "data" / "results.csv")
            pending = manager.append_result("account-a", "CODE-1", ResultStatus.PENDING, "已开始处理")
            success = manager.append_result("account-a", "CODE-1", ResultStatus.SUCCESS, "兑换成功")
            manager.append_result("account-a", "CODE-2", ResultStatus.UNKNOWN, "页面提示无法识别")
            manager.append_result("account-b", "CODE-3", ResultStatus.ALREADY_REDEEMED, "已兑换")

            self.assertEqual(pending.created_at, success.created_at)
            self.assertEqual(len(manager.query(account_tag="account-a")), 3)
            self.assertEqual(manager.get_resumable_codes("account-a", ["CODE-1", "CODE-2", "CODE-4"]), ["CODE-2", "CODE-4"])
            self.assertEqual(manager.get_resumable_codes("account-b", ["CODE-3"]), [])

    def test_storage_initializes_with_header(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "results.csv"
            manager = ResultManager(path)
            self.assertEqual(manager.query(), [])
            self.assertTrue(path.exists())
            self.assertIn("account_tag,code,status", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
