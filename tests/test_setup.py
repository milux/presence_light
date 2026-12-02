"""Whole integration: setup, entities, unload."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.presence_light.const import DOMAIN, SETTING_KEYS
from custom_components.presence_light.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .helpers import PRESENCE, ROOM

ENTITIES = [
    ("switch", "automation_enabled"),
    ("switch", "dry_run"),
    ("number", "fade_time"),
    ("number", "hold_time"),
    ("sensor", "status"),
    ("sensor", "sync"),
    ("button", "rediscover_devices"),
]


@pytest.fixture
async def entry(hass: HomeAssistant) -> MockConfigEntry:
    hass.states.async_set(PRESENCE, "off")
    entry = MockConfigEntry(
        domain=DOMAIN,
        options={},
        subentries_data=[
            ConfigSubentryData(
                data=dict(ROOM),
                subentry_id="bathroom",
                subentry_type="room",
                title="Bathroom",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def entity_id(hass: HomeAssistant, domain: str, key: str) -> str:
    found = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"bathroom_{key}")
    assert found is not None, f"{domain}.{key} missing from the registry"
    return found


async def test_all_entities_present(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    assert entry.state is ConfigEntryState.LOADED
    for domain, key in ENTITIES:
        assert hass.states.get(entity_id(hass, domain, key)) is not None


async def test_hold_time_without_mapping_is_not_available(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    assert hass.states.get(entity_id(hass, "number", "hold_time")).state == "unavailable"
    assert hass.states.get(entity_id(hass, "sensor", "sync")).state == "incomplete"


async def test_automation_switch_without_reload(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    previous = entry.runtime_data
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", "automation_enabled")},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert entry.subentries["bathroom"].data["automation_enabled"] is False
    assert entry.runtime_data is previous
    assert hass.states.get(entity_id(hass, "switch", "automation_enabled")).state == "off"


async def test_button_and_action(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": entity_id(hass, "button", "rediscover_devices")},
        blocking=True,
    )
    response = await hass.services.async_call(
        DOMAIN, "explain", {"room": "Bathroom"}, blocking=True, return_response=True
    )
    assert "Bathroom" in response
    assert response["Bathroom"]["sync"]["status"] == "incomplete"


async def test_diagnostics(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert "Bathroom" in data["rooms"]


async def test_unload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def make_entry(
    hass: HomeAssistant, *, options: dict | None = None, room: dict | None = None
) -> MockConfigEntry:
    """Creates and sets up an entry with one room."""
    hass.states.async_set(PRESENCE, "off")
    entry = MockConfigEntry(
        domain=DOMAIN,
        options=options or {},
        subentries_data=[
            ConfigSubentryData(
                data={**ROOM, **(room or {})},
                subentry_id="bathroom",
                subentry_type="room",
                title="Bathroom",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_number_attribute_shows_the_origin_of_the_value(
    hass: HomeAssistant,
) -> None:
    await make_entry(hass)
    fade = entity_id(hass, "number", "fade_time")
    assert hass.states.get(fade).attributes["source"] == "builtin"

    await hass.services.async_call(
        "number", "set_value", {"entity_id": fade, "value": 2.5}, blocking=True
    )
    await hass.async_block_till_done()
    state = hass.states.get(fade)
    assert state.state == "2.5"
    assert state.attributes["source"] == "room"


async def test_dry_run_is_inherited_and_overridable(hass: HomeAssistant) -> None:
    entry = await make_entry(hass, options={"dry_run": True})
    switch = entity_id(hass, "switch", "dry_run")
    state = hass.states.get(switch)
    assert state.state == "on"
    assert state.attributes["source"] == "global"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": switch}, blocking=True
    )
    await hass.async_block_till_done()
    state = hass.states.get(switch)
    assert state.state == "off"
    assert state.attributes["source"] == "room"
    assert entry.subentries["bathroom"].data["dry_run"] is False


async def test_explain_reports_the_source_of_every_setting(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    response = await hass.services.async_call(
        DOMAIN, "explain", {"room": "Bathroom"}, blocking=True, return_response=True
    )
    room = response["Bathroom"]
    assert set(room["setting_sources"]) == set(SETTING_KEYS)
    assert room["setting_sources"]["hold_time"] == "builtin"
    assert "exclude" not in room["configuration"]
