# Our own device: the meter and tank reader (prototype)

Phase 11 of the master plan. **No unit has been built.** The program runs on an emulated chip and passes its tests there. The circuit is a design on
paper that an electronics engineer has to check. The plan ends this phase when hardware has passed tests in a laboratory and in the field.

## What it is for

Many buildings already have water meters with a pulse output, a tank and a wet pump room, and nothing that reads all three. This one box reads:

- two meters with pulse output (reed contact or open collector),
- one 4-20 mA sensor, such as a tank level probe,
- one leak cable, and whether that cable is broken.

It answers on an RS-485 line as a Modbus RTU device, so the [site collector](edge-collector.md) reads it like any bought meter. **It has no radio.** So it needs no
frequency, and no permit for a radio network. CST's rules still speak of approval for all IoT devices; see below.

This product was chosen as an example. If a bought device does the job, buy it. The parts around it (updates, storage, calibration, factory test) can be used for
another product too.

## How it behaves

| Situation | What happens |
|---|---|
| Power goes | The counts are saved while a capacitor holds the board up. If that fails, at most ten minutes of pulses are lost |
| Power goes while it saves or updates | The last whole record, or a whole signed program, is still there. Tested at every single step of an update |
| Wire of the 4-20 mA sensor breaks | The level is reported as unknown, never as zero |
| Someone on the RS-485 line tries to change it | Refused. Every change needs a jumper inside the box, which counts for 15 minutes |
| A new program is sent | Installed only if it has our signature, is for this hardware and is newer |
| The new program crashes, hangs, or answers nobody for 10 minutes, three times | The old one comes back by itself |
| No good program is left | The boot program waits for a signed one on the same line. The lamp blinks fast |

Updates are made at the device with the workbench tool. The platform cannot send them, and the site collector has no code that writes.

## The program

In `firmware/`: `core/` is the device itself and knows nothing about the chip, `port/` is the chip, the emulator and the tests' computer, `tools/node.py` is for the workbench.
The registers are listed in `core/node.c`. The signature check comes from [Monocypher](https://monocypher.org) 4.0.3.

```
python tools/node.py new-key keys/device                                 # once; see below
make KEY=keys/device.pub                                                 # needs gcc-arm-none-eabi and libnewlib-arm-none-eabi
python tools/node.py sign build/board/app.bin 1.0.0 keys/device.key node-1.0.0.img
```

**The file `device.key` decides who can make programs for every unit ever sold.** Keep it off GitHub and in two safe places. If it is lost, units in the field can never be updated.
If it is stolen, someone else can update them.

The plan suggests PlatformIO. A plain Makefile is used instead, because the same files are also compiled for the tests and the emulator.

Tests: `tests/test_firmware.py` runs everywhere. `tests/test_firmware_chip.py` starts the emulator (QEMU) and does what a workshop would: load an empty chip, run the
factory test, read it with the real site collector, send a program that crashes and one that was tampered with. GitHub runs both for every change.

**`port/sensors.c` has never run.** It holds what the emulator lacks: analog inputs, pulse counters and the chip's flash. The watchdog has not been tried either. Test these first on a real board.

## The circuit, for the engineer

Chip: STM32F405RG at 16 MHz from its own oscillator. It is larger than needed. It was chosen because the Olimex STM32-H405 board with this chip can be bought, and QEMU emulates that board. A smaller
chip of the family would do for a product.

| Pin | Use | Circuit |
|---|---|---|
| PA2, PA3, PA8 | RS-485 data and direction | Isolated transceiver, TVS diodes, bias resistors, 120 ohm termination on a jumper |
| PA6, PB6 | Pulses A and B, counted by hardware timers | Pull-up 10 kΩ, filter of about 10 ms, Schmitt trigger. At most about 20 pulses a second |
| PA1 | 4-20 mA | 120 Ω, 0.1%, 25 ppm/°C to ground, filter, clamp. **Limit the current to about 35 mA**: 24 V straight across the resistor is nearly 5 W |
| PA5 | Leak cable | 100 kΩ to 3.3 V, 100 kΩ at the far end of the cable |
| PA4 | Supply voltage | 100 kΩ over 10 kΩ |
| PC1 | Service jumper | To ground |
| PC12 | Lamp | On the board already |

Supply 12 to 24 V DC: fuse, protection against reversed wires, 33 V TVS, step-down converter to 3.3 V that works from 4.5 V. After the diode, a capacitor keeps the board running once the supply falls below 8 V. With an
assumed 155 mW, 470 µF gives about 65 ms, enough for a normal save. About once in 450 saves the chip first clears an area, which takes up to half a second. Use 4,700 µF if no pulse may be lost even then.

Expected error of the current input after calibration at room temperature: within 0.2% of 20 mA, which is what the factory test allows. The reference of the chip changes with temperature, so measure at 0, 25, 50 and 70 °C, and
use an external reference if it drifts too far. Pump rooms and roofs in Saudi Arabia are hot: choose parts for at least 85 °C and a box of IP65 or better.

**First unit, without a circuit board of our own:** the Olimex board, an isolated RS-485 module, a 24 V supply, and the inputs above on a breadboard. That is enough to try `sensors.c`. Order a circuit board only after that.

## Factory test and calibration

`python tools/node.py --port COM5 factory 100001` leads a person through it: supply, calibration at 4 and 20 mA with a check at 12, open wire, leak cable dry, wet and broken, both pulse inputs, restart, and that settings
are locked. Only a unit that passes everything gets its serial number, once. Each run leaves a report, and `units.csv` lists all units. Use a current source with a valid calibration certificate; its details go into the report.

## The way to approval in Saudi Arabia

Read on 27 December 2026, not legal advice. Ask before spending money on tests:

1. **CST:** the IoT Regulations say that IoT devices must be approved before use (RT18, 4-2). Ask whether this covers a wired Modbus device without radio or internet connection. See [Saudi checks](saudi.md).
2. **SASO, through SABER:** the technical regulation on [hazardous substances (RoHS)](https://www.intertek.com/assuris/restricted-substances/regulatory/rohs/saso/) covers monitoring and control equipment, also when
   [made in the Kingdom](https://www.qima.com/blog/certification/understanding-rohs-requirements-for-electronics-entering-saudi-arabia). There is also one on [electromagnetic compatibility](https://www.saso.gov.sa/ar/Laws-And-Regulations/Technical_regulations/Documents/TR-Electromagnetic-Compatibility.pdf). Ask a certification body which
   standards apply. Usual ones for such equipment are IEC 61000-6-2 and 61000-6-3 or -4, and IEC 61010-1 for safety.
3. **Billing:** the readings may guide people. They are not a legal basis for a water bill; the utility's own meter is.

## Before a second unit is built

- [ ] The engineer has checked the circuit, and `sensors.c` works on a real board
- [ ] Power cut 100 times while counting and while updating, on the real board
- [ ] Two weeks beside a real meter, compared with its dial; 48 hours at 70 °C
- [ ] The emergency case tried: watchdog, wrong wiring on every terminal, 24 V on every input
- [ ] Answers from CST and a certification body, in writing
- [ ] Reading out the chip's memory is blocked, so that nobody copies the program
