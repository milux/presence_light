# Manual installation and update

> The regular route is the Marketplace (see `README.md`). This document covers the manual
> installation, updates without the Marketplace, verification and rollback.

The integration is technically named `presence_light`; its displayed name and entry title come
from the translation files, so a German UI shows the German name. The code and the documentation are
English; only `translations/de.json` holds German UI text.

## 1. Copy

The archive lives at `praesenzlicht-prototyp/dist/presence_light-0.2.0.tar.gz` (27 KB).

**Option A – on the HA host, unpack inside `/config`:**

```bash
# on the HA host, in the /config folder
tar -xzf presence_light-0.2.0.tar.gz
ls custom_components/presence_light/manifest.json
```

**Option B – from your machine:**

```bash
scp dist/presence_light-0.2.0.tar.gz root@homeassistant:/tmp/
ssh root@homeassistant "cd /config && tar -xzf /tmp/presence_light-0.2.0.tar.gz"
```

Make sure `/config/custom_components/presence_light/manifest.json` exists afterwards and that no
`__pycache__` folder was copied. An old folder `custom_components/praesenzlicht/` must not stay
around – there never was an installation there, delete it if it exists.

### Updating (already installed)

The folder may be deleted and unpacked again at any time. The entry, options and rooms do not
live in the component folder but in `.storage/core.config_entries` (plus the registry); the
`unique_id`s depend on the subentry ID, not on the file path. There is nothing to migrate and the
entities keep their IDs.

```bash
rm -rf /config/custom_components/presence_light
tar -xzf presence_light-0.2.0.tar.gz       # in the /config folder
```

Important: do not leave `__pycache__` behind (the `rm -rf` takes care of that) and restart
afterwards. Reloading the integration is not enough, because platform modules (`sensor.py`,
`switch.py`, …) are only re-imported on a restart.

## 2. Restart

*Developer tools → YAML → Check configuration* (must be green), then
*Settings → System → Restart*. Afterwards hard-reload the browser (Ctrl+F5).

## 3. Check that the integration loaded

- *Settings → Devices & services → Add integration* – the integration must appear in the list.
- If not: *Settings → System → Logs*, filter for `presence_light`. The first error lines are what
  is needed for a diagnosis.

## 4. Create the entry and one test room

1. Add integration → Presence Light. Confirm the defaults (fade 1.0 s, hold time 10 s).
2. On the new entry, "Add room" → a small room (one light, MQTT sensor).
   - Presence sensor: `binary_sensor.pm_flur_mitte_occupancy`
   - Target: `light.flur_flur_e27_mitte`
   - Lux sensor: `sensor.wohnzimmer_fp400_beleuchtungsstarke`
3. Inspect the preview in the "Device mapping" step. It must show:
   - light → OnLevel `number.flur_flur_e27_mitte_ein_level`, transitions: only
     `on_off_transition_time`
   - hold time → `number.pm_flur_mitte_motion_timeout`
4. Enable `Dry Run` first. Leave any existing automation running for comparison.
5. Trigger motion in the room. Expectation:
   - logbook: `(dry run) Light on: occupancy`
   - `sensor.flur_mitte_status`: state `on`, attributes with branch/path/brightness
   - the device does **nothing**

## 5. What a diagnosis needs

- The output of *Developer tools → Actions → `presence_light.explain`* (room: flur_mitte) as
  JSON, plus the content of `sensor.flur_mitte_status` with all attributes.
- Everything in the log under `presence_light` (warnings included).
- Whether the entities exist: `switch.flur_mitte_automatik`, `number.flur_mitte_fade_zeit`,
  `number.flur_mitte_haltezeit`, `sensor.flur_mitte_status`, `sensor.flur_mitte_geraete_abgleich`,
  `button.flur_mitte_gerate_neu_ermitteln` (display name "Rewrite device values"; the entity IDs
  are listed in the registry).

That is enough to check the detection against real data before anything switches.

## Rollback

Delete the integration (*Settings → Devices & services → Presence Light → Delete*), remove the
folder `/config/custom_components/presence_light`, restart.
