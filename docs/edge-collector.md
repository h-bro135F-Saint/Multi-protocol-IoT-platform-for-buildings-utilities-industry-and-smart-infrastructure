# The site collector, Modbus and BACnet

A small program that runs on a computer at the site. It reads Modbus meters and BACnet controllers, keeps every reading on disk
until the platform has confirmed it, and sends them over an encrypted connection. It only reads: there is no code in it
that writes to a device.

It opens one outgoing connection, to port 8883 of the platform. Nothing at the site has to accept connections from
the internet.

## Before a real site

1. In `.env`, set `COLLECTOR_HOST` to the server's public name and `COLLECTOR_BIND` to `0.0.0.0`. Open port 8883 in the
   server's firewall. Run `docker compose up -d`, then make the connection files, because the address is written into them.
2. Back up the `collector-ca` volume. It holds the key that signs every connection file. If it is lost, every site needs
   a new file. If it is stolen, someone could pretend to be a site.

## Install at a site

You need a computer with Docker that stays on, and its clock must be set automatically: readings carry its time.

1. In the platform, add the gateway (model "IoT gateway") and open its page. Under Site collector, choose Make connection
   file. The file holds a secret key and is offered only once.
2. Copy the repository's `collector` folder and the file to the site computer, then:

```
docker build -t collector collector
sudo chown 10001 collector.json && sudo chmod 400 collector.json
docker run -d --name collector --restart unless-stopped \
  -v "$PWD/collector.json:/access/collector.json:ro" -v collector-data:/data collector
```

   For an RS-485 adapter plugged into this computer, add `--device /dev/ttyUSB0` to `docker run`. For BACnet, add
   `--network host`, because controllers are found by broadcast. That needs Linux, and UDP port 47808 must be free and
   open in the computer's firewall.

3. The gateway's page shows "Collector connected".
4. On the same page, add a connection for each line:

| Type | Use it for |
|---|---|
| Modbus TCP | A meter or gateway with its own network address |
| RS-485 through a network converter | A converter that passes the serial messages on unchanged ("transparent" or "RTU over TCP" mode) |
| RS-485 on this computer | An adapter in the site computer, such as `/dev/ttyUSB0`. Speed, parity and stop bits must match the meters |
| BACnet/IP network | Controllers in the building network. See below |

5. Add each Modbus meter under Devices, with its connection and unit number.
6. On the meter's page, run the commissioning test and type in what the meter's own display shows. The comparison is
   kept with your name and time, and cannot be changed afterwards.

A test shows what the register map gives, not that the map is right. Compare every value, and compare energy or volume
again after some hours.

## BACnet controllers

Ask whoever runs the building system for the network range, a device number (instance) no controller uses, and permission to
connect. The number goes into the connection as the collector's own device number.

1. Add a connection of the type BACnet/IP network on the gateway's page. If the controllers are behind a network router,
   also enter the address of the broadcast relay (BBMD) on their side.
2. Choose Find controllers, and add the ones to read. Controllers on an MS/TP line appear too, through the BACnet
   router that joins the line to the network. The collector does not connect to an MS/TP line directly.
3. On the controller's page, list its points and choose the ones to read. For each, choose what it measures. The factor and
   offset are filled in when the unit is known: value = raw x factor + offset. Two points that measure the same thing
   need different part names. A point can belong to another asset than the controller, such as a room it serves.
4. Run the commissioning test and compare with the controller's own display or the building system.

Points are read at the device's interval. Change notifications (COV) are not used, because a lost notification looks the same as a value that
does not change. Up to 15 points are asked for at once, or one property at a time if the controller cannot do that.
A point that is out of service or reports a fault is stored as a sensor fault and does not raise value alarms.

**Points are never written.** The collector contains no code for it. Writing would need its own safety approval, as the plan says.

## What it does when something fails

| Situation | What happens |
|---|---|
| No internet | Reading goes on. Up to 1,000,000 messages are kept, then the oldest are dropped and counted on the gateway's page. Twenty meters read each minute fill that in about a month |
| Collector restarts, also without internet | It continues with the last settings it had, and nothing it kept is lost |
| A meter does not answer | Tried three times, then every 30 seconds, so it does not slow down the others on its line. Its page says why |
| Some registers of a meter fail | Nothing from that round is sent, so a set of values always belongs together |
| Some points of a controller are gone | The others are still sent. The page names the missing ones |
| Two controllers use the same number | Neither is read, and the page says so |
| Settings changed in the platform | Sent within seconds. The page says when the collector has taken them over |

## Replacing the connection file

Do this if the file may have been copied, if the computer is replaced, or before the date on the gateway's page. A file
lasts two years. The old one stops being accepted at once. The collector keeps its readings; put the new file in place
of the old one and run `docker restart collector`. Do not delete the `collector-data` volume.

The server's own certificate also lasts two years and is renewed whenever the platform starts, so restart
the platform at least once a year.

## Limits

- Modbus RTU and TCP only. Modbus ASCII and encrypted Modbus are not supported.
- Tested on simulated meters over TCP, over a serial converter protocol and over a virtual serial port. **It has not yet read a
  real meter, or a real RS-485 cable.**
- BACnet was tested with simulated controllers over BACnet/IP, one of them behind a simulated MS/TP router. **It has not yet read a real
  controller.** BACnet/SC and IPv6 are not supported. At most 500 points of a controller can be read.
- The register maps are made up for the simulator until the manufacturers' register lists arrive.
- There is no alarm yet for a connection file that is about to expire.
