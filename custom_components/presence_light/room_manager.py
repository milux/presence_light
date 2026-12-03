"""Runtime management of a single room."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
)
from homeassistant.helpers import (
    device_registry as dr,
)
from homeassistant.helpers import (
    entity_registry as er,
)
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    FADE_TOLERANCE,
    HOLD_TOLERANCE,
    LIGHT_TIMEOUT,
    LOG_SIZE,
    MODE_CALLS_ONLY,
    MODE_DEVICE_FADE,
    MODE_PARAMETER_SYNC,
    NUMBER_TIMEOUT,
    ONLEVEL_CACHE_S,
    ONLEVEL_TOLERANCE,
    REBUILD_DELAY,
    RETRY_THROTTLE,
    SUN_ENTITY,
    SYNC_DEBOUNCE,
    VERIFICATION_PADDING,
)
from .devices import WriteStatus, as_number, clamp, write_number
from .discovery import build_mapping
from .logic import (
    DecisionInput,
    Setpoint,
    Trigger,
    build_fade_out_data,
    build_light_data,
    compute_setpoint,
    decide,
    is_dark,
    supports_brightness,
    verification_delay,
)
from .models import (
    SYNC_RANGE,
    Decision,
    DeviceMapping,
    LightBinding,
    RoomConfig,
    Settings,
    SettingSource,
    StatusValue,
    SyncItem,
    SyncKind,
    SyncStatus,
    effective_status,
    resolve_settings,
    resolve_sources,
)

if TYPE_CHECKING:
    from .models import PresenceLightConfigEntry

_LOGGER = logging.getLogger(__name__)

SleepFunc = Callable[[float], Awaitable[None]]


class RoomManager:
    """Holds listeners, run task, decision log and sync state of one room."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PresenceLightConfigEntry,
        subentry: ConfigSubentry,
        *,
        sleep: SleepFunc = asyncio.sleep,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.subentry_id = subentry.subentry_id
        self.config = RoomConfig.from_subentry(subentry)
        self.settings: Settings = resolve_settings(entry.options, self.config.overrides)
        self._sleep = sleep
        self._mapping: DeviceMapping | None = None
        self._sync: dict[str, SyncItem] = {}
        self._sync_unsub: CALLBACK_TYPE | None = None
        self._history: deque[Decision] = deque(maxlen=LOG_SIZE)
        self._last_action: Decision | None = None
        self._active = False
        self._dark_before = False
        self._tasks: set[asyncio.Task[None]] = set()
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._debounce: dict[SyncKind, CALLBACK_TYPE] = {}
        self._retry_unsub: CALLBACK_TYPE | None = None
        self._last_retry = float("-inf")
        self._failsafe_unsub: CALLBACK_TYPE | None = None
        self._helper_unsub: CALLBACK_TYPE | None = None
        self._rebuild_unsub: CALLBACK_TYPE | None = None
        self._on_level_sent: dict[str, tuple[int, float]] = {}

    @property
    def title(self) -> str:
        """Name of the room."""
        return self.config.name

    @property
    def setting_sources(self) -> dict[str, SettingSource]:
        """Origin of every effective setting (room, global or built-in)."""
        return resolve_sources(self.entry.options, self.config.overrides)

    @property
    def mapping(self) -> DeviceMapping:
        """Current device mapping (lazy, rebuilt on registry changes)."""
        if self._mapping is None:
            self._mapping = build_mapping(self.hass, self.config)
            self._build_targets(self._mapping)
            self._subscribe_targets()
        return self._mapping

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Registers an entity listener."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def async_start(self) -> None:
        """Starts listeners and the initial check."""
        c = self.config
        s = self.settings
        self._unsubs.append(
            async_track_state_change_event(
                self.hass, [c.presence], self._presence_changed
            )
        )
        if s.contacts:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, list(s.contacts), self._contact_changed
                )
            )
        if s.trigger_on_dark:
            ids = [SUN_ENTITY]
            if s.lux_sensor:
                ids.append(s.lux_sensor)
            self._unsubs.append(
                async_track_state_change_event(self.hass, ids, self._dark_changed)
            )
        self._subscribe_helper()
        for event in (
            er.EVENT_ENTITY_REGISTRY_UPDATED,
            dr.EVENT_DEVICE_REGISTRY_UPDATED,
            ar.EVENT_AREA_REGISTRY_UPDATED,
        ):
            self._unsubs.append(
                self.hass.bus.async_listen(event, self._registry_changed)
            )
        presence = self.hass.states.get(c.presence)
        self._active = presence is not None and presence.state == STATE_ON
        self._dark_before = self._dark()
        self._unsubs.append(async_at_started(self.hass, self._started))

    @callback
    def _subscribe_helper(self) -> None:
        """Listens to the night mode helper (may change without a reload)."""
        if self._helper_unsub is not None:
            self._helper_unsub()
            self._helper_unsub = None
        helper = self.settings.minimal_helper
        if helper:
            self._helper_unsub = async_track_state_change_event(
                self.hass, [helper], self._helper_changed
            )

    @callback
    def _started(self, _hass: HomeAssistant) -> None:
        _ = self.mapping
        self._arm_failsafe_on_start()
        self.entry.async_create_background_task(
            self.hass,
            self.async_sync(write=self.settings.correct_drift),
            f"{DOMAIN}_{self.subentry_id}_start",
        )

    @callback
    def _arm_failsafe_on_start(self) -> None:
        """Arms the failsafe when a contact is already open after a restart."""
        s = self.settings
        if s.contact_failsafe_s <= 0 or not s.contacts or self._active:
            return
        presence = self.hass.states.get(self.config.presence)
        if presence is not None and presence.state == STATE_ON:
            return
        if not self._on_lights():
            return
        if any(
            (state := self.hass.states.get(contact)) is not None
            and state.state == STATE_ON
            for contact in s.contacts
        ):
            self._start_failsafe()

    @callback
    def stop(self) -> None:
        """Stops all listeners, timers and the run task."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._sync_unsub:
            self._sync_unsub()
            self._sync_unsub = None
        for unsub in self._debounce.values():
            unsub()
        self._debounce.clear()
        for name in ("_retry_unsub", "_failsafe_unsub", "_helper_unsub", "_rebuild_unsub"):
            unsub = getattr(self, name)
            if unsub:
                unsub()
                setattr(self, name, None)
        for task in list(self._tasks):
            task.cancel()

    @callback
    def apply_config(self, subentry: ConfigSubentry) -> None:
        """Applies non-structural changes live."""
        previous = self.settings
        self.config = RoomConfig.from_subentry(subentry)
        self.settings = resolve_settings(self.entry.options, self.config.overrides)
        if self.settings.fade_time != previous.fade_time:
            self._set_target(SyncKind.FADE, self.settings.fade_time)
            self._schedule_sync(SyncKind.FADE)
        if self.settings.hold_time != previous.hold_time:
            self._set_target(SyncKind.HOLD, float(self.settings.hold_time))
            self._schedule_sync(SyncKind.HOLD)
        if self.settings.minimal_helper != previous.minimal_helper:
            self._subscribe_helper()
        if not self.config.automation_enabled:
            self._cancel()
        self._notify()

    @callback
    def async_set_override(self, key: str, value: Any) -> None:
        """Stores a value in the subentry (persistent)."""
        sub = self.entry.subentries[self.subentry_id]
        data = dict(sub.data)
        data[key] = value
        self.hass.config_entries.async_update_subentry(self.entry, sub, data=data)

    async def async_rediscover(self) -> None:
        """Rebuilds the mapping and resyncs devices."""
        self._mapping = None
        _ = self.mapping
        await self.async_sync(write=True)
        self._notify()

    @callback
    def _cancel(self) -> None:
        self._stop_failsafe()
        for task in self._tasks:
            task.cancel()

    def _dark(self) -> bool:
        s = self.settings
        sun = self.hass.states.get(SUN_ENTITY)
        lux = self.hass.states.get(s.lux_sensor) if s.lux_sensor else None
        return is_dark(
            sun.state if sun else None,
            lux.state if lux else None,
            s.lux_threshold,
            s.lux_sensor is not None,
        )

    def _on_lights(self) -> list[str]:
        """Mapped lights that are currently on."""
        return [
            binding.light
            for binding in self.mapping.lights
            if (state := self.hass.states.get(binding.light)) is not None
            and state.state == STATE_ON
        ]

    def _light_on(self) -> bool:
        return bool(self._on_lights())

    @callback
    def _presence_changed(self, event: Event[EventStateChangedData]) -> None:
        previous, current = event.data["old_state"], event.data["new_state"]
        previous_s = previous.state if previous else None
        current_s = current.state if current else None
        if previous_s == current_s:
            return
        self._handle(Trigger.PRESENCE, event.data["entity_id"], previous_s, current_s)
        if any(z.write_requested for z in self._sync.values()):
            self._schedule_retry()

    @callback
    def _contact_changed(self, event: Event[EventStateChangedData]) -> None:
        previous, current = event.data["old_state"], event.data["new_state"]
        previous_s = previous.state if previous else None
        current_s = current.state if current else None
        if previous_s == current_s:
            return
        self._handle(Trigger.CONTACT, event.data["entity_id"], previous_s, current_s)

    @callback
    def _helper_changed(self, event: Event[EventStateChangedData]) -> None:
        previous, current = event.data["old_state"], event.data["new_state"]
        previous_s = previous.state if previous else None
        current_s = current.state if current else None
        if previous_s == current_s:
            return
        self._handle(Trigger.HELPER, event.data["entity_id"], previous_s, current_s)

    @callback
    def _dark_changed(self, event: Event[EventStateChangedData]) -> None:
        now = self._dark()
        before = self._dark_before
        self._dark_before = now
        if now and not before:
            self._handle(Trigger.DARK, event.data["entity_id"], None, "dark")

    @callback
    def _handle(
        self, trigger: Trigger, source: str, previous: str | None, current: str | None
    ) -> None:
        presence = self.hass.states.get(self.config.presence)
        on_lights = self._on_lights()
        outcome = decide(
            DecisionInput(
                trigger=trigger,
                previous=previous,
                current=current,
                active=self._active,
                automation_enabled=self.config.automation_enabled,
                dark=self._dark(),
                light_on=bool(on_lights),
                presence_state=presence.state if presence else None,
            )
        )
        if trigger is Trigger.PRESENCE:
            self._active = outcome.active_new
        entry = Decision(
            time=dt_util.utcnow(),
            trigger=trigger.value,
            source=source,
            previous=previous,
            current=current,
            action=outcome.action,
            reason=outcome.reason,
            dry_run=self.settings.dry_run,
        )
        self._history.append(entry)
        if trigger is Trigger.PRESENCE and current == STATE_ON:
            self._stop_failsafe()
        if outcome.action == "off":
            self._stop_failsafe()
        if outcome.action == "none":
            self._notify()
            return
        if (
            trigger is Trigger.CONTACT
            and outcome.action == "on"
            and self.settings.contact_failsafe_s > 0
            and not self._active
        ):
            self._start_failsafe()
        self._start_run(
            entry, apply_only=on_lights if trigger is Trigger.HELPER else None
        )

    @callback
    def _start_run(
        self, entry: Decision, *, apply_only: list[str] | None = None
    ) -> None:
        previous_tasks = {task for task in self._tasks if not task.done()}
        for task in previous_tasks:
            task.cancel()

        async def run() -> None:
            if previous_tasks:
                await asyncio.wait(previous_tasks)
            self._last_action = entry
            try:
                if entry.action == "on":
                    if apply_only is None:
                        await self._run_on(entry)
                    else:
                        await self._run_apply(entry, apply_only)
                else:
                    await self._run_off(entry)
            except asyncio.CancelledError:
                entry.notes.append("cancelled by a new trigger")
                raise
            finally:
                self._notify()

        task = self.entry.async_create_background_task(
            self.hass, run(), f"{DOMAIN}_{self.subentry_id}_run"
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        self._notify()

    @callback
    def _start_failsafe(self) -> None:
        self._stop_failsafe()

        @callback
        def due(_now: Any) -> None:
            self._failsafe_unsub = None
            self._handle(Trigger.FAILSAFE, "timer", None, None)

        self._failsafe_unsub = async_call_later(
            self.hass, self.settings.contact_failsafe_s, due
        )

    @callback
    def _stop_failsafe(self) -> None:
        if self._failsafe_unsub is not None:
            self._failsafe_unsub()
            self._failsafe_unsub = None

    def _still_wanted(self, entry: Decision) -> bool:
        return self.config.automation_enabled and (
            entry.trigger in (Trigger.CONTACT.value, Trigger.HELPER.value)
            or self._active
        )

    def _prepare_on(
        self, entry: Decision, *, running: bool = False
    ) -> tuple[Setpoint, DeviceMapping]:
        """Fills a decision with branch, path and targets, then logs it."""
        s = self.settings
        helper = self.hass.states.get(s.minimal_helper) if s.minimal_helper else None
        item = compute_setpoint(s, helper.state if helper else None)
        mapping = self.mapping
        entry.branch = "night" if item.night else "day"
        # A light that is already on ignores the OnLevel, so the level has to be
        # part of the command (path A) no matter how switching on works.
        entry.path = (
            "A"
            if running or s.mode == MODE_PARAMETER_SYNC
            else "B"
            if s.mode == MODE_DEVICE_FADE
            else "C"
        )
        entry.brightness_pct = item.brightness_pct
        entry.color_temperature = item.color_temperature
        entry.skipped = list(mapping.skipped)
        entry.dry_run = s.dry_run
        self._log_decision(entry)
        return item, mapping

    async def _run_on(self, entry: Decision) -> None:
        s = self.settings
        item, mapping = self._prepare_on(entry)
        lights = [b.light for b in mapping.lights]
        if not lights:
            entry.errors.append("no switchable lights mapped")
            return
        if s.dry_run:
            entry.notes.append("dry run: no service calls")
            return
        # Device fade sends no brightness, so the device's OnLevel is the only
        # way to set it - it has to be written. The syncing mode writes it as
        # well, so wall switches and other actors turn on at the same level.
        if s.writes_on_level:
            await self._write_on_level(mapping.lights, item.onlevel, entry)
        data = build_light_data(item, not s.device_fade, s.fade_time)
        await self._parallel(
            entry, [(light, self._light_call("turn_on", light, data)) for light in lights]
        )
        if s.device_fade:
            await self._sleep(verification_delay(s.fade_time))
            await self._recheck(entry, lights, data)

    async def _run_apply(self, entry: Decision, lights: list[str]) -> None:
        """Applies the current setpoint to lights that are already on."""
        s = self.settings
        item, mapping = self._prepare_on(entry, running=True)
        if s.dry_run:
            entry.notes.append("dry run: no service calls")
            return
        entry.notes.append("applied to lights already on: " + ", ".join(lights))
        if s.writes_on_level:
            bindings = [b for b in mapping.lights if b.light in lights]
            await self._write_on_level(bindings, item.onlevel, entry)
        data = build_light_data(item, True, s.fade_time)
        await self._parallel(
            entry, [(light, self._light_call("turn_on", light, data)) for light in lights]
        )

    async def _run_off(self, entry: Decision) -> None:
        s = self.settings
        entry.dry_run = s.dry_run
        entry.path = (
            "B"
            if s.mode == MODE_DEVICE_FADE
            else "C"
            if s.mode == MODE_CALLS_ONLY
            else "A"
        )
        self._log_decision(entry)
        lights = [b.light for b in self.mapping.lights]
        if not lights:
            entry.errors.append("no switchable lights mapped")
            return
        if s.dry_run:
            entry.notes.append("dry run: no service calls")
            return
        if s.mode == MODE_CALLS_ONLY:
            await self._run_off_emulated(entry, lights)
            return
        await self._parallel(
            entry, [(light, self._light_call("turn_off", light, {})) for light in lights]
        )

    async def _run_off_emulated(self, entry: Decision, lights: list[str]) -> None:
        """Fades running lights to the lowest level before switching them off.

        Only used without device settings: the native off-transition is not
        managed, so the ramp is sent as a command parameter instead.
        """
        fade_time = self.settings.fade_time
        ramps: list[str] = []
        for light in lights:
            state = self.hass.states.get(light)
            if state is None or state.state != STATE_ON:
                continue
            if fade_time > 0 and supports_brightness(state):
                ramps.append(light)
        off = [(light, self._light_call("turn_off", light, {})) for light in lights]
        if not ramps:
            await self._parallel(entry, off)
            return
        data = build_fade_out_data(fade_time)
        try:
            await self._parallel(
                entry,
                [(light, self._light_call("turn_on", light, data)) for light in ramps],
            )
            entry.notes.append("fade-out emulated: " + ", ".join(ramps))
            await self._sleep(fade_time + VERIFICATION_PADDING)
        finally:
            # A cancelled run must not leave a light at the ramp level.
            await self._parallel(entry, off)

    async def _recheck(
        self, entry: Decision, lights: list[str], data: dict[str, Any]
    ) -> None:
        if not self._still_wanted(entry):
            entry.notes.append("re-check skipped: switching on no longer wanted")
            return
        off = [
            light
            for light in lights
            if (state := self.hass.states.get(light)) is not None
            and state.state == STATE_OFF
        ]
        if not off:
            entry.notes.append("re-check: all lights on")
            return
        entry.notes.append("re-check: switched on again: " + ", ".join(off))
        await self._parallel(
            entry, [(light, self._light_call("turn_on", light, data)) for light in off]
        )

    async def _write_on_level(
        self, bindings: Iterable[LightBinding], target_value: int, entry: Decision
    ) -> None:
        tasks: list[tuple[str, Coroutine[Any, Any, None]]] = []
        for binding in bindings:
            if binding.on_level is None:
                entry.skipped.append(f"{binding.light}: no OnLevel mapped")
                continue
            tasks.append(
                (binding.on_level, self._on_level_for(binding.on_level, target_value, entry))
            )
        await self._parallel(entry, tasks)

    async def _on_level_for(self, entity_id: str, target_value: int, entry: Decision) -> None:
        last = self._on_level_sent.get(entity_id)
        if (
            last is not None
            and last[0] == target_value
            and time.monotonic() - last[1] < ONLEVEL_CACHE_S
        ):
            return
        result = await write_number(
            self.hass,
            entity_id,
            float(target_value),
            tolerance=ONLEVEL_TOLERANCE,
            timeout=NUMBER_TIMEOUT,
        )
        match result.status:
            case WriteStatus.WRITTEN:
                entry.on_level_written.append(entity_id)
                self._on_level_sent[entity_id] = (target_value, time.monotonic())
            case WriteStatus.UNCHANGED:
                pass
            case WriteStatus.UNREACHABLE:
                entry.skipped.append(f"{entity_id}: unreachable")
            case _:
                entry.errors.append(
                    f"{entity_id}: OnLevel {result.status.value} {result.message or ''}".strip()
                )

    async def _light_call(
        self, service: str, entity_id: str, data: dict[str, Any]
    ) -> None:
        async with asyncio.timeout(LIGHT_TIMEOUT):
            await self.hass.services.async_call(
                "light",
                service,
                {"entity_id": entity_id, **data},
                blocking=True,
            )

    async def _parallel(
        self,
        entry: Decision,
        tasks: list[tuple[str, Coroutine[Any, Any, None]]],
    ) -> None:
        async def guarded(name: str, coro: Coroutine[Any, Any, None]) -> None:
            try:
                await coro
            except TimeoutError:
                entry.errors.append(f"{name}: timeout")
            except HomeAssistantError as err:
                entry.errors.append(f"{name}: {err}")
            except Exception as err:
                _LOGGER.exception("unexpected error in %s", name)
                entry.errors.append(f"{name}: {err!r}")

        async with asyncio.TaskGroup() as group:
            for name, coro in tasks:
                group.create_task(guarded(name, coro))
        if entry.errors:
            _LOGGER.warning("Room %s: errors: %s", self.title, "; ".join(entry.errors))

    def _status_entity_id(self) -> str | None:
        return er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{self.subentry_id}_status"
        )

    def _log_decision(self, entry: Decision) -> None:
        if not self.hass.services.has_service("logbook", "log"):
            return
        text = ("Light on" if entry.action == "on" else "Light off") + f": {entry.reason}"
        if entry.dry_run:
            text = f"(dry run) {text}"
        data: dict[str, Any] = {
            "name": f"Presence Light {self.title}",
            "message": text,
            "domain": DOMAIN,
        }
        status_id = self._status_entity_id()
        if status_id:
            data["entity_id"] = status_id
        self.entry.async_create_background_task(
            self.hass,
            self.hass.services.async_call("logbook", "log", data, blocking=False),
            f"{DOMAIN}_{self.subentry_id}_logbook",
        )

    @callback
    def _registry_changed(self, _event: Event[Any]) -> None:
        self._mapping = None
        if self._rebuild_unsub is not None:
            return

        @callback
        def current(_now: Any) -> None:
            self._rebuild_unsub = None
            _ = self.mapping
            self._notify()

        self._rebuild_unsub = async_call_later(
            self.hass, REBUILD_DELAY, current
        )

    def _build_targets(self, mapping: DeviceMapping) -> None:
        previous_items = self._sync
        current: dict[str, SyncItem] = {}

        def item(entity_id: str, kind: SyncKind, target_value: float, tolerance: float) -> None:
            existing = previous_items.get(entity_id)
            if existing is not None and existing.kind is kind:
                current[entity_id] = existing
            else:
                current[entity_id] = SyncItem(entity_id, kind, target_value, tolerance)

        if self.settings.mode != MODE_CALLS_ONLY:
            for binding in mapping.lights:
                for entity_id in binding.transitions.values():
                    item(
                        entity_id,
                        SyncKind.FADE,
                        self.settings.fade_time,
                        FADE_TOLERANCE,
                    )
        if mapping.hold_time:
            item(
                mapping.hold_time,
                SyncKind.HOLD,
                float(self.settings.hold_time),
                HOLD_TOLERANCE,
            )
        self._sync = current

    def _subscribe_targets(self) -> None:
        if self._sync_unsub is not None:
            self._sync_unsub()
            self._sync_unsub = None
        if self._sync:
            self._sync_unsub = async_track_state_change_event(
                self.hass, list(self._sync), self._sync_state
            )

    def _set_target(self, kind: SyncKind, target_value: float) -> None:
        _ = self.mapping
        for item in self._sync.values():
            if item.kind is kind:
                item.target_value = target_value
                item.write_requested = True
                item.delivered = False

    @callback
    def _schedule_sync(self, kind: SyncKind) -> None:
        previous = self._debounce.pop(kind, None)
        if previous is not None:
            previous()

        @callback
        def due(_now: Any) -> None:
            self._debounce.pop(kind, None)
            self.entry.async_create_background_task(
                self.hass,
                self.async_sync(kind, write=True),
                f"{DOMAIN}_{self.subentry_id}_sync_{kind.value}",
            )

        self._debounce[kind] = async_call_later(self.hass, SYNC_DEBOUNCE, due)

    @callback
    def _schedule_retry(self) -> None:
        if self._retry_unsub is not None:
            return
        rest = max(0.0, RETRY_THROTTLE - (time.monotonic() - self._last_retry))

        @callback
        def due(_now: Any) -> None:
            self._retry_unsub = None
            self._last_retry = time.monotonic()
            self.entry.async_create_background_task(
                self.hass,
                self.async_sync(write=True, only_pending=True),
                f"{DOMAIN}_{self.subentry_id}_retry",
            )

        self._retry_unsub = async_call_later(self.hass, rest + 0.5, due)

    @callback
    def _sync_state(self, event: Event[EventStateChangedData]) -> None:
        item = self._sync.get(event.data["entity_id"])
        current = event.data["new_state"]
        if item is None or current is None:
            return
        was = item.status
        if current.state == STATE_UNAVAILABLE:
            if was is not SyncStatus.PENDING:
                item.status = SyncStatus.UNREACHABLE
                item.message = "entity not available"
            if item.write_requested:
                self._schedule_retry()
            self._notify()
            return
        actual = as_number(current.state)
        item.actual = actual
        if actual is None:
            self._notify()
            return
        target_value, _ = clamp(item.target_value, current.attributes)
        if abs(actual - target_value) <= item.tolerance:
            item.status = SyncStatus.IN_SYNC
            item.write_requested = False
            item.delivered = False
            item.since = None
            item.message = None
        else:
            self._note_drift(item, actual, target_value)
            if item.write_requested or self.settings.correct_drift:
                self._schedule_retry()
        self._notify()

    @callback
    def _note_drift(
        self, item: SyncItem, actual: float | None, target_value: float
    ) -> None:
        """Records a device value that deviates from the target.

        If the device reports a different value after a delivered write, it took
        the call but kept (or clamped to) something else. The request is then no
        longer pending, and retrying would override a manual change even with
        correct_drift off.
        """
        stale_request = item.write_requested and item.delivered
        if stale_request:
            item.write_requested = False
            item.delivered = False
            item.since = None
        if stale_request or item.status not in (SyncStatus.PENDING, SyncStatus.ERROR):
            item.status = SyncStatus.DRIFTED
        shown = f"{actual:g}" if actual is not None else "unknown"
        item.message = f"device reports {shown}, target {target_value:g}"

    async def async_sync(
        self,
        kind: SyncKind | None = None,
        *,
        write: bool = True,
        only_pending: bool = False,
    ) -> None:
        """Syncs device attributes to their target values (idempotent)."""
        _ = self.mapping
        selection = [z for z in self._sync.values() if kind is None or z.kind is kind]
        if only_pending:
            selection = [
                z
                for z in selection
                if z.write_requested
                or (self.settings.correct_drift and z.status is SyncStatus.DRIFTED)
            ]
        async with asyncio.TaskGroup() as group:
            for item in selection:
                group.create_task(self._sync_for(item, write))
        self._notify()

    async def _sync_for(self, item: SyncItem, write: bool) -> None:
        try:
            await self._sync_for_unsafe(item, write)
        except Exception as err:
            _LOGGER.exception("sync of %s failed", item.entity_id)
            item.status = SyncStatus.ERROR
            item.message = repr(err)

    async def _sync_for_unsafe(self, item: SyncItem, write: bool) -> None:
        state = self.hass.states.get(item.entity_id)
        if state is None or state.state == STATE_UNAVAILABLE:
            if write:
                # An explicit request stays open until the device can take it.
                item.write_requested = True
                item.delivered = False
                self._schedule_retry()
            item.status = SyncStatus.UNREACHABLE
            item.message = "entity not available"
            return
        target_value, _ = clamp(item.target_value, state.attributes)
        actual = as_number(state.state)
        item.actual = actual
        if actual is not None and abs(actual - target_value) <= item.tolerance:
            item.status = SyncStatus.IN_SYNC
            item.write_requested = False
            item.delivered = False
            item.since = None
            item.message = None
            return
        if not write:
            self._note_drift(item, actual, target_value)
            return
        item.write_requested = True
        item.delivered = False
        if item.since is None:
            item.since = dt_util.utcnow()
        result = await write_number(
            self.hass,
            item.entity_id,
            item.target_value,
            tolerance=item.tolerance,
            timeout=NUMBER_TIMEOUT,
        )
        match result.status:
            case WriteStatus.WRITTEN | WriteStatus.UNCHANGED:
                item.delivered = True
                current = self.hass.states.get(item.entity_id)
                actual_new = as_number(current.state) if current else None
                item.actual = actual_new
                if actual_new is not None and abs(actual_new - result.target_value) <= item.tolerance:
                    item.status = SyncStatus.IN_SYNC
                    item.write_requested = False
                    item.delivered = False
                    item.since = None
                    item.message = result.message
                else:
                    item.status = SyncStatus.PENDING
                    item.message = "written, waiting for the device to confirm" + (
                        f"; {result.message}" if result.message else ""
                    )
            case WriteStatus.UNREACHABLE:
                item.status = SyncStatus.UNREACHABLE
                item.message = result.message
            case WriteStatus.TIMEOUT:
                item.status = SyncStatus.PENDING
                item.message = "timeout, retrying on next wake up"
            case _:
                item.status = SyncStatus.ERROR
                item.message = result.message

    def _incomplete(self) -> bool:
        z = self.mapping
        s = self.settings
        if not z.lights or z.hold_time is None:
            return True
        if s.mode == MODE_CALLS_ONLY:
            return False
        # Transitions only exist for Matter lights; other platforms keep their
        # own ramp and are not a gap.
        if any(b.matter and not b.transitions for b in z.lights):
            return True
        return s.device_fade and any(b.on_level is None for b in z.lights)

    def sync_status(self) -> SyncStatus:
        """Aggregated sync status."""
        incomplete = self._incomplete()
        now = dt_util.utcnow()
        statuses = {effective_status(z, now) for z in self._sync.values()}
        if incomplete:
            statuses.add(SyncStatus.INCOMPLETE)
        for status in SYNC_RANGE:
            if status in statuses:
                return status
        return SyncStatus.IN_SYNC

    def targets_report(self) -> list[dict[str, Any]]:
        """Compact list of sync targets."""
        _ = self.mapping
        now = dt_util.utcnow()
        return [
            {
                "entity_id": z.entity_id,
                "kind": z.kind.value,
                "target_value": z.target_value,
                "actual": z.actual,
                "status": effective_status(z, now).value,
                "message": z.message,
            }
            for z in self._sync.values()
        ]

    def hold_info(self) -> dict[str, Any]:
        """Status of the hold time mapping."""
        _ = self.mapping
        for item in self._sync.values():
            if item.kind is SyncKind.HOLD:
                return {
                    "entity_id": item.entity_id,
                    "status": effective_status(item, dt_util.utcnow()).value,
                    "actual": item.actual,
                    "target_value": item.target_value,
                    "message": item.message,
                }
        return {"entity_id": None, "status": "not mapped"}

    def fade_info(self) -> dict[str, Any]:
        """Status of the transition time attributes."""
        _ = self.mapping
        targets = [z for z in self._sync.values() if z.kind is SyncKind.FADE]
        now = dt_util.utcnow()
        return {
            "attribute": len(targets),
            "in_sync": sum(
                effective_status(z, now) is SyncStatus.IN_SYNC for z in targets
            ),
            "affects": "on+off",
        }

    def hold_limits(self) -> tuple[float, float]:
        """Minimum and maximum of the mapped hold time entity."""
        entity_id = self.mapping.hold_time
        state = self.hass.states.get(entity_id) if entity_id else None
        minimum = as_number(state.attributes.get("min")) if state else None
        maximum = as_number(state.attributes.get("max")) if state else None
        return (
            minimum if minimum is not None else 1.0,
            maximum if maximum is not None else 65534.0,
        )

    def status_value(self) -> StatusValue:
        """State of the status sensor."""
        if self._last_action is None:
            return StatusValue.READY
        return StatusValue(self._last_action.action)

    def status_attribute(self) -> dict[str, Any]:
        """Compact attributes of the status sensor."""
        last = self._history[-1] if self._history else None
        action = self._last_action
        data: dict[str, Any] = {
            "occupied": self._active,
            "automation_enabled": self.config.automation_enabled,
            "dry_run": self.settings.dry_run,
        }
        if last is not None:
            data.update(
                last_trigger=last.trigger,
                last_source=last.source,
                last_time=dt_util.as_local(last.time).isoformat(),
                last_decision=last.action,
                reason=last.reason,
            )
        if action is not None:
            data.update(
                branch=action.branch,
                path=action.path,
                brightness_pct=action.brightness_pct,
                color_temperature=action.color_temperature,
                on_level_written=action.on_level_written,
                errors=action.errors[-5:],
                notes=action.notes[-5:],
            )
        return data

    def _conflicts(self) -> list[str]:
        runtime = getattr(self.entry, "runtime_data", None)
        hold = self.mapping.hold_time
        if runtime is None or hold is None:
            return []
        return [
            m.title
            for m in runtime.manager.values()
            if m is not self and m.mapping.hold_time == hold
        ]

    def explanation(self) -> dict[str, Any]:
        """Full explanation for diagnostics and the action."""
        z = self.mapping
        return {
            "room": self.title,
            "occupied": self._active,
            "automation_enabled": self.config.automation_enabled,
            "settings": asdict(self.settings),
            "setting_sources": {
                key: source.value for key, source in self.setting_sources.items()
            },
            "configuration": {
                "presence": self.config.presence,
                "target": self.config.target,
                "manual_on_level": list(self.config.manual_on_level),
                "manual_hold_time": self.config.manual_hold_time,
            },
            "mapping": {
                "lights": [asdict(b) for b in z.lights],
                "hold_time": z.hold_time,
                "skipped": z.skipped,
                "notes": z.notes,
                "hold_time_conflicts": self._conflicts(),
            },
            "sync": {
                "status": self.sync_status().value,
                "targets": self.targets_report(),
            },
            "history": [d.as_dict() for d in self._history],
        }
