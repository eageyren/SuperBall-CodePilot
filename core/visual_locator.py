"""基于截图模板的只读定位与相对区域计算。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence


class VisualLocatorError(Exception):
    """模板文件、匹配配置或图像处理不可用。"""


class VisualDependencyError(VisualLocatorError):
    """缺少视觉定位所需的可选依赖。"""


@dataclass(frozen=True)
class ScreenRegion:
    """截图中的像素矩形区域。"""

    x: int
    y: int
    width: int
    height: int

    def __post_init__(self) -> None:
        if self.x < 0 or self.y < 0 or self.width <= 0 or self.height <= 0:
            raise VisualLocatorError("区域坐标必须非负，且宽高必须大于 0。")

    @property
    def right(self) -> int:
        """返回区域右侧边界（不包含该像素）。"""
        return self.x + self.width

    @property
    def bottom(self) -> int:
        """返回区域下侧边界（不包含该像素）。"""
        return self.y + self.height


@dataclass(frozen=True)
class TemplateMatch:
    """一次模板匹配的评分和位置。"""

    name: str
    template_path: Path
    score: float
    threshold: float
    region: ScreenRegion

    @property
    def matched(self) -> bool:
        """匹配分数是否达到该模板的确认阈值。"""
        return self.score >= self.threshold


@dataclass(frozen=True)
class VisualInspectionReport:
    """截图视觉检查的完整结果。"""

    screenshot_path: Path
    matches: tuple[TemplateMatch, ...]
    resolved_regions: dict[str, ScreenRegion]
    unresolved_regions: dict[str, str]


class VisualLocator:
    """在截图中匹配经人工确认的模板，并计算动态相对区域。"""

    def __init__(self, templates_dir: Path, default_threshold: float = 0.90) -> None:
        self.templates_dir = templates_dir
        self.default_threshold = self._validate_threshold(default_threshold)

    @staticmethod
    def _cv2() -> Any:
        """按需导入 OpenCV，避免普通命令依赖视觉组件。"""
        try:
            import cv2
        except ImportError as exc:
            raise VisualDependencyError(
                "未安装视觉定位依赖。请使用项目虚拟环境执行："
                "python -m pip install -r requirements.txt"
            ) from exc
        return cv2

    @staticmethod
    def _validate_threshold(value: object) -> float:
        """校验归一化模板匹配阈值。"""
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 < float(value) <= 1:
            raise VisualLocatorError("模板阈值必须是大于 0 且不大于 1 的数字。")
        return float(value)

    @staticmethod
    def _load_image(path: Path, description: str) -> Any:
        """读取 PNG/JPG 图像，并为常见问题提供清晰提示。"""
        cv2 = VisualLocator._cv2()
        if not path.is_file():
            raise VisualLocatorError(f"找不到{description}：{path}")
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            raise VisualLocatorError(f"无法读取{description}：{path}。请使用有效的 PNG 或 JPG 文件。")
        return image

    def _template_path(self, filename: str) -> Path:
        """限制模板文件必须位于项目的模板目录，避免读取意外路径。"""
        if not filename or Path(filename).is_absolute():
            raise VisualLocatorError("模板 file 必须是 templates_dir 内的相对文件名。")
        template_root = self.templates_dir.resolve()
        candidate = (template_root / filename).resolve()
        try:
            candidate.relative_to(template_root)
        except ValueError as exc:
            raise VisualLocatorError("模板 file 不能跳出 templates_dir。") from exc
        return candidate

    @staticmethod
    def _parse_region(value: object, field_name: str) -> ScreenRegion:
        """将四个整数的 CLI/配置参数转换为屏幕区域。"""
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)) or len(value) != 4:
            raise VisualLocatorError(f"{field_name} 必须由 x,y,width,height 四个整数组成。")
        if any(not isinstance(item, int) or isinstance(item, bool) for item in value):
            raise VisualLocatorError(f"{field_name} 必须由整数构成。")
        return ScreenRegion(*value)

    @staticmethod
    def _parse_relative_region(value: object, field_name: str) -> tuple[str, tuple[float, float, float, float]]:
        """读取相对定位规则，坐标以锚点矩形宽高的比例表示。"""
        if not isinstance(value, Mapping):
            raise VisualLocatorError(f"visual.regions.{field_name} 必须是对象或 null。")
        anchor = value.get("anchor")
        relative = value.get("relative")
        if not isinstance(anchor, str) or not anchor.strip():
            raise VisualLocatorError(f"visual.regions.{field_name}.anchor 必须是模板名称。")
        if not isinstance(relative, Sequence) or isinstance(relative, (str, bytes)) or len(relative) != 4:
            raise VisualLocatorError(
                f"visual.regions.{field_name}.relative 必须为 left,top,width,height 四个比例值。"
            )
        if any(not isinstance(item, (int, float)) or isinstance(item, bool) for item in relative):
            raise VisualLocatorError(f"visual.regions.{field_name}.relative 必须全部为数字。")
        left, top, width, height = (float(item) for item in relative)
        if left < 0 or top < 0 or width <= 0 or height <= 0 or left + width > 1 or top + height > 1:
            raise VisualLocatorError(
                f"visual.regions.{field_name}.relative 必须完全落在 0 到 1 的锚点范围内。"
            )
        return anchor, (left, top, width, height)

    def create_template(self, source_path: Path, name: str, crop: Sequence[int]) -> Path:
        """从人工确认的截图区域裁剪模板；不会写入或修改设备页面。"""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name):
            raise VisualLocatorError("模板名称仅允许字母、数字、下划线、连字符和点，长度为 1 到 64。")
        source = self._load_image(source_path, "源截图")
        region = self._parse_region(crop, "--rect")
        image_height, image_width = source.shape[:2]
        if region.right > image_width or region.bottom > image_height:
            raise VisualLocatorError(
                f"裁剪区域 {region} 超出源截图尺寸 {image_width}x{image_height}。"
            )
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        output_path = self.templates_dir / f"{name}.png"
        if output_path.exists():
            raise VisualLocatorError(f"模板已存在，不会覆盖：{output_path}")
        cv2 = self._cv2()
        cropped = source[region.y : region.bottom, region.x : region.right]
        if not cv2.imwrite(str(output_path), cropped):
            raise VisualLocatorError(f"无法写入模板文件：{output_path}")
        return output_path

    def match_template(
        self,
        screenshot_path: Path,
        name: str,
        filename: str,
        threshold: object | None = None,
    ) -> TemplateMatch:
        """用灰度归一化相关系数匹配一个经人工确认的截图模板。"""
        if not name:
            raise VisualLocatorError("模板名称不能为空。")
        screenshot = self._load_image(screenshot_path, "待检查截图")
        template_path = self._template_path(filename)
        template = self._load_image(template_path, "模板文件")
        screenshot_height, screenshot_width = screenshot.shape[:2]
        template_height, template_width = template.shape[:2]
        if template_width > screenshot_width or template_height > screenshot_height:
            raise VisualLocatorError(
                f"模板 {name!r} 的尺寸 {template_width}x{template_height} 大于截图尺寸 "
                f"{screenshot_width}x{screenshot_height}。"
            )
        cv2 = self._cv2()
        screen_gray = cv2.cvtColor(screenshot, cv2.COLOR_BGR2GRAY)
        template_gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        if float(template_gray.std()) < 1e-6:
            raise VisualLocatorError(
                f"模板 {name!r} 是纯色或缺少可辨识纹理，不能用于可靠的相关系数匹配。"
            )
        scores = cv2.matchTemplate(screen_gray, template_gray, cv2.TM_CCOEFF_NORMED)
        _, max_score, _, max_location = cv2.minMaxLoc(scores)
        return TemplateMatch(
            name=name,
            template_path=template_path,
            score=float(max_score),
            threshold=self.default_threshold if threshold is None else self._validate_threshold(threshold),
            region=ScreenRegion(max_location[0], max_location[1], template_width, template_height),
        )

    @staticmethod
    def resolve_relative_region(anchor: ScreenRegion, relative: Sequence[float]) -> ScreenRegion:
        """依据匹配到的锚点矩形，计算同一弹窗内的动态像素区域。"""
        left, top, width, height = relative
        return ScreenRegion(
            x=anchor.x + round(anchor.width * left),
            y=anchor.y + round(anchor.height * top),
            width=max(1, round(anchor.width * width)),
            height=max(1, round(anchor.height * height)),
        )

    def inspect(
        self,
        screenshot_path: Path,
        templates: object,
        regions: object,
        selected_templates: Sequence[str] | None = None,
    ) -> VisualInspectionReport:
        """匹配已配置模板，并计算所有具备有效锚点的目标区域。"""
        if not isinstance(templates, Mapping):
            raise VisualLocatorError("visual.templates 必须是对象。")
        if not isinstance(regions, Mapping):
            raise VisualLocatorError("visual.regions 必须是对象。")
        self._load_image(screenshot_path, "待检查截图")
        selected = set(selected_templates or templates.keys())
        unknown = selected.difference(templates.keys())
        if unknown:
            raise VisualLocatorError("未配置模板：" + ", ".join(sorted(unknown)))

        matches: list[TemplateMatch] = []
        for name, raw_config in templates.items():
            if name not in selected:
                continue
            if not isinstance(raw_config, Mapping):
                raise VisualLocatorError(f"visual.templates.{name} 必须是对象。")
            filename = raw_config.get("file")
            if not isinstance(filename, str) or not filename.strip():
                raise VisualLocatorError(f"visual.templates.{name}.file 必须是模板文件名。")
            matches.append(self.match_template(screenshot_path, name, filename, raw_config.get("threshold")))

        match_by_name = {item.name: item for item in matches}
        resolved: dict[str, ScreenRegion] = {}
        unresolved: dict[str, str] = {}
        for region_name, raw_definition in regions.items():
            if raw_definition is None:
                unresolved[str(region_name)] = "未配置"
                continue
            anchor_name, relative = self._parse_relative_region(raw_definition, str(region_name))
            anchor_match = match_by_name.get(anchor_name)
            if anchor_match is None:
                unresolved[str(region_name)] = f"锚点模板 {anchor_name!r} 未参与本次检查"
            elif not anchor_match.matched:
                unresolved[str(region_name)] = (
                    f"锚点模板 {anchor_name!r} 分数 {anchor_match.score:.3f} 未达到阈值 "
                    f"{anchor_match.threshold:.3f}"
                )
            else:
                resolved[str(region_name)] = self.resolve_relative_region(anchor_match.region, relative)
        return VisualInspectionReport(screenshot_path, tuple(matches), resolved, unresolved)
