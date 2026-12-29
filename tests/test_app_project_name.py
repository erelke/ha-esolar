"""Configurable appProjectName helper tests.

Run from the repo root:
    python tests/test_app_project_name.py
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


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = payload
        self.status_code = 200

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


class _RecordingSession:
    def __init__(self, app_project_name: str | None = None) -> None:
        self.esolar_origin = "https://portal.example.com"
        if app_project_name is not None:
            self.esolar_app_project_name = app_project_name
        self.calls: list[dict] = []

    def post(self, url, *, json=None, data=None, headers=None, timeout=None):
        self.calls.append(
            {
                "method": "POST",
                "url": url,
                "json": json,
                "data": data,
                "headers": headers,
            }
        )
        return _FakeResponse({"errCode": 0, "data": {}})

    def get(self, url, *, params=None, headers=None, timeout=None):
        self.calls.append(
            {
                "method": "GET",
                "url": url,
                "params": params,
                "headers": headers,
            }
        )
        return _FakeResponse({"errCode": 0, "data": []})


class AppProjectNameTest(unittest.TestCase):
    def test_empty_defaults_to_elekeeper(self) -> None:
        self.assertEqual(esolar.normalize_app_project_name(None), "elekeeper")
        self.assertEqual(esolar.normalize_app_project_name(""), "elekeeper")
        self.assertEqual(esolar.normalize_app_project_name("   "), "elekeeper")
        self.assertEqual(esolar._request_app_project_name(None), "elekeeper")

    def test_custom_value_is_trimmed(self) -> None:
        self.assertEqual(
            esolar.normalize_app_project_name("  oem4Greenheiss  "),
            "oem4Greenheiss",
        )

    def test_v2_common_fields_and_headers_use_project_name(self) -> None:
        common = esolar._v2_common_fields("oem4Greenheiss")
        headers = esolar._v2_request_headers(common)
        self.assertEqual(common["appProjectName"], "oem4Greenheiss")
        self.assertEqual(headers["X-App-Project-Name"], "oem4Greenheiss")

    def test_post_v2_uses_session_project_name(self) -> None:
        session = _RecordingSession("oem4Greenheiss")
        esolar._post_v2(session, "eu", "/sys/user/login", {"username": "u"})
        call = session.calls[0]
        self.assertEqual(call["json"]["appProjectName"], "oem4Greenheiss")
        self.assertEqual(call["headers"]["X-App-Project-Name"], "oem4Greenheiss")

    def test_post_v2_defaults_without_session_attribute(self) -> None:
        session = _RecordingSession()
        esolar._post_v2(session, "eu", "/sys/user/login", {"username": "u"})
        call = session.calls[0]
        self.assertEqual(call["json"]["appProjectName"], "elekeeper")
        self.assertEqual(call["headers"]["X-App-Project-Name"], "elekeeper")

    def test_v1_endpoints_use_session_project_name(self) -> None:
        session = _RecordingSession("oem4Greenheiss")
        plant_info = {
            "plantList": [
                {
                    "plantUid": "uid-1",
                    "plantName": "Plant 1",
                    "isInstallMeter": 1,
                    "devices": [{"deviceSn": "SN1", "hasBattery": 1, "type": 2}],
                }
            ]
        }

        esolar._latest_rawdata_row("eu", session, "SN1", 2)
        esolar.web_get_sec_statistics("eu", session, plant_info)
        esolar.web_get_batteries_data("eu", session, plant_info)
        esolar.web_get_device_battery_data("eu", session, plant_info)
        esolar.web_get_ems_list("eu", session, plant_info)

        self.assertEqual(len(session.calls), 5)
        for call in session.calls:
            payload = call["data"] if call["method"] == "POST" else call["params"]
            self.assertEqual(
                payload["appProjectName"],
                "oem4Greenheiss",
                msg=f"Wrong appProjectName for {call['url']}",
            )


if __name__ == "__main__":
    unittest.main()
