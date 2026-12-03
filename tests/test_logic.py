"""Pure logic without I/O."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.presence_light.logic import (
    DecisionInput,
    Trigger,
    build_light_data,
    compute_setpoint,
    decide,
    is_dark,
    verification_delay,
)
from custom_components.presence_light.models import (
    SettingSource,
    SyncItem,
    SyncKind,
    SyncStatus,
    effective_status,
    resolve_settings,
    resolve_sources,
)


def decision_input(**kw: object) -> DecisionInput:
    base: dict[str, object] = {
        "trigger": Trigger.PRESENCE,
        "previous": "off",
        "current": "on",
        "active": False,
        "automation_enabled": True,
        "dark": True,
    }
    base.update(kw)
    return DecisionInput(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("kw", "action"),
    [
        ({}, "on"),
        ({"dark": False}, "none"),
        ({"previous": "on", "current": "off", "active": True}, "off"),
        ({"previous": "on", "current": "off", "active": True, "dark": False}, "off"),
        ({"previous": "unavailable", "current": "on", "active": True}, "none"),
        ({"previous": "unavailable", "current": "on", "active": False}, "on"),
        ({"previous": "on", "current": "unavailable", "active": True}, "none"),
        ({"previous": "on", "current": "unknown", "active": True}, "none"),
        ({"previous": "unavailable", "current": "off", "active": True}, "off"),
        ({"previous": "unavailable", "current": "off", "active": False}, "none"),
        ({"previous": "unknown", "current": "off", "active": False}, "none"),
        ({"automation_enabled": False}, "none"),
        ({"previous": "on", "current": "off", "active": True, "automation_enabled": False}, "none"),
        ({"trigger": Trigger.CONTACT}, "on"),
        ({"trigger": Trigger.CONTACT, "dark": False}, "none"),
        ({"trigger": Trigger.CONTACT, "previous": "on", "current": "off"}, "none"),
        ({"trigger": Trigger.CONTACT, "previous": "unavailable", "current": "on"}, "none"),
        (
            {
                "trigger": Trigger.DARK,
                "previous": None,
                "current": "dark",
                "active": True,
                "presence_state": "on",
            },
            "on",
        ),
        (
            {
                "trigger": Trigger.DARK,
                "active": True,
                "presence_state": "on",
                "light_on": True,
            },
            "none",
        ),
        ({"trigger": Trigger.DARK, "active": False, "presence_state": "off"}, "none"),
        ({"trigger": Trigger.FAILSAFE, "active": False}, "off"),
        ({"trigger": Trigger.FAILSAFE, "active": True}, "none"),
        (
            {
                "trigger": Trigger.HELPER,
                "previous": "off",
                "current": "on",
                "light_on": True,
            },
            "on",
        ),
        (
            {
                "trigger": Trigger.HELPER,
                "previous": "on",
                "current": "off",
                "light_on": True,
            },
            "on",
        ),
        ({"trigger": Trigger.HELPER, "previous": "off", "current": "on"}, "none"),
        (
            {
                "trigger": Trigger.HELPER,
                "previous": "on",
                "current": "unavailable",
                "light_on": True,
            },
            "none",
        ),
    ],
)
def test_decide(kw: dict[str, object], action: str) -> None:
    assert decide(decision_input(**kw)).action == action


def test_active_is_also_synced_with_disabled_automation() -> None:
    outcome = decide(decision_input(automation_enabled=False))
    assert outcome.active_new is True


@pytest.mark.parametrize(
    ("sun", "lux", "threshold", "configured", "expected"),
    [
        ("below_horizon", None, None, False, True),
        ("above_horizon", None, None, False, False),
        ("above_horizon", "5", 10.0, True, True),
        ("above_horizon", "50", 10.0, True, False),
        ("above_horizon", "unavailable", 10.0, True, False),
        ("above_horizon", "unknown", 10.0, True, False),
        ("below_horizon", "unavailable", 10.0, True, True),
        ("above_horizon", "5", None, True, False),
        ("above_horizon", "5", 10.0, False, False),
        (None, "5", 10.0, True, True),
    ],
)
def test_is_dark(
    sun: str | None,
    lux: str | None,
    threshold: float | None,
    configured: bool,
    expected: bool,
) -> None:
    assert is_dark(sun, lux, threshold, configured) is expected


HELPER_DEFAULTS = {
    "minimal_helper": "input_boolean.min",
    "minimal_brightness": 3,
    "color_temperature": 2700,
}


def test_target_without_helper_leaves_color_untouched() -> None:
    item = compute_setpoint(resolve_settings({"color_temperature": 2700}, {}), "on")
    assert (item.brightness_pct, item.brightness, item.onlevel) == (100, 255, 254)
    assert item.color_temperature is None
    assert item.night is False


def test_target_helper_inactive() -> None:
    item = compute_setpoint(resolve_settings(HELPER_DEFAULTS, {}), "off")
    assert (item.brightness, item.onlevel, item.color_temperature) == (255, 254, 2700)


def test_target_helper_active() -> None:
    item = compute_setpoint(resolve_settings(HELPER_DEFAULTS, {}), "on")
    assert (item.brightness, item.onlevel, item.color_temperature) == (8, 8, 2200)
    assert item.night is True


def test_target_helper_unavailable_counts_as_inactive() -> None:
    item = compute_setpoint(resolve_settings(HELPER_DEFAULTS, {}), "unavailable")
    assert item.brightness == 255


def test_light_data_path_a() -> None:
    item = compute_setpoint(resolve_settings({}, {}), None)
    assert build_light_data(item, True, 1.0) == {
        "brightness": 255,
        "transition": 1.0,
    }
    assert build_light_data(item, True, 0.01)["transition"] == 0.1


def test_light_data_path_b_without_parameter() -> None:
    item = compute_setpoint(resolve_settings(HELPER_DEFAULTS, {}), "on")
    assert build_light_data(item, False, 1.0) == {"color_temp_kelvin": 2200}
    item = compute_setpoint(resolve_settings({}, {}), None)
    assert build_light_data(item, False, 1.0) == {}


@pytest.mark.parametrize(("fade", "expected"), [(0.1, 1.2), (1.0, 1.2), (3.0, 3.2)])
def test_verification_delay(fade: float, expected: float) -> None:
    assert verification_delay(fade) == pytest.approx(expected)


def test_settings_inheritance() -> None:
    s = resolve_settings(
        {"hold_time": 20, "mode": "device_fade", "fade_time": 2.0},
        {"hold_time": 5, "fade_time": None},
    )
    assert s.hold_time == 5
    assert s.mode == "device_fade"
    assert s.device_fade is True
    assert s.fade_time == 2.0
    assert resolve_settings({}, {}).hold_time == 10
    assert resolve_settings({}, {}).mode == "parameter_sync"


def test_room_mode_overrides_global() -> None:
    s = resolve_settings({"mode": "device_fade"}, {"mode": "calls_only"})
    assert s.mode == "calls_only"
    assert resolve_settings({"mode": "calls_only"}, {}).mode == "calls_only"
    assert resolve_settings({}, {"mode": "calls_only"}).mode == "calls_only"
    assert resolve_settings({}, {}).mode == "parameter_sync"


def test_pending_timeout() -> None:
    now = dt_util.utcnow()
    item = SyncItem(
        "number.x",
        SyncKind.HOLD,
        10,
        0.5,
        status=SyncStatus.PENDING,
        since=now - timedelta(hours=25),
    )
    assert effective_status(item, now) is SyncStatus.ERROR
    item.since = now - timedelta(hours=23)
    assert effective_status(item, now) is SyncStatus.PENDING


def test_sources_report_room_global_and_builtin() -> None:
    sources = resolve_sources(
        {"hold_time": 20, "fade_time": 1.5},
        {"hold_time": 30},
    )
    assert sources["hold_time"] is SettingSource.ROOM
    assert sources["fade_time"] is SettingSource.GLOBAL
    assert sources["minimal_color_temperature"] is SettingSource.BUILTIN
    assert sources["contacts"] is SettingSource.UNSET
    assert sources["minimal_helper"] is SettingSource.UNSET


def test_source_of_a_value_matches_the_effective_value() -> None:
    defaults = {"hold_time": 20}
    overrides = {"fade_time": 2.5}
    settings = resolve_settings(defaults, overrides)
    sources = resolve_sources(defaults, overrides)
    assert settings.hold_time == 20 and sources["hold_time"] == "global"
    assert settings.fade_time == 2.5 and sources["fade_time"] == "room"


@pytest.mark.parametrize(
    ("current", "reason"),
    [("on", "night mode on"), ("off", "night mode off")],
)
def test_helper_reason_names_the_mode(current: str, reason: str) -> None:
    outcome = decide(
        decision_input(
            trigger=Trigger.HELPER, previous=None, current=current, light_on=True
        )
    )
    assert outcome.reason == reason
