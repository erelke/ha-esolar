"""Multi-inverter plant PV totals must not copy a single inverter.

Run from the repo root:
    python tests/test_plant_pv_totals.py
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


def _inverter(sn, today, month, total, power, year=None):
    device = {
        "deviceSn": sn,
        "deviceType": 1,
        "todayPvEnergy": today,
        "monthPvEnergy": month,
        "totalPvEnergy": total,
        "powerNow": power,
        "pvPower": power,
        "deviceStatisticsData": {
            "todayPvEnergy": today,
            "monthPvEnergy": month,
            "totalPvEnergy": total,
            "powerNow": power,
        },
    }
    if year is not None:
        device["yearPvEnergy"] = year
        device["deviceStatisticsData"]["yearPvEnergy"] = year
    return device


def _plant(devices, **fields):
    plant = {
        "plantName": "Test",
        "devices": devices,
        "todayPvEnergy": fields.get("today"),
        "monthPvEnergy": fields.get("month"),
        "yearPvEnergy": fields.get("year"),
        "totalPvEnergy": fields.get("total"),
        "totalPvPower": fields.get("power"),
        "totalReduceCo2": 10,
        "totalPlantTreeNum": 2,
        "totalCoal": 4,
    }
    return {"plantList": [plant]}


class PlantPvTotalsTest(unittest.TestCase):
    def test_plant_matching_first_inverter_is_summed(self) -> None:
        info = _plant(
            [
                _inverter("A", 6, 6, 100, 1200, 6),
                _inverter("B", 4, 4, 80, 800, 4),
            ],
            today=6,
            month=6,
            year=6,
            total=100,
            power=1200,
        )
        esolar._compat_plant_pv_totals(info)
        plant = info["plantList"][0]
        self.assertEqual(plant["todayPvEnergy"], 10)
        self.assertEqual(plant["monthPvEnergy"], 10)
        self.assertEqual(plant["yearPvEnergy"], 10)
        self.assertEqual(plant["totalPvEnergy"], 180)
        self.assertEqual(plant["totalPvPower"], 2000)

    def test_reversed_device_order_still_sums(self) -> None:
        info = _plant(
            [
                _inverter("B", 4, 4, 80, 800, 4),
                _inverter("A", 6, 6, 100, 1200, 6),
            ],
            today=6,
            month=6,
            year=6,
            total=100,
            power=1200,
        )
        esolar._compat_plant_pv_totals(info)
        plant = info["plantList"][0]
        self.assertEqual(plant["todayPvEnergy"], 10)
        self.assertEqual(plant["totalPvPower"], 2000)

    def test_already_aggregated_plant_values_are_kept(self) -> None:
        info = _plant(
            [
                _inverter("H2", 0.09, 0.09, 6970.17, 128, 0.09),
                _inverter("R5", 0.16, 0.16, 11140.34, 232, 0.16),
            ],
            today=0.24,
            month=0.09,
            year=0.09,
            total=14312.19,
            power=370,
        )
        esolar._compat_plant_pv_totals(info)
        plant = info["plantList"][0]
        self.assertEqual(plant["todayPvEnergy"], 0.24)
        self.assertEqual(plant["totalPvEnergy"], 14312.19)
        self.assertEqual(plant["totalPvPower"], 370)
        self.assertEqual(plant["monthPvEnergy"], 0.25)
        self.assertEqual(plant["yearPvEnergy"], 0.25)

    def test_missing_inverter_reading_clears_partial_plant_total(self) -> None:
        info = _plant(
            [
                _inverter("A", 6, 6, 100, 1200, 6),
                _inverter("B", None, None, None, None, None),
            ],
            today=6,
            month=6,
            year=6,
            total=100,
            power=1200,
        )
        esolar._compat_plant_pv_totals(info)
        plant = info["plantList"][0]
        self.assertIsNone(plant["todayPvEnergy"])
        self.assertIsNone(plant["monthPvEnergy"])
        self.assertIsNone(plant["yearPvEnergy"])
        self.assertIsNone(plant["totalPvEnergy"])
        self.assertIsNone(plant["totalPvPower"])

    def test_single_inverter_plant_is_unchanged(self) -> None:
        info = _plant(
            [_inverter("A", 6, 6, 100, 1200, 6)],
            today=6,
            month=6,
            year=6,
            total=100,
            power=1200,
        )
        esolar._compat_plant_pv_totals(info)
        plant = info["plantList"][0]
        self.assertEqual(plant["todayPvEnergy"], 6)
        self.assertEqual(plant["totalPvPower"], 1200)
        self.assertEqual(plant["totalPvEnergy"], 100)

    def test_inverter_detail_maps_own_energy_fields(self) -> None:
        device = {"deviceSn": "R5", "deviceType": 1}
        esolar._apply_inverter_energy_detail(
            device,
            {
                "todayEnergy": "0.16",
                "monthEnergy": "0.16",
                "totalEnergy": "11140.34",
                "powerNow": 232,
            },
        )
        self.assertEqual(device["todayPvEnergy"], 0.16)
        self.assertEqual(device["monthPvEnergy"], 0.16)
        self.assertEqual(device["totalPvEnergy"], 11140.34)
        self.assertEqual(device["deviceStatisticsData"]["totalPvEnergy"], 11140.34)
        self.assertEqual(device["powerNow"], 232.0)


if __name__ == "__main__":
    unittest.main()
