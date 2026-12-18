"""Hybrid inverters report temperature on the storage raw-data table.

Run from the repo root:
    python tests/test_inverter_temp.py
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

_LOADER = Path(__file__).resolve().parent / "test_derived_fields.py"
_spec = importlib.util.spec_from_file_location("test_derived_fields", _LOADER)
if _spec is None or _spec.loader is None:
    raise RuntimeError("Cannot load test_derived_fields.py")
_derived = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_derived)
esolar = _derived.esolar


class InverterTemperatureTest(unittest.TestCase):
    def test_ongrid_temperature_is_kept(self) -> None:
        device = {"deviceSn": "R5", "pac": 1153, "deviceTemp": 12.5}
        ongrid = {"deviceTemp": 12.5, "deviceTempStr": "12.50", "pac": 1153}
        storage = {"deviceTemp": 0.0, "deviceTempStr": "0.00", "pac": 0, "batPower": 0}
        self.assertEqual(esolar._reported_device_temp(ongrid), 12.5)
        self.assertIsNone(esolar._reported_device_temp(storage))
        self.assertFalse(esolar._apply_storage_inverter_temp(device, ongrid, storage))
        self.assertEqual(device["deviceTemp"], 12.5)
        self.assertEqual(device["pac"], 1153)

    def test_hybrid_temperature_comes_from_the_storage_table(self) -> None:
        device = {"deviceSn": "HS3", "pac": -3, "deviceTemp": 0.0, "pVP": 0}
        ongrid = {"deviceTemp": 0.0, "deviceTempStr": "0.00", "pac": -3, "PVP": 0}
        storage = {
            "deviceTemp": 32.2,
            "deviceTempStr": "32.20",
            "pac": -3,
            "batPower": 69,
            "totalLoadPowerWatt": 250,
        }
        self.assertTrue(esolar._apply_storage_inverter_temp(device, ongrid, storage))
        self.assertEqual(device["deviceTemp"], 32.2)
        self.assertEqual(device["deviceTempStr"], "32.20")
        self.assertEqual(device["pac"], -3)
        self.assertEqual(device["pVP"], 0)
        self.assertNotIn("batPower", device)
        self.assertNotIn("totalLoadPowerWatt", device)

    def test_zero_on_both_tables_stays_zero(self) -> None:
        device = {"deviceTemp": 0.0}
        ongrid = {"deviceTemp": 0.0, "deviceTempStr": "0.00"}
        storage = {"deviceTemp": 0.0, "deviceTempStr": "0.00"}
        self.assertFalse(esolar._apply_storage_inverter_temp(device, ongrid, storage))
        self.assertEqual(device["deviceTemp"], 0.0)

    def test_missing_ongrid_row_uses_storage_temperature(self) -> None:
        device = {"deviceSn": "HS3"}
        storage = {"deviceTemp": "32.20", "deviceTempStr": "32.20"}
        self.assertTrue(esolar._apply_storage_inverter_temp(device, None, storage))
        self.assertEqual(device["deviceTemp"], "32.20")
        self.assertEqual(device["deviceTempStr"], "32.20")

    def test_hybrid_only_fields_are_copied_without_touching_pv(self) -> None:
        device = {"deviceSn": "HS3", "pac": -3, "deviceTemp": 0.0, "pVP": 0}
        ongrid = {"deviceTemp": 0.0, "pac": -3, "PVP": 0, "rOnGridOutPowerWatt": 0}
        storage = {
            "deviceTemp": 32.2,
            "pac": 999,
            "batVolt": 450.1,
            "batCurr": 0.16,
            "rOnGridOutVolt": 234.2,
            "rOnGridOutCurr": 0.75,
            "rOnGridOutPowerWatt": 177.0,
            "sOnGridOutPowerWatt": 0.0,
            "rOutVolt": 232.8,
            "sOutVolt": 0,
            "totalBackupLoadEnergy": 5.21,
            "totalLoadPowerWatt": 250,
        }
        self.assertTrue(esolar._apply_storage_only_fields(device, ongrid, storage))
        self.assertEqual(device["batVolt"], 450.1)
        self.assertEqual(device["batCurr"], 0.16)
        self.assertEqual(device["rOnGridOutVolt"], 234.2)
        self.assertEqual(device["rOnGridOutCurr"], 0.75)
        self.assertEqual(device["rOnGridOutPowerWatt"], 177.0)
        self.assertEqual(device["rOutVolt"], 232.8)
        self.assertEqual(device["totalBackupLoadEnergy"], 5.21)
        self.assertNotIn("sOnGridOutPowerWatt", device)
        self.assertNotIn("sOutVolt", device)
        self.assertNotIn("totalLoadPowerWatt", device)
        self.assertEqual(device["pac"], -3)
        self.assertEqual(device["deviceTemp"], 0.0)

    def test_grid_tied_zero_placeholders_are_not_copied(self) -> None:
        device = {"deviceSn": "R5", "pac": 1153, "deviceTemp": 12.5}
        ongrid = {"deviceTemp": 12.5, "pac": 1153}
        storage = {
            "deviceTemp": 0.0,
            "batVolt": 0,
            "rOnGridOutVolt": 0.0,
            "rOnGridOutPowerWatt": 0,
            "rOutVolt": None,
            "totalBackupLoadEnergy": 0,
            "rGridPowerWatt": -386.0,
        }
        self.assertFalse(esolar._apply_storage_only_fields(device, ongrid, storage))
        self.assertEqual(set(device), {"deviceSn", "pac", "deviceTemp"})
        self.assertFalse(
            esolar._uses_storage_raw_table({"type": 0, "hasBattery": 0}, {"type": 0})
        )
        self.assertTrue(
            esolar._uses_storage_raw_table({"type": 1, "hasBattery": 1}, {"type": 1})
        )

    def test_unusable_storage_temperature_is_ignored(self) -> None:
        device = {"deviceTemp": 0.0, "pac": 10}
        self.assertFalse(
            esolar._apply_storage_inverter_temp(
                device,
                {"deviceTemp": 0},
                {"deviceTemp": 250, "pac": 999},
            )
        )
        self.assertFalse(
            esolar._apply_storage_inverter_temp(device, {"deviceTemp": 0}, None)
        )
        self.assertEqual(device["deviceTemp"], 0.0)
        self.assertEqual(device["pac"], 10)


if __name__ == "__main__":
    unittest.main()
