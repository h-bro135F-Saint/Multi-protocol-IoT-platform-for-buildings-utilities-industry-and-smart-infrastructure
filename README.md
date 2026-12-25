# IoT platform

One backend, one database and one dashboard for every device, whatever protocol it speaks. It covers
phases 1 and 2 of the master plan on simulated devices from all nine product families. It needs no hardware.

**Everything measured here is simulated.** The data layouts in `adapters/profiles/` were made up for the
simulator. None of the 38 catalogue models is certified; that needs each manufacturer's datasheet and a test on
real hardware.

## Run it

You need Docker Desktop (Windows, macOS) or Docker Engine with Compose (Linux).

```
cp .env.example .env          # on Windows Command Prompt: copy .env.example .env
docker compose up -d --build
```

Open http://localhost:3000. The password for every demo user is `DEMO_PASSWORD` in `.env`
(`demo-password` unless you changed it).

| Email | What they can do |
|---|---|
| admin@demo.example | Everything, including adding devices, assets and alarm rules |
| operator@demo.example | Acknowledge alarms, assign and work on work orders |
| technician@demo.example | Acknowledge alarms, work on and close work orders |
| viewer@demo.example | Look only |
| admin@farm.example | A second customer, who sees only their own tank |

The API and its interactive documentation are at http://localhost:8000/docs.

## What to watch

The simulator repeats a 12-minute story:

1. The water tank drains. It passes below 20% after about 3 minutes.
2. After staying low for one minute it raises a critical alarm and a work order. (The plan's example waits five
   minutes; change it under Alarm rules.)
3. The site gateway loses its connection for 25 seconds at minute 5, then sends the readings it kept.
4. The tank refills. The alarm clears above 25%, and the work order stays open until someone closes it.
5. The bin sensor goes silent at minute 7 and raises a separate "not reporting" alarm.

It also skips, repeats and damages a few messages at random, and sends some impossible values.

## Add a device yourself

Three more simulated sensors are already sending, but the platform does not know them yet. Sign in as
admin@demo.example, open Devices, choose Add device, and use one of these. Each reports every 10 seconds.

| Model | Identifier | Measurements |
|---|---|---|
| Water level LoRaWAN sensor | `a84041000181c101` | Sensor height 2.5, level when full 2.0, capacity 20 |
| Waste level sensor | `a84041000181c102` | Distance when empty 1.2, when full 0.2 |
| 8-in-1 indoor air quality sensor | `a84041000181c103` | None |

Its first reading arrives within about 10 seconds. Then add a rule for it under Alarm rules.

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
| `backend/app/` | API, ingestion worker, rules engine, seed data |
| `backend/migrations/` | Database schema |
| `simulator/` | The simulated fleet and its faults |
| `web/` | Arabic/English dashboard |
| `docs/` | [Architecture](docs/architecture.md), [adding a device](docs/device-onboarding.md) |

## License

Apache License 2.0. See [LICENSE](LICENSE).
