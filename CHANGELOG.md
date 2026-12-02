# Changelog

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
