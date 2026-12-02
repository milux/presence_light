"""Idempotent number writes."""

from __future__ import annotations

import asyncio
import math

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.presence_light.devices import (
    WriteStatus,
    as_number,
    clamp,
    write_number,
)

from .helpers import Call, calls

NUM = "number.test"


async def test_within_tolerance_no_write(
    hass: HomeAssistant, services: list[Call]
) -> None:
    hass.states.async_set(NUM, "1.04")
    result = await write_number(hass, NUM, 1.0, tolerance=0.05, timeout=1)
    assert result.status is WriteStatus.UNCHANGED
    assert not calls(services, "number", "set_value")


async def test_deviation_is_written(
    hass: HomeAssistant, services: list[Call]
) -> None:
    hass.states.async_set(NUM, "1.2")
    result = await write_number(hass, NUM, 1.0, tolerance=0.05, timeout=1)
    assert result.status is WriteStatus.WRITTEN
    assert calls(services, "number", "set_value") == [
        {"entity_id": NUM, "value": 1.0}
    ]


async def test_unknown_is_written(
    hass: HomeAssistant, services: list[Call]
) -> None:
    hass.states.async_set(NUM, "unknown")
    result = await write_number(hass, NUM, 254, tolerance=0.5, timeout=1)
    assert result.status is WriteStatus.WRITTEN


async def test_clamp_and_idempotence(
    hass: HomeAssistant, services: list[Call]
) -> None:
    hass.states.async_set(NUM, "15", {"min": 15, "max": 65535})
    result = await write_number(hass, NUM, 10, tolerance=0.5, timeout=1)
    assert result.status is WriteStatus.UNCHANGED
    assert result.target_value == 15
    hass.states.async_set(NUM, "20", {"min": 15, "max": 65535})
    result = await write_number(hass, NUM, 10, tolerance=0.5, timeout=1)
    assert result.status is WriteStatus.WRITTEN
    assert calls(services, "number", "set_value")[-1]["value"] == 15
    assert "clamped" in (result.message or "")


async def test_not_reachable(hass: HomeAssistant, services: list[Call]) -> None:
    hass.states.async_set(NUM, "unavailable")
    result = await write_number(hass, NUM, 1.0, tolerance=0.05, timeout=1)
    assert result.status is WriteStatus.UNREACHABLE
    missing = await write_number(hass, "number.missing", 1.0, tolerance=0.05, timeout=1)
    assert missing.status is WriteStatus.UNREACHABLE
    assert not calls(services, "number", "set_value")


async def test_timeout(hass: HomeAssistant) -> None:
    async def slow(call: ServiceCall) -> None:
        await asyncio.sleep(5)

    hass.services.async_register("number", "set_value", slow)
    hass.states.async_set(NUM, "1.2")
    result = await write_number(hass, NUM, 1.0, tolerance=0.05, timeout=0.01)
    assert result.status is WriteStatus.TIMEOUT


async def test_error_is_reported(hass: HomeAssistant) -> None:
    async def broken(call: ServiceCall) -> None:
        raise HomeAssistantError("broken")

    hass.services.async_register("number", "set_value", broken)
    hass.states.async_set(NUM, "1.2")
    result = await write_number(hass, NUM, 1.0, tolerance=0.05, timeout=1)
    assert result.status is WriteStatus.ERROR
    assert "broken" in (result.message or "")


def test_helpers() -> None:
    assert as_number("unknown") is None
    assert as_number(None) is None
    assert as_number("nan") is None
    assert as_number("inf") is None
    assert as_number("1.5") == 1.5
    assert clamp(5, {"min": 15, "max": 20}) == (15, True)
    assert clamp(18, {"min": 15, "max": 20}) == (18, False)
    assert clamp(1e9, {}) == (1e9, False)
    assert math.isfinite(clamp(1, {"min": "x"})[0])
