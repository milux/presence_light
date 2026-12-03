"""Config flow with defaults, options flow and room subentries."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TargetSelector,
    TextSelector,
)
from homeassistant.helpers.translation import async_get_translations

from .const import (
    BOOL_KEYS,
    CONF_AUTOMATION_ENABLED,
    CONF_COLOR_TEMPERATURE,
    CONF_CONTACT_FAILSAFE_S,
    CONF_CONTACTS,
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
    CONF_NAME,
    CONF_OVERRIDES,
    CONF_PRESENCE,
    CONF_TARGET,
    DEFAULTS,
    DOMAIN,
    FLOAT_KEYS,
    INT_KEYS,
    MODE_CHOICES,
    MODE_INHERIT,
    MODES,
    SETTING_KEYS,
    SUBENTRY_ROOM,
)
from .discovery import build_mapping, mapping_as_text
from .models import RoomConfig

TRI_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=["inherit", "enabled", "disabled"],
        translation_key="tri",
        mode=SelectSelectorMode.DROPDOWN,
    )
)

MODE_SELECTOR_GLOBAL = SelectSelector(
    SelectSelectorConfig(
        options=list(MODES),
        translation_key="mode",
        mode=SelectSelectorMode.DROPDOWN,
    )
)

MODE_SELECTOR_ROOM = SelectSelector(
    SelectSelectorConfig(
        options=list(MODE_CHOICES),
        translation_key="mode",
        mode=SelectSelectorMode.DROPDOWN,
    )
)


def _number_field(minimum: float, maximum: float, step: float, unit: str | None) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


def _opt(key: str, value: Any) -> vol.Optional:
    if value is None or value == [] or value == "":
        return vol.Optional(key)
    return vol.Optional(key, description={"suggested_value": value})


def _tri(value: Any) -> str:
    if value is None:
        return "inherit"
    return "enabled" if value else "disabled"


def _fields(defaults: Mapping[str, Any], *, room: bool) -> dict[Any, Any]:
    fields: dict[Any, Any] = {
        _opt(CONF_FADE_TIME, defaults.get(CONF_FADE_TIME)): _number_field(0.1, 60, 0.1, "s"),
        _opt(CONF_HOLD_TIME, defaults.get(CONF_HOLD_TIME)): _number_field(1, 65534, 1, "s"),
        **(
            {
                vol.Optional(
                    CONF_MODE, default=defaults.get(CONF_MODE) or MODE_INHERIT
                ): MODE_SELECTOR_ROOM
            }
            if room
            else {
                vol.Required(
                    CONF_MODE, default=defaults.get(CONF_MODE, DEFAULTS[CONF_MODE])
                ): MODE_SELECTOR_GLOBAL
            }
        ),
        _opt(CONF_LUX_THRESHOLD, defaults.get(CONF_LUX_THRESHOLD)): _number_field(
            0, 100000, 1, "lx"
        ),
        _opt(CONF_MINIMAL_BRIGHTNESS, defaults.get(CONF_MINIMAL_BRIGHTNESS)): _number_field(
            1, 100, 1, "%"
        ),
        _opt(CONF_COLOR_TEMPERATURE, defaults.get(CONF_COLOR_TEMPERATURE)): _number_field(
            1500, 6500, 1, "K"
        ),
        _opt(CONF_MINIMAL_COLOR_TEMPERATURE, defaults.get(CONF_MINIMAL_COLOR_TEMPERATURE)): _number_field(
            1500, 6500, 1, "K"
        ),
        **(
            {
                _opt(
                    CONF_MINIMAL_HELPER, defaults.get(CONF_MINIMAL_HELPER)
                ): EntitySelector(EntitySelectorConfig(domain="input_boolean")),
                _opt(CONF_LUX_SENSOR, defaults.get(CONF_LUX_SENSOR)): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="illuminance")
                ),
                _opt(CONF_CONTACTS, defaults.get(CONF_CONTACTS)): EntitySelector(
                    EntitySelectorConfig(domain="binary_sensor", multiple=True)
                ),
            }
            if room
            else {}
        ),
        _opt(
            CONF_CONTACT_FAILSAFE_S, defaults.get(CONF_CONTACT_FAILSAFE_S)
        ): _number_field(0, 86400, 1, "s"),
    }
    for key in BOOL_KEYS:
        if room:
            fields[vol.Optional(key, default=_tri(defaults.get(key)))] = TRI_SELECTOR
        elif key in DEFAULTS:
            fields[
                vol.Required(key, default=bool(defaults.get(key, DEFAULTS[key])))
            ] = BooleanSelector()
    return fields


def _clean_input(data: Mapping[str, Any], *, room: bool) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in data.items():
        if key not in SETTING_KEYS:
            continue
        if key == CONF_MODE:
            if value in (None, "") or value == MODE_INHERIT:
                continue
            if value not in MODES:
                continue
            result[key] = value
            continue
        if key in BOOL_KEYS:
            if room:
                if value == "enabled":
                    result[key] = True
                elif value == "disabled":
                    result[key] = False
            else:
                result[key] = bool(value)
            continue
        if value is None or value == "" or value == []:
            continue
        if key in INT_KEYS:
            value = int(value)
        elif key in FLOAT_KEYS:
            value = float(value)
        result[key] = value
    return result


TARGET_KEYS: Final = ("area_id", "device_id", "entity_id", "floor_id", "label_id")


def _ids(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else list(value)


def _normalize_target(target: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in TARGET_KEYS:
        if value := target.get(key):
            result[key] = _ids(value)
    raw_exclude = target.get(CONF_EXCLUDE) or {}
    exclude = {key: _ids(value) for key in TARGET_KEYS if (value := raw_exclude.get(key))}
    if exclude and result:
        # An exclude block alone is not a target.
        result[CONF_EXCLUDE] = exclude
    return result


def _with_unit(value: Any, unit: str) -> str:
    """Formats a default for the override description."""
    if value is None or value == "":
        return "–"
    number = float(value)
    return f"{number:g} {unit}" if unit else f"{number:g}"


def _defaults_text(defaults: Mapping[str, Any]) -> dict[str, str]:
    """Placeholders naming every numeric global default."""
    units = {
        CONF_FADE_TIME: "s",
        CONF_HOLD_TIME: "s",
        CONF_LUX_THRESHOLD: "lx",
        CONF_MINIMAL_BRIGHTNESS: "%",
        CONF_COLOR_TEMPERATURE: "K",
        CONF_MINIMAL_COLOR_TEMPERATURE: "K",
        CONF_CONTACT_FAILSAFE_S: "s",
    }
    return {key: _with_unit(defaults.get(key), unit) for key, unit in units.items()}


class PresenceLightConfigFlow(ConfigFlow, domain=DOMAIN):
    """Creates the single entry holding the defaults."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Asks for the global defaults."""
        if user_input is not None:
            return self.async_create_entry(
                title=await self._localized_title(),
                data={},
                options=_clean_input(user_input, room=False),
            )
        defaults = {**DEFAULTS, CONF_COLOR_TEMPERATURE: 2700}
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema(_fields(defaults, room=False))
        )

    async def _localized_title(self) -> str:
        """Returns the integration title in the user's language."""
        translations = await async_get_translations(
            self.hass, self.hass.config.language, "title", {DOMAIN}
        )
        return translations.get(f"component.{DOMAIN}.title", "Presence Light")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Returns the options flow."""
        return PresenceLightOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Returns the supported subentry types (rooms)."""
        return {SUBENTRY_ROOM: RoomSubentryFlow}


class PresenceLightOptionsFlow(OptionsFlow):
    """Changes the global defaults."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Shows the defaults."""
        if user_input is not None:
            return self.async_create_entry(
                data=_clean_input(user_input, room=False)
            )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                _fields(self.config_entry.options, room=False)
            ),
        )


class RoomSubentryFlow(ConfigSubentryFlow):
    """Creates and edits a room."""

    def __init__(self) -> None:
        super().__init__()
        self._data: dict[str, Any] = {}

    @property
    def _reconfigure(self) -> bool:
        return self.source == SOURCE_RECONFIGURE

    def _defaults(self) -> dict[str, Any]:
        if not self._reconfigure:
            return {}
        sub = self._get_reconfigure_subentry()
        return {CONF_NAME: sub.title, **sub.data}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Name, presence sensor and target."""
        return await self._step_room("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Edits an existing room."""
        return await self._step_room("reconfigure", user_input)

    async def _step_room(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        defaults = {**self._defaults(), **(user_input or {})}
        if user_input is not None:
            target = _normalize_target(user_input.get(CONF_TARGET, {}))
            if not target:
                errors[CONF_TARGET] = "target_empty"
            else:
                self._data.update(
                    {
                        CONF_NAME: user_input[CONF_NAME].strip(),
                        CONF_PRESENCE: user_input[CONF_PRESENCE],
                        CONF_TARGET: target,
                    }
                )
                return await self.async_step_overrides()
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_NAME, description={"suggested_value": defaults.get(CONF_NAME)}
                ): TextSelector(),
                vol.Required(
                    CONF_PRESENCE,
                    description={"suggested_value": defaults.get(CONF_PRESENCE)},
                ): EntitySelector(
                    EntitySelectorConfig(
                        domain="binary_sensor",
                        device_class=["occupancy", "motion", "presence"],
                    )
                ),
                vol.Required(
                    CONF_TARGET,
                    description={"suggested_value": defaults.get(CONF_TARGET)},
                ): TargetSelector({"entity": {"domain": "light"}}),
            }
        )
        return self.async_show_form(step_id=step_id, data_schema=schema, errors=errors)

    def _global_defaults(self) -> dict[str, Any]:
        """Global defaults including the built-in fallbacks."""
        return {**DEFAULTS, **self._get_entry().options}

    async def async_step_overrides(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Overrides of the defaults."""
        if user_input is not None:
            self._data.update(
                _clean_input(user_input.get(CONF_OVERRIDES, {}), room=True)
            )
            return await self.async_step_devices()
        schema = vol.Schema(
            {
                vol.Required(CONF_OVERRIDES): section(
                    vol.Schema(_fields(self._defaults(), room=True)),
                    {"collapsed": False},
                )
            }
        )
        return self.async_show_form(
            step_id="overrides",
            data_schema=schema,
            description_placeholders=_defaults_text(self._global_defaults()),
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Mapping preview and manual overrides."""
        if user_input is not None:
            if user_input.get(CONF_MANUAL_ON_LEVEL):
                self._data[CONF_MANUAL_ON_LEVEL] = list(user_input[CONF_MANUAL_ON_LEVEL])
            if user_input.get(CONF_MANUAL_HOLD_TIME):
                self._data[CONF_MANUAL_HOLD_TIME] = user_input[CONF_MANUAL_HOLD_TIME]
            return self._finish()
        defaults = self._defaults()
        preview = build_mapping(
            self.hass,
            RoomConfig(
                subentry_id="preview",
                name=self._data[CONF_NAME],
                presence=self._data[CONF_PRESENCE],
                target=self._data[CONF_TARGET],
                overrides={},
                manual_on_level=tuple(defaults.get(CONF_MANUAL_ON_LEVEL, ())),
                manual_hold_time=defaults.get(CONF_MANUAL_HOLD_TIME),
            ),
        )
        schema = vol.Schema(
            {
                _opt(CONF_MANUAL_ON_LEVEL, defaults.get(CONF_MANUAL_ON_LEVEL)): EntitySelector(
                    EntitySelectorConfig(domain="number", multiple=True)
                ),
                _opt(CONF_MANUAL_HOLD_TIME, defaults.get(CONF_MANUAL_HOLD_TIME)): EntitySelector(
                    EntitySelectorConfig(domain="number")
                ),
            }
        )
        return self.async_show_form(
            step_id="devices",
            data_schema=schema,
            description_placeholders={"preview": mapping_as_text(preview)},
        )

    def _finish(self) -> SubentryFlowResult:
        name = self._data.pop(CONF_NAME)
        if self._reconfigure:
            previous = self._get_reconfigure_subentry()
            data = {CONF_AUTOMATION_ENABLED: previous.data.get(CONF_AUTOMATION_ENABLED, True), **self._data}
            return self.async_update_and_abort(
                self._get_entry(), previous, title=name, data=data
            )
        return self.async_create_entry(title=name, data=dict(self._data))
