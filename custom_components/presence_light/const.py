"""Constants of the Presence Light integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final

DOMAIN: Final = "presence_light"
SUBENTRY_ROOM: Final = "room"
SUN_ENTITY: Final = "sun.sun"

CONF_FADE_TIME: Final = "fade_time"
CONF_HOLD_TIME: Final = "hold_time"
CONF_LUX_THRESHOLD: Final = "lux_threshold"
CONF_MINIMAL_BRIGHTNESS: Final = "minimal_brightness"
CONF_COLOR_TEMPERATURE: Final = "color_temperature"
CONF_MINIMAL_COLOR_TEMPERATURE: Final = "minimal_color_temperature"
CONF_MODE: Final = "mode"
CONF_MINIMAL_HELPER: Final = "minimal_helper"
CONF_LUX_SENSOR: Final = "lux_sensor"
CONF_CONTACTS: Final = "contacts"
CONF_TRIGGER_ON_DARK: Final = "trigger_on_dark"
CONF_CONTACT_FAILSAFE_S: Final = "contact_failsafe_s"
CONF_CORRECT_DRIFT: Final = "correct_drift"
CONF_DRY_RUN: Final = "dry_run"

CONF_NAME: Final = "name"
CONF_PRESENCE: Final = "presence"
CONF_TARGET: Final = "target"
CONF_EXCLUDE: Final = "exclude"
CONF_MANUAL_ON_LEVEL: Final = "manual_on_level"
CONF_MANUAL_HOLD_TIME: Final = "manual_hold_time"
CONF_AUTOMATION_ENABLED: Final = "automation_enabled"
CONF_OVERRIDES: Final = "overrides"

# Switching behaviour, ordered from device-driven to command-only.
MODE_INHERIT: Final = "inherit"
MODE_DEVICE_FADE: Final = "device_fade"
MODE_PARAMETER_SYNC: Final = "parameter_sync"
MODE_CALLS_ONLY: Final = "calls_only"
MODES: Final = (MODE_DEVICE_FADE, MODE_PARAMETER_SYNC, MODE_CALLS_ONLY)
MODE_CHOICES: Final = (MODE_INHERIT, *MODES)

SETTING_KEYS: Final = (
    CONF_FADE_TIME,
    CONF_HOLD_TIME,
    CONF_LUX_THRESHOLD,
    CONF_MINIMAL_BRIGHTNESS,
    CONF_COLOR_TEMPERATURE,
    CONF_MINIMAL_COLOR_TEMPERATURE,
    CONF_MODE,
    CONF_MINIMAL_HELPER,
    CONF_LUX_SENSOR,
    CONF_CONTACTS,
    CONF_TRIGGER_ON_DARK,
    CONF_CONTACT_FAILSAFE_S,
    CONF_CORRECT_DRIFT,
    CONF_DRY_RUN,
)
BOOL_KEYS: Final = (
    CONF_TRIGGER_ON_DARK,
    CONF_CORRECT_DRIFT,
    CONF_DRY_RUN,
)
INT_KEYS: Final = (
    CONF_HOLD_TIME,
    CONF_MINIMAL_BRIGHTNESS,
    CONF_COLOR_TEMPERATURE,
    CONF_MINIMAL_COLOR_TEMPERATURE,
    CONF_CONTACT_FAILSAFE_S,
)
FLOAT_KEYS: Final = (CONF_FADE_TIME, CONF_LUX_THRESHOLD)
TUNABLE_KEYS: Final = frozenset(
    {CONF_FADE_TIME, CONF_HOLD_TIME, CONF_AUTOMATION_ENABLED, CONF_DRY_RUN}
)

DEFAULTS: Final[dict[str, Any]] = {
    CONF_FADE_TIME: 1.0,
    CONF_HOLD_TIME: 10,
    CONF_LUX_THRESHOLD: None,
    CONF_MINIMAL_BRIGHTNESS: 1,
    CONF_COLOR_TEMPERATURE: None,
    CONF_MINIMAL_COLOR_TEMPERATURE: 2200,
    CONF_MODE: MODE_PARAMETER_SYNC,
    CONF_TRIGGER_ON_DARK: False,
    CONF_CONTACT_FAILSAFE_S: 0,
    CONF_CORRECT_DRIFT: False,
    CONF_DRY_RUN: False,
}

LIGHT_TIMEOUT: Final = 10.0
NUMBER_TIMEOUT: Final = 15.0
PENDING_TIMEOUT: Final = timedelta(hours=24)
RETRY_THROTTLE: Final = 60.0
SYNC_DEBOUNCE: Final = 3.0
REBUILD_DELAY: Final = 1.0
VERIFICATION_MIN: Final = 1.2
VERIFICATION_PADDING: Final = 0.2
ONLEVEL_CACHE_S: Final = 10.0
LOG_SIZE: Final = 30

FADE_TOLERANCE: Final = 0.05
HOLD_TOLERANCE: Final = 0.5
ONLEVEL_TOLERANCE: Final = 0.5

LEVEL_CLUSTER: Final = 8
ATTR_ON_OFF_TRANSITION: Final = 16
ATTR_ON_LEVEL: Final = 17
ATTR_ON_TRANSITION: Final = 18
ATTR_OFF_TRANSITION: Final = 19
OCCUPANCY_CLUSTER: Final = 1030
ATTR_HOLD_TIME: Final = 3
