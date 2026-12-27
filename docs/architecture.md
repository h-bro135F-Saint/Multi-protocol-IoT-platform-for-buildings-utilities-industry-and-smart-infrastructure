# Architecture, as built up to phase 11

```
LoRaWAN:  gateway ──> mosquitto <──> ChirpStack ──> mosquitto ──> worker (below); commands go back the same way

Modbus and BACnet:
          meter, controller <── collector at the site (keeps readings on disk) ── MQTT over TLS, own certificate ──> mosquitto

other devices, converters, RF gateways ─ MQTT over TLS, own login ─> mosquitto ──> worker ──> PostgreSQL + TimescaleDB <── api <── web
                                     │  connectors: protocol -> native message
                                     │  adapters:   profile  -> standard envelope
                                     └─ rules -> alarms -> work orders -> notifications -> email, phones
```

The worker is the only writer of telemetry. The API registers LoRaWAN devices with ChirpStack and records commands; the
worker sends them. Only LoRaWAN commands listed in a device's profile exist. See [LoRaWAN](lorawan.md).
The worker also sends each site collector its settings. Modbus and BACnet are read only. See [site collector](edge-collector.md).
Rules, work orders, notifications and the technician app: see [operations](operations.md).
Reports, timed settings, planned maintenance and collection rounds: see [reports](reports.md). Unusual readings and wear: see
[early warnings](early-warnings.md).
Devices with an MQTT login of their own: see [MQTT devices](mqtt-devices.md).

## The path of a message

1. The broker keeps each message until the worker confirms it. The worker confirms only after the database commit.
2. The connector (`connectors/parse.py`) reads the transport: a ChirpStack event, a Modbus register
   block, BACnet object values, or a site
   gateway's report. For devices with their own MQTT login, `backend/app/external.py` does this: the login says who is
   sending, and the topic says which device behind it the message is about.
3. The device is found by its identifier. A message through a site collector is accepted only for devices linked
   to that collector.
4. The profile (`adapters/profiles/*.yaml`) turns it into metrics with units and a quality flag.
   A BACnet controller has no fixed list: each of its points is mapped in the platform to a metric, a part name, a factor and,
   if wanted, another asset. Readings and alarm rules follow the point's asset.
5. The raw message and the readings are stored in one transaction, then the rules run.

## Behaviour worth knowing

| Situation | What happens |
|---|---|
| Same message twice | Recognised by device and event id, counted, not stored again |
| Same value at a new time | Stored. It is a real reading |
| Late message | Goes into history. Never replaces a newer current value and never re-runs a rule |
| Message older than 15 minutes | History only, raises no alarm (`LIVE_WINDOW_S`). A problem that began and ended during a longer outage is therefore visible in the chart but not in the alarm list |
| Device clock over 5 minutes ahead | Rejected, kept for diagnosis |
| Impossible value | Stored and flagged; ignored by rules and charts |
| Missing value | Left out. Never stored as zero |
| Damaged message | Kept on the device's page if the topic names a known device, otherwise in `quarantined_messages`, which is emptied after 7 days |
| Rule edited or turned off, or a device moved to another asset | Its open alarm is cleared and the rule starts judging again from the next message. Work orders stay open |
| Broker connection lost | The dashboard warns, and devices are not blamed for being silent |

The broker has three ports, each with its own logins and list of allowed topics: 1883 for the platform's own programs, 8883
for site collectors with certificates, 8884 for MQTT devices with passwords. The worker writes the device logins, as
hashes, from the database to the broker.

Times are stored in UTC and shown in the site's time zone. The device's time and the server's time are both kept.

## Customer separation

Every query in the API filters by the customer in the signed session. Composite foreign keys make the database
itself refuse a row that links two customers. `tests/test_api.py` tries to read and change another customer's data
through each API group, and checks that every route needs a session.

As a second layer the API works as the database role `iot_api`, which sees only the rows of the customer in the session (PostgreSQL
row-level security). The worker serves all customers and is not limited this way. See [security](security.md).

## Choices that differ from the plan

- **No Redis or Celery yet.** One worker process covers ingestion and the silence check. Scheduled reports, timed
  settings and planned work are looked up in the database by the same process. Commands and notifications wait in database tables, which survive a restart. The Redis that runs here belongs to
  ChirpStack.
- **Reports read hourly summaries** (`telemetry_hourly`, kept up to date by TimescaleDB), and the single readings only where a counter
  behaved oddly. The newest hours are added when a report is opened.
- **ChirpStack keeps its tables in the same PostgreSQL server**, in its own database with its own login. A larger
  installation should separate them.
- **BACnet is polled.** Change notifications (COV) are left out, because a lost one cannot be told from a steady value.
- **Photos and signatures are kept in the database**, made small first. They are then covered by the same backup and the same
  customer separation. Move them to file storage if they grow past a few gigabytes.
- **The technician app is part of the website**, not a separate program. It keeps an ordered list of actions on the phone. Each
  has its own identifier, so sending one twice changes nothing.
- **The platform signs its own certificates** for site collectors. They have no revocation list: a replaced collector
  can still connect until its certificate expires, but nothing it sends is accepted.

## Restart tests

Numbered messages were sent at 10 per second while parts were stopped, then counted in the database.

| Stopped during the run | Sent | Stored once |
|---|---|---|
| Worker killed, database killed, broker restarted | 420 | 420 |
| Broker killed while the worker was also down | 250 | 250 |

This was one run of each on one computer, not a load test.

Alarms and notifications, on the demo tank:

| Stopped during the run | Result |
|---|---|
| Worker killed, 12 s, while the tank had just fallen below the limit | The alarm opened exactly one minute after the fall, as its rule says, and joined the unfinished work order |
| Mail server off for 9 minutes from before the alarm. Worker and database killed while the emails waited | One alarm, one work order, and each email once |

LoRaWAN, with the whole simulated fleet sending every 10 seconds:

| Stopped during the run | Result |
|---|---|
| ChirpStack, 23 s | Readings arrived afterwards. A waiting command was sent and confirmed after the restart. Adding a device was refused with a clear message, and nothing was half saved |
| Worker, 25 s | No reading missing |
| Broker restarted | No reading missing. The next command was confirmed |
| Gateway and all devices, 80 s | Commands with a 60 s limit expired. The devices joined again, and the next command was confirmed |

The site collector, with two simulated meters and two simulated BACnet controllers read every 10 seconds:

| Stopped during the run | Result |
|---|---|
| Internet cut for 100 s, and the collector killed during it | No reading missing |
| Broker killed, 20 s | No reading missing |
| Worker killed, 30 s | No reading missing |
| Connection file replaced, new one installed 85 s later | No reading missing |
| Meters switched off | No readings, as expected. They returned within 30 s of the meters |
