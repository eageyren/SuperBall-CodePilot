"""CSV 兑换记录、历史查询和断点续兑筛选。"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Iterable


class ResultStorageError(Exception):
    """CSV 记录无法读取或写入。"""


class ResultStatus(str, Enum):
    """兑换处理状态。"""

    PENDING = "pending"
    SUCCESS = "success"
    ALREADY_REDEEMED = "already_redeemed"
    FAILED = "failed"
    UNKNOWN = "unknown"


CSV_FIELDS = ("account_tag", "code", "status", "message", "created_at", "updated_at")
TERMINAL_SKIP_STATUSES = frozenset({ResultStatus.SUCCESS, ResultStatus.ALREADY_REDEEMED})


def _now_iso() -> str:
    """生成带时区的 ISO 8601 时间，避免本地时间歧义。"""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class RedemptionRecord:
    """单次兑换码处理的不可变历史记录。"""

    account_tag: str
    code: str
    status: ResultStatus
    message: str
    created_at: str
    updated_at: str


class ResultManager:
    """以追加写方式维护 CSV 历史，保证每次状态更新即时落盘。"""

    def __init__(self, path: Path) -> None:
        self.path = path

    def ensure_storage(self) -> None:
        """创建记录目录和 CSV 表头；已有文件不会被覆盖。"""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.path.exists() or self.path.stat().st_size == 0:
                with self.path.open("w", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
                    writer.writeheader()
                    handle.flush()
                    os.fsync(handle.fileno())
        except OSError as exc:
            raise ResultStorageError(f"无法初始化 CSV 记录文件：{self.path}（{exc}）") from exc

    def query(
        self,
        account_tag: str | None = None,
        status: ResultStatus | None = None,
    ) -> list[RedemptionRecord]:
        """读取历史记录，可按账号标识和状态筛选。"""
        self.ensure_storage()
        records: list[RedemptionRecord] = []
        try:
            with self.path.open("r", newline="", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                if tuple(reader.fieldnames or ()) != CSV_FIELDS:
                    raise ResultStorageError(f"CSV 表头不符合预期：{self.path}")
                for line_number, row in enumerate(reader, start=2):
                    try:
                        record = RedemptionRecord(
                            account_tag=row["account_tag"],
                            code=row["code"],
                            status=ResultStatus(row["status"]),
                            message=row["message"],
                            created_at=row["created_at"],
                            updated_at=row["updated_at"],
                        )
                    except (KeyError, ValueError, TypeError) as exc:
                        raise ResultStorageError(f"CSV 第 {line_number} 行格式不正确：{exc}") from exc
                    if account_tag is not None and record.account_tag != account_tag:
                        continue
                    if status is not None and record.status != status:
                        continue
                    records.append(record)
        except OSError as exc:
            raise ResultStorageError(f"无法读取 CSV 记录文件：{self.path}（{exc}）") from exc
        return records

    def latest_by_code(self, account_tag: str) -> dict[str, RedemptionRecord]:
        """返回指定账号下每个兑换码最新的一条记录。"""
        return {record.code: record for record in self.query(account_tag=account_tag)}

    def get_resumable_codes(self, account_tag: str, codes: Iterable[str]) -> list[str]:
        """过滤已成功或已兑换的兑换码，其余状态可在下次继续处理。"""
        latest = self.latest_by_code(account_tag)
        return [code for code in codes if latest.get(code, None) is None or latest[code].status not in TERMINAL_SKIP_STATUSES]

    def append_result(
        self,
        account_tag: str,
        code: str,
        status: ResultStatus,
        message: str,
    ) -> RedemptionRecord:
        """追加一条处理结果，并强制刷新到磁盘以降低异常退出丢记录的风险。"""
        if not account_tag.strip():
            raise ResultStorageError("account_tag 不能为空。")
        if not code.strip():
            raise ResultStorageError("兑换码不能为空。")
        self.ensure_storage()
        previous = self.latest_by_code(account_tag).get(code)
        now = _now_iso()
        record = RedemptionRecord(
            account_tag=account_tag,
            code=code,
            status=status,
            message=message,
            created_at=previous.created_at if previous else now,
            updated_at=now,
        )
        try:
            with self.path.open("a", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
                writer.writerow(
                    {
                        "account_tag": record.account_tag,
                        "code": record.code,
                        "status": record.status.value,
                        "message": record.message,
                        "created_at": record.created_at,
                        "updated_at": record.updated_at,
                    }
                )
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            raise ResultStorageError(f"无法写入 CSV 记录文件：{self.path}（{exc}）") from exc
        return record
