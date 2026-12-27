# Reports and planning

Reports are under Reports, the planned work under Planning. Administrators and managers change settings, operators can also set
a group at once and make collection rounds, everyone else can look.

## Reports

Seven reports, each for a day, a week (from Sunday) or a month in the site's own time: energy, water, air quality, air
conditioning, streetlights, waste, and alarms and maintenance. Each can be downloaded as a spreadsheet (CSV), printed or saved
as PDF, and sent by email. Every download and every email is written to the audit log.

How the figures are made:

| Figure | How |
|---|---|
| Usage | What the meter's counter gained. Not worked out from power |
| Counter starts again, or a unit is replaced | What was counted before and after is added up. The step between them is not usage |
| One wrong reading | Left out when the next reading carries on from the one before it |
| Device was silent | The amount gained is spread evenly over the silence. The report shows for how many hours that was done |
| Meter behind another meter | Switch it off under Report settings, or its usage is counted twice in the site's total |
| Cost | Usage times your own price, by the day it was used, with an optional second price above a monthly amount. Not the utility's bill: fixed charges and tax are not in it |
| Change | Against the period before. While a period is running, against the same length of the last one |
| Emptied bin | The level drops by 25 points, or the weight by more than half |
| Expected readings received | Counted against how often the device should report, from the day it was added |

A wrong reading that is the newest one shows until the next reading arrives.

**Prices are yours to enter.** The platform does not know tariffs, because they change and differ by type of customer. The
prices in the demo are made up.

### Air limits

You can set your own limit for each site. Until then these are used:

| Measurement | Limit | Average over | From |
|---|---|---|---|
| PM2.5 | 15 µg/m³ | 24 hours | [WHO air quality guidelines 2021](https://www.ncbi.nlm.nih.gov/books/NBK574591/) |
| PM10 | 45 µg/m³ | 24 hours | the same |
| Nitrogen dioxide | 13 ppb (25 µg/m³) | 24 hours | the same |
| Ozone | 51 ppb (100 µg/m³) | 8 hours | the same |
| Carbon monoxide | 3.5 ppm (4 mg/m³) | 24 hours | the same |
| CO₂ | 1000 ppm | 1 hour | Common practice for judging fresh air. It is not a health limit, and ASHRAE 62.1 does not set it |
| Temperature, humidity | 20 to 26 °C, 30 to 60 % | 1 hour | Common practice for comfort |

They are not Saudi legal limits. Enter those yourself where they apply. The sensors in the demo are simulated, and a low-cost
sensor is not a reference instrument.

### Reports by email

When a period is over, its reports go out at the hour you choose. Only people with an account in the organisation can receive
them. After an outage only the newest period is sent. Email has to be set up first, see [operations](operations.md).

## Timed settings

A timed setting gives lamps or thermostats a value at fixed times, or with sunrise and sunset, which need the site's position.

- It only works for devices whose remote control an administrator has turned on, and every value is checked against what the
  model allows. Each command is on record like one sent by hand, in the name of whoever last saved the timed setting.
- The worker looks at what should hold now. After an outage it sends that, and not the steps that were missed.
- A step that a device does not confirm is tried four times. Then the office is notified.
- A device can follow only one timed setting for the same thing.
- A command sent by hand, or "Set all now", holds until the next time in the list.

Do not rely on this alone for road lighting or anything else where darkness is a danger: a lamp that hears nothing stays as it is.
Keep the lamp's own light sensor or clock as a fallback.

## Planned maintenance

A plan makes a work order for every due day, some days ahead if you want. It never opens a second one while the last is
unfinished; if several due days pass, one work order stands for them. A plan for the 31st falls on the last day of shorter months.

## Collection rounds

Bins with a level sensor are listed fullest first, with an estimate of when each is full. Choose some, and the platform works out
an order to visit them and makes one work order with a step for each bin.

The order is made over straight lines: go to the nearest next bin, then undo detours. It knows nothing of streets, traffic
or the truck's size, so the real drive is longer. For real roads, connect a routing service later. The map is drawn by the platform itself. "Directions"
opens Google Maps with that bin's position, only when somebody presses it.

## Not tested yet

The plan asks that a pilot customer checks the reports and the daily work against a real site. That is still to do. Until
then, compare one month of energy and water with the utility's meter and bill.
