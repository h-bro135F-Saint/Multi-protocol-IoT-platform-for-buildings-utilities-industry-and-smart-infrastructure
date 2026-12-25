# IoT platform

One backend, one database and one dashboard for every device, whatever protocol it speaks. It covers
phases 1 to 6 of the master plan on simulated devices from all nine product families. It needs no hardware.
LoRaWAN devices go through a real network server, [ChirpStack](https://www.chirpstack.io), which starts with the rest.
Modbus and BACnet devices are read by a real [site collector](docs/edge-collector.md), a small program meant for a computer at the site.

**Everything measured here is simulated.** The data layouts in `adapters/profiles/` were made up for the
simulator. None of the 38 catalogue models is certified; that needs each manufacturer's datasheet and a test on
real hardware.

## Run it

You need Docker Desktop (Windows, macOS) or Docker Engine with Compose (Linux).

```
cp .env.example .env          # on Windows Command Prompt: copy .env.example .env
docker compose up -d --build
```

If you ran an earlier version, copy the new lines of `.env.example` into `.env` and run `docker compose down -v` once
before starting. That deletes the old demo data.

Open http://localhost:3000. The password for every demo user is `DEMO_PASSWORD` in `.env`
(`demo-password` unless you changed it).

| Email | What they can do |
|---|---|
| admin@demo.example | Everything, including adding devices, assets and alarm rules, and turning remote control on or off |
| operator@demo.example | Acknowledge alarms, assign and work on work orders, send commands to devices |
| technician@demo.example | Acknowledge alarms, work on and close work orders |
| viewer@demo.example | Look only |
| admin@farm.example | A second customer, who sees only their own tank |

The API and its interactive documentation are at http://localhost:8000/docs.

## What to watch

The simulator repeats a 12-minute story:

1. The water tank drains. It passes below 20% after about 3 minutes.
2. After staying low for one minute it raises a critical alarm and a work order. (The plan's example waits five
   minutes; change it under Alarm rules.)
3. The tank refills. The alarm clears above 25%, and the work order stays open until someone closes it.
4. The bin sensor goes silent at minute 7 and raises a separate "not reporting" alarm.

It also skips, repeats and damages a few messages at random, and sends some impossible values.

## Add a device yourself

Three more simulated sensors are already asking to join, but nobody has registered them yet. Sign in as
admin@demo.example, open Devices, choose Add device, and use one of these. Each reports every 10 seconds.

| Model | Identifier | AppKey (join key) | Measurements |
|---|---|---|---|
| Water level LoRaWAN sensor | `a84041000181c101` | `e1c9c210d2dc7a7096f6982c52d102a8` | Sensor height 2.5, level when full 2.0, capacity 20 |
| Waste level sensor | `a84041000181c102` | `ea4d8476db1f210942b2469e47fa4c86` | Distance when empty 1.2, when full 0.2 |
| 8-in-1 indoor air quality sensor | `a84041000181c103` | `77aa9846d37e24ab0a6bdfcfc31d9445` | None |

It joins the network and sends its first reading within about 15 seconds. The device's page shows each step. Type a wrong
AppKey to see how that is reported and corrected. Then add a rule for it under Alarm rules.

A Modbus meter is waiting too. Choose the model Single-phase DIN-rail Modbus meter, identifier `meter-chiller-01`,
connection "Plant room RS-485 converter" and unit number 12. On its page, "Read the device now" runs the commissioning
test. Try unit number 13 first to see what a wrong number looks like.

A BACnet controller is waiting as well. On the page of the Plant room IoT gateway, choose "Find controllers" and add number
205. On its page, choose "List the controller's points", pick the ones to read and say what each one measures. This one
reports in Fahrenheit, so the platform fills in the conversion.

Two Zigbee sensors and a second chiller already send through registered gateways. On the page of the Zigbee gateway, or of the
Chiller BACnet converter, choose "Add device" beside one, then pick its values. To connect a real MQTT device, see
[MQTT devices](docs/mqtt-devices.md).

To see the collector keep readings through an internet outage, cut its connection for a minute or two and watch
"Readings waiting to be sent" on the page of the Plant room IoT gateway afterwards:

```
docker network disconnect iot-platform_default iot-platform-collector-1
docker network connect iot-platform_default iot-platform-collector-1
```

## Send a command

Open the car park light controller or the meeting room thermostat and use Remote control. A command is reviewed before it
is sent, and its row shows when the device confirmed it and what the device reports afterwards. A new device has
remote control off until an administrator turns it on. Details: [LoRaWAN](docs/lorawan.md).

## Stop, reset, test

```
docker compose down        # stop, keep the data
docker compose down -v     # stop and delete the demo data
```

Tests need [uv](https://docs.astral.sh/uv/) and the `db` service running. They use their own database, `iot_test`.

```
docker compose up -d db
uv run pytest
uv run ruff check .
```

If you changed `POSTGRES_PASSWORD`, set `TEST_ADMIN_URL=postgresql://iot:<password>@localhost:5432/iot`.

## Where things are

| Folder | Contents |
|---|---|
| `adapters/` | Device profiles, the metric dictionary, and the decoders they share |
| `connectors/` | Reads each protocol's messages, without knowing device models |
| `collector/` | The site collector. It runs by itself and needs nothing else from this repository |
| `backend/app/` | API, ingestion worker, rules engine, seed data |
| `backend/migrations/` | Database schema |
| `simulator/` | The simulated fleet and its faults |
| `web/` | Arabic/English dashboard |
| `infrastructure/` | Settings for the message broker and ChirpStack |
| `docs/` | [Architecture](docs/architecture.md), [adding a device](docs/device-onboarding.md), [LoRaWAN](docs/lorawan.md), [site collector, Modbus and BACnet](docs/edge-collector.md), [MQTT devices, converters and RF gateways](docs/mqtt-devices.md) |

## License

Apache License 2.0. See [LICENSE](LICENSE).
