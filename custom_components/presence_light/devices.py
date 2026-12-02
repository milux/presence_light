"""Idempotent writes to number entities."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError


class WriteStatus(StrEnum):
    """Result of a write attempt."""

    WRITTEN = "written"
    UNCHANGED = "unchanged"
    UNREACHABLE = "unreachable"
    TIMEOUT = "timeout"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class WriteResult:
    """Result of a write."""

    entity_id: str
    status: WriteStatus
    target_value: float
    actual: float | None
    message: str | None = None


def as_number(value: Any) -> float | None:
    """Converts a state into a finite number."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def clamp(target_value: float, attribute: Mapping[str, Any]) -> tuple[float, bool]:
    """Clamps the target value to the min/max of the entity."""
    value = target_value
    minimum = as_number(attribute.get("min"))
    maximum = as_number(attribute.get("max"))
    if minimum is not None:
        value = max(value, minimum)
    if maximum is not None:
        value = min(value, maximum)
    return value, value != target_value


async def write_number(
    hass: HomeAssistant,
    entity_id: str,
    target_value: float,
    *,
    tolerance: float,
    timeout: float,
) -> WriteResult:
    """Writes only when the deviation exceeds the tolerance."""
    state = hass.states.get(entity_id)
    if state is None or state.state == STATE_UNAVAILABLE:
        return WriteResult(
            entity_id,
            WriteStatus.UNREACHABLE,
            target_value,
            None,
            "entity not available",
        )
    value, clamped = clamp(target_value, state.attributes)
    actual = as_number(state.state)
    if actual is not None and abs(actual - value) <= tolerance:
        return WriteResult(entity_id, WriteStatus.UNCHANGED, value, actual)
    hint = (
        f"clamped to {value:g} (range {state.attributes.get('min')}"
        f"..{state.attributes.get('max')})"
        if clamped
        else None
    )
    try:
        async with asyncio.timeout(timeout):
            await hass.services.async_call(
                "number",
                "set_value",
                {ATTR_ENTITY_ID: entity_id, "value": value},
                blocking=True,
            )
    except TimeoutError:
        return WriteResult(
            entity_id, WriteStatus.TIMEOUT, value, actual, "timeout"
        )
    except HomeAssistantError as err:
        return WriteResult(entity_id, WriteStatus.ERROR, value, actual, str(err))
    return WriteResult(entity_id, WriteStatus.WRITTEN, value, actual, hint)
