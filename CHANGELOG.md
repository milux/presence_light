# Changelog

## 0.3.0 – 2026-12-03

- **Switching behaviour replaces the two boolean flags.** One selector per room with four states
  (`inherit`, `device_fade`, `parameter_sync`, `calls_only`) and a three-state selector in the
  global defaults. There is no migration from the old boolean flags: a room created before 0.3
  sets the selector once after upgrading.
- `device_fade` now always writes the OnLevel (it carries the brightness), and
  `parameter_sync` keeps OnLevel and the transition times in sync as well.
- New `calls_only` mode writes no light settings at all (the presence sensor's hold time stays
  synced) and emulates the fade-out by ramping to brightness 1 and then switching off.
- The sync sensor no longer reports `incomplete` for lights whose platform provides no
  transition entities (only Matter exposes them) and no longer requires an OnLevel unless
  `device_fade` needs it.
- The contact failsafe is armed on startup when a contact is already open, the light is on and
  nobody is present.

## 0.2.0 – 2026-12-02

First published release (Marketplace/HACS).

- Room logic with presence sensor, door/window contacts, darkness during occupancy and a failsafe
  after a contact opens.
- Night mode helper takes effect immediately: if a light is already on, the brightness and color
  temperature of the new mode are applied right away with the fade time; lights that are off
  follow on their next turn-on.
- Parameterless switching via the device's OnLevel, with optional OnLevel syncing.
- Device sync for fade time, hold time and OnLevel with drift reporting; correction only with
  `correct_drift`, and an open write request is not repeated after the device reports a value.
- Global defaults with per-room overrides; empty fields inherit, numeric fields are input boxes
  (not sliders) so that "empty" stays possible.
- Dry Run per room, status and sync sensors, diagnostics, `presence_light.explain`.

## 0.1.0 – 2026-11-26

Prototype, never published.
