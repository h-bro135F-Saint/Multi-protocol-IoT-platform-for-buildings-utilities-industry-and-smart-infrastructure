# The public demo on Vercel

A link that opens for anyone, for free, with simulated devices only. **Real devices cannot connect to it.** For those see [the free server](oracle-cloud.md).

Vercel runs code only while someone is asking for something. The platform's worker, MQTT broker and ChirpStack must run all the time, so they are not there. Instead the API plays the simulated devices itself while a dashboard is open
(`backend/app/demo.py`). Their messages take the normal path: decoding, storage, alarms, work orders, reports. When someone comes back after hours, the time in between is filled in within a few minutes.

| Works | Does not |
|---|---|
| Live readings every 20 seconds, charts, reports, early warnings | MQTT, Modbus, BACnet and LoRaWAN connections from outside |
| Alarms, work orders, the technician's app, planned maintenance | Emails and notifications to phones |
| Commands to simulated lights and thermostats | Reading a wired device now, searching for controllers |
| Adding the three spare sensors from the README | Changing passwords and people, so that no visitor can lock out the others |

## Set up

1. Vercel project linked to this repository. `vercel.json` describes the two parts, the dashboard and the API.
2. In the project under **Storage**, create a **Neon** database, Free plan, Frankfurt, and connect it. That sets `DATABASE_URL` and `DATABASE_URL_UNPOOLED`.
3. Environment variables: `JWT_SECRET` and `DATA_KEY` (32 or more random characters each), and `DEMO_PASSWORD` (12 or more; not the one from the README).
4. Deploy. The build creates the tables and the demo customers.
5. Open `/api/v1/demo/warm` a few times, until `still_to_fill` is 0. It fills in four weeks of history and needs no sign-in.

The demo users are those in the [README](../README.md#run-it). `DEMO_PASSWORD` counts only the first time: people keep the password they were made with.

## What is free

Vercel's Hobby plan is for [personal or non-commercial use](https://vercel.com/legal/terms#4-hobby-plan): showing the work, not serving customers. It includes 4 hours of computing a month. Neon's free plan includes 1 GB of storage and 100 compute hours a month.
When either is used up the demo stops until the next month, and nothing is charged. Raw messages are deleted after a day and readings after 36 days.
Neon has only the open-source part of TimescaleDB, so hourly values are worked out on each request instead of being kept.
