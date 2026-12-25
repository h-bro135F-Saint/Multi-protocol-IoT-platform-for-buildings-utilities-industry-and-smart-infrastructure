<!-- Written by app.docs. Change adapters/support.yaml or adapters/guides.yaml and run it again. -->

# Support matrix

38 catalogue models: 0 certified, 38 working on simulated devices, 0 without a profile.

**No simulated model may be sold or installed as supported.** Its data layout was made up for testing. It is blocked by the documents in the last column, and by a comparison with a real unit.

A model becomes certified by itself when `adapters/support.yaml` holds proof for every check below. Interfaces are as printed on the public product pages, read on 2026-12-25.

## Energy meters

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [Single-phase DIN-rail Modbus meter](https://saudi.matrixinfi.com/products/single-phase-din-rail-energy-meter) | Modbus RTU | modbus, v1 | simulated | manual, registers, test device |
| [Three-phase LoRaWAN DIN-rail meter](https://saudi.matrixinfi.com/products/three-phase-lorawan-din-rail-energy-meter) | LoRaWAN class C | lorawan, v1 | simulated | manual, payload, radio, test device |
| [Single-phase wall-mount meter](https://saudi.matrixinfi.com/products/single-phase-wall-mount-energy-meter) | Modbus, LoRaWAN | modbus, v1 | simulated | manual, registers, payload, radio, test device |
| [Three-phase LoRaWAN wall-mount meter](https://saudi.matrixinfi.com/products/three-phase-lorawan-wall-mount-energy-meter) | LoRaWAN | lorawan, v1 | simulated | manual, payload, radio, test device |
| [Three-phase LoRaWAN panel meter](https://saudi.matrixinfi.com/products/three-phase-lorawan-panel-meter) | LoRaWAN | lorawan, v1 | simulated | manual, payload, radio, test device |

## Water metering and leak detection

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [Water level LoRaWAN sensor](https://saudi.matrixinfi.com/products/water-level-lorawan-sensor) | LoRaWAN class A | lorawan, v1 | simulated | manual, payload, radio, test device |
| [Battery operated water meter](https://saudi.matrixinfi.com/products/battery-operated-water-meter) | LoRaWAN | lorawan, v1 | simulated | manual, payload, radio, test device |
| [12VDC powered water meter](https://saudi.matrixinfi.com/products/12vdc-powered-water-meter) | Modbus, LoRaWAN, NB-IoT | modbus, v1 | simulated | manual, registers, payload, radio, test device |
| [Water leak detection LoRaWAN device](https://saudi.matrixinfi.com/products/water-leak-detection-lorawan-device) | LoRaWAN class A | lorawan, v1 | simulated | manual, payload, radio, test device |

## Smart thermostats

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [Touchscreen LoRaWAN smart thermostat](https://saudi.matrixinfi.com/products/touchscreen-lorawan-smart-thermostat) | LoRaWAN | lorawan, v2 | simulated | manual, payload, commands, radio, test device |
| [Button press LoRaWAN thermostat](https://saudi.matrixinfi.com/products/button-press-lorawan-thermostat) | LoRaWAN class A | lorawan, v1 | simulated | manual, payload, commands, radio, test device |

## Air quality sensors

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [3-in-1 indoor air quality sensor](https://saudi.matrixinfi.com/products/3-in-1-indoor-air-quality-sensor) | LoRaWAN 868 MHz, Modbus RTU | lorawan, v1 | simulated | manual, payload, registers, radio, test device |
| [7-in-1 indoor air quality sensor](https://saudi.matrixinfi.com/products/7-in-1-indoor-air-quality-sensor) | Modbus RTU, Wi-Fi | modbus, v1 | simulated | manual, registers, test device |
| [8-in-1 indoor LoRaWAN air quality sensor](https://saudi.matrixinfi.com/products/8-in-1-indoor-lorawan-air-quality-sensor) | LoRaWAN class A | lorawan, v2 | simulated | manual, payload, radio, test device |
| [7-in-1 outdoor LoRaWAN air quality sensor](https://saudi.matrixinfi.com/products/7-in-1-outdoor-lorawan-air-quality-sensor) | LoRaWAN class A | lorawan, v1 | simulated | manual, payload, radio, test device |

## HVAC and building sensors

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [Edge controller MAI-2026](https://saudi.matrixinfi.com/products/edge-controllers) | BACnet IP, BACnet MS/TP, Modbus RTU, Modbus TCP, MQTT | bacnet, v2 | simulated | manual, objects, registers, mqtt, test device |
| [Motorized valve](https://saudi.matrixinfi.com/products/motorized-valve) | Modbus (optional) | modbus, v1 | simulated | manual, registers, test device |
| [Duct temperature and humidity sensor](https://saudi.matrixinfi.com/products/duct-temp-humidity-sensor-lorawan) | LoRaWAN | lorawan, v1 | simulated | manual, payload, radio, test device |
| [Duct CO₂ sensor](https://saudi.matrixinfi.com/products/duct-co2-sensor) | Modbus RTU, 0-10 V | modbus, v1 | simulated | manual, registers, test device |
| [Differential pressure sensor](https://saudi.matrixinfi.com/products/differential-pressure-sensor) | Modbus, 4-20 mA, 0-10 V | modbus, v1 | simulated | manual, registers, test device |
| [Actuator control](https://saudi.matrixinfi.com/products/actuator-control) | BACnet MS/TP, Modbus RTU | bacnet, v1 | simulated | manual, objects, registers, commands, test device |
| [Air velocity sensor](https://saudi.matrixinfi.com/products/air-velocity-sensor) | Modbus, 4-20 mA, 0-10 V | modbus, v1 | simulated | manual, registers, test device |
| [Digital input module](https://saudi.matrixinfi.com/products/digital-input-device) | BACnet MS/TP, Modbus RTU | bacnet, v1 | simulated | manual, objects, registers, test device |
| [Digital output module](https://saudi.matrixinfi.com/products/digital-output-device) | BACnet MS/TP, Modbus RTU | bacnet, v1 | simulated | manual, objects, registers, commands, test device |
| [Analog input module](https://saudi.matrixinfi.com/products/analog-input-device) | BACnet MS/TP, Modbus RTU | bacnet, v1 | simulated | manual, objects, registers, test device |
| [Analog output module](https://saudi.matrixinfi.com/products/analog-output-device) | BACnet MS/TP, Modbus RTU | bacnet, v1 | simulated | manual, objects, registers, commands, test device |

## Protocol converters

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [BACnet-to-MQTT converter](https://saudi.matrixinfi.com/products/bacnet-to-mqtt-convertor) | BACnet IP, BACnet MS/TP, MQTT 3.1.1, MQTT 5 | mqtt, v2 | simulated | manual, mqtt, test device |
| [MQTT-to-BACnet converter](https://saudi.matrixinfi.com/products/mqtt-to-bacnet-convertor) | MQTT 3.1.1, MQTT 5, BACnet IP | mqtt, v1 | simulated | manual, mqtt, objects, test device |
| [Modbus-to-LoRaWAN converter](https://saudi.matrixinfi.com/products/modbus-to-lorawan-convertor) | Modbus RTU, Modbus TCP, LoRaWAN class C | lorawan, v1 | simulated | manual, payload, radio, test device |

## Gateways

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [LoRaWAN outdoor gateway](https://saudi.matrixinfi.com/products/lorawan-gateway) | LoRaWAN, 4G LTE, Ethernet | lorawan gateway, v2 | simulated | manual, gateway api, radio, test device |
| [RF gateway](https://saudi.matrixinfi.com/products/rf-gateway) | Zigbee 3.0, Z-Wave Plus, Sub-GHz | mqtt, v1 | simulated | manual, gateway api, mqtt, radio, test device |
| [IoT gateway](https://saudi.matrixinfi.com/products/iot-gateway) | Modbus, BACnet, MQTT, OPC UA | collector, v2 | simulated | manual, gateway api, test device |

## Streetlight controllers

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [Single pole LoRaWAN controller](https://saudi.matrixinfi.com/products/single-pole-lorawan-controller) | LoRaWAN | lorawan, v1 | simulated | manual, payload, commands, radio, test device |
| [Double pole LoRaWAN controller](https://saudi.matrixinfi.com/products/double-pole-lorawan-controller) | LoRaWAN | lorawan, v3 | simulated | manual, payload, commands, radio, test device |

## Smart waste sensors

| Model | Interfaces listed | Simulated over | Status | Missing |
|---|---|---|---|---|
| [Waste level sensor](https://saudi.matrixinfi.com/products/waste-level-sensor) | LoRaWAN class A | lorawan, v1 | simulated | manual, payload, radio, test device |
| [Weight sensor](https://saudi.matrixinfi.com/products/waste-weight-sensor) | LoRaWAN, Modbus | lorawan, v1 | simulated | manual, payload, registers, radio, test device |
| [Proxy sensor](https://saudi.matrixinfi.com/products/waste-proxy-sensor) | LoRaWAN | lorawan, v1 | simulated | manual, payload, radio, test device |
| [GPS device](https://saudi.matrixinfi.com/products/waste-gps-device) | LoRaWAN, 4G LTE | lorawan, v1 | simulated | manual, payload, radio, test device |

## The ten checks

Section 13 of the master plan. The number of models in each state:

| Check | Done | On a simulated device only | Waiting for the manufacturer | No remote control |
|---|---|---|---|---|
| Exact model number and firmware identified | 0 | 0 | 38 | 0 |
| Manufacturer's documents stored | 0 | 0 | 38 | 0 |
| Valid and invalid messages tested | 0 | 38 | 0 | 0 |
| Units, scale, range, quality and time checked | 0 | 38 | 0 | 0 |
| Repeated, out-of-order and old messages handled | 0 | 38 | 0 | 0 |
| Values match the device's own display | 0 | 0 | 38 | 0 |
| Going silent and coming back checked | 0 | 38 | 0 | 0 |
| Remote control off until tested and approved | 0 | 4 | 0 | 34 |
| Customer, site and device links and access between customers tested | 38 | 0 | 0 | 0 |
| Guide for installing, diagnosing and replacing | 38 | 0 | 0 | 0 |

## What the documents are

- **manual**: Datasheet and installation manual for the exact model number and firmware
- **payload**: LoRaWAN payload document with sample messages and device class
- **registers**: Modbus register map: addresses, types, word order, scale and which can be written
- **objects**: BACnet object list and PICS (the maker's statement of supported services)
- **mqtt**: MQTT topics, message format and login method
- **gateway api**: Local API: device list, health, settings and access rights
- **commands**: Command document: format, allowed range and how the device confirms
- **radio**: Saudi type approval and the radio plan it covers
- **test device**: A test unit with known good readings

## Questions for the manufacturer

Where the public page contradicts itself or leaves out something the platform needs.

- **Three-phase LoRaWAN DIN-rail meter**: Which radio plan does the Saudi version use? The page lists EU868 and AS923.
- **Single-phase wall-mount meter**: Is it Modbus, LoRaWAN, or two versions? The page names both. The simulated one uses Modbus.
- **Three-phase LoRaWAN panel meter**: Which current transformers does it need, and is the ratio set in the meter? The page does not say.
- **12VDC powered water meter**: Which interface does it have? The label says Modbus and the specification says LoRaWAN and NB-IoT. The simulated one uses Modbus.
- **Water leak detection LoRaWAN device**: Does it report a cut cable separately from a leak, and how often does it send when dry?
- **Touchscreen LoRaWAN smart thermostat**: Which LoRaWAN class is it? It has mains power, so it may take commands at once. The simulated one listens only after it sends.
- **Button press LoRaWAN thermostat**: Can the setpoint be changed remotely at all? The page does not say.
- **3-in-1 indoor air quality sensor**: Is it LoRaWAN, Modbus, or two versions? The label says LoRaWAN and the specification lists both. The simulated one uses LoRaWAN.
- **7-in-1 indoor air quality sensor**: It is powered by USB-C: where does the Modbus line connect, and what does it send over Wi-Fi?
- **7-in-1 outdoor LoRaWAN air quality sensor**: Does it measure noise? The description mentions it but the list of sensors does not. Is it sold with a calibration certificate?
- **Motorized valve**: Does the Modbus version report the measured position or only the requested one?
- **Differential pressure sensor**: The range can be selected: is it set by a switch, and does the register follow it?
- **Digital output module**: What state do the relays take when the connection or the power is lost?
- **Analog output module**: What level do the outputs take when the connection or the power is lost?
- **Modbus-to-LoRaWAN converter**: How does it pack 200 registers into LoRaWAN messages, and how is a meter that does not answer reported?
- **LoRaWAN outdoor gateway**: Which packet forwarder does it run, and does it support a secure connection to our own network server?
- **RF gateway**: What does it send, and in what format? The simulated one uses the published Zigbee2MQTT format, which this gateway may not use. Which Z-Wave region is it made for?
- **IoT gateway**: Can it run Docker containers? Our site collector needs that.
- **Single pole LoRaWAN controller**: What does the lamp do when it hears nothing from the network?
- **Double pole LoRaWAN controller**: What do the lamps do when they hear nothing from the network?
- **Weight sensor**: Does it send kilograms or raw counts? The page lists both. How is it zeroed with an empty bin?
- **Proxy sensor**: It stores 1000 events: does it send each one, or a count?
- **GPS device**: What does it send over 4G, and to which server?

## What each model measures

In the simulation. A controller or module without a list is mapped point by point.

| Model | Measurements |
|---|---|
| Single-phase DIN-rail Modbus meter | Active power, Current, Energy imported, Frequency, Power factor, Voltage |
| Three-phase LoRaWAN DIN-rail meter | Active power, Current, Energy exported, Energy imported, Frequency, Power factor, Signal strength, Signal-to-noise, Voltage |
| Single-phase wall-mount meter | Active power, Current, Energy imported, Frequency, Power factor, Meter cover, Voltage |
| Three-phase LoRaWAN wall-mount meter | Active power, Current, Energy exported, Energy imported, Power factor, Reactive power, Signal strength, Signal-to-noise, Temperature, Voltage |
| Three-phase LoRaWAN panel meter | Active power, Current, Demand, Energy imported, Frequency, Power factor, Reactive energy, Reactive power, Signal strength, Signal-to-noise, Current distortion (THD), Voltage distortion (THD), Voltage |
| Water level LoRaWAN sensor | Battery, Measured distance, Water level, Tank level, Signal strength, Signal-to-noise, Stored volume |
| Battery operated water meter | Battery, Water flow, Leak, Reverse flow, Signal strength, Signal-to-noise, Temperature, Water used |
| 12VDC powered water meter | Water flow, Leak, Reverse flow, Supply voltage, Temperature, Water used |
| Water leak detection LoRaWAN device | Battery, Leak, Leak cable, Signal strength, Signal-to-noise |
| Touchscreen LoRaWAN smart thermostat | Mode, Setpoint, Signal strength, Signal-to-noise, Temperature |
| Button press LoRaWAN thermostat | Battery, Mode, Equipment, Setpoint, Signal strength, Signal-to-noise, Temperature |
| 3-in-1 indoor air quality sensor | CO₂, Humidity, Signal strength, Signal-to-noise, Temperature |
| 7-in-1 indoor air quality sensor | CO₂, Humidity, Light, PM10, PM2.5, Temperature, TVOC |
| 8-in-1 indoor LoRaWAN air quality sensor | CO₂, Humidity, Ozone, PM10, PM1, PM2.5, Signal strength, Signal-to-noise, Temperature, TVOC |
| 7-in-1 outdoor LoRaWAN air quality sensor | Battery, Carbon monoxide, Humidity, Nitrogen dioxide, Ozone, PM10, PM2.5, Signal strength, Signal-to-noise, Temperature |
| Edge controller MAI-2026 | Chosen at each installation |
| Motorized valve | Equipment fault, Valve position |
| Duct temperature and humidity sensor | Humidity, Signal strength, Signal-to-noise, Temperature |
| Duct CO₂ sensor | CO₂, Sensor |
| Differential pressure sensor | Pressure difference |
| Actuator control | Chosen at each installation |
| Air velocity sensor | Air velocity, Temperature |
| Digital input module | Chosen at each installation |
| Digital output module | Chosen at each installation |
| Analog input module | Chosen at each installation |
| Analog output module | Chosen at each installation |
| BACnet-to-MQTT converter | Bridge errors, Time since last poll, Messages waiting |
| MQTT-to-BACnet converter | Bridge errors, Time since last update, Messages waiting |
| Modbus-to-LoRaWAN converter | Bridge errors, Time since last poll, Messages waiting, Signal strength, Signal-to-noise |
| LoRaWAN outdoor gateway | Damaged packets per report, Packets received per report, Packets sent per report |
| RF gateway | Messages waiting, Radio service, Uptime |
| IoT gateway | Uptime, Readings lost to a full buffer, Readings waiting to be sent |
| Single pole LoRaWAN controller | Dimming level, Lamp energy, Lamp fault, Lamp, Lamp power, Signal strength, Signal-to-noise |
| Double pole LoRaWAN controller | Dimming level, Lamp energy, Lamp fault, Lamp, Lamp power, Signal strength, Signal-to-noise |
| Waste level sensor | Battery, Measured distance, Bin fill, Signal strength, Signal-to-noise, Temperature |
| Weight sensor | Battery, Signal strength, Signal-to-noise, Weight |
| Proxy sensor | Battery, Lid, Lid openings, Signal strength, Signal-to-noise |
| GPS device | Battery, Position, Latitude, Longitude, Signal strength, Signal-to-noise, Speed |
