from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.code_manager import CodeFileNotFoundError, CodeManager


class CodeManagerTests(unittest.TestCase):
    def test_load_filters_invalid_and_preserves_first_seen_order(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "exchange_codes.txt"
            path.write_text("\ufeffFIRST\n\n# comment\nFIRST\nWITH SPACE\n第二个码\n第二个码\n", encoding="utf-8")

            report = CodeManager(path).load()

        self.assertEqual(report.codes, ("FIRST", "第二个码"))
        self.assertEqual(report.total_count, 6)
        self.assertEqual(report.valid_count, 2)
        self.assertEqual(report.duplicate_count, 2)
        self.assertEqual(report.invalid_count, 2)
        self.assertEqual([item.line_number for item in report.invalid_entries], [3, 5])

    def test_missing_file_has_clear_domain_exception(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            missing = Path(temp_dir) / "missing.txt"
            with self.assertRaisesRegex(CodeFileNotFoundError, "找不到兑换码文件"):
                CodeManager(missing).load()


if __name__ == "__main__":
    unittest.main()
