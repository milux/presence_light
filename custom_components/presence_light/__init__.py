"""Presence Light integration."""

from __future__ import annotations

import json
import logging

import voluptuous as vol
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, SUBENTRY_ROOM, TUNABLE_KEYS
from .models import PresenceLightConfigEntry, RuntimeData
from .room_manager import RoomManager

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SWITCH, Platform.NUMBER, Platform.SENSOR, Platform.BUTTON]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

EXPLAIN_SCHEMA = vol.Schema({vol.Optional("room"): cv.string})


def _signature(entry: PresenceLightConfigEntry) -> str:
    data = {
        "options": dict(entry.options),
        "rooms": {
            sid: {
                "title": sub.title,
                "type": sub.subentry_type,
                "data": {k: v for k, v in sub.data.items() if k not in TUNABLE_KEYS},
            }
            for sid, sub in sorted(entry.subentries.items())
        },
    }
    return json.dumps(data, sort_keys=True, default=str)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registers the presence_light.explain action."""

    async def explain(call: ServiceCall) -> ServiceResponse:
        filter_name = call.data.get("room")
        result: dict[str, object] = {}
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            for manager in entry.runtime_data.manager.values():
                if filter_name is None or manager.title == filter_name:
                    result[manager.title] = manager.explanation()
        return result

    hass.services.async_register(
        DOMAIN,
        "explain",
        explain,
        schema=EXPLAIN_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: PresenceLightConfigEntry) -> bool:
    """Sets up the config entry and all rooms."""
    manager = {
        sid: RoomManager(hass, entry, sub)
        for sid, sub in entry.subentries.items()
        if sub.subentry_type == SUBENTRY_ROOM
    }
    entry.runtime_data = RuntimeData(manager=manager, signature=_signature(entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    for room in manager.values():
        room.async_start()
        entry.async_on_unload(room.stop)
    entry.async_on_unload(entry.add_update_listener(_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PresenceLightConfigEntry) -> bool:
    """Unloads the config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _update_listener(hass: HomeAssistant, entry: PresenceLightConfigEntry) -> None:
    runtime = entry.runtime_data
    if _signature(entry) != runtime.signature:
        _LOGGER.debug("Structural change detected, reloading Presence Light")
        hass.config_entries.async_schedule_reload(entry.entry_id)
        return
    for sid, room in runtime.manager.items():
        sub = entry.subentries.get(sid)
        if sub is not None:
            room.apply_config(sub)
