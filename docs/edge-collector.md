# The site collector and Modbus

A small program that runs on a computer at the site. It reads Modbus meters and sensors, keeps every reading on disk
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

   For an RS-485 adapter plugged into this computer, add `--device /dev/ttyUSB0` to `docker run`.

3. The gateway's page shows "Collector connected".
4. On the same page, add a connection for each line:

| Type | Use it for |
|---|---|
| Modbus TCP | A meter or gateway with its own network address |
| RS-485 through a network converter | A converter that passes the serial messages on unchanged ("transparent" or "RTU over TCP" mode) |
| RS-485 on this computer | An adapter in the site computer, such as `/dev/ttyUSB0`. Speed, parity and stop bits must match the meters |

5. Add each meter under Devices, with its connection and unit number.
6. On the meter's page, run the commissioning test and type in what the meter's own display shows. The comparison is
   kept with your name and time, and cannot be changed afterwards.

A test shows what the register map gives, not that the map is right. Compare every value, and compare energy or volume
again after some hours.

## What it does when something fails

| Situation | What happens |
|---|---|
| No internet | Reading goes on. Up to 1,000,000 messages are kept, then the oldest are dropped and counted on the gateway's page. Twenty meters read each minute fill that in about a month |
| Collector restarts, also without internet | It continues with the last settings it had, and nothing it kept is lost |
| A meter does not answer | Tried three times, then every 30 seconds, so it does not slow down the others on its line. Its page says why |
| Some registers of a meter fail | Nothing from that round is sent, so a set of values always belongs together |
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
- The register maps are made up for the simulator until the manufacturers' register lists arrive.
- There is no alarm yet for a connection file that is about to expire.
