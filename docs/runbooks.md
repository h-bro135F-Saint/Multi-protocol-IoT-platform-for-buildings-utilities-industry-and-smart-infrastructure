# When something is wrong

Run everything in the platform's folder on the server (`/srv/iot`), with `sudo` in front.

First look:

```
docker compose exec api python -m app.manage status     # known problems and the last backups
docker compose ps -a                                    # everything should be "Up", and "setup" should be "Exited (0)"
docker compose logs --since 30m --tail 200 worker       # or api, web, proxy, db, mqtt, chirpstack, backup
```

A program that stopped is started again by itself. `docker compose restart worker` restarts one by hand; nothing is lost by it.

## The warnings by name

Each problem is mailed once it has lasted 3 minutes, again every day, and once more when it is solved.

### status does not answer
The outside monitor reports this. If the server itself does not answer, see the hosting provider. On Oracle's free server, first see under
Compute > Instances whether Oracle [stopped it as idle](oracle-cloud.md#two-things-that-can-go-wrong), and start it again. If only the page fails, look at
`docker compose ps -a` and the logs of `proxy`, `api` and `db`. Below 1 GB of free disk the database stops: see *disk*.

If it answers "problem", the platform is reachable but something is wrong: run `app.manage status`. If that shows nothing, the worker has stopped or hangs. Look
at its log, then `docker compose restart worker`. Messages wait in the broker meanwhile.

### broker
The worker cannot reach the MQTT broker, so no readings arrive. See `docker compose logs mqtt`, then `docker compose restart mqtt`.
Devices and collectors connect again by themselves. The platform does not blame devices for silence meanwhile.

### backlog
More messages wait than the database can store. Right after an outage this is normal and shrinks. If it grows, see which part is busy with
`docker stats`, and look for one device that sends far too often (its page shows the last messages). A larger server
is the lasting answer.

### disk
See what uses it: `df -h`, `docker system df`, `du -sh /srv/iot-backups`. Old builds go with `docker builder prune` and
`docker image prune`. **Never use `docker system prune --volumes` or `docker compose down -v`: they delete the data.** Then make the disk larger, or lower
`RAW_MESSAGE_DAYS` in `.env` and run `docker compose up -d`; the old messages are then deleted bit by bit.

### mail
Emails wait. The worker's log names the reason. Usually the password in `.env` (`SMTP_PASSWORD`) has changed. After
correcting it: `docker compose up -d`. Alarms still show in the platform and on phones. Mail older than 24 hours is not sent any more.

### unknown_devices
Many messages come from devices nobody registered: a new installation not entered yet, or a neighbour's device in range. If one
MQTT login sends them, cancel that login on its device's page.

### collector_files
The connection files of a site collector last for a limited time. On its gateway's page make a new one and install it, as in
[site collector](edge-collector.md), before the date in the message. Otherwise that site stops reporting.

### backup
`docker compose logs backup` names the reason, most often a full disk. After solving it: `docker compose exec backup python3 /backup.py now`.

### restore_test
The weekly test has not worked. `docker compose exec backup python3 /backup.py test` runs it now and says what is wrong. Until it works, do
not trust the backups.

## People who cannot sign in

| What they say | What to do |
|---|---|
| Forgot the password | "Forgot password" on the sign-in page. Without email: `docker compose exec api python -m app.manage link EMAIL` and hand over the link in person or by phone |
| Lost the phone | They use one of their recovery codes. Otherwise their own administrator turns two-step sign-in off for them under People |
| The only administrator lost both | Make sure by phone, on a number you already had, that it is them. Then `docker compose exec api python -m app.manage two-step-off EMAIL` |
| "Too many tries" | Wait 15 minutes. If they were not trying, someone else was: see *incident* |

## Restore on a new server

You need the newest backup file, the private key and this repository. Tried on 27 December 2026 with a small database: 30 seconds from an empty
machine to working, once the programs were built.

1. Install Docker and the code as in [deployment](deployment.md), but do not run `make-env.sh`. If you can, use the version of the code that made the backup.
2. Put the backup in `/srv/iot-backups` and the key in `/root/key.txt`. Then:

   ```
   FILE=platform-20270101T0200.tar.age
   docker build -t iot-platform-backup infrastructure/backup
   (umask 077; docker run --rm -v /root/key.txt:/key:ro -v /srv/iot-backups:/backups:ro iot-platform-backup env /backups/$FILE > .env)
   docker compose up -d db
   docker compose run --rm -v /root/key.txt:/key:ro restore restore /backups/$FILE
   docker compose up -d --build
   shred -u /root/key.txt
   ```

3. Point the server's name to the new address, and sign in to check. Passwords, two-step sign-in, device logins and site collectors keep working,
   because the keys are in the backup.

Site collectors send what they kept since the outage. Other devices only send what they keep themselves.

To put a backup back on the **same** server, stop everything but the database first (`docker compose stop`, `docker compose up -d db`) and add
`--replace` at the end of the restore line. This deletes everything newer than the backup.

## Incident

Someone may have got in, or data may have reached the wrong person.

1. **Write down the time** you learned of it. The law counts from then: SDAIA has to be told within 72 hours if people may be
   harmed. See [Saudi checks](saudi.md).
2. **Stop it, without destroying traces.**
   - One person's account: turn it off under People. This ends all their sessions at once.
   - One device or collector: cancel its login, or make a new connection file, on its page.
   - The server itself: close its ports in the provider's firewall and make a snapshot of the disk. Do not delete or reinstall it.
3. **Find out what happened.** People, Activity log shows sign-ins, exports, commands and changes for each customer. The addresses of all
   requests are in `docker compose logs proxy`.
4. **Close the hole.** After an intrusion on the server, set up a new one from a backup made before it, and replace every secret in `.env` except `DATA_KEY`
   (the database passwords also have to be changed in the database). A new `JWT_SECRET` signs everybody out. If `DATA_KEY` leaked, turn two-step sign-in off and on
   again for everybody.
5. **Tell people**: the affected customers, and SDAIA if it applies. Say what happened, which data, what you did and what they should do.
6. **Afterwards**, write down what would have caught it earlier, and do that.

## Regularly

| When | What |
|---|---|
| Every week | Merge the update proposals on GitHub whose checks are green, then [update](deployment.md#update). Install the server's own updates |
| Every month | Check that the copies of the backups elsewhere are new |
| Every 3 months | Restore a backup on another machine, with the key from its safe place. Write down how long it took |
| Every 3 months | Ask each customer's administrator to look through their list of people |
