"""Derived dashboard fields must be recomputed on every poll.

Run from the repo root:
    python tests/test_derived_fields.py
"""
from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path

_COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "saj_esolar_air"
_LIVE_KEYS = {
    "batEnergyPercent",
    "batPower",
    "userModeName",
    "totalLoadPowerwatt",
    "sysGridPowerwatt",
    "batteryDirection",
    "gridDirection",
}


def _install_import_stubs() -> None:
    """Satisfy esolar imports when the integration deps are not installed."""
    if "dateutil" not in sys.modules:
        dateutil = types.ModuleType("dateutil")
        relativedelta_mod = types.ModuleType("dateutil.relativedelta")

        class _relativedelta:
            def __init__(self, *args, **kwargs) -> None:
                pass

        relativedelta_mod.relativedelta = _relativedelta
        dateutil.relativedelta = relativedelta_mod
        sys.modules["dateutil"] = dateutil
        sys.modules["dateutil.relativedelta"] = relativedelta_mod
    if "requests" not in sys.modules:
        requests = types.ModuleType("requests")

        class _ConnectionError(Exception):
            pass

        class _SSLError(_ConnectionError):
            pass

        requests.exceptions = types.SimpleNamespace(
            HTTPError=Exception,
            ConnectionError=_ConnectionError,
            SSLError=_SSLError,
            Timeout=Exception,
            RequestException=Exception,
        )
        adapters = types.ModuleType("requests.adapters")

        class _HTTPAdapter:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def send(self, *args, **kwargs):
                raise RuntimeError("stub")

        adapters.HTTPAdapter = _HTTPAdapter
        requests.adapters = adapters
        sys.modules["requests"] = requests
        sys.modules["requests.adapters"] = adapters
    if "Crypto" not in sys.modules:
        crypto = types.ModuleType("Crypto")
        cipher = types.ModuleType("Crypto.Cipher")

        class _AES:
            MODE_CBC = 2
            MODE_ECB = 1
            block_size = 16

            @staticmethod
            def new(*args, **kwargs):
                raise RuntimeError("AES stub")

        cipher.AES = _AES
        crypto.Cipher = cipher
        sys.modules["Crypto"] = crypto
        sys.modules["Crypto.Cipher"] = cipher


def _load_esolar():
    """Load esolar.py without importing Home Assistant."""
    _install_import_stubs()
    package = sys.modules.get("saj_esolar_air")
    if package is None:
        package = types.ModuleType("saj_esolar_air")
        package.__path__ = [str(_COMPONENT)]
        sys.modules["saj_esolar_air"] = package
    spec = importlib.util.spec_from_file_location(
        "saj_esolar_air.esolar",
        _COMPONENT / "esolar.py",
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load esolar.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


esolar = _load_esolar()


def _plant():
    return {
        "plantList": [
            {
                "plantName": "Test",
                "systemPower": 10,
                "todayPvEnergy": 20,
                "totalPvEnergy": 100,
                "selfUsePercent": "40%",
                "batEnergyPercent": 58,
                "batPower": 1000,
                "batteryDirection": 1,
                "totalLoadPowerwatt": 800,
                "batteries": [
                    {"batCapacity": 5.0, "batSoc": 58, "batModel": "BU3-5.0-TV2-PRO"},
                    {"batCapacity": 5.0, "batSoc": 58, "batModel": "BU3-5.0-TV2-PRO"},
                    {"batCapacity": 5.0, "batSoc": 58, "batModel": "BU3-5.0-TV2-PRO"},
                ],
                "devices": [
                    {
                        "deviceSn": "H2SN",
                        "deviceType": 1,
                        "deviceStatus": 1,
                        "type": 1,
                        "hasBattery": 1,
                        "todayPvEnergy": 20,
                        "totalPvEnergy": 100,
                        "deviceStatisticsData": {"batPower": 0},
                    }
                ],
            }
        ]
    }


def _poll(
    plant_info,
    *,
    soc,
    today,
    total,
    self_use,
    bat_power,
    direction=1,
    api_usable=None,
    api_today_hours=None,
    device_bat_power=None,
):
    """One cached poll: drop previous derived keys, merge live data, derive."""
    esolar._drop_cached_derived(plant_info)
    plant = plant_info["plantList"][0]
    plant["batEnergyPercent"] = soc
    plant["todayPvEnergy"] = today
    plant["totalPvEnergy"] = total
    plant["selfUsePercent"] = self_use
    plant["batPower"] = bat_power
    plant["batteryDirection"] = direction
    for battery in plant["batteries"]:
        battery["batSoc"] = soc
    device = plant["devices"][0]
    device["todayPvEnergy"] = today
    device["totalPvEnergy"] = total
    if device_bat_power is not None:
        device["batPower"] = device_bat_power
        stats = device.get("deviceStatisticsData")
        if isinstance(stats, dict):
            stats["batPower"] = device_bat_power
    if api_usable is not None:
        plant["usableBatCapacity"] = api_usable
    if api_today_hours is not None:
        plant["todayEquivalentHours"] = api_today_hours
    esolar._compat_equivalent_hours(plant_info)
    esolar._compat_dashboard_fields(plant_info)
    return plant


class DerivedFieldsTest(unittest.TestCase):
    def test_same_plant_dict_recomputes_across_polls(self) -> None:
        info = _plant()
        plant = _poll(
            info, soc=58, today=20, total=100, self_use="40%", bat_power=1000
        )
        self.assertEqual(plant["usableBatCapacity"], 8.7)
        self.assertEqual(plant["todayEquivalentHours"], 2.0)
        self.assertEqual(plant["totalEquivalentHours"], 10.0)
        self.assertEqual(plant["selfUseRate"], "40%")
        self.assertEqual(plant["batteryWorkTime"], 522.0)

        plant = _poll(
            info, soc=25, today=35, total=130, self_use="61%", bat_power=1500
        )
        self.assertEqual(plant["usableBatCapacity"], 3.75)
        self.assertEqual(plant["todayEquivalentHours"], 3.5)
        self.assertEqual(plant["totalEquivalentHours"], 13.0)
        self.assertEqual(plant["selfUseRate"], "61%")
        self.assertEqual(plant["batteryWorkTime"], 150.0)

        plant = _poll(
            info, soc=97, today=7, total=140, self_use="12%", bat_power=500
        )
        self.assertEqual(plant["usableBatCapacity"], 14.55)
        self.assertEqual(plant["todayEquivalentHours"], 0.7)
        self.assertEqual(plant["totalEquivalentHours"], 14.0)
        self.assertEqual(plant["selfUseRate"], "12%")

    def test_api_value_arriving_after_drop_is_kept(self) -> None:
        info = _plant()
        plant = _poll(
            info, soc=58, today=20, total=100, self_use="40%", bat_power=1000
        )
        self.assertEqual(plant["usableBatCapacity"], 8.7)
        self.assertEqual(plant["todayEquivalentHours"], 2.0)

        plant = _poll(
            info,
            soc=25,
            today=35,
            total=130,
            self_use="61%",
            bat_power=1500,
            api_usable=12.5,
            api_today_hours=7.5,
        )
        self.assertEqual(plant["usableBatCapacity"], 12.5)
        self.assertEqual(plant["todayEquivalentHours"], 7.5)

    def test_live_device_fields_are_not_tracked_as_derived(self) -> None:
        info = _plant()
        plant = _poll(
            info, soc=58, today=20, total=100, self_use="40%", bat_power=1000
        )
        device = plant["devices"][0]
        stats = device["deviceStatisticsData"]
        for obj in (device, stats):
            derived = set(obj.get(esolar._DERIVED_KEY) or [])
            self.assertFalse(derived & _LIVE_KEYS)
        self.assertNotIn("batPower", plant.get(esolar._DERIVED_KEY) or [])

        plant = _poll(
            info,
            soc=58,
            today=20,
            total=100,
            self_use="40%",
            bat_power=1500,
            device_bat_power=4321,
        )
        self.assertEqual(device["batPower"], 4321)
        self.assertEqual(stats["batPower"], 4321)


if __name__ == "__main__":
    unittest.main()
