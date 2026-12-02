"""Numbers: fade time and hold time."""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_FADE_TIME, CONF_HOLD_TIME
from .entity import RoomEntity
from .models import PresenceLightConfigEntry
from .room_manager import RoomManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceLightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Creates the numbers for each room."""
    for sid, manager in entry.runtime_data.manager.items():
        async_add_entities(
            [FadeTimeNumber(manager), HoldTimeNumber(manager)],
            config_subentry_id=sid,
        )


class FadeTimeNumber(RoomEntity, NumberEntity):
    """Fade time in seconds; applies to device attributes and the on command."""

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = 0.1
    _attr_native_max_value = 60.0
    _attr_native_step = 0.1
    _attr_mode = NumberMode.BOX

    def __init__(self, manager: RoomManager) -> None:
        super().__init__(manager, "fade_time")

    @property
    def native_value(self) -> float:
        """Configured fade time."""
        return self._manager.settings.fade_time

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Sync state of the device attributes and the origin of the value."""
        return {
            **self._manager.fade_info(),
            "source": self._manager.setting_sources[CONF_FADE_TIME].value,
        }

    async def async_set_native_value(self, value: float) -> None:
        """Stores the value; the sync runs debounced."""
        self._manager.async_set_override(CONF_FADE_TIME, round(value, 1))


class HoldTimeNumber(RoomEntity, NumberEntity):
    """Hold time in seconds; written through to the sensor entity."""

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, manager: RoomManager) -> None:
        super().__init__(manager, "hold_time")

    @property
    def available(self) -> bool:
        """Only available when the sensor hold time is unambiguously mapped."""
        return self._manager.mapping.hold_time is not None

    @property
    def native_min_value(self) -> float:
        """Minimum of the sensor entity."""
        return self._manager.hold_limits()[0]

    @property
    def native_max_value(self) -> float:
        """Maximum of the sensor entity."""
        return self._manager.hold_limits()[1]

    @property
    def native_value(self) -> float:
        """Configured hold time."""
        return float(self._manager.settings.hold_time)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Sync state of the sensor entity and the origin of the value."""
        return {
            **self._manager.hold_info(),
            "source": self._manager.setting_sources[CONF_HOLD_TIME].value,
        }

    async def async_set_native_value(self, value: float) -> None:
        """Stores the value; the sync runs debounced."""
        self._manager.async_set_override(CONF_HOLD_TIME, int(value))
