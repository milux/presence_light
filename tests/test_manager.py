""""Run flow, re-trigger, failsafe and sync."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.presence_light.models import DeviceMapping, SyncStatus

from .conftest import Factory
from .helpers import (
    CONTACT,
    FADE_1_ON,
    HELPER,
    HOLD_TIME,
    LIGHT_1,
    LIGHT_2,
    LUX,
    ONLEVEL_1,
    ONLEVEL_2,
    PRESENCE,
    Call,
    Clock,
    calls,
    settle,
    wait_until,
)


def count(log: list[Call], domain: str, service: str) -> int:
    return len(calls(log, domain, service))


async def test_path_a_on_with_transition(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    await build()
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    data = {d["entity_id"]: d for d in calls(services, "light", "turn_on")}
    assert data[LIGHT_1] == {"entity_id": LIGHT_1, "brightness": 255, "transition": 1.0}
    assert data[LIGHT_2] == {"entity_id": LIGHT_2, "brightness": 255, "transition": 1.0}
    assert clock.calls == []
    assert count(services, "number", "set_value") == 0


async def test_off_has_no_parameters_and_no_delay(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    await build()
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    hass.states.async_set(PRESENCE, "off")
    await wait_until(lambda: count(services, "light", "turn_off") == 2)
    for data in calls(services, "light", "turn_off"):
        assert set(data) == {"entity_id"}
    assert clock.calls == []


async def test_device_fade_and_recheck(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    await build(room={"mode": "device_fade"})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    for data in calls(services, "light", "turn_on"):
        assert set(data) == {"entity_id"}
    await wait_until(lambda: clock.calls == [pytest.approx(1.2)])
    clock.tor.set()
    await wait_until(lambda: count(services, "light", "turn_on") == 4)
    targets = sorted(d["entity_id"] for d in calls(services, "light", "turn_on")[2:])
    assert targets == [LIGHT_1, LIGHT_2]


async def test_recheck_time_grows_with_fade(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    await build(room={"mode": "device_fade", "fade_time": 3.0})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: len(clock.calls) == 1)
    assert clock.calls[0] == pytest.approx(3.2)


async def test_recheck_only_for_switched_off(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    await build(room={"mode": "device_fade"})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: len(clock.calls) == 1)
    hass.states.async_set(LIGHT_1, "on")
    clock.tor.set()
    await wait_until(lambda: count(services, "light", "turn_on") == 3)
    assert calls(services, "light", "turn_on")[2]["entity_id"] == LIGHT_2


async def test_retrigger_cancels_recheck(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    manager = await build(room={"mode": "device_fade"})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: len(clock.calls) == 1)
    hass.states.async_set(PRESENCE, "off")
    await wait_until(lambda: count(services, "light", "turn_off") == 2)
    clock.tor.set()
    await settle(hass)
    assert count(services, "light", "turn_on") == 2
    assert "cancelled by a new trigger" in manager._history[0].notes
    assert not manager._tasks


async def test_triple_retrigger_leaves_only_last(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    manager = await build(room={"mode": "device_fade"})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: len(clock.calls) == 1)
    hass.states.async_set(PRESENCE, "off")
    hass.states.async_set(PRESENCE, "on")
    hass.states.async_set(PRESENCE, "off")
    clock.tor.set()
    await settle(hass)
    assert count(services, "light", "turn_on") == 2
    assert count(services, "light", "turn_off") == 2
    assert not manager._tasks


async def test_ignored_trigger_does_not_cancel(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    manager = await build(room={"mode": "device_fade"})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: len(clock.calls) == 1)
    hass.states.async_set(PRESENCE, "unavailable")
    await settle(hass)
    assert len(manager._tasks) == 1
    clock.tor.set()
    await wait_until(lambda: count(services, "light", "turn_on") == 4)


async def test_unavailable_does_not_switch_off(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    await build()
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    hass.states.async_set(PRESENCE, "unavailable")
    await settle(hass)
    assert count(services, "light", "turn_off") == 0
    hass.states.async_set(PRESENCE, "off")
    await wait_until(lambda: count(services, "light", "turn_off") == 2)


async def test_available_again_with_occupancy_does_not_switch_again(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    await build()
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    hass.states.async_set(PRESENCE, "unavailable")
    hass.states.async_set(PRESENCE, "on")
    await settle(hass)
    assert count(services, "light", "turn_on") == 2


async def test_on_level_before_switch_on_and_night_values(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(HELPER, "on")
    await build(
        options={
            "minimal_helper": HELPER,
            "minimal_brightness": 3,
            "color_temperature": 2700,
        }
    )
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    writes = calls(services, "number", "set_value")
    assert {(d["entity_id"], d["value"]) for d in writes} == {
        (ONLEVEL_1, 8.0),
        (ONLEVEL_2, 8.0),
    }
    first_turn_on = next(i for i, (_, s, _) in enumerate(services) if s == "turn_on")
    assert all(
        i < first_turn_on for i, (_, s, _) in enumerate(services) if s == "set_value"
    )
    for data in calls(services, "light", "turn_on"):
        assert data["brightness"] == 8
        assert data["color_temp_kelvin"] == 2200


async def test_helper_inactive_uses_configured_color(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(HELPER, "off")
    await build(options={"minimal_helper": HELPER, "color_temperature": 2700})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    for data in calls(services, "light", "turn_on"):
        assert data["brightness"] == 255
        assert data["color_temp_kelvin"] == 2700


async def test_helper_change_applies_to_lights_that_are_on(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(HELPER, "off")
    await build(
        options={
            "minimal_helper": HELPER,
            "minimal_brightness": 3,
            "color_temperature": 2700,
        }
    )
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    hass.states.async_set(LIGHT_1, "on")
    hass.states.async_set(LIGHT_2, "on")

    # One of the two lamps was switched off by hand.
    hass.states.async_set(LIGHT_2, "off")
    hass.states.async_set(HELPER, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 3)

    data = calls(services, "light", "turn_on")[-1]
    assert data == {
        "entity_id": LIGHT_1,
        "brightness": 8,
        "transition": 1.0,
        "color_temp_kelvin": 2200,
    }
    assert count(services, "light", "turn_off") == 0

    hass.states.async_set(HELPER, "off")
    await wait_until(lambda: count(services, "light", "turn_on") == 4)
    data = calls(services, "light", "turn_on")[-1]
    assert data["brightness"] == 255
    assert data["color_temp_kelvin"] == 2700


async def test_helper_change_sends_level_in_device_fade(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    hass.states.async_set(HELPER, "off")
    manager = await build(
        room={"mode": "device_fade"},
        options={"minimal_helper": HELPER, "minimal_brightness": 3},
    )
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    clock.tor.set()  # let the device-fade re-check run
    await wait_until(lambda: count(services, "light", "turn_on") == 4)
    hass.states.async_set(LIGHT_1, "on")
    hass.states.async_set(LIGHT_2, "on")

    hass.states.async_set(HELPER, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 6)

    # A running light ignores the OnLevel, so the level is part of the command.
    for data in calls(services, "light", "turn_on")[-2:]:
        assert data["brightness"] == 8
        assert data["transition"] == 1.0
    assert manager.status_attribute()["path"] == "A"
    assert manager.status_attribute()["last_trigger"] == "helper"


async def test_helper_change_without_running_light_does_nothing(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(HELPER, "off")
    manager = await build(options={"minimal_helper": HELPER})
    hass.states.async_set(HELPER, "on")
    await settle(hass)

    assert count(services, "light", "turn_on") == 0
    attributes = manager.status_attribute()
    assert attributes["last_trigger"] == "helper"
    assert attributes["reason"] == "no light on"


async def test_helper_change_respects_dry_run(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(HELPER, "off")
    manager = await build(options={"minimal_helper": HELPER, "dry_run": True})
    hass.states.async_set(PRESENCE, "on")
    await settle(hass)
    hass.states.async_set(LIGHT_1, "on")
    hass.states.async_set(HELPER, "on")
    await settle(hass)

    assert count(services, "light", "turn_on") == 0
    assert manager.status_attribute()["notes"] == ["dry run: no service calls"]


async def test_on_level_idempotent_and_cache(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    await build()
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    assert count(services, "number", "set_value") == 0

    hass.states.async_set(PRESENCE, "off")
    await wait_until(lambda: count(services, "light", "turn_off") == 2)
    hass.states.async_set(ONLEVEL_1, "200", {"min": 0, "max": 255})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 4)
    assert calls(services, "number", "set_value") == [
        {"entity_id": ONLEVEL_1, "value": 254.0}
    ]

    hass.states.async_set(PRESENCE, "off")
    await wait_until(lambda: count(services, "light", "turn_off") == 4)
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 6)
    assert count(services, "number", "set_value") == 1


async def test_automation_off(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    await build(room={"automation_enabled": False})
    hass.states.async_set(PRESENCE, "on")
    await settle(hass)
    assert not [d for d in services if d[0] == "light"]


async def test_dry_run_logs_without_switching(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    manager = await build(room={"dry_run": True})
    hass.states.async_set(PRESENCE, "on")
    await settle(hass)
    assert services == []
    entry = manager._history[-1]
    assert entry.action == "on"
    assert entry.dry_run is True
    assert entry.reason == "occupancy"


async def test_bright_does_not_switch(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set("sun.sun", "above_horizon")
    await build()
    hass.states.async_set(PRESENCE, "on")
    await settle(hass)
    assert services == []


async def test_lux_below_threshold_switches_despite_day(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set("sun.sun", "above_horizon")
    hass.states.async_set(LUX, "5")
    await build(options={"lux_sensor": LUX, "lux_threshold": 10})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)


async def test_lux_unavailable_prevents_nothing_at_night(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(LUX, "unavailable")
    await build(options={"lux_sensor": LUX, "lux_threshold": 10})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)


async def test_dark_trigger(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set("sun.sun", "above_horizon")
    hass.states.async_set(PRESENCE, "on")
    await build(room={"trigger_on_dark": True})
    await settle(hass)
    assert services == []
    hass.states.async_set("sun.sun", "below_horizon")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)


async def test_contact_failsafe(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(CONTACT, "off")
    manager = await build(
        room={"contacts": [CONTACT], "contact_failsafe_s": 30}
    )
    hass.states.async_set(CONTACT, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await wait_until(lambda: count(services, "light", "turn_off") == 2)
    assert "failsafe off" in manager._history[-1].reason


async def test_contact_failsafe_skipped_with_occupancy(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(CONTACT, "off")
    await build(room={"contacts": [CONTACT], "contact_failsafe_s": 30})
    hass.states.async_set(CONTACT, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    hass.states.async_set(PRESENCE, "on")
    await settle(hass)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await settle(hass)
    assert count(services, "light", "turn_off") == 0


async def test_hold_time_is_clamped_without_write(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(HOLD_TIME, "15", {"min": 15, "max": 65535})
    manager = await build(room={"hold_time": 10})
    await manager.async_sync()
    assert count(services, "number", "set_value") == 0
    assert manager.hold_info()["status"] == "in_sync"


async def test_hold_time_pending_until_device_confirmed(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    attribute = {"min": 1, "max": 65534}
    hass.states.async_set(HOLD_TIME, "20", attribute)
    manager = await build(room={"hold_time": 30})
    await manager.async_sync()
    assert calls(services, "number", "set_value") == [
        {"entity_id": HOLD_TIME, "value": 30.0}
    ]
    assert manager.hold_info()["status"] == "pending"
    hass.states.async_set(HOLD_TIME, "30", attribute)
    await settle(hass)
    assert manager.hold_info()["status"] == "in_sync"


async def test_manual_change_after_delivered_write_is_not_retried(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    """correct_drift off: a device value after our write wins, no retry."""
    attribute = {"min": 1, "max": 65534}
    hass.states.async_set(HOLD_TIME, "20", attribute)
    manager = await build(room={"hold_time": 30})
    await manager.async_sync()
    assert count(services, "number", "set_value") == 1
    assert manager.hold_info()["status"] == "pending"

    # The device took the call but kept another value (clamped or manual).
    hass.states.async_set(HOLD_TIME, "25", attribute)
    await settle(hass)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await settle(hass)

    assert count(services, "number", "set_value") == 1
    assert manager.hold_info()["status"] == "drifted"


async def test_deviation_is_retried_with_correct_drift(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    attribute = {"min": 1, "max": 65534}
    hass.states.async_set(HOLD_TIME, "20", attribute)
    manager = await build(room={"hold_time": 30, "correct_drift": True})
    # correct_drift makes the initial sync write already.
    assert count(services, "number", "set_value") == 1
    assert manager.hold_info()["status"] == "pending"

    hass.states.async_set(HOLD_TIME, "25", attribute)
    await settle(hass)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await settle(hass)

    assert count(services, "number", "set_value") == 2
    assert calls(services, "number", "set_value")[-1] == {
        "entity_id": HOLD_TIME,
        "value": 30.0,
    }


async def test_open_request_survives_unavailable_device(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    attribute = {"min": 1, "max": 65534}
    hass.states.async_set(HOLD_TIME, "unavailable", attribute)
    manager = await build(room={"hold_time": 30})
    await manager.async_sync()
    assert manager.hold_info()["status"] == "unreachable"
    assert count(services, "number", "set_value") == 0

    # The device returns with its old value: the request is still open, so it
    # must be retried instead of being dropped as "device says otherwise".
    hass.states.async_set(HOLD_TIME, "20", attribute)
    await settle(hass)
    assert manager.hold_info()["status"] == "drifted"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await settle(hass)
    assert count(services, "number", "set_value") == 1


async def test_fade_only_on_deviation(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(FADE_1_ON, "1.04")
    manager = await build()
    await manager.async_sync()
    assert count(services, "number", "set_value") == 0
    hass.states.async_set(FADE_1_ON, "1.2")
    await manager.async_sync()
    assert calls(services, "number", "set_value") == [
        {"entity_id": FADE_1_ON, "value": 1.0}
    ]


async def test_sync_without_write_reports_drift(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(FADE_1_ON, "2.0")
    manager = await build()
    assert manager.sync_status() is SyncStatus.DRIFTED
    assert count(services, "number", "set_value") == 0


async def test_incomplete_without_hold_time(
    hass: HomeAssistant, build: Factory, mapping: DeviceMapping
) -> None:
    mapping.hold_time = None
    manager = await build()
    assert manager.sync_status() is SyncStatus.INCOMPLETE


async def test_parameter_sync_writes_on_level(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(ONLEVEL_1, "1", {"min": 0, "max": 255, "step": 1})
    hass.states.async_set(ONLEVEL_2, "1", {"min": 0, "max": 255, "step": 1})
    await build(room={"mode": "parameter_sync"})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    writes = calls(services, "number", "set_value")
    assert {w["entity_id"] for w in writes} == {ONLEVEL_1, ONLEVEL_2}
    for data in calls(services, "light", "turn_on"):
        assert data["brightness"] == 255
        assert data["transition"] == 1.0


async def test_calls_only_sends_parameters_and_writes_nothing(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    hass.states.async_set(ONLEVEL_1, "1", {"min": 0, "max": 255, "step": 1})
    hass.states.async_set(ONLEVEL_2, "1", {"min": 0, "max": 255, "step": 1})
    manager = await build(room={"mode": "calls_only"})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    for data in calls(services, "light", "turn_on"):
        assert data["brightness"] == 255
        assert data["transition"] == 1.0
    assert count(services, "number", "set_value") == 0
    assert {t["kind"] for t in manager.targets_report()} == {"hold"}


async def test_calls_only_emulates_the_fade_out(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    await build(room={"mode": "calls_only"})
    for light in (LIGHT_1, LIGHT_2):
        hass.states.async_set(light, "on", {"supported_color_modes": ["brightness"]})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    hass.states.async_set(PRESENCE, "off")
    await wait_until(lambda: len(calls(services, "light", "turn_on")) == 4)
    for data in calls(services, "light", "turn_on")[2:]:
        assert data["brightness"] == 1
        assert data["transition"] == 1.0
    # The ramp is awaited before the light is switched off.
    assert count(services, "light", "turn_off") == 0
    await wait_until(lambda: clock.calls == [pytest.approx(1.2)])
    clock.tor.set()
    await wait_until(lambda: count(services, "light", "turn_off") == 2)
    for data in calls(services, "light", "turn_off"):
        assert set(data) == {"entity_id"}


async def test_calls_only_skips_the_ramp_for_lights_that_are_off(
    hass: HomeAssistant, build: Factory, services: list[Call], clock: Clock
) -> None:
    await build(room={"mode": "calls_only"})
    hass.states.async_set(PRESENCE, "on")
    await wait_until(lambda: count(services, "light", "turn_on") == 2)
    hass.states.async_set(PRESENCE, "off")
    await wait_until(lambda: count(services, "light", "turn_off") == 2)
    assert clock.calls == []


async def test_non_matter_lights_without_transitions_are_complete(
    hass: HomeAssistant, build: Factory, mapping: DeviceMapping
) -> None:
    for binding in mapping.lights:
        binding.transitions = {}
        binding.matter = False
    manager = await build(room={"mode": "parameter_sync"})
    assert manager.sync_status() is SyncStatus.IN_SYNC


async def test_failsafe_is_armed_on_startup(
    hass: HomeAssistant, build: Factory, services: list[Call]
) -> None:
    hass.states.async_set(CONTACT, "on")
    hass.states.async_set(LIGHT_1, "on")
    hass.states.async_set(LIGHT_2, "on")
    manager = await build(room={"contacts": [CONTACT], "contact_failsafe_s": 30})
    assert manager._failsafe_unsub is not None
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await wait_until(lambda: count(services, "light", "turn_off") == 2)
    assert "failsafe off" in manager._history[-1].reason
