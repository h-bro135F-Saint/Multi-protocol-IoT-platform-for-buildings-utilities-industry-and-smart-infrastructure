# Alarms, work orders and the technician app

## Alarm rules

A rule opens one alarm when its condition has lasted long enough, and clears it when the value passes a second threshold.
While that alarm is open, the same problem does not open another. Alarms are set under Alarm rules, by an administrator or
manager.

| Setting | What it does |
|---|---|
| Lasting at least | How long the condition must hold without a break. A gap of three missed messages starts the wait again |
| Clears at | The distance between the two thresholds stops an alarm from flickering |
| Further conditions | Up to four more readings, of any device, that must also be true. A reading that is missing or old opens no alarm and ends none |
| When the rule applies | Days and hours in the site's own time. Hours that end before they start run past midnight and belong to the day they started. An alarm already open still clears outside them |
| Escalate | If nobody acknowledges the alarm in time, everyone who runs operations and the technician are told again, once |
| Also create a work order | One per problem. If the problem returns before the work order is closed, the new alarm joins it |

**Planned maintenance** (on the Alarms page) stops new alarms for a device, or for an asset and everything inside it, for up
to a week. A problem that is still there at the end raises its alarm then.

**Snooze** puts off an alarm's escalation for a while and then reminds the office.

**A silent gateway** takes the devices behind it with it. That counts as one incident: only the gateway raises an alarm. A
device that stays silent after its gateway is back raises its own.

## Work orders

`Open → Accepted → In progress → Closed`, with `On hold` in between when needed. A technician can hand a job back with a
reason, and the office can reopen a closed one.

- Closing needs every checklist step done, a note on what was done, and a photo if the job asks for one. An alarm that has
  recovered does not close its work order. A person does.
- Scanning the label on the equipment records that the technician was there. A label of other equipment is refused.
- Photos are redrawn and made smaller on arrival, which removes the location and other hidden data in them. The customer can
  sign on the screen.
- Each priority has a time to accept and a time to finish: 30 minutes and 4 hours for high, 4 and 24 hours for medium, 1 and 3
  days for low. Change them on the Work orders page. The clock runs day and night, weekends included. Time on hold does
  not count.

## The technician app

It is the same website, opened on a phone by someone with the technician role. "Add to home screen" installs it.
On an iPhone it must be installed that way before it can show notifications.

Print the labels under Sites and assets, from the address the phones will use. Any phone camera can open one.

**Without signal**, the technician's own jobs stay readable once they have been opened with a signal. Everything done is
kept on the phone, in order, with its time, and sent when the signal returns. The page shows what is still waiting.
If the office changed the job in the meantime, the server decides: the page then says what was refused and why, and offers
to keep the note. Signing out removes the jobs from the phone, so it warns first if something is still waiting.

**https is required.** Browsers allow the camera, work without signal and notifications only on https addresses, and on
`localhost`. Put a web server that handles https in front of port 3000 before trying it on a phone.

## Notifications

Everyone with an operations role is told about alarms, and a technician about their own work. The Notifications page keeps
the list. Each person chooses email, phone, language and the lowest severity that is sent out.

- **Email**: set `PUBLIC_URL` and the `SMTP_` lines in `.env`. Until then every email goes to the demo mailbox at
  http://localhost:8025 and none leaves the computer. Several alarms within 15 seconds become one email.
- **Phones and browsers**: works without an account. The worker must be able to reach the message services of Google, Apple,
  Mozilla and Microsoft. The signing key is made on the first start and kept in the `push-keys` volume. If it is lost,
  every phone has to be allowed again.
- **SMS and WhatsApp** are not included. Both need a paid provider and, in Saudi Arabia, a registered sender name.

A failed message is tried again after 1, 5, 15, 60 and 240 minutes, and given up after 24 hours. If the worker is killed in the
moment between sending a message and recording it, that message is sent twice.

## Not tested yet

Notifications were tested against a simulated message service, with real encryption, and not against Google's or Apple's.
The app was tested in a phone-sized browser with a simulated camera, and not on a real phone.
