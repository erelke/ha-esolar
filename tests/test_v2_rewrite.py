"""Remaining live calls must use the Elekeeper v2 API.

Run from the repo root:
    python tests/test_v2_rewrite.py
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

_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "saj_esolar_air"
    / "esolar.py"
).read_text(encoding="utf-8")


class _JsonResponse:
    def __init__(self, payload=None, text="", status_code=200):
        self._payload = payload
        self.text = text
        self.status_code = status_code

    def json(self):
        if self._payload is None:
            raise ValueError("Expecting value: line 1 column 1 (char 0)")
        return self._payload

    def raise_for_status(self):
        return None


class V2RewriteTest(unittest.TestCase):
    def test_live_fetch_no_longer_calls_v1_paths(self) -> None:
        self.assertNotIn('base_url(region, session) + "/monitor/', _SOURCE)
        self.assertNotIn("getBatteryList", _SOURCE)
        self.assertNotIn("/monitor/battery/getBatteryList", _SOURCE)
        self.assertIn("/monitor/deviceData/findRawdataPageList", _SOURCE)
        self.assertIn("/monitor/battery/userBatteryPage", _SOURCE)
        self.assertIn("/monitor/battery/getOneBatteryInfo", _SOURCE)
        self.assertIn("/monitor/battery/getOneDeviceBatteryInfo", _SOURCE)

    def test_plaintext_v1_body_is_a_value_error(self) -> None:
        response = _JsonResponse(text="接口无法访问")
        with self.assertRaises(ValueError) as raised:
            esolar._response_json(response, "findRawdataPageList")
        self.assertIn("non-JSON", str(raised.exception))

    def test_rawdata_uses_v2_post(self) -> None:
        calls = []

        def fake_post(session, region, path, payload):
            calls.append((path, payload))
            return _JsonResponse(
                {
                    "errCode": 0,
                    "data": {
                        "list": [
                            {
                                "deviceTemp": 12.5,
                                "pac": 1153,
                                "datetime": "2026-12-31 15:00:00",
                            }
                        ]
                    },
                }
            )

        original = esolar._post_v2
        esolar._post_v2 = fake_post
        try:
            row = esolar._latest_rawdata_row("eu", object(), "R5TEST", 0)
        finally:
            esolar._post_v2 = original

        self.assertEqual(row["deviceTemp"], 12.5)
        self.assertEqual(calls[0][0], "/monitor/deviceData/findRawdataPageList")
        self.assertEqual(calls[0][1]["deviceSn"], "R5TEST")
        self.assertEqual(calls[0][1]["deviceType"], 0)
        self.assertEqual(len(calls[0][1]["timeStr"]), 10)

    def test_battery_aliases_and_plant_filter(self) -> None:
        plant = {
            "plantUid": "uid-1",
            "plantName": "EElemér",
            "deviceSnList": ["R5TEST"],
            "devices": [{"deviceSn": "R5TEST"}],
        }
        record = esolar._normalize_battery_record(
            {
                "sn": "BAT1",
                "soc": "84.6%",
                "temperature": "26℃",
                "batteryCabinetBean": {"batTemperature": None},
            }
        )
        self.assertEqual(record["batSn"], "BAT1")
        self.assertEqual(record["batSoc"], "84.6%")
        self.assertEqual(record["batTemperature"], "26℃")
        self.assertTrue(
            esolar._battery_belongs_to_plant(
                {"plantUid": "uid-1", "batSn": "BAT1"}, plant
            )
        )
        self.assertFalse(
            esolar._battery_belongs_to_plant(
                {"plantUid": "other", "batSn": "BAT2"}, plant
            )
        )

        merged = esolar._merge_plant_batteries(
            {"batteries": [{"batSn": "BAT1", "batModel": "BU2"}]},
            [record],
        )
        self.assertEqual(merged[0]["batSoc"], "84.6%")
        self.assertEqual(merged[0]["batModel"], "BU2")


if __name__ == "__main__":
    unittest.main()
