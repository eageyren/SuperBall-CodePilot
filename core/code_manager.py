"""兑换码文件读取、过滤、去重与统计。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class CodeFileNotFoundError(Exception):
    """兑换码文件不存在或不可读取。"""


@dataclass(frozen=True)
class InvalidCodeEntry:
    """被过滤的兑换码行及原因。"""

    line_number: int
    content: str
    reason: str


@dataclass(frozen=True)
class CodeLoadReport:
    """兑换码读取结果及统计信息。"""

    codes: tuple[str, ...]
    total_count: int
    valid_count: int
    duplicate_count: int
    invalid_entries: tuple[InvalidCodeEntry, ...]

    @property
    def invalid_count(self) -> int:
        """返回无效行数量。"""
        return len(self.invalid_entries)


class CodeManager:
    """从 UTF-8 文本文件加载官方兑换码。"""

    def __init__(self, path: Path) -> None:
        self.path = path

    @staticmethod
    def _validate(code: str) -> str | None:
        """返回无效原因；不臆测具体游戏兑换码格式。"""
        if not code:
            return "空行"
        if code.startswith("#"):
            return "注释行"
        if any(char.isspace() for char in code):
            return "兑换码中包含空白字符"
        if any(ord(char) < 32 or ord(char) == 127 for char in code):
            return "兑换码中包含控制字符"
        return None

    def load(self) -> CodeLoadReport:
        """按原始顺序读取、过滤、去重并生成统计信息。"""
        try:
            lines = self.path.read_text(encoding="utf-8-sig").splitlines()
        except FileNotFoundError as exc:
            raise CodeFileNotFoundError(f"找不到兑换码文件：{self.path}") from exc
        except OSError as exc:
            raise CodeFileNotFoundError(f"无法读取兑换码文件：{self.path}（{exc}）") from exc

        seen: set[str] = set()
        codes: list[str] = []
        invalid_entries: list[InvalidCodeEntry] = []
        total_count = 0
        duplicate_count = 0
        for line_number, raw in enumerate(lines, start=1):
            code = raw.strip()
            if not code:
                continue
            total_count += 1
            reason = self._validate(code)
            if reason:
                invalid_entries.append(InvalidCodeEntry(line_number, raw, reason))
                continue
            if code in seen:
                duplicate_count += 1
                continue
            seen.add(code)
            codes.append(code)
        return CodeLoadReport(
            codes=tuple(codes),
            total_count=total_count,
            valid_count=len(codes),
            duplicate_count=duplicate_count,
            invalid_entries=tuple(invalid_entries),
        )
