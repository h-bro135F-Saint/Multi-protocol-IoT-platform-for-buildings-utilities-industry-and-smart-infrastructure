<!-- Written by app.docs. Change adapters/support.yaml or adapters/guides.yaml and run it again. -->

# Commissioning guides

Installing, checking, diagnosing and replacing, by how the device is reached. Every model's page in the platform shows the same steps in English and Arabic. The manufacturer's manual decides on wiring, tools and safety.

## LoRaWAN sensors and controllers

For: Three-phase LoRaWAN DIN-rail meter, Three-phase LoRaWAN wall-mount meter, Three-phase LoRaWAN panel meter, Water level LoRaWAN sensor, Battery operated water meter, Water leak detection LoRaWAN device, Touchscreen LoRaWAN smart thermostat, Button press LoRaWAN thermostat, 3-in-1 indoor air quality sensor, 8-in-1 indoor LoRaWAN air quality sensor, 7-in-1 outdoor LoRaWAN air quality sensor, Duct temperature and humidity sensor, Modbus-to-LoRaWAN converter, Single pole LoRaWAN controller, Double pole LoRaWAN controller, Waste level sensor, Weight sensor, Proxy sensor, GPS device.

### Install

1. Before mounting, note the DevEUI and AppKey printed on the device or its box.
2. Make sure the gateway is online and its radio plan matches the device and the Saudi approval.
3. Add the device in the platform with both numbers, its asset and how often it sends. Then switch it on.
4. Mount it, close the enclosure, and read the signal margin again in its final position.

### Check

1. Its page shows Joined and Sending. A margin below 5 dB is weak: move the device or the gateway.
2. Wait for three messages in a row at the expected interval.

### Find a fault

1. Gateway not reporting: check its power and internet first. Its devices are probably fine.
2. Has not joined: check that it is on, in range, and that the DevEUI is right.
3. AppKey does not match: correct it on the device's page.
4. Joined but silent: check the battery, the range and the sending interval.
5. Messages rejected: the device's firmware does not match the profile. Open the message and keep it for the manufacturer.

### Replace

1. On the device's page choose Replace device, and enter the new unit's DevEUI and AppKey. History, alarm rules and the asset stay.
2. Switch the old unit off. The network no longer accepts it.
3. Do the checks again. Remote control is off until an administrator turns it on for the new unit.

## LoRaWAN gateway

For: LoRaWAN outdoor gateway.

### Install

1. Get the radio plan and antenna confirmed for Saudi Arabia before switching the gateway on.
2. Mount it high and in the open, with the antenna connected before the power.
3. Add it in the platform with its gateway EUI, and point it at the network server over a secure connection.

### Check

1. Its page shows Online for ten minutes without a gap.
2. A device at the far end of the site joins, with a margin of 5 dB or more.

### Find a fault

1. Not reporting: check power, network cable or SIM, then the server address.
2. Online but no device is heard: check the antenna and the radio plan.

### Replace

1. On the gateway's page choose Replace device and enter the new EUI. Its devices need no change.
2. Return the old one to factory settings before it leaves the site.

## Modbus devices

For: Single-phase DIN-rail Modbus meter, Single-phase wall-mount meter, 12VDC powered water meter, 7-in-1 indoor air quality sensor, Motorized valve, Duct CO₂ sensor, Differential pressure sensor, Air velocity sensor.

### Install

1. Have a licensed electrician wire it, with the supply isolated.
2. Give it a unit number no other device on the line uses, and the line's speed, parity and stop bits.
3. On RS-485, run one line from device to device and fit a 120 ohm resistor at both ends only.
4. Add it in the platform with its connection and unit number.

### Check

1. Run the commissioning test on its page and type in what its own display or a reference instrument shows.
2. Repeat with a different load or condition, so that a wrong scale cannot match by chance.

### Find a fault

1. No answer: check power, unit number, then the two wires A and B, which may be swapped.
2. The whole line is silent: check the converter and its connection on the gateway's page.
3. Works now and then: check the end resistors, the shield and two devices with the same number.
4. Values far off: the register map does not match this firmware. Do not correct it by hand; get the right map.

### Replace

1. Note the last reading of the old unit, then set the new one to the same unit number and line settings.
2. On the device's page choose Replace device and enter the new identifier. History, alarm rules and the asset stay.
3. Run the commissioning test again.

## BACnet controllers and modules

For: Edge controller MAI-2026, Actuator control, Digital input module, Digital output module, Analog input module, Analog output module.

### Install

1. Agree a device number with whoever runs the building system. Every number in the network must be different.
2. On an MS/TP line, set a free address and the line's speed. The platform reaches it through a BACnet router.
3. On the gateway's page choose Find controllers and add it. Then choose its points and what each one measures.

### Check

1. Run the commissioning test and compare every point with the controller's display or the building system.
2. For each input, change the real signal once and see the right point change.

### Find a fault

1. Not found: check the network range, the device number, and the relay (BBMD) if there is a router between.
2. Two devices with one number: neither is read. Change one of them.
3. One point shows a sensor fault: the controller itself reports it as faulty or out of service.

### Replace

1. Give the new unit the same device number, address and program as the old one.
2. On the device's page choose Replace device and enter the new identifier. The chosen points stay.
3. Run the commissioning test again for every point.

## MQTT gateways and converters

For: BACnet-to-MQTT converter, MQTT-to-BACnet converter, RF gateway.

### Install

1. Add it in the platform and create its login on its page. The password is shown once.
2. In the device, enter the server, port, login and topic shown there, and load the platform's certificate.
3. Choose which of its values to keep and what each one measures.

### Check

1. Its page shows Connected, and each value matches the source device's own display.
2. Unplug one device behind it: only that device goes offline.

### Find a fault

1. Never connected: check the port, the certificate and the clock, then make a new login.
2. Connected but no readings: the topics arriving are listed on its page. Compare them with the chosen values.

### Replace

1. On the device's page choose Replace device and enter the new identifier. The old login stops at once.
2. Create a login for the new unit and repeat its settings. The chosen values and the devices behind it stay.

## IoT gateway with the site collector

For: IoT gateway.

### Install

1. Set the computer to start by itself after a power cut and to keep its clock right automatically.
2. Add the gateway in the platform, make its connection file and install the site collector with it.
3. Add a connection for each Modbus line and BACnet network.

### Check

1. Its page shows Collector connected and the settings as taken over.
2. Unplug the internet for ten minutes. Afterwards the charts must have no gap.

### Find a fault

1. Not connected: check the computer, its internet and its clock, then the date on the connection file.
2. Connected but one line is silent: its page names the connection and the reason.

### Replace

1. Install the collector on the new computer. On the gateway's page make a new connection file, which stops the old one.
2. If the old disk works, copy the collector-data volume first, so readings not yet sent are kept.

## What to compare, by family

### Energy meters

- With a known load running, compare voltage, current and power on each phase. Negative power means a current transformer is the wrong way round.
- Compare the energy counter with the display now and again after 24 hours.

### Water metering and leak detection

- Meter: run a measured volume, such as 100 litres, and compare the counter. The arrow on the body must follow the flow.
- Tank: measure the sensor height with a tape, enter it, and compare the level with the tank's own gauge.
- Leak cable: wet it at the far end with a cloth. The alarm must appear, and clear after drying.

### Smart thermostats

- Compare the temperature with a reference thermometer beside it after 30 minutes.
- Change the setpoint on the wall: the platform must show it. Then try a remote command with someone in the room.

### Air quality sensors

- Let it warm up as its manual says, then compare it with a calibrated instrument beside it for an hour.
- Outdoors with clean air, CO₂ should read near 420 ppm.

### HVAC and building sensors

- Compare each value with a reference instrument at the same place in the duct or pipe.
- For a valve, damper or output, compare the reported position with what is seen on the equipment, fully open and fully closed.

### Protocol converters

- Compare three values from different source devices with their own displays, not with the converter's screen.

### Gateways

- Record its position, serial number and firmware version in the site file.

### Streetlight controllers

- In daylight with the pole closed off, switch the lamp on, off and to 50%. Someone at the pole must confirm each step.
- Two channels: check that channel 1 and 2 are the lamps you think they are.

### Smart waste sensors

- Level: enter the measured distance when empty and full, then compare with a half-filled bin.
- Weight: compare the empty bin and a known weight. Lid: open it ten times and compare the count.
- GPS: compare the position with a phone, outdoors.
