# LoRaWAN

## Before any real gateway transmits

- **Radio plan.** The settings use EU868 only because the simulated devices never transmit. The plan for a real site has
  to be confirmed with the Saudi regulator (CST) and must match the gateway and every device. Then change
  `infrastructure/chirpstack/region_eu868.toml`, `enabled_regions` in `chirpstack.toml`, and `LORAWAN_REGION` and
  `LORAWAN_REGION_CONFIG` for the backend.
- **Data layouts.** Every profile here is made up. A real model needs its manufacturer's payload document, a new profile
  version made from it, and a test on the device.
- **Security.** All ports listen on this computer only. A real gateway needs TLS and its own login on the broker, and
  ChirpStack's screens must not be public. Replace every value in `.env`.

Tested so far: ChirpStack 4.20.2 with simulated class A and class C devices that do the LoRaWAN 1.0.3 join and encryption.
Not tested: any real gateway or device. Phase 3 of the plan is finished only when one approved device has passed this.

## Adding a device

The platform creates it in ChirpStack, in a tenant that belongs to that customer alone. The AppKey goes straight to
ChirpStack: the platform does not store, log or show it. If ChirpStack is down, nothing is saved and the user is told.

## Finding out why a device is silent

The device's page shows the chain in order: is the gateway online, did the device join, is it sending. Below that are the
last problem ChirpStack reported, the signal margin and the battery.

| What you see | Likely cause |
|---|---|
| Gateway not reporting | Power or internet at the gateway. Its devices are probably fine |
| Has not joined, no problem shown | Device off, out of range, wrong identifier or radio plan |
| AppKey does not match | Typing mistake. Correct it on the same page |
| Joined, not sending | Battery, range or the device's sending interval |
| Messages arrive but are rejected | The data does not fit the profile. See Recent messages |

ChirpStack's own screens are at http://localhost:8080 (user `admin`, password `CHIRPSTACK_ADMIN_PASSWORD` in `.env`).
They show every radio frame. Add and remove devices in the platform, not there.

## Commands

| Rule | Why |
|---|---|
| Off for every new device; an administrator turns it on | Nobody controls equipment by accident |
| Administrators, managers and operators may send; a reason is required and kept | The audit trail names the person |
| Only the commands, range and steps in the device's profile | No raw bytes from users |
| One open command per device and output, at most 20 an hour per device | No repeated switching |
| Expires after 1 hour unless changed (1 minute to 1 day) | An old command must not act later |

| Status | Meaning |
|---|---|
| Waiting | Not transmitted yet. A battery device (class A) listens only after it sends |
| Sent | The gateway transmitted it |
| Confirmed | The device acknowledged it. "Device now reports" shows whether its state really changed |
| Failed | The device did not acknowledge it. It may still have acted: check what it reports |
| Expired | Given up before it was transmitted |

This is for lights and room settings. It is not a safety system: never use it for fire, life safety or emergency stops.
