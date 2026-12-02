"""Translation files stay in sync with the code."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations

from custom_components.presence_light.const import (
    DOMAIN,
    FLOAT_KEYS,
    INT_KEYS,
    SETTING_KEYS,
)
from custom_components.presence_light.models import StatusValue, SyncStatus

PACKAGE = Path(__file__).parents[1] / "custom_components" / "presence_light"
TRANSLATIONS = PACKAGE / "translations"
PLATFORMS = ("switch", "number", "sensor", "button")
CONFIG_FILES = ("config_flow.py", "const.py")


def load(language: str) -> dict[str, Any]:
    return json.loads((TRANSLATIONS / f"{language}.json").read_text())


def shape(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: shape(item) for key, item in sorted(value.items())}
    return type(value).__name__


def entity_keys(platform: str) -> set[str]:
    """Collects the translation keys passed to RoomEntity.__init__."""
    tree = ast.parse((PACKAGE / f"{platform}.py").read_text())
    keys: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "__init__" or len(node.args) < 2:
            continue
        argument = node.args[1]
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            keys.add(argument.value)
    return keys


def flow_steps() -> tuple[set[str], set[str]]:
    """Returns the config flow steps and the subentry steps."""
    tree = ast.parse((PACKAGE / "config_flow.py").read_text())
    entries: set[str] = set()
    subentries: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        for item in node.body:
            if not isinstance(item, ast.FunctionDef):
                continue
            if item.name == "async_step_init":
                entries.add("init")
            elif item.name.startswith("async_step_"):
                subentries.add(item.name.removeprefix("async_step_"))
    return entries, subentries


def error_keys() -> set[str]:
    tree = ast.parse((PACKAGE / "config_flow.py").read_text())
    keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "errors"
                    and isinstance(node.value.value, str)
                ):
                    keys.add(node.value.value)
    return keys


def test_translations_have_the_same_keys() -> None:
    english = load("en")
    german = load("de")
    assert shape(english) == shape(german)


def test_integration_title_is_localized() -> None:
    assert load("en")["title"] == "Presence Light"
    assert load("de")["title"] == "Präsenzlicht"


def test_entity_keys_exist() -> None:
    for language in ("en", "de"):
        data = load(language)
        for platform in PLATFORMS:
            expected = entity_keys(platform)
            assert expected, f"{platform} declares translation keys"
            for key in expected:
                assert key in data["entity"][platform], (
                    f"{language}.json: entity.{platform}.{key} missing"
                )


def test_status_states_match_enum() -> None:
    for language in ("en", "de"):
        data = load(language)
        states = set(data["entity"]["sensor"]["sync"]["state"])
        assert states == {status.value for status in SyncStatus}
        assert set(data["entity"]["sensor"]["status"]["state"]) == {
            value.value for value in StatusValue
        }


def test_flow_steps_exist() -> None:
    entries, subentries = flow_steps()
    for language in ("en", "de"):
        data = load(language)
        for step in entries:
            assert step in data["config"]["step"]
            assert step in data["options"]["step"]
        for step in subentries:
            assert step in data["config_subentries"]["room"]["step"], (
                f"{language}.json: step {step} missing"
            )


def test_config_keys_exist() -> None:
    english = load("en")
    main = english["config"]["step"]["user"]["data"]
    overrides = english["config_subentries"]["room"]["step"]["overrides"]["sections"][
        "overrides"
    ]["data"]
    assert set(overrides) == set(SETTING_KEYS)
    assert set(main) == set(SETTING_KEYS) - {
        "minimal_helper",
        "lux_sensor",
        "contacts",
    }
    assert set(english["config_subentries"]["room"]["step"]["user"]["data"]) == {
        "name",
        "presence",
        "target",
    }


def test_error_and_service_keys_exist() -> None:
    assert error_keys() == {"target_empty"}
    for language in ("en", "de"):
        data = load(language)
        assert error_keys() <= set(data["config_subentries"]["room"]["error"])
        assert "explain" in data["services"]
        assert "room" in data["services"]["explain"]["fields"]
        assert "{preview}" in data["config_subentries"]["room"]["step"]["devices"][
            "description"
        ]


def test_selector_options_match_code() -> None:
    for language in ("en", "de"):
        data = load(language)
        assert set(data["selector"]["tri"]["options"]) == {
            "inherit",
            "enabled",
            "disabled",
        }


def placeholders(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for item in value.values():
            found |= placeholders(item)
    elif isinstance(value, str):
        found |= set(re.findall(r"{(\w+)}", value))
    return found


NUMERIC_KEYS = set(FLOAT_KEYS) | set(INT_KEYS)


def test_placeholders_match() -> None:
    expected = {"preview"} | NUMERIC_KEYS
    assert placeholders(load("en")) == placeholders(load("de")) == expected


def test_overrides_description_names_all_numeric_defaults() -> None:
    """Either every numeric default or none - no partial list."""
    for language in ("en", "de"):
        description = load(language)["config_subentries"]["room"]["step"][
            "overrides"
        ]["description"]
        assert set(re.findall(r"{(\w+)}", description)) == NUMERIC_KEYS


def test_dry_run_is_not_translated() -> None:
    for language in ("en", "de"):
        data = load(language)
        assert data["entity"]["switch"]["dry_run"]["name"] == "Dry Run"
        assert data["config"]["step"]["user"]["data"]["dry_run"] == "Dry Run"
        assert (
            data["config_subentries"]["room"]["step"]["overrides"]["sections"][
                "overrides"
            ]["data"]["dry_run"]
            == "Dry Run"
        )


def test_no_excluded_lights_field() -> None:
    for language in ("en", "de"):
        room = load(language)["config_subentries"]["room"]["step"]
        for step in ("user", "reconfigure"):
            assert "exclude" not in room[step]["data"]


def test_services_match_services_yaml() -> None:
    declared = yaml.safe_load((PACKAGE / "services.yaml").read_text())
    for language in ("en", "de"):
        data = load(language)
        assert set(declared) <= set(data["services"])
        for name, spec in declared.items():
            fields = set((spec or {}).get("fields", {}))
            assert fields <= set(data["services"][name]["fields"])


async def test_ha_resolves_translation_paths(hass: HomeAssistant) -> None:
    """Home Assistant itself must resolve the keys, not just our JSON."""
    titles = {"en": "Presence Light", "de": "Präsenzlicht"}
    for language in ("en", "de"):
        entity = await async_get_translations(hass, language, "entity", {DOMAIN})
        assert entity[f"component.{DOMAIN}.entity.number.fade_time.name"]
        assert entity[f"component.{DOMAIN}.entity.sensor.status.name"]
        subentries = await async_get_translations(
            hass, language, "config_subentries", {DOMAIN}
        )
        assert subentries[
            f"component.{DOMAIN}.config_subentries.room.step.user.title"
        ]
        title = await async_get_translations(hass, language, "title", {DOMAIN})
        assert title[f"component.{DOMAIN}.title"] == titles[language]


def test_descriptions_exist_for_unclear_fields() -> None:
    expected = {
        "trigger_on_dark",
        "correct_drift",
        "contact_failsafe_s",
        "sync_on_level",
    }
    paths = [
        ("config", "step", "user"),
        ("options", "step", "init"),
        ("config_subentries", "room", "step", "overrides", "sections", "overrides"),
    ]
    for language in ("en", "de"):
        data = load(language)
        for path in paths:
            node: Any = data
            for part in path:
                node = node[part]
            description = node.get("data_description", {})
            # Room-only fields may carry their own help text.
            extra = {"minimal_helper"} if "minimal_helper" in node.get("data", {}) else set()
            assert set(description) == expected | extra, f"{language}: {path}"
            assert all(description.values()), f"{language}: {path} has empty text"


NIGHT_MODE_KEYS = ("minimal_brightness", "minimal_color_temperature", "minimal_helper")
NIGHT_MODE_WORD = {"de": "Nachtmodus", "en": "night mode"}
OLD_WORD = {"de": "minimal", "en": "minimum"}


def data_nodes(language: str) -> list[dict[str, Any]]:
    """Every place that labels a setting."""
    data = load(language)
    return [
        data["config"]["step"]["user"]["data"],
        data["options"]["step"]["init"]["data"],
        data["config_subentries"]["room"]["step"]["overrides"]["sections"]["overrides"][
            "data"
        ],
    ]


def test_night_mode_naming() -> None:
    for language in ("de", "en"):
        word = NIGHT_MODE_WORD[language]
        for labels in data_nodes(language):
            for key in NIGHT_MODE_KEYS:
                if key not in labels:
                    continue
                label = labels[key]
                assert word.lower() in label.lower(), f"{language}: {key} = {label}"
                assert OLD_WORD[language] not in label.lower(), (
                    f"{language}: {key} still uses the old wording: {label}"
                )
        # Placeholders are config keys and legitimately keep their names.
        description = load(language)["config_subentries"]["room"]["step"]["overrides"][
            "description"
        ]
        prose = re.sub(r"{\w+}", "", description).lower()
        assert OLD_WORD[language] not in prose


def test_failsafe_label_names_the_contact_opening() -> None:
    for language, word in (("de", "Kontaktöffnung"), ("en", "contact opened")):
        data = load(language)
        nodes = [
            data["config"]["step"]["user"]["data"],
            data["options"]["step"]["init"]["data"],
            data["config_subentries"]["room"]["step"]["overrides"]["sections"][
                "overrides"
            ]["data"],
        ]
        for labels in nodes:
            assert word.lower() in labels["contact_failsafe_s"].lower()


def test_button_name_describes_the_effect() -> None:
    for language, word in (("de", "neu schreiben"), ("en", "rewrite")):
        name = load(language)["entity"]["button"]["rediscover_devices"]["name"]
        assert word in name.lower(), f"{language}: {name}"
        assert "ermitteln" not in name.lower() and "discover" not in name.lower()
