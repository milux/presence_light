"""Device mapping from registry data."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

import pytest
from homeassistant.config_entries import ConfigSubentry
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
from homeassistant.helpers import (
    floor_registry as fr,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.presence_light.discovery import (
    RegistryInfo,
    build_mapping,
    find_hold_time,
    find_matter_number,
    mapping_as_text,
    on_level_plausible,
    parse_matter_uid,
    resolve_lights,
)
from custom_components.presence_light.models import (
    DeviceMapping,
    LightBinding,
    RoomConfig,
)

FP400 = "56BE956D0903C3C1-0000000000000024-MatterNodeDevice"
FP300 = "56BE956D0903C3C1-0000000000000025-MatterNodeDevice"
LIGHT_E27 = "56BE956D0903C3C1-0000000000000010-MatterNodeDevice"


def info(
    entity_id: str,
    unique_id: str | None,
    *,
    translation_key: str | None = None,
    device_id: str | None = "dev",
    platform: str = "matter",
    disabled: bool = False,
    **kw: Any,
) -> RegistryInfo:
    return RegistryInfo(
        entity_id=entity_id,
        unique_id=unique_id,
        translation_key=translation_key,
        device_id=device_id,
        domain=entity_id.split(".")[0],
        platform=platform,
        disabled=disabled,
        **kw,
    )


@pytest.mark.parametrize(
    ("uid", "expected"),
    [
        (f"{FP400}-3-OccupancySensor-1030-0", (3, 1030, 0)),
        (f"{FP400}-3-OccupancySensingHoldTime-1030-3", (3, 1030, 3)),
        (f"{FP300}-1-OccupancySensingHoldTime-1030-3", (1, 1030, 3)),
        ("56BE956D0903C3C1-000000000000001B-MatterNodeDevice-1-MatterLight-6-0", (1, 6, 0)),
        (f"{LIGHT_E27}-1-on_level-8-17", (1, 8, 17)),
        (f"{LIGHT_E27}-1-power_on_level-8-16384", (1, 8, 16384)),
        ("00124B0001234567_occupancy_timeout_zigbee2mqtt", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_matter_uid(uid: str | None, expected: tuple[int, int, int] | None) -> None:
    assert parse_matter_uid(uid) == expected


def fp400_numbers() -> list[RegistryInfo]:
    return [
        info(f"number.zone_{ep}", f"{FP400}-{ep}-OccupancySensingHoldTime-1030-3")
        for ep in (1, 3, 4, 5)
    ] + [info("number.led", f"{FP400}-1-LedBrightness-8-17")]


@pytest.mark.parametrize("endpoint", [1, 3, 4, 5])
def test_fp400_endpoint_match(endpoint: int) -> None:
    presence = info(
        f"binary_sensor.zone_{endpoint}", f"{FP400}-{endpoint}-OccupancySensor-1030-0"
    )
    matches = find_hold_time(presence, fp400_numbers())
    assert matches.entity_id == f"number.zone_{endpoint}"


def test_fp400_unknown_endpoint() -> None:
    presence = info("binary_sensor.x", f"{FP400}-9-OccupancySensor-1030-0")
    matches = find_hold_time(presence, fp400_numbers())
    assert matches.entity_id is None
    assert "not found" in (matches.note or "")


def test_matter_ambiguous_on_same_endpoint() -> None:
    presence = info("binary_sensor.x", f"{FP300}-1-OccupancySensor-1030-0")
    candidates = [
        info("number.a", f"{FP300}-1-OccupancySensingHoldTime-1030-3"),
        info("number.b", f"{FP300}-1-OccupancySensingHoldTime-1030-3"),
    ]
    matches = find_hold_time(presence, candidates)
    assert matches.entity_id is None
    assert "ambiguous" in (matches.note or "")


def test_matter_disabled() -> None:
    presence = info("binary_sensor.x", f"{FP300}-1-OccupancySensor-1030-0")
    candidates = [
        info("number.a", f"{FP300}-1-OccupancySensingHoldTime-1030-3", disabled=True)
    ]
    matches = find_hold_time(presence, candidates)
    assert matches.entity_id is None
    assert "disabled" in (matches.note or "")


def test_presence_without_registry_or_device() -> None:
    assert find_hold_time(None, []).entity_id is None
    assert find_hold_time(info("binary_sensor.x", "u", device_id=None), []).entity_id is None


@pytest.mark.parametrize("name", ["occupancy_timeout", "motion_timeout"])
def test_mqtt_one_candidate(name: str) -> None:
    presence = info("binary_sensor.pm", "ieee_occupancy_zigbee2mqtt", platform="mqtt")
    candidates = [
        info(f"number.pm_{name}", f"ieee_{name}_zigbee2mqtt", platform="mqtt"),
        info("number.pm_led", "ieee_led_brightness_zigbee2mqtt", platform="mqtt"),
    ]
    assert find_hold_time(presence, candidates).entity_id == f"number.pm_{name}"


def test_mqtt_ambiguous() -> None:
    presence = info("binary_sensor.pm", "ieee_occupancy_zigbee2mqtt", platform="mqtt")
    candidates = [
        info("number.a", "ieee_occupancy_timeout_zigbee2mqtt", platform="mqtt"),
        info("number.b", "ieee_delay_zigbee2mqtt", platform="mqtt"),
    ]
    matches = find_hold_time(presence, candidates)
    assert matches.entity_id is None
    assert "ambiguous" in (matches.note or "")


def find_on_level(candidates: list[RegistryInfo]) -> Any:
    return find_matter_number(
        candidates,
        endpoint=1,
        cluster=8,
        attribute=17,
        key="on_level",
        label="OnLevel",
        plausible=on_level_plausible,
    )


def test_on_level_unique_and_power_on_level_ignored() -> None:
    candidates = [
        info("number.a", f"{LIGHT_E27}-1-on_level-8-17", translation_key="on_level"),
        info(
            "number.b",
            f"{LIGHT_E27}-1-power_on_level-8-16384",
            translation_key="power_on_level",
        ),
    ]
    assert find_on_level(candidates).entity_id == "number.a"


def test_on_level_disagreeing() -> None:
    candidates = [info("number.a", f"{LIGHT_E27}-1-on_level-8-17", translation_key="x")]
    matches = find_on_level(candidates)
    assert matches.entity_id is None
    assert "disagree" in (matches.note or "")


def test_on_level_plausibility_veto() -> None:
    candidates = [
        info(
            "number.a",
            f"{LIGHT_E27}-1-on_level-8-17",
            translation_key="on_level",
            unit="%",
        )
    ]
    assert find_on_level(candidates).entity_id is None


def test_on_level_ambiguous_on_same_endpoint() -> None:
    candidates = [
        info("number.a", f"{LIGHT_E27}-1-on_level-8-17", translation_key="on_level"),
        info("number.b", f"{LIGHT_E27}-1-on_level-8-17", translation_key="on_level"),
    ]
    matches = find_on_level(candidates)
    assert matches.entity_id is None
    assert "ambiguous" in (matches.note or "")


def test_on_level_other_endpoint_is_ignored() -> None:
    candidates = [
        info("number.a", f"{LIGHT_E27}-2-on_level-8-17", translation_key="on_level")
    ]
    assert find_on_level(candidates).entity_id is None


@pytest.fixture
def device(hass: HomeAssistant) -> dr.DeviceEntry:
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "1")}
    )


def create(
    hass: HomeAssistant,
    domain: str,
    platform: str,
    uid: str,
    object: str,
    device_id: str | None,
    **kw: Any,
) -> er.RegistryEntry:
    return er.async_get(hass).async_get_or_create(
        domain,
        platform,
        uid,
        suggested_object_id=object,
        device_id=device_id,
        **kw,
    )


async def test_resolve_lights(hass: HomeAssistant, device: dr.DeviceEntry) -> None:
    create(hass, "light", "matter", "u1", "bathroom_1", device.id)
    create(
        hass,
        "light",
        "matter",
        "u2",
        "bathroom_2",
        device.id,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    hass.states.async_set("light.bathroom_ceiling", "on", {"entity_id": ["light.bathroom_1"]})
    item = {
        "entity_id": [
            "light.bathroom_ceiling",
            "light.bathroom_1",
            "light.bathroom_2",
            "light.bathroom_3",
            "switch.not_a_light",
        ]
    }
    lights, skipped = resolve_lights(hass, item)
    assert lights == ["light.bathroom_1"]
    text = "\n".join(skipped)
    assert "light.bathroom_ceiling: no device" in text
    assert "light.bathroom_2: disabled" in text
    assert "light.bathroom_3: no device" in text

    excluded = {**item, "exclude": {"entity_id": ["light.bathroom_1"]}}
    lights, skipped = resolve_lights(hass, excluded)
    assert lights == []
    assert any("excluded by the target" in u for u in skipped)


async def test_resolve_lights_via_room(
    hass: HomeAssistant, device: dr.DeviceEntry
) -> None:
    create(hass, "light", "matter", "u1", "bathroom_1", device.id)
    room = ar.async_get(hass).async_create("Bathroom")
    dr.async_get(hass).async_update_device(device.id, area_id=room.id)
    lights, _ = resolve_lights(hass, {"area_id": [room.id]})
    assert lights == ["light.bathroom_1"]


async def test_mapping_e27_only_on_off(
    hass: HomeAssistant, device: dr.DeviceEntry
) -> None:
    create(hass, "light", "matter", f"{LIGHT_E27}-1-MatterLight-6-0", "hallway", device.id)
    create(
        hass,
        "number",
        "matter",
        f"{LIGHT_E27}-1-on_level-8-17",
        "hallway_on_level",
        device.id,
        translation_key="on_level",
    )
    create(
        hass,
        "number",
        "matter",
        f"{LIGHT_E27}-1-power_on_level-8-16384",
        "hallway_power_on_level",
        device.id,
        translation_key="power_on_level",
    )
    create(
        hass,
        "number",
        "matter",
        f"{LIGHT_E27}-1-on_off_transition_time-8-16",
        "hallway_on_off",
        device.id,
        translation_key="on_off_transition_time",
    )
    config = RoomConfig(
        subentry_id="t",
        name="Hallway",
        presence="binary_sensor.missing",
        target={"entity_id": ["light.hallway"]},
        overrides={},
        manual_on_level=(),
        manual_hold_time=None,
    )
    result = build_mapping(hass, config)
    binding = result.lights[0]
    assert binding.on_level == "number.hallway_on_level"
    assert binding.transitions == {"on_off": "number.hallway_on_off"}
    assert binding.notes == ["transition times not found: on, off"]
    assert result.hold_time is None


async def test_mapping_hold_time_fp400_zone(
    hass: HomeAssistant, device: dr.DeviceEntry
) -> None:
    for ep, name in ((1, "living_room"), (3, "kitchen")):
        create(
            hass,
            "binary_sensor",
            "matter",
            f"{FP400}-{ep}-OccupancySensor-1030-0",
            f"fp400_{name}",
            device.id,
        )
        create(
            hass,
            "number",
            "matter",
            f"{FP400}-{ep}-OccupancySensingHoldTime-1030-3",
            f"fp400_hold_time_{name}",
            device.id,
        )
    config = RoomConfig(
        subentry_id="t",
        name="Kitchen",
        presence="binary_sensor.fp400_kitchen",
        target={"entity_id": []},
        overrides={},
        manual_on_level=(),
        manual_hold_time=None,
    )
    assert build_mapping(hass, config).hold_time == "number.fp400_hold_time_kitchen"


async def test_manual_hold_time_has_precedence(
    hass: HomeAssistant, device: dr.DeviceEntry
) -> None:
    create(hass, "number", "mqtt", "x_timeout", "manual", device.id)
    config = RoomConfig(
        subentry_id="t",
        name="X",
        presence="binary_sensor.missing",
        target={},
        overrides={},
        manual_on_level=(),
        manual_hold_time="number.manual",
    )
    assert build_mapping(hass, config).hold_time == "number.manual"


async def test_exclude_removes_a_light_from_an_area_target(
    hass: HomeAssistant, device: dr.DeviceEntry
) -> None:
    create(hass, "light", "matter", "u1", "bathroom_1", device.id)
    create(hass, "light", "matter", "u2", "bathroom_2", device.id)
    room = ar.async_get(hass).async_create("Bathroom")
    dr.async_get(hass).async_update_device(device.id, area_id=room.id)
    target = {
        "area_id": [room.id],
        "exclude": {"entity_id": ["light.bathroom_1"]},
    }
    lights, skipped = resolve_lights(hass, target)
    assert lights == ["light.bathroom_2"]
    assert skipped == ["light.bathroom_1: excluded by the target"]


async def test_floor_and_label_targets(
    hass: HomeAssistant, device: dr.DeviceEntry
) -> None:
    create(hass, "light", "matter", "u1", "bathroom_1", device.id)
    floor = fr.async_get(hass).async_create("Ground floor")
    room = ar.async_get(hass).async_create("Bathroom", floor_id=floor.floor_id)
    dr.async_get(hass).async_update_device(device.id, area_id=room.id)

    lights, _ = resolve_lights(hass, {"floor_id": [floor.floor_id]})
    assert lights == ["light.bathroom_1"]

    er.async_get(hass).async_update_entity("light.bathroom_1", labels={"hall"})
    lights, _ = resolve_lights(hass, {"label_id": ["hall"]})
    assert lights == ["light.bathroom_1"]

    lights, _ = resolve_lights(
        hass, {"label_id": ["hall"], "exclude": {"area_id": [room.id]}}
    )
    assert lights == []


def test_legacy_exclude_is_folded_into_the_target() -> None:
    sub = ConfigSubentry(
        data=MappingProxyType(
            {
                "presence": "binary_sensor.x",
                "target": {"entity_id": ["light.a", "light.b"]},
                "exclude": ["light.b"],
            }
        ),
        subentry_id="legacy",
        subentry_type="room",
        title="Legacy",
        unique_id=None,
    )
    target = RoomConfig.from_subentry(sub).target
    assert target["entity_id"] == ["light.a", "light.b"]
    assert target["exclude"] == {"entity_id": ["light.b"]}


def test_preview_is_a_table_with_links_and_notes() -> None:
    mapping = DeviceMapping(
        lights=[
            LightBinding(
                "light.a",
                "dev",
                on_level="number.a_level",
                transitions={"on_off": "number.a_fade"},
            )
        ],
        hold_time="number.hold",
        notes=["light.a: transition times not found: on, off"],
        skipped=["light.group: no device (group) - skipped"],
    )
    text = mapping_as_text(mapping)
    assert "| Light | OnLevel | Transitions |" in text
    assert "| light.a | number.a_level | on_off |" in text
    assert "**Hold time:** number.hold" in text
    assert "**Skipped**\n- light.group: no device (group) - skipped" in text
    assert "**Notes**\n- light.a: transition times not found: on, off" in text


def test_preview_without_lights() -> None:
    text = mapping_as_text(DeviceMapping())
    assert text.startswith("no switchable lights found")
    assert "– (select manually)" in text
