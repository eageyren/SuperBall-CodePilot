"""基于视觉锚点执行礼包兑换流程。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

from core.result_manager import ResultManager, ResultStatus
from core.visual_locator import ScreenRegion, VisualLocator, VisualLocatorError

LOGGER = logging.getLogger(__name__)


class AutomationNotConfiguredError(Exception):
    """真实兑换尚未完成页面验证或功能开发。"""


class RedemptionFlowError(Exception):
    """当前页面未处于预期状态，因而没有执行不确定的点击。"""


@dataclass(frozen=True)
class RunSummary:
    """一次兑换流程的摘要。"""

    planned_count: int
    dry_run: bool
    completed_count: int = 0
    stopped_early: bool = False


class ExchangeEngine:
    """在已验证的视觉模板和相对区域内执行单码兑换。"""

    REQUIRED_REGIONS = ("input_box", "redeem_button", "reinput_button")

    def __init__(
        self,
        config: dict[str, object],
        result_manager: ResultManager,
        device: Any | None = None,
        locator: VisualLocator | None = None,
        artifacts_dir: Path | None = None,
    ) -> None:
        self.config = config
        self.result_manager = result_manager
        self.device = device
        self.locator = locator
        self.artifacts_dir = artifacts_dir

    @property
    def _automation(self) -> Mapping[str, object]:
        automation = self.config.get("automation")
        return automation if isinstance(automation, Mapping) else {}

    @property
    def _visual(self) -> Mapping[str, object]:
        visual = self.config.get("visual")
        return visual if isinstance(visual, Mapping) else {}

    def validate_locator_configuration(self) -> None:
        """确认真实执行所需的模板、动态区域和等待参数都已配置。"""
        if self._automation.get("locator_strategy") != "visual_template":
            raise AutomationNotConfiguredError("automation.locator_strategy 必须为 visual_template。")
        templates = self._visual.get("templates")
        regions = self._visual.get("regions")
        if not isinstance(templates, Mapping) or not templates:
            raise AutomationNotConfiguredError("尚未配置 visual.templates，无法确认当前仍是礼包兑换页面。")
        if not isinstance(regions, Mapping):
            raise AutomationNotConfiguredError("visual.regions 必须是对象。")
        missing = [name for name in self.REQUIRED_REGIONS if not regions.get(name)]
        if missing:
            raise AutomationNotConfiguredError("缺少经过验证的动态区域：" + ", ".join(missing) + "。")
        self._positive_number("response_wait_seconds")
        self._positive_number("page_ready_timeout_seconds")
        self._positive_number("poll_interval_seconds")

    def _positive_number(self, name: str) -> float:
        value = self._automation.get(name)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or float(value) <= 0:
            raise AutomationNotConfiguredError(f"automation.{name} 必须是大于 0 的数字。")
        return float(value)

    def _capture(self, label: str) -> Path:
        if self.device is None or self.artifacts_dir is None:
            raise AutomationNotConfiguredError("真实运行需要已连接的设备和 artifacts_dir。")
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        path = self.artifacts_dir / f"redeem_{label}_{timestamp}.png"
        try:
            self.device.screenshot(str(path))
        except Exception as exc:
            raise RedemptionFlowError(f"无法保存页面截图：{exc}") from exc
        if not path.is_file() or path.stat().st_size == 0:
            raise RedemptionFlowError("设备未生成有效截图，已停止以避免盲点点击。")
        return path

    def _regions_from_current_screen(self, label: str) -> dict[str, ScreenRegion]:
        if self.locator is None:
            raise AutomationNotConfiguredError("真实运行需要 VisualLocator。")
        screenshot = self._capture(label)
        try:
            report = self.locator.inspect(
                screenshot,
                self._visual.get("templates"),
                self._visual.get("regions"),
            )
        except VisualLocatorError as exc:
            raise RedemptionFlowError(f"视觉定位失败：{exc}") from exc
        missing = [name for name in self.REQUIRED_REGIONS if name not in report.resolved_regions]
        if missing:
            details = "; ".join(f"{name}: {reason}" for name, reason in report.unresolved_regions.items())
            raise RedemptionFlowError(
                "当前截图未能确认礼包兑换弹窗或所需区域（缺少 "
                + ", ".join(missing)
                + f"）。{details}"
            )
        return report.resolved_regions

    @staticmethod
    def _center(region: ScreenRegion) -> tuple[int, int]:
        return region.x + region.width // 2, region.y + region.height // 2

    def _click(self, region: ScreenRegion, description: str) -> None:
        if self.device is None:
            raise AutomationNotConfiguredError("真实运行需要已连接的设备。")
        x, y = self._center(region)
        LOGGER.debug("点击%s：(%d, %d)", description, x, y)
        try:
            self.device.click(x, y)
        except Exception as exc:
            raise RedemptionFlowError(f"点击{description}失败：{exc}") from exc

    def _input_code(self, region: ScreenRegion, code: str) -> None:
        if self.device is None:
            raise AutomationNotConfiguredError("真实运行需要已连接的设备。")
        self._click(region, "兑换码输入框")
        try:
            self.device.set_fastinput_ime(True)
            self.device.send_keys(code, clear=True)
            # send_keys 使用 AdbKeyboard 时会自行发送 ADB_KEYBOARD_HIDE。
            # 不能再按 Android back：在微信小程序中它会直接返回会话列表。
        except Exception as exc:
            raise RedemptionFlowError(f"输入兑换码失败：{exc}") from exc

    def _configured_result_templates(self) -> dict[str, ResultStatus]:
        raw = self._automation.get("result_templates", {})
        if raw is None:
            return {}
        if not isinstance(raw, Mapping):
            raise AutomationNotConfiguredError("automation.result_templates 必须是对象。")
        result: dict[str, ResultStatus] = {}
        for template_name, raw_status in raw.items():
            if not isinstance(template_name, str) or not template_name.strip():
                raise AutomationNotConfiguredError("result_templates 的模板名称必须是非空字符串。")
            try:
                result[template_name] = ResultStatus(raw_status)
            except (TypeError, ValueError) as exc:
                raise AutomationNotConfiguredError(
                    f"result_templates.{template_name} 必须是有效的兑换状态。"
                ) from exc
        return result

    def _wait_for_result(self) -> tuple[ResultStatus, str]:
        """等待结果模板；没有结果模板时只等待配置的最短响应窗口。"""
        result_templates = self._configured_result_templates()
        wait_seconds = self._positive_number("response_wait_seconds")
        if not result_templates:
            time.sleep(wait_seconds)
            return ResultStatus.UNKNOWN, ""

        if self.locator is None:
            raise AutomationNotConfiguredError("真实运行需要 VisualLocator。")
        deadline = time.monotonic() + wait_seconds
        template_config = self._visual.get("templates")
        while True:
            screenshot = self._capture("result")
            try:
                report = self.locator.inspect(screenshot, template_config, {}, list(result_templates))
            except VisualLocatorError as exc:
                raise RedemptionFlowError(f"结果模板检查失败：{exc}") from exc
            for match in report.matches:
                if match.matched:
                    status = result_templates[match.name]
                    return status, f"结果模板 {match.name!r} 已匹配（score={match.score:.3f}）。"
            if time.monotonic() >= deadline:
                return ResultStatus.UNKNOWN, ""
            time.sleep(min(self._positive_number("poll_interval_seconds"), max(0, deadline - time.monotonic())))

    def _wait_until_ready(self, label: str) -> dict[str, ScreenRegion]:
        deadline = time.monotonic() + self._positive_number("page_ready_timeout_seconds")
        last_error: RedemptionFlowError | None = None
        while True:
            try:
                return self._regions_from_current_screen(label)
            except RedemptionFlowError as exc:
                last_error = exc
            if time.monotonic() >= deadline:
                raise RedemptionFlowError(f"等待礼包兑换页就绪超时：{last_error}") from last_error
            time.sleep(self._positive_number("poll_interval_seconds"))

    def _redeem_one(self, code: str) -> tuple[ResultStatus, str]:
        regions = self._wait_until_ready("ready")
        self._input_code(regions["input_box"], code)

        # 输入后必须再次通过模板定位，避免界面移动时按旧坐标提交。
        regions = self._wait_until_ready("before_submit")
        self._click(regions["redeem_button"], "确认兑换")
        status, message = self._wait_for_result()

        # “重新输入”也从最新截图计算，不能复用提交前的位置。
        regions = self._wait_until_ready("before_reinput")
        self._click(regions["reinput_button"], "重新输入")
        self._wait_until_ready("after_reinput")
        return status, message

    def run(self, codes: Iterable[str], account_tag: str, dry_run: bool) -> RunSummary:
        """执行演练，或在页面配置完整时逐个输入、提交并重置兑换码。"""
        codes_to_process = list(codes)
        if dry_run:
            LOGGER.info("dry-run：不连接手机、不输入文字、不点击按钮、不写入 CSV。")
            for index, code in enumerate(codes_to_process, start=1):
                LOGGER.info(
                    "[%d/%d] 计划步骤：匹配礼包模板 → 定位输入区 → 输入 %s → "
                    "定位确认兑换 → 等待结果 → 定位并点击重新输入。",
                    index,
                    len(codes_to_process),
                    code,
                )
            return RunSummary(planned_count=len(codes_to_process), dry_run=True)

        self.validate_locator_configuration()
        if self.device is None or self.locator is None or self.artifacts_dir is None:
            raise AutomationNotConfiguredError("真实运行需要设备连接、视觉定位器和 artifacts_dir。")

        completed = 0
        consecutive_failures = 0
        maximum_failures = self._automation.get("max_consecutive_failed", 4)
        if not isinstance(maximum_failures, int) or isinstance(maximum_failures, bool) or maximum_failures < 1:
            raise AutomationNotConfiguredError("automation.max_consecutive_failed 必须是大于 0 的整数。")
        for index, code in enumerate(codes_to_process, start=1):
            LOGGER.info("[%d/%d] 正在处理兑换码：%s", index, len(codes_to_process), code)
            try:
                status, message = self._redeem_one(code)
            except RedemptionFlowError as exc:
                status, message = ResultStatus.UNKNOWN, str(exc)
                self.result_manager.append_result(account_tag, code, status, message)
                completed += 1
                LOGGER.error("兑换码 %s：%s，继续处理下一条。", code, message)
                continue

            self.result_manager.append_result(account_tag, code, status, message)
            completed += 1
            if message:
                LOGGER.info("兑换码 %s：%s（%s）", code, status.value, message)
            else:
                LOGGER.info("兑换码 %s：%s", code, status.value)
            consecutive_failures = consecutive_failures + 1 if status is ResultStatus.FAILED else 0
            if consecutive_failures >= maximum_failures:
                LOGGER.warning("已连续 %d 次识别为失败，停止以避免触发页面的兑换限制。", consecutive_failures)
                return RunSummary(len(codes_to_process), False, completed, stopped_early=True)
        return RunSummary(len(codes_to_process), False, completed)
