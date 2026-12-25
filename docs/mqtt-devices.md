# MQTT devices, converters and RF gateways

Use this for equipment that can send MQTT by itself: a sensor or controller with an MQTT setting, a BACnet-to-MQTT
converter, or a Zigbee gateway. What it sends is up to its maker, so each value is given its meaning on screen.

**Tested on simulated devices only.** The health reports of the two BACnet converters and the message layout of the
Modbus-to-LoRaWAN converter were made up. The catalogue's own converters and RF gateway need their manufacturers'
documents before they can be called supported.

## Connect one

1. Devices, Add device. Choose the converter or gateway model, or "Other MQTT device".
2. On its page choose "Make a login". Write the password down: it is shown once.
3. Download the server's certificate from the same page.
4. In the device, enter the address, port 8884, user name and password. Turn TLS on and load the certificate as the
   trusted authority. Set its topic beginning (often called base topic or prefix) as the page shows.
5. When messages arrive, "Look at the newest messages" lists the values. Choose the ones to use and what each measures.
6. Compare the readings with the device's own display under Commissioning test.

Before a device outside this computer can connect, set `COLLECTOR_HOST` in `.env` to the server's public name and
`DEVICE_BIND` to `0.0.0.0`, open port 8884 in the firewall, and restart.

A login may write only below `from-device/{user name}/` and read only below `to-device/{user name}/`. It allows one
connection at a time. Replacing it cuts the old one off within a few seconds.

## Equipment behind a gateway or converter

A gateway or converter is a device of its own, and so is each thing behind it. The page of the gateway lists what it has
passed on. "Add device" beside an entry registers it with its topic filled in. Every reading then keeps both identities,
and the pages tell a silent sensor from a silent gateway.

**Zigbee.** The gateway model reads the messages that [Zigbee2MQTT](https://www.zigbee2mqtt.io) publishes. Set its
`base_topic` to `from-device/{user name}`, and `advanced.last_seen` to `ISO_8601` so that readings carry their time. The
platform only listens: it does not pair, switch or configure Zigbee devices. Its settings messages, which can hold the
network key, are dropped. Z-Wave and sub-GHz devices are not covered.

**Modbus to LoRaWAN.** This converter joins like any LoRaWAN sensor. Which register is in which numbered slot is set in the
converter; what a slot measures is chosen on its page. A register it could not read is shown as a sensor fault.

## Readings for a building system

An MQTT-to-BACnet converter shows platform readings to a building system. On its page choose the readings and a name for
each. It receives them on `to-device/{user name}/{name}`, at every change and at least once a minute:

```
{"value": 41.2, "unit": "%", "state": "good", "time": "2026-01-01T09:00:00+00:00"}
```

`state` is `bad` when the sensor is silent, faulty or out of range, and the converter should then mark its object as
not reliable. If no message comes for three minutes, it should do the same.

Nothing read from BACnet, or received through a BACnet converter, can be chosen. That is what keeps a value from going round
in a loop. No commands travel this way.

## Health

| Shown | Meaning |
|---|---|
| Sending messages, with a time | The login is in use. Any message counts, not only readings |
| Messages waiting, bridge errors | From the converter's own report |
| Time since last poll, time since last update | How fresh the converter's other side is |
| Radio service | Zigbee2MQTT's own state. The broker reports it as stopped when the gateway's connection breaks |

The "Device not reporting" alarm covers gateways and converters as well as the equipment behind them.

## Limits

- The device must let you set the beginning of its topics.
- A reading without its own time gets the time of arrival. After an outage of the platform such readings all get the time
  at which they were finally processed, and a message delivered twice can be stored twice. A time is used when it is in a top-level field named
  `time`, `timestamp`, `ts`, `observed_at`, `last_seen` or `response_time`, as seconds, milliseconds or ISO text with a time zone.
- A message that the broker repeats on connecting is not stored as a new reading unless it carries its own time.
- 500 topics for each login are kept for choosing values, and 64 KB for each message.
