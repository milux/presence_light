"""Pure decision logic without I/O."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from homeassistant.components.light import ATTR_SUPPORTED_COLOR_MODES
from homeassistant.core import State

from .const import VERIFICATION_MIN, VERIFICATION_PADDING
from .models import Settings

UNAVAILABLE_STATES = frozenset({"unavailable", "unknown"})

Action = Literal["on", "off", "none"]


class Trigger(StrEnum):
    """Trigger of a decision."""

    PRESENCE = "presence"
    CONTACT = "contact"
    DARK = "dark"
    HELPER = "helper"
    FAILSAFE = "failsafe"


@dataclass(frozen=True, slots=True)
class DecisionInput:
    """Snapshot used for the decision."""

    trigger: Trigger
    previous: str | None
    current: str | None
    active: bool
    automation_enabled: bool
    dark: bool
    light_on: bool = False
    presence_state: str | None = None


@dataclass(frozen=True, slots=True)
class Outcome:
    """Result of the decision."""

    action: Action
    reason: str
    active_new: bool


@dataclass(frozen=True, slots=True)
class Setpoint:
    """Target values for switching on."""

    brightness_pct: int
    brightness: int
    onlevel: int
    color_temperature: int | None
    night: bool


def _is_unknown(state: str | None) -> bool:
    return state is None or state in UNAVAILABLE_STATES


def decide(e: DecisionInput) -> Outcome:
    """Decides whether to switch on, off or do nothing."""
    active_new = e.active
    if e.trigger is Trigger.PRESENCE:
        if e.current == "on":
            active_new = True
        elif e.current == "off":
            active_new = False

    def none(reason: str) -> Outcome:
        return Outcome("none", reason, active_new)

    if not e.automation_enabled:
        return none("automation disabled")

    if e.trigger is Trigger.PRESENCE:
        if _is_unknown(e.current):
            return none("sensor unavailable")
        if e.current == "on":
            if e.previous == "on":
                return none("no change")
            if _is_unknown(e.previous) and e.active:
                return none("sensor available again, occupancy already active")
            if not e.dark:
                return none("bright enough")
            return Outcome("on", "occupancy", active_new)
        if e.current == "off":
            if e.previous == "on":
                return Outcome("off", "occupancy ended", active_new)
            if e.active:
                return Outcome(
                    "off",
                    "occupancy ended (sensor was unavailable in between)",
                    active_new,
                )
            return none("no known occupancy")
        return none("unknown state")

    if e.trigger is Trigger.CONTACT:
        if e.current != "on" or e.previous != "off":
            return none("not an opening")
        if not e.dark:
            return none("bright enough")
        return Outcome("on", "contact", active_new)

    if e.trigger is Trigger.DARK:
        if not e.dark:
            return none("not dark")
        if not e.active or e.presence_state != "on":
            return none("no occupancy")
        if e.light_on:
            return none("light already on")
        return Outcome("on", "darkness during occupancy", active_new)

    if e.trigger is Trigger.HELPER:
        if _is_unknown(e.current):
            return none("helper unavailable")
        if not e.light_on:
            return none("no light on")
        night = e.current == "on"
        return Outcome(
            "on", "night mode on" if night else "night mode off", active_new
        )

    if e.active:
        return none("occupancy active")
    return Outcome(
        "off", "failsafe off (contact without occupancy)", active_new
    )


def is_dark(
    sun: str | None,
    lux: str | None,
    threshold: float | None,
    lux_configured: bool,
) -> bool:
    """Sun below the horizon OR illuminance below the threshold."""
    if sun == "below_horizon":
        return True
    if lux_configured and threshold is not None and lux is not None:
        try:
            return float(lux) < threshold
        except ValueError:
            return False
    return False


def compute_setpoint(settings: Settings, helper_state: str | None) -> Setpoint:
    """Computes brightness, OnLevel and color temperature."""
    pct = 100
    kelvin: int | None = None
    night = False
    if settings.minimal_helper is not None:
        if helper_state == "on":
            night = True
            pct = settings.minimal_brightness
            kelvin = settings.minimal_color_temperature
        else:
            kelvin = settings.color_temperature
    brightness = min(255, max(1, round(pct * 255 / 100)))
    onlevel = min(254, max(1, round(brightness / 255 * 254)))
    return Setpoint(pct, brightness, onlevel, kelvin, night)


def build_light_data(
    item: Setpoint, with_parameters: bool, fade_time: float
) -> dict[str, Any]:
    """Builds the data for light.turn_on (path A/C or B)."""
    data: dict[str, Any] = {}
    if with_parameters:
        data["brightness"] = item.brightness
        data["transition"] = max(0.1, fade_time)
    if item.color_temperature is not None:
        data["color_temp_kelvin"] = item.color_temperature
    return data


def build_fade_out_data(fade_time: float) -> dict[str, Any]:
    """Builds the emulated fade-out step used without device settings."""
    return {"brightness": 1, "transition": max(0.1, fade_time)}


def supports_brightness(state: State) -> bool:
    """Whether the light accepts a brightness value."""
    modes = state.attributes.get(ATTR_SUPPORTED_COLOR_MODES) or ()
    return any(mode != "onoff" for mode in modes)


def verification_delay(fade_time: float) -> float:
    """Delay of the re-check in path B."""
    return max(VERIFICATION_MIN, fade_time + VERIFICATION_PADDING)
