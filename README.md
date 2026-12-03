# Presence Light – a custom integration for Home Assistant

The integration covers both parts: the room logic (when to switch on and off) and the device
handling (fade times, hold times, OnLevel).

**Language:** all source code is English (modules, classes, functions, variables, comments,
docstrings, log messages, config keys, service names, enum values) and so is all documentation.
German exists only in `translations/de.json`, the place where it becomes visible in the UI.
English is the base (`translations/en.json`), German the translation. Entity IDs consequently
stay German although the code is English: `translation_key` plus the German label yield e.g.
`number.flur_mitte_fade_zeit`. The integration name and the entry title also come from `title`
in the translation file.

## Status

| | |
|---|---|
| Version | 0.3.0 |
| Tests | 175 passed (pytest, `pytest-homeassistant-custom-component` 0.13.316) |
| Lint | `ruff check` clean |
| Test environment | HA **2026.2.3** on Python 3.13 – the PyPI mirror ends there |
| Target environment | HA **2026.11.3** on Python **3.14.2** |
| Import smoke test | all 14 modules import under 2026.11.3 / 3.14.2 |
| Schema test | main and room schema build and validate under 2026.11.3 (probatio shim) |
| Translation test | code keys against `en.json` and `de.json`, both files structurally identical |
| Installed in HA | all rooms |

## Structure

```
custom_components/presence_light/
  __init__.py        setup/unload, service presence_light.explain
  config_flow.py     main entry (defaults) + subentry flow per room
  room_manager.py    state machine, triggers, runs, device sync
  logic.py           pure functions: dark?, setpoints, decision
  discovery.py       light -> OnLevel/transitions, sensor -> hold time
  devices.py         idempotent writes, drift/pending model
  models.py          Settings, Setpoint, Decision, SyncStatus, RoomConfig
  entity.py          shared base (DeviceInfo, unique_id)
  switch.py          automation and Dry Run per room
  number.py          fade time, hold time (write into the subentry)
  sensor.py          status, device sync
  button.py          rewrite device values
  diagnostics.py     full diagnostics
  translations/      en.json (base), de.json (translation)
  services.yaml      presence_light.explain (response)
tests/               pytest suite (logic, discovery, devices, manager, flow, setup, translations)
```

## Installation

### Via the Marketplace (HACS)

1. *Settings → Marketplace* (formerly HACS) → menu → *Custom repositories* → add
   `https://github.com/milux/presence_light`, category "Integration".
2. Download "Presence Light", restart Home Assistant, then hard-reload the browser.
3. Updates then appear as a Marketplace entry: install, restart, done.

### Manual (without the Marketplace)

1. Copy the folder `custom_components/presence_light/` to
   `/config/custom_components/presence_light/` (SSH or Samba add-on). Do not copy
   `__pycache__` or `.venv*`.
2. Restart Home Assistant, then hard-reload the browser.

### Setup

Applies to both installation routes; the entry is created once, rooms are added as subentries.

1. *Settings → Devices & services → Add integration → Presence Light*.
2. Set the global defaults (fade 1.0 s, hold time 10 s, brightness, color temperatures,
   Dry Run). Night mode helper, lux sensor and contacts are deliberately **not** part of the
   global defaults – they are device- or room-specific and are set per room. Fields whose effect
   is not self-explanatory (switching behaviour, turn on when it gets dark during occupancy,
   correct drift automatically, failsafe after contact opened, night mode helper) carry a help
   text on the field itself.
3. Add rooms via "Add room": presence sensor and target. Exceptions from a large target (floor,
   area, device) are handled by "Exclude target" in the target selector – there is no separate
   field for excluded lights. Then optionally contacts, lux sensor and overrides. The preview in
   the "Device mapping" step shows the detected mapping as a table.

Background and rollback are documented in `DEPLOY.md`.

## Inheritance and overrides

Every value comes either from the room, from the global defaults or from the built-in fallback.
That is visible in four places:

- **Numbers and the Dry Run switch** carry a `source` attribute (`room`, `global`, `builtin`,
  `unset`) – see the attributes dialog of the entity.
- **`presence_light.explain`** returns `setting_sources` with the origin of every key.
- **All numeric fields are input boxes, not sliders.** That is the only way a field can stay
  empty, and empty means inherit (in the global form: built-in fallback). A test pins this so
  nobody accidentally switches the fields to `SLIDER` later.
- **The "Overrides" form** names **all** numeric global values in its description (fade, hold
  time, lux threshold, night mode brightness and color temperature, contact failsafe); empty
  fields and "inherit" take exactly those. A test keeps the list complete – all or none.
- **The switching-behaviour select is a four-state field per room** (`inherit`, `device_fade`,
  `parameter_sync`, `calls_only`) and a three-state field in the global defaults, because the
  root cannot inherit from itself.

## Language notes

- Logbook messages from the integration are English (`Light on: occupancy`). Home Assistant
  cannot translate logbook messages coming from an integration – the text is created at runtime.
- Sensor states are English (`on`, `in_sync`, `pending`, …); the UI translates them through
  `translations/de.json`.
- Attribute names (e.g. `occupied`, `targets`, `history`) are part of the data structure and stay
  English; they are deliberately not translated so automations remain stable.

## Design decisions

- **Darkness:** `sun.sun == below_horizon` instead of `condition: sun after: sunset`; the latter
  only holds until midnight.
- **Three switching modes form one hierarchy, and rooms can inherit the global mode:**
  `device_fade` puts neither brightness nor a transition into the turn-on call; OnLevel, on/off
  transition times and hold time are written, the OnLevel carries the brightness, and the
  turn-on is verified after the fade. `parameter_sync` sends brightness and transition with the
  call and still keeps OnLevel and the device times in sync, so wall switches and other actors
  turn on at the same level. `calls_only` writes no light settings at all and therefore keeps the
  device's own fade time and OnLevel untouched; only the presence sensor's hold time stays
  synced. The mode is stored as `mode`; there is no migration from the old boolean flags, so a
  room created before 0.3 sets the selector once after upgrading.
- **Turning off never carries parameters** in the two syncing modes; the device's off-transition
  time is synced instead. Only `calls_only` emulates the fade-out: ramp to the lowest brightness
  level with `transition = fade_time`, then turn off. The price of that mode is a short visible
  ramp and whatever the device does on its own off command, because its off time is not managed.
- **`correct_drift` is the only automatic correction.** With the option off, a deviating device
  value is only reported. That also holds after our own write: if the device reports a different
  value afterwards (rounded, clamped or changed manually), it is not written again. Only if the
  device was unreachable during the write does the request stay open and get retried.
- **Night mode takes effect immediately:** when the night mode helper changes state while lights
  are on, the new target (brightness and color temperature) is applied to the running lights with
  the fade time as transition. Lights that are off stay off and get the new mode on their next
  turn-on. A running light ignores the OnLevel, so the level is always part of the command here
  (path A), and the OnLevel is written as well in both syncing modes, so the next turn-on and the
  switch-off flash match. The transition is a device fade via `transition`, not a software fade.
- **Path labels in the decision log:** A = parameters in the call, B = device fade, C = commands
  only. Night mode always applies as A, because a running light ignores the OnLevel.
- **The safety net scales:** `max(1.2 s, off_fade + 0.2 s)`, retry only while the light is still
  wanted.
- **The hold-time number** is disabled while the sensor entity is not mapped unambiguously
  (instead of silently doing nothing).

## Compatibility check against 2026.11.3

Checked against the tag `2026.11.3` (source, not runtime):

- `ConfigSubentryFlow`, `_get_reconfigure_subentry`, `async_update_and_abort`
- `ConfigEntries.async_update_subentry(entry, subentry, *, data=...)` – synchronous callback
- `async_add_entities(..., config_subentry_id=...)`
- `async_get_supported_subentry_types`, `async_loaded_entries`, `async_schedule_reload`
- `async_create_background_task(..., eager_start: bool = True)` (no longer needed)
- `section` from `homeassistant.data_entry_flow`
- `er.async_entries_for_device(..., include_disabled_entities=True)`
- `async_at_started`, `SupportsResponse.ONLY`, `_unrecorded_attributes`

The full suite also runs on 2026.11.3 / Python 3.14.2 (`.venv-2611`). It only needs a local shim
in `.compat/sitecustomize.py` (not part of the tarball): it aliases `httpx` to `httpx2` and
re-exports `_clear_logger_overwrites`, which 2026.11 no longer provides from
`homeassistant.components.logger` but the test plugin imports.

In addition, `hassfest` (from the Core tag 2026.11.3) reports **0 invalid integrations**.

Call:

```bash
PYTHONPATH=.:.compat .venv-2611/bin/python -m pytest -q
```

Note on 2026.11: `voluptuous` is a shim on `probatio` there. Home Assistant imports
`homeassistant` before every integration, so the shim applies. When testing modules individually,
`import homeassistant` has to run first.

## Running the tests

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check custom_components tests
.venv/bin/python -m pytest -q
```

Import check against 2026.11.3 (already set up in `.venv-2611`):

```bash
PYTHONPATH=. .venv-2611/bin/python -c "import custom_components.presence_light"
```
