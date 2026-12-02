"""Diagnostics download."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .models import PresenceLightConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PresenceLightConfigEntry
) -> dict[str, Any]:
    """Returns the defaults and the explanation of every room."""
    return {
        "defaults": dict(entry.options),
        "rooms": {
            manager.title: manager.explanation()
            for manager in entry.runtime_data.manager.values()
        },
    }
