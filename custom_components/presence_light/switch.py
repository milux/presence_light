"""Switches: automation and dry run."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_AUTOMATION_ENABLED, CONF_DRY_RUN
from .entity import RoomEntity
from .models import PresenceLightConfigEntry
from .room_manager import RoomManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Creates the switches for each room."""
    for sid, manager in entry.runtime_data.manager.items():
        async_add_entities(
            [AutomationSwitch(manager), DryRunSwitch(manager)],
            config_subentry_id=sid,
        )


class AutomationSwitch(RoomEntity, SwitchEntity):
    """Enables or disables the automation of a room."""

    def __init__(self, manager: RoomManager) -> None:
        super().__init__(manager, "automation_enabled")

    @property
    def is_on(self) -> bool:
        """Automation active."""
        return self._manager.config.automation_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enables the automation."""
        self._manager.async_set_override(CONF_AUTOMATION_ENABLED, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disables the automation."""
        self._manager.async_set_override(CONF_AUTOMATION_ENABLED, False)


class DryRunSwitch(RoomEntity, SwitchEntity):
    """Decides and logs, but does not switch."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: RoomManager) -> None:
        super().__init__(manager, "dry_run")

    @property
    def is_on(self) -> bool:
        """Dry run active."""
        return self._manager.settings.dry_run

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Origin of the effective value."""
        return {"source": self._manager.setting_sources[CONF_DRY_RUN].value}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enables the dry run."""
        self._manager.async_set_override(CONF_DRY_RUN, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disables the dry run."""
        self._manager.async_set_override(CONF_DRY_RUN, False)
