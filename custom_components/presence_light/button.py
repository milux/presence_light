"""Button: rediscover devices and resync them."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import RoomEntity
from .models import PresenceLightConfigEntry
from .room_manager import RoomManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Creates the button for each room."""
    for sid, manager in entry.runtime_data.manager.items():
        async_add_entities([SyncButton(manager)], config_subentry_id=sid)


class SyncButton(RoomEntity, ButtonEntity):
    """Rebuilds the device mapping and writes deviations."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: RoomManager) -> None:
        super().__init__(manager, "rediscover_devices")

    async def async_press(self) -> None:
        """Runs rediscovery and resync."""
        await self._manager.async_rediscover()
