# Adding a device

## A new unit of a model that already has a profile

Open Devices and choose Add device, as an admin or manager. (`POST /api/v1/devices` does the same.) It appears on
the dashboard at once. Modbus and BACnet devices need a
connection on a gateway first, and a BACnet controller needs its points mapped; see [site collector](edge-collector.md). LoRaWAN
sensors need the AppKey printed on the device or its box; see [LoRaWAN](lorawan.md). Tanks and bins need their
measurements, or no percentage is shown:

- Tank: `sensor_height_m` (sensor above the floor), `full_level_m`, and optionally `capacity_m3`
- Bin: `empty_distance_m`, `full_distance_m`

A device can be deleted only until it sends its first message. After that its history is kept. When a unit breaks, use
Replace device on its page, so the new unit continues the same history. The new unit is read with the newest profile
version of its model.

What to do on site is in the [commissioning guides](commissioning.md).

## A new model

1. Get the datasheet for the exact model and firmware, and add the model to `adapters/support.yaml`.
2. Add `adapters/profiles/<model>.v1.yaml`. Copy the closest existing one. The decoders are `bytes` (LoRaWAN),
   `registers` (Modbus), `points` (BACnet, with an empty list when each controller is programmed differently) `json` and `topics` (MQTT),
   and `slots` (converters that pack numbered values). A device that merely sends its own MQTT format needs no profile:
   see [MQTT devices](mqtt-devices.md).
3. If it measures something new, add it to `adapters/common/metrics.yaml` with English and Arabic names.
4. Add real sample messages from the manufacturer to `tests/samples.py`, with the values worked out by hand.
5. If it can be controlled over LoRaWAN, list each command with its range, as `thermostat_touchscreen.v2.yaml` does.
   Add only commands the manufacturer documents and that have been tried on the device.
6. Run `uv run pytest`, then `docker compose up -d --build`.

Registers may be read in several blocks, with functions 1 to 4. Field types are `bit`, `u16`, `i16`, `u32`, `i32`, `f32`,
`u64` and `i64`. Set `word_order: low_first` when the manufacturer sends the low word first. Datasheets often number registers from
1 or from 40001; the profile uses the address on the wire, which starts at 0.

## A changed register map or payload

Add a `v2` file with `version: 2`. Never edit a version that has been used: the setup step refuses to start if you
do, because old readings would silently change meaning. Devices stay on the version they were registered with.

## Before calling a model certified

`adapters/support.yaml` holds what is known about each model: the interfaces its public page names, the missing documents,
and open questions for the manufacturer. The ten checks are the definition of done in section 13 of the master plan.

1. Store the manufacturer's documents and write a new profile version from them, with their own sample messages as tests.
2. Compare the readings with a real unit's display, and try each command on it.
3. For each check that has passed, add a line under the model's `evidence` with the proof, its date and where it is kept.
   Have someone else review it. The model shows as certified only when all ten checks are done.
4. Run `PYTHONPATH=.:backend uv run python -m app.docs` to rewrite the [support matrix](support-matrix.md) and the
   commissioning guides. A test fails if they are out of date.
