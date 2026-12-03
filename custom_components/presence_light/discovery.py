"""Device mapping resolved from registry data."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
)
from homeassistant.helpers import (
    device_registry as dr,
)
from homeassistant.helpers import (
    entity_registry as er,
)

from .const import (
    ATTR_HOLD_TIME,
    ATTR_OFF_TRANSITION,
    ATTR_ON_LEVEL,
    ATTR_ON_OFF_TRANSITION,
    ATTR_ON_TRANSITION,
    CONF_EXCLUDE,
    LEVEL_CLUSTER,
    OCCUPANCY_CLUSTER,
)
from .models import DeviceMapping, LightBinding, RoomConfig

__all__ = ["ar", "build_mapping"]

MATTER_UID = re.compile(r"-(\d+)-([^-]+)-(\d+)-(\d+)$")
TIMEOUT_TOKEN = re.compile(r"(timeout|hold_time|hold_?time|delay)", re.IGNORECASE)

TRANSITIONS: tuple[tuple[str, int, str], ...] = (
    ("on_off", ATTR_ON_OFF_TRANSITION, "on_off_transition_time"),
    ("on", ATTR_ON_TRANSITION, "on_transition_time"),
    ("off", ATTR_OFF_TRANSITION, "off_transition_time"),
)


@dataclass(frozen=True, slots=True)
class RegistryInfo:
    """Registry entry data relevant for the mapping."""

    entity_id: str
    unique_id: str | None
    translation_key: str | None
    device_id: str | None
    domain: str
    platform: str
    disabled: bool
    unit: str | None = None
    minimum: float | None = None
    maximum: float | None = None


@dataclass(frozen=True, slots=True)
class LookupResult:
    """Result of a lookup."""

    entity_id: str | None
    note: str | None = None


def parse_matter_uid(unique_id: str | None) -> tuple[int, int, int] | None:
    """Returns (endpoint, cluster, attribute) from a Matter unique_id."""
    if not unique_id:
        return None
    matches = MATTER_UID.search(unique_id)
    if matches is None:
        return None
    return int(matches.group(1)), int(matches.group(3)), int(matches.group(4))


def _endpoint(unique_id: str | None) -> int | None:
    parts = parse_matter_uid(unique_id)
    return parts[0] if parts else None


def on_level_plausible(info: RegistryInfo) -> bool:
    """Veto criterion: no unit, range covers 1..254."""
    return (
        info.unit is None
        and (info.maximum is None or info.maximum >= 254)
        and (info.minimum is None or info.minimum <= 1)
    )


def find_matter_number(
    candidates: Iterable[RegistryInfo],
    *,
    endpoint: int | None,
    cluster: int,
    attribute: int,
    key: str | None,
    label: str,
    plausible: Callable[[RegistryInfo], bool] | None = None,
) -> LookupResult:
    """Finds exactly one Matter number via unique_id suffix and translation_key."""
    found: list[tuple[RegistryInfo, bool, bool]] = []
    for candidate in candidates:
        if candidate.domain != "number" or candidate.platform != "matter":
            continue
        parts = parse_matter_uid(candidate.unique_id)
        suffix_ok = parts is not None and parts[1] == cluster and parts[2] == attribute
        key_ok = key is None or candidate.translation_key == key
        if not suffix_ok and not (key is not None and key_ok):
            continue
        if endpoint is not None and parts is not None and parts[0] != endpoint:
            continue
        found.append((candidate, suffix_ok, key_ok))
    if not found:
        return LookupResult(None, f"{label}: not found")
    active_entries = [g for g in found if not g[0].disabled]
    if not active_entries:
        return LookupResult(None, f"{label}: entity disabled")
    if len(active_entries) > 1:
        ids = ", ".join(g[0].entity_id for g in active_entries)
        return LookupResult(None, f"{label}: ambiguous ({ids})")
    info, suffix_ok, key_ok = active_entries[0]
    if not (suffix_ok and key_ok):
        return LookupResult(
            None,
            f"{label}: unique_id and translation_key disagree ({info.entity_id})",
        )
    if plausible is not None and not plausible(info):
        return LookupResult(
            None, f"{label}: plausibility check failed ({info.entity_id})"
        )
    return LookupResult(info.entity_id)


def find_hold_time(
    presence: RegistryInfo | None, candidates: Sequence[RegistryInfo]
) -> LookupResult:
    """Finds the hold time number of the presence sensor (platform dependent)."""
    if presence is None:
        return LookupResult(None, "hold time: presence sensor not in the registry")
    if presence.device_id is None:
        return LookupResult(None, "hold time: presence sensor without device")
    same_device = [
        k
        for k in candidates
        if k.domain == "number" and k.device_id == presence.device_id
    ]
    if presence.platform == "matter":
        return find_matter_number(
            same_device,
            endpoint=_endpoint(presence.unique_id),
            cluster=OCCUPANCY_CLUSTER,
            attribute=ATTR_HOLD_TIME,
            key=None,
            label="hold time",
        )
    matches = [k for k in same_device if TIMEOUT_TOKEN.search(k.unique_id or "")]
    active_entries = [k for k in matches if not k.disabled]
    if not matches:
        return LookupResult(None, "hold time: no candidate on the device")
    if not active_entries:
        return LookupResult(None, "hold time: candidate disabled")
    if len(active_entries) > 1:
        ids = ", ".join(k.entity_id for k in active_entries)
        return LookupResult(None, f"hold time: ambiguous ({ids})")
    return LookupResult(active_entries[0].entity_id)


def _info(hass: HomeAssistant, entry: er.RegistryEntry) -> RegistryInfo:
    state = hass.states.get(entry.entity_id)
    attribute: dict[str, Any] = dict(state.attributes) if state else {}

    def number(value: Any) -> float | None:
        try:
            return None if value is None else float(value)
        except (TypeError, ValueError):
            return None

    return RegistryInfo(
        entity_id=entry.entity_id,
        unique_id=entry.unique_id,
        translation_key=entry.translation_key,
        device_id=entry.device_id,
        domain=entry.domain,
        platform=entry.platform,
        disabled=entry.disabled_by is not None,
        unit=attribute.get("unit_of_measurement"),
        minimum=number(attribute.get("min")),
        maximum=number(attribute.get("max")),
    )


def _numbers_on_device(
    hass: HomeAssistant, registry: er.EntityRegistry, device_id: str
) -> list[RegistryInfo]:
    return [
        _info(hass, e)
        for e in er.async_entries_for_device(
            registry, device_id, include_disabled_entities=True
        )
        if e.domain == "number"
    ]


def _expand_target(hass: HomeAssistant, target: Mapping[str, Any]) -> dict[str, None]:
    """Expands a target (area, floor, label, device, entity) to entity ids."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    area_reg = ar.async_get(hass)
    found: dict[str, None] = {}

    def add_entities_of_device(device_id: str) -> None:
        for entry in er.async_entries_for_device(ent_reg, device_id):
            found[entry.entity_id] = None

    def add_area(area_id: str) -> None:
        for entry in er.async_entries_for_area(ent_reg, area_id):
            found[entry.entity_id] = None
        for device in dr.async_entries_for_area(dev_reg, area_id):
            for entry in er.async_entries_for_device(ent_reg, device.id):
                # An entity with its own area is not part of its device's area.
                if entry.area_id is None:
                    found[entry.entity_id] = None

    for entity_id in target.get("entity_id", []):
        found[entity_id] = None
    for device_id in target.get("device_id", []):
        add_entities_of_device(device_id)
    for area_id in target.get("area_id", []):
        add_area(area_id)
    for floor_id in target.get("floor_id", []):
        for area in ar.async_entries_for_floor(area_reg, floor_id):
            add_area(area.id)
    for label_id in target.get("label_id", []):
        for entry in er.async_entries_for_label(ent_reg, label_id):
            found[entry.entity_id] = None
        for device in dr.async_entries_for_label(dev_reg, label_id):
            add_entities_of_device(device.id)
        for area in ar.async_entries_for_label(area_reg, label_id):
            add_area(area.id)
    return found


def resolve_lights(
    hass: HomeAssistant, target: Mapping[str, Any]
) -> tuple[list[str], list[str]]:
    """Resolves the target to the individual lights that have a device."""
    ent_reg = er.async_get(hass)
    candidates = _expand_target(hass, target)
    excluded = set(_expand_target(hass, target.get(CONF_EXCLUDE) or {}))
    lights: list[str] = []
    skipped: list[str] = []
    for entity_id in candidates:
        if not entity_id.startswith("light."):
            continue
        if entity_id in excluded:
            skipped.append(f"{entity_id}: excluded by the target")
            continue
        entry = ent_reg.async_get(entity_id)
        if entry is None or entry.device_id is None:
            skipped.append(f"{entity_id}: no device (group) - skipped")
            continue
        if entry.disabled_by is not None:
            skipped.append(f"{entity_id}: disabled")
            continue
        lights.append(entity_id)
    return lights, skipped


def build_mapping(hass: HomeAssistant, config: RoomConfig) -> DeviceMapping:
    """Resolves lights, OnLevel, transition times and hold time."""
    ent_reg = er.async_get(hass)
    result = DeviceMapping()
    lights, result.skipped = resolve_lights(hass, config.target)

    manual_to_device: dict[str, list[str]] = {}
    for entity_id in config.manual_on_level:
        entry = ent_reg.async_get(entity_id)
        if entry is None or entry.device_id is None:
            result.notes.append(f"manual OnLevel {entity_id}: without device")
            continue
        manual_to_device.setdefault(entry.device_id, []).append(entity_id)

    for light_id in lights:
        reg = ent_reg.async_get(light_id)
        if reg is None or reg.device_id is None:
            continue
        binding = LightBinding(light=light_id, device_id=reg.device_id)
        manual = manual_to_device.get(reg.device_id, [])
        if len(manual) == 1:
            binding.on_level = manual[0]
        elif len(manual) > 1:
            binding.notes.append("several manual OnLevel entities on the device")
        binding.matter = reg.platform == "matter"
        if not binding.matter:
            binding.notes.append("not a Matter light: transition times not managed")
        else:
            numbers = _numbers_on_device(hass, ent_reg, reg.device_id)
            endpoint = _endpoint(reg.unique_id)
            if not manual:
                matches = find_matter_number(
                    numbers,
                    endpoint=endpoint,
                    cluster=LEVEL_CLUSTER,
                    attribute=ATTR_ON_LEVEL,
                    key="on_level",
                    label="OnLevel",
                    plausible=on_level_plausible,
                )
                binding.on_level = matches.entity_id
                if matches.note:
                    binding.notes.append(matches.note)
            for kind, attribute, key in TRANSITIONS:
                matches = find_matter_number(
                    numbers,
                    endpoint=endpoint,
                    cluster=LEVEL_CLUSTER,
                    attribute=attribute,
                    key=key,
                    label=f"transition time {kind}",
                )
                if matches.entity_id:
                    binding.transitions[kind] = matches.entity_id
            missing = [kind for kind, _, _ in TRANSITIONS if kind not in binding.transitions]
            if missing:
                binding.notes.append(
                    "transition times not found: " + ", ".join(missing)
                )
        for note in binding.notes:
            result.notes.append(f"{light_id}: {note}")
        result.lights.append(binding)

    if config.manual_hold_time:
        if ent_reg.async_get(config.manual_hold_time) is None:
            result.notes.append(
                f"manual hold time {config.manual_hold_time}: not in the registry"
            )
        else:
            result.hold_time = config.manual_hold_time
    else:
        presence = ent_reg.async_get(config.presence)
        candidates: list[RegistryInfo] = []
        if presence is not None and presence.device_id is not None:
            candidates = _numbers_on_device(hass, ent_reg, presence.device_id)
        matches = find_hold_time(
            _info(hass, presence) if presence else None, candidates
        )
        result.hold_time = matches.entity_id
        if matches.note:
            result.notes.append(matches.note)
    return result


def mapping_as_text(mapping: DeviceMapping) -> str:
    """Human readable preview for the config flow."""
    lines: list[str] = []
    if mapping.lights:
        lines.append("| Light | OnLevel | Transitions |")
        lines.append("| --- | --- | --- |")
        for binding in mapping.lights:
            transitions = ", ".join(sorted(binding.transitions)) or "–"
            lines.append(
                f"| {binding.light} | {binding.on_level or '–'} | {transitions} |"
            )
    else:
        lines.append("no switchable lights found")
    lines.append("")
    lines.append(f"**Hold time:** {mapping.hold_time or '– (select manually)'}")
    if mapping.skipped:
        lines.append("")
        lines.append("**Skipped**")
        lines.extend(f"- {item}" for item in mapping.skipped)
    if mapping.notes:
        lines.append("")
        lines.append("**Notes**")
        lines.extend(f"- {note}" for note in mapping.notes)
    return "\n".join(lines)
