# Architecture, as built in sprint 1

```
simulator ── MQTT ──> mosquitto ──> worker ──> PostgreSQL + TimescaleDB <── api <── web
                                     │  connectors: protocol -> native message
                                     │  adapters:   profile  -> standard envelope
                                     └─ rules -> alarms -> work orders
```

The worker is the only writer of telemetry. The API never talks to devices, and nothing here sends commands to
equipment: control stays off until the plan's safety steps are designed.

## The path of a message

1. The broker keeps each message until the worker confirms it. The worker confirms only after the database commit.
2. The connector (`connectors/parse.py`) reads the transport: a ChirpStack-style LoRaWAN uplink, a Modbus register
   block, BACnet object values, or plain MQTT.
3. The device is found by its identifier. A message through an edge collector is accepted only for devices linked
   to that collector.
4. The profile (`adapters/profiles/*.yaml`) turns it into metrics with units and a quality flag.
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

Times are stored in UTC and shown in the site's time zone. The device's time and the server's time are both kept.

## Customer separation

Every query in the API filters by the customer in the signed session. Composite foreign keys make the database
itself refuse a row that links two customers. `tests/test_api.py` tries to read and change another customer's data
through each API group, and checks that every route needs a session.

Still to do before real customers: PostgreSQL row-level security as a second layer, as the plan says; TLS on MQTT
and HTTP; a separate login per device on the broker; limits on login attempts; password change and MFA.

## Choices that differ from the plan

- **No Redis or Celery yet.** One worker process covers ingestion and the silence check. Add them when there are
  scheduled reports or command queues.
- **ChirpStack is not running.** The simulator publishes in the shape ChirpStack v4 uses, so the connector should
  carry over in phase 3, but that has not been tried against a real ChirpStack server.
- **Modbus and BACnet arrive over MQTT** as an edge collector would forward them. The collector itself is phase 4.

## Restart tests

Numbered messages were sent at 10 per second while parts were stopped, then counted in the database.

| Stopped during the run | Sent | Stored once |
|---|---|---|
| Worker killed, database killed, broker restarted | 420 | 420 |
| Broker killed while the worker was also down | 250 | 250 |

This was one run of each on one computer, not a load test.
