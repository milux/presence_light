"""Config flow and room subentries."""

from __future__ import annotations

from unittest.mock import patch

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.selector import NumberSelector, NumberSelectorMode

from custom_components.presence_light.config_flow import _clean_input, _fields
from custom_components.presence_light.const import (
    DEFAULTS,
    DOMAIN,
    FLOAT_KEYS,
    INT_KEYS,
)

USER_INPUT = {
    "fade_time": 1.0,
    "hold_time": 10,
    "color_temperature": 2700,
    "mode": "parameter_sync",
    "trigger_on_dark": False,
    "correct_drift": False,
    "dry_run": True,
}


async def setup(hass: HomeAssistant):
    with patch("custom_components.presence_light.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
        await hass.async_block_till_done()
    return result


async def test_defaults_and_single_instance(hass: HomeAssistant) -> None:
    result = await setup(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].title == "Presence Light"
    options = result["result"].options
    assert options["hold_time"] == 10
    assert isinstance(options["hold_time"], int)
    assert options["color_temperature"] == 2700
    assert options["mode"] == "parameter_sync"
    assert options["dry_run"] is True
    assert "lux_threshold" not in options

    second = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert second["type"] is FlowResultType.ABORT
    assert second["reason"] == "single_instance_allowed"


async def test_entry_title_uses_server_language(hass: HomeAssistant) -> None:
    hass.config.language = "de"
    result = await setup(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].title == "Präsenzlicht"


async def test_room_add(hass: HomeAssistant) -> None:
    entry = (await setup(hass))["result"]
    manager = hass.config_entries.subentries
    result = await manager.async_init((entry.entry_id, "room"), context={"source": "user"})
    assert result["step_id"] == "user"
    result = await manager.async_configure(
        result["flow_id"],
        {
            "name": "Bathroom",
            "presence": "binary_sensor.bathroom_occupancy",
            "target": {"entity_id": ["light.bathroom_1"]},
        },
    )
    assert result["step_id"] == "overrides"
    result = await manager.async_configure(
        result["flow_id"],
        {"overrides": {"fade_time": 2.5, "mode": "device_fade", "hold_time": 15}},
    )
    assert result["step_id"] == "devices"
    result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    sub = next(iter(entry.subentries.values()))
    assert sub.title == "Bathroom"
    assert sub.data["fade_time"] == 2.5
    assert sub.data["hold_time"] == 15
    assert sub.data["mode"] == "device_fade"
    assert "correct_drift" not in sub.data
    assert sub.data["target"] == {"entity_id": ["light.bathroom_1"]}


async def test_room_without_target_is_rejected(hass: HomeAssistant) -> None:
    entry = (await setup(hass))["result"]
    manager = hass.config_entries.subentries
    result = await manager.async_init((entry.entry_id, "room"), context={"source": "user"})
    result = await manager.async_configure(
        result["flow_id"],
        {"name": "Bathroom", "presence": "binary_sensor.x", "target": {}},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"target": "target_empty"}


def field_names(fields: dict) -> set[str]:
    return {str(getattr(key, "schema", key)) for key in fields}


def test_global_defaults_skip_room_only_fields() -> None:
    names = field_names(_fields(DEFAULTS, room=False))
    assert {"minimal_helper", "lux_sensor", "contacts"}.isdisjoint(names)
    assert {"fade_time", "hold_time", "contact_failsafe_s"} <= names


def test_dry_run_is_a_global_default() -> None:
    assert "dry_run" in field_names(_fields(DEFAULTS, room=False))


async def test_room_step_has_no_exclude_field(hass: HomeAssistant) -> None:
    entry = (await setup(hass))["result"]
    manager = hass.config_entries.subentries
    result = await manager.async_init(
        (entry.entry_id, "room"), context={"source": "user"}
    )
    assert "exclude" not in field_names(dict(result["data_schema"].schema))


def test_room_overrides_keep_room_only_fields() -> None:
    names = field_names(_fields(DEFAULTS, room=True))
    assert {"minimal_helper", "lux_sensor", "contacts"} <= names


async def test_overrides_form_shows_every_numeric_default(hass: HomeAssistant) -> None:
    entry = (await setup(hass))["result"]
    manager = hass.config_entries.subentries
    result = await manager.async_init(
        (entry.entry_id, "room"), context={"source": "user"}
    )
    result = await manager.async_configure(
        result["flow_id"],
        {
            "name": "Bathroom",
            "presence": "binary_sensor.bathroom_occupancy",
            "target": {"entity_id": ["light.bathroom_1"]},
        },
    )
    assert result["step_id"] == "overrides"
    placeholders = result["description_placeholders"]
    assert set(placeholders) == set(FLOAT_KEYS) | set(INT_KEYS)
    assert placeholders["fade_time"] == "1 s"
    assert placeholders["hold_time"] == "10 s"
    assert placeholders["lux_threshold"] == "–"
    assert placeholders["minimal_brightness"] == "1 %"
    assert placeholders["color_temperature"] == "2700 K"
    assert placeholders["minimal_color_temperature"] == "2200 K"
    assert placeholders["contact_failsafe_s"] == "0 s"


def test_numeric_fields_stay_emptyable() -> None:
    """A slider always has a value; only a box can stay empty (= inherit)."""
    for room in (False, True):
        for marker, selector in _fields(DEFAULTS, room=room).items():
            if not isinstance(selector, NumberSelector):
                continue
            assert isinstance(marker, vol.Optional), marker
            assert selector.config["mode"] == NumberSelectorMode.BOX, marker


def test_empty_numbers_are_dropped() -> None:
    """Empty input must not become a stored override."""
    assert _clean_input({"fade_time": "", "hold_time": None}, room=True) == {}


def test_mode_selector_offers_the_hierarchy() -> None:
    from homeassistant.helpers.selector import SelectSelector

    def selector(room: bool) -> SelectSelector:
        for marker, value in _fields(DEFAULTS, room=room).items():
            if getattr(marker, "schema", None) == "mode":
                assert isinstance(value, SelectSelector)
                return value
        raise AssertionError("mode field missing")

    assert selector(False).config["options"] == [
        "device_fade",
        "parameter_sync",
        "calls_only",
    ]
    assert selector(True).config["options"] == [
        "inherit",
        "device_fade",
        "parameter_sync",
        "calls_only",
    ]


def test_inherit_is_dropped_for_rooms() -> None:
    assert _clean_input({"mode": "inherit"}, room=True) == {}
    assert _clean_input({"mode": "calls_only"}, room=True) == {"mode": "calls_only"}
    assert _clean_input({"mode": "device_fade"}, room=False) == {"mode": "device_fade"}
