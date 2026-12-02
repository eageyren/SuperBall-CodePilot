"""ADB 检测和 uiautomator2 设备连接。"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class DeviceConnectionError(Exception):
    """ADB 或 Android 设备连接不可用。"""


@dataclass(frozen=True)
class AdbDevice:
    """从 ``adb devices -l`` 解析出的设备信息。"""

    serial: str
    state: str
    product: str | None = None
    model: str | None = None
    device_name: str | None = None
    transport_id: str | None = None
    extra: dict[str, str] = field(default_factory=dict)


class DeviceConnector:
    """封装 ADB 检查、设备选择和 uiautomator2 连接。"""

    def __init__(self, config: dict[str, object]) -> None:
        configured_path = config.get("adb_path", "")
        self._configured_adb_path = configured_path if isinstance(configured_path, str) else ""
        self._adb_executable: str | None = None

    def ensure_adb_available(self) -> str:
        """确认 ADB 可执行，并返回可调用路径。"""
        if self._adb_executable:
            return self._adb_executable
        configured = self._configured_adb_path.strip()
        if configured:
            candidate = Path(configured)
            if candidate.exists():
                self._adb_executable = str(candidate)
            else:
                resolved = shutil.which(configured)
                if resolved:
                    self._adb_executable = resolved
                else:
                    raise DeviceConnectionError(f"config.json 中的 adb_path 无法使用：{configured}")
        else:
            resolved = shutil.which("adb")
            if not resolved:
                raise DeviceConnectionError(
                    "未找到 adb。请安装 Android SDK Platform-Tools，并将其目录加入 PATH；"
                    "也可以在 config.json 的 adb_path 中填写 adb.exe 的绝对路径。"
                )
            self._adb_executable = resolved
        self._run_adb("version")
        return self._adb_executable

    def _run_adb(self, *arguments: str) -> str:
        """执行 ADB 子命令，并将可理解的失败信息转为项目异常。"""
        executable = self._adb_executable or self.ensure_adb_available()
        try:
            completed = subprocess.run(
                [executable, *arguments],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
        except OSError as exc:
            raise DeviceConnectionError(f"无法启动 adb：{exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise DeviceConnectionError("adb 命令超时。请重新插拔设备或执行 adb kill-server 后重试。") from exc
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip()
            raise DeviceConnectionError(f"adb {' '.join(arguments)} 执行失败：{detail or '未知错误'}")
        return completed.stdout

    def list_devices(self) -> list[AdbDevice]:
        """读取 ``adb devices -l`` 并解析当前所有可见设备。"""
        output = self._run_adb("devices", "-l")
        devices: list[AdbDevice] = []
        for raw_line in output.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("List of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            values: dict[str, str] = {}
            for token in parts[2:]:
                if ":" in token:
                    key, value = token.split(":", 1)
                    values[key] = value
            devices.append(
                AdbDevice(
                    serial=serial,
                    state=state,
                    product=values.get("product"),
                    model=(values.get("model") or "").replace("_", " ") or None,
                    device_name=values.get("device"),
                    transport_id=values.get("transport_id"),
                    extra=values,
                )
            )
        return devices

    def select_authorized_device(self, devices: list[AdbDevice], serial: str | None) -> AdbDevice:
        """选择唯一的 authorized（ADB 输出为 ``device``）设备。"""
        if serial:
            matched = [item for item in devices if item.serial == serial]
            if not matched:
                raise DeviceConnectionError(f"未找到序列号为 {serial!r} 的设备。请执行 adb devices -l 确认。")
            selected = matched[0]
        else:
            authorized = [item for item in devices if item.state == "device"]
            if not authorized:
                states = ", ".join(f"{item.serial}={item.state}" for item in devices) or "无"
                raise DeviceConnectionError(
                    "没有处于 authorized 状态的设备。请在手机上确认“允许 USB 调试”，"
                    f"当前状态：{states}。"
                )
            if len(authorized) > 1:
                raise DeviceConnectionError("检测到多台已授权设备。请使用 --serial 指定目标设备，避免误操作。")
            selected = authorized[0]
        if selected.state != "device":
            raise DeviceConnectionError(
                f"设备 {selected.serial} 当前状态为 {selected.state!r}，不是 authorized。"
                "请解锁手机并在 USB 调试授权弹窗中点击允许。"
            )
        return selected

    def connect_uiautomator(self, serial: str) -> Any:
        """用官方 uiautomator2 客户端建立与指定序列号的连接。"""
        try:
            import uiautomator2 as u2
        except ImportError as exc:
            raise DeviceConnectionError(
                "未安装 uiautomator2。请在项目目录执行：python -m pip install -r requirements.txt"
            ) from exc
        try:
            return u2.connect(serial)
        except Exception as exc:
            raise DeviceConnectionError(
                f"uiautomator2 无法连接设备 {serial}：{exc}。请确认 USB 调试已授权，"
                "首次连接时允许工具在手机上初始化。"
            ) from exc

    def get_device_details(self, device: Any, adb_device: AdbDevice) -> dict[str, object]:
        """读取 uiautomator2 提供的设备、窗口和前台应用基础信息。"""
        details: dict[str, object] = {
            "serial": adb_device.serial,
            "adb_model": adb_device.model or "未知",
            "adb_product": adb_device.product or "未知",
        }
        try:
            details["device_info"] = device.device_info
            details["window_size"] = device.window_size()
            details["foreground_app"] = device.app_current()
        except Exception as exc:
            raise DeviceConnectionError(f"已连接 uiautomator2，但读取设备信息失败：{exc}") from exc
        return details
