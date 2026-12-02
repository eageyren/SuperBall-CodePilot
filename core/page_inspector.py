"""Android 当前页 XML、截图采集与控件摘要。"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


class PageInspectionError(Exception):
    """页面层级或截图采集失败。"""


@dataclass(frozen=True)
class UiControl:
    """从 XML 中识别出的控件摘要。"""

    text: str
    resource_id: str
    class_name: str
    bounds: str
    clickable: bool


@dataclass(frozen=True)
class PageInspectionReport:
    """本次页面分析输出。"""

    xml_path: Path
    screenshot_path: Path
    controls: tuple[UiControl, ...]


class PageInspector:
    """调用 uiautomator2 采集当前页面，但不执行任何页面操作。"""

    def __init__(self, device: Any, artifacts_dir: Path) -> None:
        self.device = device
        self.artifacts_dir = artifacts_dir

    def capture(self, serial: str) -> PageInspectionReport:
        """导出 XML 和截图到 artifacts 目录，并解析可识别控件。"""
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        safe_serial = re.sub(r"[^A-Za-z0-9_.-]", "_", serial)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        xml_path = self.artifacts_dir / f"page_{safe_serial}_{stamp}.xml"
        screenshot_path = self.artifacts_dir / f"screen_{safe_serial}_{stamp}.png"
        try:
            xml = self.device.dump_hierarchy(compressed=False, pretty=True)
            if not isinstance(xml, str) or not xml.strip():
                raise PageInspectionError("uiautomator2 返回了空的页面层级。请解锁手机后重试。")
            xml_path.write_text(xml, encoding="utf-8")
            self.device.screenshot(str(screenshot_path))
            if not screenshot_path.exists() or screenshot_path.stat().st_size == 0:
                raise PageInspectionError("uiautomator2 未生成有效截图文件。")
        except PageInspectionError:
            raise
        except Exception as exc:
            raise PageInspectionError(f"导出当前页面失败：{exc}") from exc
        return PageInspectionReport(xml_path, screenshot_path, tuple(self.parse_controls(xml)))

    @staticmethod
    def parse_controls(xml: str) -> list[UiControl]:
        """解析 XML 中带文本、描述或资源 ID 的控件，不猜测业务含义。"""
        try:
            root = ET.fromstring(xml)
        except ET.ParseError as exc:
            raise PageInspectionError(f"页面 XML 无法解析：{exc}") from exc
        controls: list[UiControl] = []
        for element in root.iter():
            text = element.attrib.get("text", "") or element.attrib.get("content-desc", "")
            resource_id = element.attrib.get("resource-id", "")
            class_name = element.attrib.get("class", element.tag)
            bounds = element.attrib.get("bounds", "")
            clickable = element.attrib.get("clickable", "false").lower() == "true"
            if text or resource_id:
                controls.append(UiControl(text, resource_id, class_name, bounds, clickable))
        return controls
