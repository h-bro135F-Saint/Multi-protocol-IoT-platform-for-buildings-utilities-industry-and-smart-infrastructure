# Running it on a real server

One server holds everything. That suits a pilot and the first customers. It also means that when the server is down, the
platform is down; site collectors keep their readings and send them afterwards.

## What you need

- **A server with Linux** (Ubuntu 24.04 or newer), 4 processors, 8 GB memory and 100 GB disk to begin with. This is an estimate, not
  a load test. Watch the disk: the platform warns below 15% free.
- **A place for it.** For Saudi customers, keep it in the Kingdom. The first one is [free, at Oracle in Riyadh](oracle-cloud.md), and smaller than the line above. Intel, AMD and Arm processors all work.
- **A name** such as `iot.example.com` that points to the server's address.
- **A mail server's** name, user and password. Invitations, alarms and warnings to you all go by email.
- **A second place for backups**, outside this server.
- **An outside monitor.** Any service that opens a web page every minute and tells you when it fails.

Open only these ports in the hosting provider's own firewall. Docker goes around a firewall such as `ufw` on the server itself.

| Port | For |
|---|---|
| 80, 443 | People. Port 80 only sends them on to https and proves the name for the certificate |
| 8883 | Site collectors, with a certificate each |
| 8884 | MQTT devices, converters and RF gateways, with a login each |
| 22 | You, from your own address only, with a key instead of a password |

**A real LoRaWAN gateway cannot connect yet.** How it should depends on the gateway's model, so its encrypted connection is set up with the
first real one. See [LoRaWAN](lorawan.md).

## Set it up

1. Install [Docker Engine](https://docs.docker.com/engine/install/) and put this repository in `/srv/iot`.
2. **On your own computer**, not on the server, make the key pair for the backups with [age](https://github.com/FiloSottile/age):
   `age-keygen -o backup-key.txt`. It prints the public key. Keep the file in two safe places, such as a password manager and a
   printed copy in a safe. **Without it no backup can be opened, by anyone.**
3. On the server:

   ```
   cd /srv/iot
   sudo mkdir -p /srv/iot-backups
   sudo sh infrastructure/production/make-env.sh iot.example.com you@example.com age1... /srv/iot-backups
   ```

   This writes `.env` with new random secrets. Fill in the mail server at its end.
4. `sudo docker compose up -d --build`. The first start takes some minutes. The certificate for https is fetched by itself.
5. Open `https://iot.example.com/status`. It should answer `{"status":"ok"}`. Point the outside monitor at this address. It answers with
   an error when the database is out of reach, the worker has stopped, or one of the [warnings](runbooks.md#the-warnings-by-name) has lasted 3 minutes.
6. Make the first backup and test it: `sudo docker compose exec backup python3 /backup.py test`.
7. Check that warnings reach you: `sudo docker compose exec api python -m app.manage status` shows what is wrong now, and
   the same goes by email to the address you gave.
8. Try the [restore](runbooks.md#restore-on-a-new-server) once on another machine before the first customer depends on it.

Then add the customer: [customer onboarding](onboarding.md).

## What is different from the demo

- Only the ports above are open. The database, the API's documentation and ChirpStack cannot be reached from outside.
- There are no demo users, no simulator and no demo mailbox. The platform refuses to start with a demo password or a short key.
- Sign-in cookies travel over https only, and browsers are told to use https for a year.
- Raw messages are deleted after a year (`RAW_MESSAGE_DAYS`). The readings taken from them stay.

ChirpStack's own screens are seldom needed. To see them, first run `ssh -L 8080:localhost:8080 your-server`, then open
http://localhost:8080 on your computer. The password is `CHIRPSTACK_ADMIN_PASSWORD` in `.env`.

## Backups

Every night at 02:00 (`BACKUP_AT`) the database, ChirpStack's database, the certificates, the keys and `.env` go into one encrypted file. It
keeps one for each of the last 14 days, 8 weeks and 12 months. Once a week the newest backup is restored into a separate
database and its rows are counted. You are told when no backup has worked for 30 hours or no test for 35 days.

The server holds only the public key, so a stolen server or a stolen backup cannot be read. **The files are still on the same machine.
Copy them elsewhere every day**, from the other machine, so that an intruder on the server cannot delete the copies:

```
0 4 * * *  rsync -a server:/srv/iot-backups/ /backups/iot/
```

At worst a day of work is lost: what was measured or changed since the last backup. Set `BACKUP_AT` and the nightly
copy with that in mind.

## Update

```
cd /srv/iot
sudo docker compose exec backup python3 /backup.py now
sudo git pull
sudo docker compose up -d --build
```

The database changes itself to the new version at the start. People see an interruption of about a minute, and devices send again what was
not confirmed. An update cannot be taken back by starting the old version, so to go back, restore the backup with the
old version of the code.
