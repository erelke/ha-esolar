"""Regression tests for linking child devices to their plant (issue #68).

Run from the repo root:
    python tests/test_via_device.py
"""
from __future__ import annotations

import unittest

from test_plant_offline import _load_component_module

_load_component_module("const", "const.py")
helpers = _load_component_module("sensor_helpers", "sensor_helpers.py")


class OldDeviceInfo:
    """Keys of DeviceInfo before Home Assistant 2026.8."""

    via_device: tuple[str, str]


class NewDeviceInfo:
    """Keys of DeviceInfo from Home Assistant 2026.8."""

    via_device_id: str


class ViaPlantTests(unittest.TestCase):
    def test_older_home_assistant_uses_identifier_tuple(self) -> None:
        self.assertEqual(
            helpers.via_plant_kwargs(OldDeviceInfo, "saj", "plant", "abc"),
            {"via_device": ("saj", "plant")},
        )

    def test_newer_home_assistant_uses_device_id(self) -> None:
        self.assertEqual(
            helpers.via_plant_kwargs(NewDeviceInfo, "saj", "plant", "abc"),
            {"via_device_id": "abc"},
        )

    def test_no_plant_on_older_home_assistant(self) -> None:
        self.assertEqual(
            helpers.via_plant_kwargs(OldDeviceInfo, "saj", "", None), {}
        )


if __name__ == "__main__":
    unittest.main()
