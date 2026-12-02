"""Shared fixtures."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant, ServiceCall
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.presence_light.const import DOMAIN
from custom_components.presence_light.models import DeviceMapping, LightBinding
from custom_components.presence_light.room_manager import RoomManager

from .helpers import (
    FADE_1_OFF,
    FADE_1_ON,
    FADE_1_ON_OFF,
    FADE_2_ON_OFF,
    HOLD_TIME,
    LIGHT_1,
    LIGHT_2,
    ONLEVEL_1,
    ONLEVEL_2,
    ROOM,
    Call,
    Clock,
    initial_state,
    settle,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enables custom integrations in all tests."""


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def services(hass: HomeAssistant) -> list[Call]:
    """Records light.turn_on/turn_off and number.set_value."""
    log: list[Call] = []

    async def handler(call: ServiceCall) -> None:
        log.append((call.domain, call.service, dict(call.data)))

    for domain, service in (
        ("light", "turn_on"),
        ("light", "turn_off"),
        ("number", "set_value"),
    ):
        hass.services.async_register(domain, service, handler)
    return log


@pytest.fixture
def mapping() -> DeviceMapping:
    return DeviceMapping(
        lights=[
            LightBinding(
                LIGHT_1,
                "dev1",
                on_level=ONLEVEL_1,
                transitions={
                    "on": FADE_1_ON,
                    "off": FADE_1_OFF,
                    "on_off": FADE_1_ON_OFF,
                },
            ),
            LightBinding(
                LIGHT_2,
                "dev2",
                on_level=ONLEVEL_2,
                transitions={"on_off": FADE_2_ON_OFF},
            ),
        ],
        hold_time=HOLD_TIME,
    )


type Factory = Callable[..., Awaitable[RoomManager]]


@pytest.fixture
async def build(
    hass: HomeAssistant, clock: Clock, mapping: DeviceMapping, services: list[Call]
) -> AsyncGenerator[Factory]:
    """Creates a RoomManager with a patched device mapping and a fake sleep."""
    created: list[RoomManager] = []

    async def factory(
        *,
        room: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
    ) -> RoomManager:
        initial_state(hass)
        entry = MockConfigEntry(
            domain=DOMAIN,
            options=options or {},
            subentries_data=[
                ConfigSubentryData(
                    data={**ROOM, **(room or {})},
                    subentry_id="bathroom",
                    subentry_type="room",
                    title="Bathroom",
                    unique_id=None,
                )
            ],
        )
        entry.add_to_hass(hass)
        manager = RoomManager(hass, entry, entry.subentries["bathroom"], sleep=clock.sleep)
        manager.async_start()
        created.append(manager)
        await settle(hass)
        return manager

    with patch(
        "custom_components.presence_light.room_manager.build_mapping",
        return_value=mapping,
    ):
        yield factory
        for manager in created:
            manager.stop()
        await asyncio.sleep(0)
