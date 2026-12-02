"""Test helpers."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant

PRESENCE = "binary_sensor.bathroom_occupancy"
CONTACT = "binary_sensor.bathroom_door"
LIGHT_1 = "light.bathroom_e14_1"
LIGHT_2 = "light.bathroom_e14_2"
HELPER = "input_boolean.bathroom_minimal"
LUX = "sensor.bathroom_lux"
HOLD_TIME = "number.pm_bathroom_occupancy_timeout"
ONLEVEL_1 = "number.bathroom_1_on_level"
ONLEVEL_2 = "number.bathroom_2_on_level"
FADE_1_ON = "number.bathroom_1_on"
FADE_1_OFF = "number.bathroom_1_off"
FADE_1_ON_OFF = "number.bathroom_1_on_off"
FADE_2_ON_OFF = "number.bathroom_2_on_off"

ROOM: dict[str, Any] = {
    "presence": PRESENCE,
    "target": {"entity_id": [LIGHT_1, LIGHT_2]},
    "automation_enabled": True,
}

Call = tuple[str, str, dict[str, Any]]


class Clock:
    """Injectable sleep that returns only after release."""

    def __init__(self) -> None:
        self.calls: list[float] = []
        self.tor = asyncio.Event()

    async def sleep(self, seconds: float) -> None:
        self.calls.append(seconds)
        await self.tor.wait()


def calls(log: list[Call], domain: str, service: str) -> list[dict[str, Any]]:
    """Data of all recorded calls of one service."""
    return [d for dom, srv, d in log if dom == domain and srv == service]


async def wait_until(condition: Callable[[], bool], rounds: int = 1000) -> None:
    """Gives the event loop time until the condition holds."""
    for _ in range(rounds):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition was not reached")


async def settle(hass: HomeAssistant, rounds: int = 60) -> None:
    """Runs pending callbacks and tasks."""
    for _ in range(rounds):
        await asyncio.sleep(0)
    await hass.async_block_till_done()


def initial_state(hass: HomeAssistant) -> None:
    """Sets missing states to a dark, unoccupied room."""
    initial: dict[str, tuple[str, dict[str, Any]]] = {
        PRESENCE: ("off", {}),
        LIGHT_1: ("off", {}),
        LIGHT_2: ("off", {}),
        "sun.sun": ("below_horizon", {}),
        ONLEVEL_1: ("254", {"min": 0, "max": 255, "step": 1}),
        ONLEVEL_2: ("254", {"min": 0, "max": 255, "step": 1}),
        FADE_1_ON: ("1.0", {}),
        FADE_1_OFF: ("1.0", {}),
        FADE_1_ON_OFF: ("1.0", {}),
        FADE_2_ON_OFF: ("1.0", {}),
        HOLD_TIME: ("10", {"min": 1, "max": 65534}),
    }
    for entity_id, (state, attribute) in initial.items():
        if hass.states.get(entity_id) is None:
            hass.states.async_set(entity_id, state, attribute)
