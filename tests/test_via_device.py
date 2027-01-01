"""Regression tests for linking child devices to their plant (issue #68).

Run from the repo root:
    python tests/test_via_device.py
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import tempfile
import unittest

from test_plant_offline import _load_component_module

_load_component_module("const", "const.py")
helpers = _load_component_module("sensor_helpers", "sensor_helpers.py")


class OldDeviceInfo:
    """Keys of DeviceInfo before Home Assistant 2026.8."""

    via_device: tuple[str, str]


class NewDeviceInfo:
    """Keys of DeviceInfo from Home Assistant 2026.8."""

    via_device: tuple[str, str]
    via_device_id: str


@dataclass
class NewDataclassDeviceInfo:
    """Home Assistant 2026.8+ DeviceInfo is a dataclass."""

    via_device: tuple[str, str] | None = None
    via_device_id: str | None = None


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

    def test_newer_dataclass_device_info_uses_device_id(self) -> None:
        self.assertTrue(
            helpers.device_info_supports_via_device_id(NewDataclassDeviceInfo)
        )
        self.assertEqual(
            helpers.via_plant_kwargs(
                NewDataclassDeviceInfo, "saj", "plant", "abc"
            ),
            {"via_device_id": "abc"},
        )

    def test_newer_home_assistant_omits_missing_device_id(self) -> None:
        self.assertEqual(
            helpers.via_plant_kwargs(NewDeviceInfo, "saj", "plant", None),
            {},
        )

    def test_no_plant_on_older_home_assistant(self) -> None:
        self.assertEqual(
            helpers.via_plant_kwargs(OldDeviceInfo, "saj", "", None), {}
        )

    def test_installed_home_assistant_device_info_accepts_link(self) -> None:
        try:
            from homeassistant.helpers.entity import DeviceInfo
        except ImportError:
            self.skipTest("Home Assistant is not installed")

        kwargs = helpers.via_plant_kwargs(
            DeviceInfo,
            "saj_esolar_air",
            "plant",
            "plant-device-id",
        )
        info = DeviceInfo(identifiers={("saj_esolar_air", "child")}, **kwargs)
        if helpers.device_info_supports_via_device_id(DeviceInfo):
            self.assertEqual(kwargs, {"via_device_id": "plant-device-id"})
            self.assertEqual(info.via_device_id, "plant-device-id")
        else:
            self.assertEqual(
                kwargs, {"via_device": ("saj_esolar_air", "plant")}
            )
            self.assertEqual(info.via_device, ("saj_esolar_air", "plant"))

    def test_registry_links_child_device_to_plant(self) -> None:
        try:
            from homeassistant.config_entries import ConfigEntries, ConfigEntry
            from homeassistant.core import HomeAssistant
            from homeassistant.helpers import device_registry as dr
            from homeassistant.helpers.entity import DeviceInfo
            from homeassistant import loader
        except ImportError:
            self.skipTest("Home Assistant is not installed")

        async def _run() -> None:
            hass = HomeAssistant(tempfile.mkdtemp(prefix="ha-via-device-"))
            loader.async_setup(hass)
            hass.config_entries = ConfigEntries(hass, {})
            await hass.config_entries.async_initialize()
            await hass.async_start()
            try:
                dr.async_setup(hass)
                await dr.async_load(hass, load_empty=True)
                entry = ConfigEntry(
                    version=1,
                    minor_version=1,
                    domain="via_device_link_test",
                    title="SAJ",
                    data={},
                    options={},
                    source="user",
                    unique_id="via-device-test",
                    discovery_keys={},
                    subentries_data=None,
                )
                await hass.config_entries.async_add(entry)
                registry = dr.async_get(hass)
                plant = registry.async_get_or_create(
                    config_entry_id=entry.entry_id,
                    identifiers={("saj_esolar_air", "plant")},
                    manufacturer="SAJ",
                    model="Solar Plant",
                    name="Plant",
                )
                plant_device_id = None
                if helpers.device_info_supports_via_device_id(DeviceInfo):
                    found = registry.async_get_device_by_identifier(
                        ("saj_esolar_air", "plant"), entry.entry_id
                    )
                    self.assertIsNotNone(found)
                    self.assertEqual(found.id, plant.id)
                    plant_device_id = found.id
                kwargs = helpers.via_plant_kwargs(
                    DeviceInfo, "saj_esolar_air", "plant", plant_device_id
                )
                child = registry.async_get_or_create(
                    config_entry_id=entry.entry_id,
                    identifiers={("saj_esolar_air", "plant_inverter")},
                    manufacturer="SAJ",
                    name="Inverter",
                    **kwargs,
                )
                if helpers.device_info_supports_via_device_id(DeviceInfo):
                    self.assertEqual(kwargs, {"via_device_id": plant.id})
                else:
                    self.assertEqual(
                        kwargs, {"via_device": ("saj_esolar_air", "plant")}
                    )
                self.assertEqual(child.via_device_id, plant.id)
            finally:
                await hass.async_stop()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
