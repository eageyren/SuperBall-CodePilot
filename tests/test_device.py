from __future__ import annotations

import unittest

from core.device import DeviceConnectionError, DeviceConnector


class StubConnector(DeviceConnector):
    def __init__(self, output: str) -> None:
        super().__init__({"adb_path": ""})
        self.output = output

    def _run_adb(self, *arguments: str) -> str:
        return self.output


class DeviceConnectorTests(unittest.TestCase):
    def test_parse_adb_devices_and_select_authorized_device(self) -> None:
        connector = StubConnector(
            "List of devices attached\n"
            "ABC123 device product:pixel model:Pixel_8 device:shiba transport_id:1\n"
            "DEF456 unauthorized transport_id:2\n"
        )
        devices = connector.list_devices()

        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0].model, "Pixel 8")
        self.assertEqual(connector.select_authorized_device(devices, None).serial, "ABC123")
        with self.assertRaisesRegex(DeviceConnectionError, "不是 authorized"):
            connector.select_authorized_device(devices, "DEF456")

    def test_multiple_authorized_devices_require_explicit_serial(self) -> None:
        connector = StubConnector("List of devices attached\nA device\nB device\n")
        with self.assertRaisesRegex(DeviceConnectionError, "多台"):
            connector.select_authorized_device(connector.list_devices(), None)


if __name__ == "__main__":
    unittest.main()
