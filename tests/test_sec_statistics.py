"""SEC snType 2 is the fallback when inverter statistics copy PV into sell.

Run from the repo root:
    python tests/test_sec_statistics.py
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


def _stats(pv_total, sell_total, buy_total=0, load_total=0, pv_today=1, sell_today=1):
    return {
        "energyDataList": [
            {"dataType": "PV_ENERGY", "energy1Today": pv_today, "energy1Total": pv_total},
            {"dataType": "LOAD_ENERGY", "energy1Today": 0, "energy1Total": load_total},
            {
                "dataType": "BUY_AND_SELL",
                "energy1Today": 0,
                "energy1Total": buy_total,
                "energy2Today": sell_today,
                "energy2Total": sell_total,
            },
        ]
    }


class SecStatisticsTest(unittest.TestCase):
    def test_sell_copied_from_pv_needs_the_sec_fallback(self) -> None:
        self.assertTrue(esolar._statistics_need_sec_fallback(_stats(100, 100)))

    def test_empty_grid_energy_needs_the_sec_fallback(self) -> None:
        self.assertTrue(
            esolar._statistics_need_sec_fallback(_stats(100, 0, sell_today=0))
        )

    def test_real_buy_or_load_keeps_the_inverter_statistics(self) -> None:
        self.assertFalse(esolar._statistics_need_sec_fallback(_stats(100, 40, buy_total=10)))
        self.assertFalse(esolar._statistics_need_sec_fallback(_stats(100, 40, load_total=50)))

    def test_no_pv_does_not_request_a_fallback(self) -> None:
        self.assertFalse(esolar._statistics_need_sec_fallback(_stats(0, 0, pv_today=0, sell_today=0)))

    def test_capability_prefers_the_sec_serial(self) -> None:
        payload = {
            "snList": [
                {"sn": "INV1", "snType": 1},
                {"sn": "SEC1", "snType": 2, "inverterTag": "R5"},
            ]
        }
        self.assertEqual(esolar._sec_serial_from_capability(payload, "INV1"), "SEC1")
        self.assertIsNone(
            esolar._sec_serial_from_capability({"snList": [{"sn": "INV1", "snType": 1}]}, "INV1")
        )

    def test_sec_flow_overlays_grid_and_load_only(self) -> None:
        plant = {"todayPvEnergy": 12, "sysGridPowerwatt": 0, "totalLoadPowerwatt": 0}
        esolar._overlay_sec_flow_power(
            plant,
            {"gridPower": 400, "totalLoadPower": 900, "todayPvEnergy": 0},
        )
        self.assertEqual(plant["sysGridPowerwatt"], 400)
        self.assertEqual(plant["totalLoadPowerwatt"], 900)
        self.assertEqual(plant["todayPvEnergy"], 12)


if __name__ == "__main__":
    unittest.main()
