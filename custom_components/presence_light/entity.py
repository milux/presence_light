"""Base class for room entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .room_manager import RoomManager


class RoomEntity(Entity):
    """Shared base: one device per room."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: RoomManager, key: str) -> None:
        self._manager = manager
        self._attr_unique_id = f"{manager.subentry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, manager.subentry_id)},
            name=manager.title,
            manufacturer="Presence Light",
            model="Room",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Subscribes to changes of the manager."""
        self.async_on_remove(self._manager.async_add_listener(self.async_write_ha_state))
