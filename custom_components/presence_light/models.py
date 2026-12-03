"""Data models of the Presence Light integration."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry

from .const import (
    CONF_AUTOMATION_ENABLED,
    CONF_COLOR_TEMPERATURE,
    CONF_CONTACT_FAILSAFE_S,
    CONF_CONTACTS,
    CONF_CORRECT_DRIFT,
    CONF_DRY_RUN,
    CONF_EXCLUDE,
    CONF_FADE_TIME,
    CONF_HOLD_TIME,
    CONF_LUX_SENSOR,
    CONF_LUX_THRESHOLD,
    CONF_MANUAL_HOLD_TIME,
    CONF_MANUAL_ON_LEVEL,
    CONF_MINIMAL_BRIGHTNESS,
    CONF_MINIMAL_COLOR_TEMPERATURE,
    CONF_MINIMAL_HELPER,
    CONF_MODE,
    CONF_PRESENCE,
    CONF_TARGET,
    CONF_TRIGGER_ON_DARK,
    DEFAULTS,
    MODE_CALLS_ONLY,
    MODE_DEVICE_FADE,
    MODES,
    PENDING_TIMEOUT,
    SETTING_KEYS,
)

if TYPE_CHECKING:
    from .room_manager import RoomManager


def _empty(value: Any) -> bool:
    return value is None or value == "" or (isinstance(value, (list, tuple)) and not value)


def _as_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _as_int(value: Any) -> int | None:
    return None if value is None else int(value)


def effective_mode(
    overrides: Mapping[str, Any], defaults: Mapping[str, Any]
) -> str:
    """Switching mode of a room, falling back to the global default."""
    for source in (overrides, defaults):
        value = source.get(CONF_MODE)
        if not _empty(value) and value in MODES:
            return str(value)
    return str(DEFAULTS[CONF_MODE])


@dataclass(frozen=True, slots=True)
class Settings:
    """Effective settings of a room (override or default)."""

    fade_time: float
    hold_time: int
    lux_threshold: float | None
    minimal_brightness: int
    color_temperature: int | None
    minimal_color_temperature: int
    mode: str
    minimal_helper: str | None
    lux_sensor: str | None
    contacts: tuple[str, ...]
    trigger_on_dark: bool
    contact_failsafe_s: int
    correct_drift: bool
    dry_run: bool

    @property
    def device_fade(self) -> bool:
        """The device fades and carries the brightness through its OnLevel."""
        return self.mode == MODE_DEVICE_FADE

    @property
    def writes_on_level(self) -> bool:
        """The OnLevel is written, because the mode manages device settings."""
        return self.mode != MODE_CALLS_ONLY


def resolve_settings(
    defaults: Mapping[str, Any], overrides: Mapping[str, Any]
) -> Settings:
    """Builds settings from override, global default and fallback."""

    def fetch(key: str) -> Any:
        for source in (overrides, defaults, DEFAULTS):
            value = source.get(key)
            if not _empty(value):
                return value
        return None

    return Settings(
        fade_time=max(0.1, float(fetch(CONF_FADE_TIME))),
        hold_time=int(fetch(CONF_HOLD_TIME)),
        lux_threshold=_as_float(fetch(CONF_LUX_THRESHOLD)),
        minimal_brightness=min(100, max(1, int(fetch(CONF_MINIMAL_BRIGHTNESS)))),
        color_temperature=_as_int(fetch(CONF_COLOR_TEMPERATURE)),
        minimal_color_temperature=int(fetch(CONF_MINIMAL_COLOR_TEMPERATURE)),
        mode=effective_mode(overrides, defaults),
        minimal_helper=fetch(CONF_MINIMAL_HELPER),
        lux_sensor=fetch(CONF_LUX_SENSOR),
        contacts=tuple(fetch(CONF_CONTACTS) or ()),
        trigger_on_dark=bool(fetch(CONF_TRIGGER_ON_DARK)),
        contact_failsafe_s=int(fetch(CONF_CONTACT_FAILSAFE_S) or 0),
        correct_drift=bool(fetch(CONF_CORRECT_DRIFT)),
        dry_run=bool(fetch(CONF_DRY_RUN)),
    )


class SettingSource(StrEnum):
    """Where an effective setting comes from."""

    ROOM = "room"
    GLOBAL = "global"
    BUILTIN = "builtin"
    UNSET = "unset"


def resolve_sources(
    defaults: Mapping[str, Any], overrides: Mapping[str, Any]
) -> dict[str, SettingSource]:
    """Source of every effective setting (mirrors resolve_settings)."""
    sources: dict[str, SettingSource] = {}
    for key in SETTING_KEYS:
        if key == CONF_MODE:
            continue
        if not _empty(overrides.get(key)):
            sources[key] = SettingSource.ROOM
        elif not _empty(defaults.get(key)):
            sources[key] = SettingSource.GLOBAL
        elif not _empty(DEFAULTS.get(key)):
            sources[key] = SettingSource.BUILTIN
        else:
            sources[key] = SettingSource.UNSET
    if not _empty(overrides.get(CONF_MODE)):
        sources[CONF_MODE] = SettingSource.ROOM
    elif not _empty(defaults.get(CONF_MODE)):
        sources[CONF_MODE] = SettingSource.GLOBAL
    else:
        sources[CONF_MODE] = SettingSource.BUILTIN
    return sources


def _normalized_target(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Normalizes a target, keeping the nested exclude block intact."""
    target: dict[str, Any] = {}
    for key, value in raw.items():
        if not value:
            continue
        if key == CONF_EXCLUDE:
            if nested := {k: list(v) for k, v in value.items() if v}:
                target[key] = nested
            continue
        target[key] = list(value)
    return target


@dataclass(frozen=True, slots=True)
class RoomConfig:
    """Raw configuration of a room taken from the subentry."""

    subentry_id: str
    name: str
    presence: str
    target: dict[str, Any]
    overrides: dict[str, Any]
    manual_on_level: tuple[str, ...]
    manual_hold_time: str | None
    automation_enabled: bool = True

    @classmethod
    def from_subentry(cls, sub: ConfigSubentry) -> RoomConfig:
        """Creates the configuration from a subentry."""
        data = sub.data
        target = _normalized_target(data.get(CONF_TARGET, {}))
        # Rooms created before 0.2 kept the excluded lights in a separate key.
        if legacy := [e for e in data.get(CONF_EXCLUDE, ()) if e]:
            target.setdefault(CONF_EXCLUDE, {})["entity_id"] = list(legacy)
        return cls(
            subentry_id=sub.subentry_id,
            name=sub.title,
            presence=data[CONF_PRESENCE],
            target=target,
            overrides={k: v for k, v in data.items() if k in SETTING_KEYS},
            manual_on_level=tuple(data.get(CONF_MANUAL_ON_LEVEL, ())),
            manual_hold_time=data.get(CONF_MANUAL_HOLD_TIME) or None,
            automation_enabled=bool(data.get(CONF_AUTOMATION_ENABLED, True)),
        )


@dataclass(slots=True)
class LightBinding:
    """Mapping of a light to its device attributes."""

    light: str
    device_id: str
    on_level: str | None = None
    transitions: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    matter: bool = False


@dataclass(slots=True)
class DeviceMapping:
    """Result of the device discovery for one room."""

    lights: list[LightBinding] = field(default_factory=list)
    hold_time: str | None = None
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Decision:
    """Decision log entry (replacement for automation traces)."""

    time: datetime
    trigger: str
    source: str
    previous: str | None
    current: str | None
    action: str
    reason: str
    branch: str = ""
    path: str = ""
    brightness_pct: int | None = None
    color_temperature: int | None = None
    on_level_written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    dry_run: bool = False

    def as_dict(self) -> dict[str, Any]:
        """Serializes the entry."""
        data = asdict(self)
        data["time"] = self.time.isoformat()
        return data


class StatusValue(StrEnum):
    """State of the status sensor."""

    READY = "ready"
    ON = "on"
    OFF = "off"


class SyncStatus(StrEnum):
    """Sync status of a device attribute."""

    IN_SYNC = "in_sync"
    PENDING = "pending"
    DRIFTED = "drifted"
    INCOMPLETE = "incomplete"
    UNREACHABLE = "unreachable"
    ERROR = "error"


SYNC_RANGE: tuple[SyncStatus, ...] = (
    SyncStatus.ERROR,
    SyncStatus.DRIFTED,
    SyncStatus.UNREACHABLE,
    SyncStatus.PENDING,
    SyncStatus.INCOMPLETE,
    SyncStatus.IN_SYNC,
)


class SyncKind(StrEnum):
    """Kind of a managed device attribute."""

    FADE = "fade"
    HOLD = "hold"


@dataclass(slots=True)
class SyncItem:
    """Target state of a number entity."""

    entity_id: str
    kind: SyncKind
    target_value: float
    tolerance: float
    status: SyncStatus = SyncStatus.DRIFTED
    write_requested: bool = False
    # True once a set_value call returned successfully. Distinguishes "the device
    # was asked and answered differently" from "the device was never reached".
    delivered: bool = False
    since: datetime | None = None
    actual: float | None = None
    message: str | None = "not checked yet"


def effective_status(item: SyncItem, now: datetime) -> SyncStatus:
    """Applies the pending timeout."""
    if (
        item.status is SyncStatus.PENDING
        and item.since is not None
        and now - item.since > PENDING_TIMEOUT
    ):
        return SyncStatus.ERROR
    return item.status


@dataclass(slots=True)
class RuntimeData:
    """Runtime data of the config entry."""

    manager: dict[str, RoomManager]
    signature: str


type PresenceLightConfigEntry = ConfigEntry[RuntimeData]
