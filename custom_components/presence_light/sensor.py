"""Sensors: status and device sync."""

from __future__ import annotations

from typing import Any, ClassVar

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import MATCH_ALL, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import RoomEntity
from .models import PresenceLightConfigEntry, StatusValue, SyncStatus
from .room_manager import RoomManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Creates the sensors for each room."""
    for sid, manager in entry.runtime_data.manager.items():
        async_add_entities(
            [StatusSensor(manager), SyncSensor(manager)],
            config_subentry_id=sid,
        )


class StatusSensor(RoomEntity, SensorEntity):
    """Last executed action with decision details as attributes."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = [status.value for status in StatusValue]
    _unrecorded_attributes = frozenset({MATCH_ALL})

    def __init__(self, manager: RoomManager) -> None:
        super().__init__(manager, "status")

    @property
    def native_value(self) -> str:
        """Last action."""
        return self._manager.status_value()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Compact decision data."""
        return self._manager.status_attribute()


class SyncSensor(RoomEntity, SensorEntity):
    """Aggregated sync status of the device attributes."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = [status.value for status in SyncStatus]
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({MATCH_ALL})

    def __init__(self, manager: RoomManager) -> None:
        super().__init__(manager, "sync")

    @property
    def native_value(self) -> str:
        """Aggregated status."""
        return self._manager.sync_status().value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Mapping, notes and individual sync targets."""
        mapping = self._manager.mapping
        return {
            "targets": self._manager.targets_report(),
            "hold_time_entity": mapping.hold_time,
            "notes": mapping.notes,
            "skipped": mapping.skipped,
        }
