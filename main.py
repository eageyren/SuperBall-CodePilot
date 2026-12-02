"""超级精灵球自动兑换助手的命令行入口。"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

from core.code_manager import CodeFileNotFoundError, CodeManager
from core.config import ConfigError, get_project_path, load_config
from core.device import DeviceConnectionError, DeviceConnector
from core.exchange_engine import AutomationNotConfiguredError, ExchangeEngine
from core.logging_setup import configure_logging
from core.page_inspector import PageInspector, PageInspectionError
from core.result_manager import ResultManager, ResultStatus, ResultStorageError
from core.visual_locator import VisualDependencyError, VisualInspectionReport, VisualLocator, VisualLocatorError

PROJECT_ROOT = Path(__file__).resolve().parent
LOGGER = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """创建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        description="超级精灵球自动兑换助手（截图模板动态定位）"
    )
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "config.json", help="配置文件路径")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")

    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser("check", help="检查 ADB、USB 设备与 uiautomator2 连接")
    check.add_argument("--serial", help="目标设备序列号；多台设备时必须指定")

    inspect = subparsers.add_parser("inspect", help="导出当前页 XML、截图并打印可识别控件")
    inspect.add_argument("--serial", help="目标设备序列号；多台设备时必须指定")

    visual_check = subparsers.add_parser("visual-check", help="在截图中检查已配置的视觉模板与相对区域")
    visual_check.add_argument("--image", type=Path, required=True, help="待检查的 PNG/JPG 截图路径")
    visual_check.add_argument(
        "--template",
        action="append",
        default=None,
        help="只检查指定模板；可重复传入。默认检查 config.json 中全部模板",
    )

    template_crop = subparsers.add_parser("template-crop", help="从人工确认的截图区域裁剪视觉模板")
    template_crop.add_argument("--image", type=Path, required=True, help="源 PNG/JPG 截图路径")
    template_crop.add_argument("--name", required=True, help="模板文件名（不含扩展名）")
    template_crop.add_argument(
        "--rect",
        nargs=4,
        type=int,
        metavar=("X", "Y", "WIDTH", "HEIGHT"),
        required=True,
        help="人工确认的截图裁剪区域；不会用于手机点击",
    )

    subparsers.add_parser("list-codes", help="读取、去重并统计 exchange_codes.txt")

    run = subparsers.add_parser("run", help="执行已配置的礼包兑换流程")
    run.add_argument("--dry-run", action="store_true", help="只输出计划，不连接设备、不点击、不写兑换结果")
    run.add_argument("--serial", help="目标设备序列号；多台设备时必须指定")
    run.add_argument("--account-tag", default="default", help="手动填写的账号标识，不保存账号密码")
    run.add_argument("--limit", type=int, default=None, help="最多演练的兑换码数量")

    history = subparsers.add_parser("history", help="查询 CSV 历史兑换记录")
    history.add_argument("--account-tag", help="按账号标识筛选")
    history.add_argument("--status", choices=[item.value for item in ResultStatus], help="按处理状态筛选")
    history.add_argument("--limit", type=int, default=50, help="最多显示记录数，默认 50")
    return parser


def command_check(config: dict[str, object], serial: str | None) -> int:
    """执行设备检查并输出已连接设备的基础信息。"""
    connector = DeviceConnector(config)
    connector.ensure_adb_available()
    devices = connector.list_devices()
    if not devices:
        raise DeviceConnectionError("未检测到 USB 设备。请确认手机已开启 USB 调试，并执行 adb devices 检查授权。")

    LOGGER.info("ADB 已检测到 %d 台设备：", len(devices))
    for item in devices:
        LOGGER.info("  serial=%s, state=%s, model=%s", item.serial, item.state, item.model or "未知")

    selected = connector.select_authorized_device(devices, serial)
    device = connector.connect_uiautomator(selected.serial)
    details = connector.get_device_details(device, selected)
    LOGGER.info("uiautomator2 连接成功：")
    for key, value in details.items():
        LOGGER.info("  %s: %s", key, value)
    return 0


def command_inspect(config: dict[str, object], serial: str | None) -> int:
    """连接手机，采集当前页面 XML 和截图，并输出控件信息。"""
    connector = DeviceConnector(config)
    connector.ensure_adb_available()
    selected = connector.select_authorized_device(connector.list_devices(), serial)
    device = connector.connect_uiautomator(selected.serial)
    artifacts_dir = get_project_path(PROJECT_ROOT, config, "artifacts_dir")
    inspector = PageInspector(device, artifacts_dir)
    report = inspector.capture(selected.serial)

    LOGGER.info("XML 已导出：%s", report.xml_path)
    LOGGER.info("截图已保存：%s", report.screenshot_path)
    LOGGER.info("识别到 %d 个含文本、资源 ID 或描述的控件：", len(report.controls))
    for index, control in enumerate(report.controls, start=1):
        LOGGER.info(
            "[%d] text=%r | resource_id=%r | class=%s | bounds=%s | clickable=%s",
            index,
            control.text,
            control.resource_id,
            control.class_name,
            control.bounds,
            control.clickable,
        )
    return 0


def _resolve_cli_path(path: Path) -> Path:
    """将命令行中的相对路径按项目根目录解析。"""
    return path if path.is_absolute() else PROJECT_ROOT / path


def _visual_locator_from_config(config: dict[str, object]) -> tuple[VisualLocator, dict[str, object]]:
    """构建视觉定位器，并验证视觉配置的外层结构。"""
    visual = config.get("visual")
    if not isinstance(visual, dict):
        raise VisualLocatorError("config.json 的 visual 必须是对象。")
    threshold = visual.get("default_threshold", 0.90)
    templates_dir = get_project_path(PROJECT_ROOT, config, "templates_dir")
    return VisualLocator(templates_dir, default_threshold=threshold), visual


def _log_visual_report(report: VisualInspectionReport) -> None:
    """在控制台输出视觉模板得分和经过验证的动态区域。"""
    if not report.matches:
        LOGGER.warning("未配置视觉模板。请先使用 template-crop 从人工确认的截图创建模板，再填写 config.json。")
    for match in report.matches:
        status = "匹配" if match.matched else "未达到阈值"
        LOGGER.info(
            "模板 %s：%s，score=%.3f，threshold=%.3f，region=(%d,%d,%d,%d)，file=%s",
            match.name,
            status,
            match.score,
            match.threshold,
            match.region.x,
            match.region.y,
            match.region.width,
            match.region.height,
            match.template_path,
        )
    for name, region in report.resolved_regions.items():
        LOGGER.info("已计算动态区域 %s：(%d,%d,%d,%d)", name, region.x, region.y, region.width, region.height)
    for name, reason in report.unresolved_regions.items():
        LOGGER.warning("未计算区域 %s：%s", name, reason)


def command_visual_check(config: dict[str, object], args: argparse.Namespace) -> int:
    """仅从已有截图中验证模板，不连接或操作手机。"""
    locator, visual = _visual_locator_from_config(config)
    report = locator.inspect(
        _resolve_cli_path(args.image),
        visual.get("templates"),
        visual.get("regions"),
        args.template,
    )
    _log_visual_report(report)
    return 0


def command_template_crop(config: dict[str, object], args: argparse.Namespace) -> int:
    """从人工确认的截图区域生成模板文件，不更新任何自动化定位规则。"""
    locator, _ = _visual_locator_from_config(config)
    output_path = locator.create_template(_resolve_cli_path(args.image), args.name, args.rect)
    LOGGER.info("模板已创建：%s", output_path)
    LOGGER.info("下一步请人工检查模板内容，并在 config.json 中配置其阈值和相对区域；程序不会自动猜测。")
    return 0


def command_list_codes(config: dict[str, object]) -> int:
    """读取兑换码并显示统计数据。"""
    codes_path = get_project_path(PROJECT_ROOT, config, "codes_file")
    report = CodeManager(codes_path).load()
    LOGGER.info(
        "兑换码统计：总非空行=%d，有效去重后=%d，重复=%d，无效=%d",
        report.total_count,
        report.valid_count,
        report.duplicate_count,
        report.invalid_count,
    )
    for index, code in enumerate(report.codes, start=1):
        print(f"{index:>4}: {code}")
    if report.invalid_entries:
        LOGGER.warning("已过滤无效行：%s", ", ".join(str(item.line_number) for item in report.invalid_entries))
    return 0


def command_run(config: dict[str, object], args: argparse.Namespace) -> int:
    """执行演练，或连接用户指定设备执行已验证的视觉流程。"""
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit 必须是大于 0 的整数。")
    if args.account_tag == "default":
        LOGGER.warning("未指定 --account-tag，当前仅以默认标识“default”进行演练；真实使用前请手动设置账号标识。")

    code_report = CodeManager(get_project_path(PROJECT_ROOT, config, "codes_file")).load()
    result_manager = ResultManager(get_project_path(PROJECT_ROOT, config, "results_file"))
    resume_codes = result_manager.get_resumable_codes(args.account_tag, code_report.codes)
    skipped_count = len(code_report.codes) - len(resume_codes)
    if args.limit is not None:
        resume_codes = resume_codes[: args.limit]
    if args.dry_run:
        engine = ExchangeEngine(config, result_manager)
    else:
        locator, _ = _visual_locator_from_config(config)
        connector = DeviceConnector(config)
        connector.ensure_adb_available()
        selected = connector.select_authorized_device(connector.list_devices(), args.serial)
        device = connector.connect_uiautomator(selected.serial)
        engine = ExchangeEngine(
            config,
            result_manager,
            device=device,
            locator=locator,
            artifacts_dir=get_project_path(PROJECT_ROOT, config, "artifacts_dir"),
        )
    summary = engine.run(resume_codes, account_tag=args.account_tag, dry_run=args.dry_run)
    LOGGER.info(
        "%s完成：候选=%d，因 success/already_redeemed 跳过=%d，计划处理=%d，已完成=%d%s。",
        "演练" if args.dry_run else "兑换",
        len(code_report.codes),
        skipped_count,
        summary.planned_count,
        summary.completed_count,
        "，已提前停止" if summary.stopped_early else "",
    )
    return 0


def command_history(config: dict[str, object], args: argparse.Namespace) -> int:
    """查询并打印已有的兑换记录。"""
    manager = ResultManager(get_project_path(PROJECT_ROOT, config, "results_file"))
    status = ResultStatus(args.status) if args.status else None
    records = manager.query(account_tag=args.account_tag, status=status)
    if args.limit < 1:
        raise ValueError("--limit 必须是大于 0 的整数。")
    records = records[-args.limit :]
    if not records:
        LOGGER.info("没有符合条件的历史记录。")
        return 0
    for record in records:
        print(
            f"account_tag={record.account_tag}\tcode={record.code}\tstatus={record.status.value}"
            f"\tmessage={record.message}\tcreated_at={record.created_at}\tupdated_at={record.updated_at}"
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """解析命令并将预期异常转换为清晰的控制台提示。"""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        configure_logging(get_project_path(PROJECT_ROOT, config, "logs_dir"), args.verbose)
        if args.command == "check":
            return command_check(config, args.serial)
        if args.command == "inspect":
            return command_inspect(config, args.serial)
        if args.command == "visual-check":
            return command_visual_check(config, args)
        if args.command == "template-crop":
            return command_template_crop(config, args)
        if args.command == "list-codes":
            return command_list_codes(config)
        if args.command == "run":
            return command_run(config, args)
        if args.command == "history":
            return command_history(config, args)
        parser.error(f"未知命令：{args.command}")
    except KeyboardInterrupt:
        LOGGER.warning("收到 Ctrl+C，中止操作。已有 CSV 记录已在每次写入后立即落盘。")
        return 130
    except (
        ConfigError,
        CodeFileNotFoundError,
        ResultStorageError,
        DeviceConnectionError,
        PageInspectionError,
        VisualLocatorError,
        VisualDependencyError,
        AutomationNotConfiguredError,
        ValueError,
    ) as exc:
        LOGGER.error("操作失败：%s", exc)
        return 2
    except Exception:  # pragma: no cover - 保留完整堆栈，方便排查真实设备问题
        LOGGER.exception("发生未预期错误。请查看 logs 目录中的日志文件。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
