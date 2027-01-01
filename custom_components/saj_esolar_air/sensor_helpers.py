"""Shared helpers for SAJ eSolar sensor entities."""
from __future__ import annotations

from typing import Any

from .const import PLANT_RUNNING_STATE_OFFLINE

_OFFLINE_ONLINE_VALUES = frozenset({"N", "0", "FALSE"})
_EMPTY_VALUES = frozenset({"", "--", "N/A", "n/a", "null"})


def has_value(value: Any) -> bool:
    """Return True when the API sent a real (possibly zero) value."""
    if value is None:
        return False
    if isinstance(value, str) and value.strip() in _EMPTY_VALUES:
        return False
    return True


def as_number(value: Any) -> float | None:
    """Parse a numeric API field, ignoring empty placeholders."""
    if not has_value(value):
        return None
    if isinstance(value, str):
        value = value.strip().rstrip("%").replace(",", ".")
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def first_present(*values: Any) -> Any:
    """Return the first non-empty API value."""
    for value in values:
        if has_value(value):
            return value
    return None


def find_inverter(plant: dict, inverter_sn: str) -> dict:
    for device in plant.get("devices") or []:
        if isinstance(device, dict) and device.get("deviceSn") == inverter_sn:
            return device
    return {}


def inverter_properties(device: dict) -> dict[str, Any]:
    """Firmware/warranty fields for the inverter device page."""
    attrs: dict[str, Any] = {}
    mapping = (
        ("display_fw", "displayFw"),
        ("master_mcu_fw", "masterMcuFw"),
        ("software_version", "softwareVersion"),
        ("hardware_version", "hardwareVersion"),
        ("device_pc", "devicePc"),
        ("warranty_end", "warrantyEndTime"),
        ("device_model", "deviceModel"),
    )
    for dest, src in mapping:
        value = device.get(src)
        if has_value(value):
            attrs[dest] = value
    return attrs


def battery_properties(battery: dict) -> dict[str, Any]:
    """BMS/warranty fields for the battery device page."""
    attrs: dict[str, Any] = {}
    mapping = (
        ("bms_sn", "bmsSn"),
        ("bms_software_version", "bmsSoftwareVersion"),
        ("bms_hardware_version", "bmsHardwareVersion"),
        ("warranty_start", "warrantyStartTime"),
        ("warranty_end", "warrantyEndTime"),
        ("heat_film_status", "batHeatFilmStatusName"),
        ("battery_model", "batModel"),
        ("device_sn", "deviceSn"),
        ("cluster_id", "clusterId"),
    )
    for dest, src in mapping:
        value = battery.get(src)
        if has_value(value):
            attrs[dest] = value
    if not attrs.get("heat_film_status") and has_value(battery.get("batHeatFilmStatus")):
        attrs["heat_film_status"] = battery.get("batHeatFilmStatus")
    return attrs


def module_properties(module: dict) -> dict[str, Any]:
    """Firmware fields for AIO/WiFi/SEC/meter devices."""
    attrs: dict[str, Any] = {}
    mapping = (
        ("software_version", "softwareVersion"),
        ("hardware_version", "hardwareVersion"),
        ("module_fw", "moduleFw"),
        ("module_pc", "modulePc"),
        ("ccid", "ccid"),
        ("alias_name", "aliasName"),
        ("module_model", "moduleModel"),
    )
    for dest, src in mapping:
        value = module.get(src)
        if has_value(value):
            attrs[dest] = value
    return attrs


def _as_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def plant_is_offline(plant: dict) -> bool:
    """Return True when the plant is offline.

    ``runningState`` is the plant online flag when the API sends it (1 normal,
    2 alarm, 3 offline; v2 energy-flow uses 6 for normal). A contradictory
    plant ``deviceStatus`` of 3 must not hide fresh telemetry in that case.

    ``deviceStatus`` remains the fallback for older payloads that omit
    ``runningState``. ``isOnline`` stays an independent offline signal.
    """
    state = _as_int(plant.get("runningState"))
    if state == PLANT_RUNNING_STATE_OFFLINE:
        return True

    if state is None:
        status = _as_int(plant.get("deviceStatus"))
        if status == PLANT_RUNNING_STATE_OFFLINE:
            return True

    online = plant.get("isOnline")
    if online is not None and str(online).upper() in _OFFLINE_ONLINE_VALUES:
        return True

    return False


def device_is_offline(device: dict) -> bool:
    """Return True when an inverter/device is offline."""
    state = _as_int(device.get("runningState"))
    if state == PLANT_RUNNING_STATE_OFFLINE:
        return True

    online = _as_int(device.get("onLine"))
    if online == PLANT_RUNNING_STATE_OFFLINE or online == 0:
        return True

    online_str = _as_int(device.get("onLineStr"))
    if online_str == PLANT_RUNNING_STATE_OFFLINE:
        return True

    return False


def is_live_data_offline(plant: dict, device: dict | None = None) -> bool:
    """Return True when plant or optional device should not expose live readings."""
    return plant_is_offline(plant) or (
        device is not None and device_is_offline(device)
    )


def offline_blocks_live_sensor(
    sensor: Any,
    plant: dict,
    device: dict | None = None,
    *,
    report_zero: bool = False,
) -> bool:
    """Mark a live sensor offline; optionally report zero instead of unavailable."""
    if not is_live_data_offline(plant, device):
        return False

    if report_zero:
        sensor._attr_available = True
        sensor._attr_native_value = 0
    else:
        sensor._attr_available = False
        sensor._attr_native_value = None
    return True


def device_info_supports_via_device_id(device_info_cls: type) -> bool:
    """Return True when DeviceInfo accepts via_device_id.

    Home Assistant 2026.8 turned DeviceInfo into a dataclass. Older releases
    expose the accepted keys through TypedDict annotations.
    """
    dataclass_fields = getattr(device_info_cls, "__dataclass_fields__", None)
    if isinstance(dataclass_fields, dict) and dataclass_fields:
        return "via_device_id" in dataclass_fields
    return "via_device_id" in getattr(device_info_cls, "__annotations__", {})


def via_plant_kwargs(
    device_info_cls: type, domain: str, plant_uid: str, plant_device_id: str | None
) -> dict[str, Any]:
    """Return the DeviceInfo argument linking a child device to its plant.

    Home Assistant added via_device_id to DeviceInfo in 2026.8 and deprecated
    via_device. Older releases raise TypeError on via_device_id.
    """
    if device_info_supports_via_device_id(device_info_cls):
        if not plant_device_id:
            return {}
        return {"via_device_id": plant_device_id}
    if not plant_uid:
        return {}
    return {"via_device": (domain, plant_uid)}
