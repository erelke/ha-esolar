"""Custom portal origin and fixed plant UID helpers.

Run from the repo root:
    python tests/test_portal_origin.py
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


class PortalOriginTest(unittest.TestCase):
    def test_empty_portal_keeps_the_regional_origin(self) -> None:
        self.assertEqual(esolar.portal_origin("eu"), "https://eop.saj-electric.com")
        self.assertEqual(esolar.portal_origin("eu", "  "), "https://eop.saj-electric.com")
        self.assertIsNone(esolar.normalize_portal_origin(None))
        self.assertIsNone(esolar.normalize_portal_origin(""))

    def test_custom_origin_drops_the_trailing_slash(self) -> None:
        origin = esolar.normalize_portal_origin("https://eopv3.example.com/")
        self.assertEqual(origin, "https://eopv3.example.com")
        self.assertEqual(
            esolar.portal_origin("eu", "https://eopv3.example.com/"),
            "https://eopv3.example.com",
        )

    def test_session_origin_is_used_for_api_urls(self) -> None:
        class _Session:
            esolar_origin = "https://eopv3.example.com"

        session = _Session()
        self.assertEqual(
            esolar.base_url_v2("eu", session),
            "https://eopv3.example.com/dev-api/api/v2",
        )
        self.assertEqual(
            esolar.base_url("eu", session),
            "https://eopv3.example.com/dev-api/api/v1",
        )
        self.assertEqual(
            esolar.base_url_v2("eu"),
            "https://eop.saj-electric.com/dev-api/api/v2",
        )

    def test_portal_url_must_be_an_https_origin(self) -> None:
        for value in (
            "http://eopv3.example.com",
            "https://eopv3.example.com/dev-api",
            "https://user:secret@eopv3.example.com",
            "https://eopv3.example.com?plant=1",
            "eopv3.example.com",
        ):
            with self.assertRaises(esolar.PortalUrlError):
                esolar.normalize_portal_origin(value)

    def test_detail_without_a_name_uses_the_plant_number(self) -> None:
        result = esolar._plant_list_from_detail(
            {"plantUid": "11111111-1111-1111-1111-111111111111", "plantNo": "GH-1"},
            "11111111-1111-1111-1111-111111111111",
        )
        self.assertEqual(result["plantList"][0]["plantName"], "GH-1")

    def test_missing_detail_is_not_a_plant(self) -> None:
        with self.assertRaises(esolar.PlantNotFoundError):
            esolar._plant_list_from_detail(None, "not-a-uid")


if __name__ == "__main__":
    unittest.main()
