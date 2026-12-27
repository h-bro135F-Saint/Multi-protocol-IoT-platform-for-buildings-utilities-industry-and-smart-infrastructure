# Early warnings

An alarm needs a limit that somebody typed in, and it comes when the limit is passed. An early warning needs no limit: the
platform compares each reading with the same device's own past weeks. It finds three things.

| Warning | Meaning | Example |
|---|---|---|
| Unusual | The reading is far from what it usually is at this hour | A pipe leaks at night, or cooling is left on after closing |
| Heading for a limit | A slow change will reach the limit of an alarm rule, and roughly when | A bearing wears out, a filter fills, a battery runs down |
| Unchanged | A reading that always moves has been the same for a day | A sensor or a meter has stopped |

**It has only been tried on invented data.** How good it is at a real site is not known until it has run at one.

## What people see

The page **Planned maintenance > Early warnings** lists them, the nearest date first, each with a chart of what led to it.
Managers and operators can:

- make a work order from it;
- say **Not a problem**, which ends it and keeps it quiet for 30 days;
- say **This is normal now** after a lasting change, such as a new machine. The usual values are then learned anew, which takes
  two weeks.

Nothing else happens by itself. A warning opens no work order and nobody is reminded of it. The office gets one notification
inside the platform. An email or a message to the phone is sent only if a limit will be reached within two weeks, or to people who
chose to receive everything from "Information" up. It ends by itself when the reading has been as usual for a day. During planned
maintenance no new ones are made.

## How it works

The statistics are in `backend/app/patterns.py`, without a trained model, so every warning can be explained from its chart.
The worker runs them ten minutes after each hour (`backend/app/early.py`).

**Unusual.** Once a day the platform learns from the last 35 days what a reading usually is for each hour of a working day and of a
weekend day (Friday and Saturday), as the median. The usual range is five times the usual spread to each side, and never narrower than a
difference that matters (`WATCHED` in `early.py`). Three hours in a row outside it make a warning. Meters are judged by what they
counted in each hour.

Some faults hide in single hours, because the hours themselves differ a lot. So the average of 24 hours is judged as well,
with its own and much narrower range. Two days in a row outside it make a warning.

What a warning was about is not learned from, so a leak that nobody repairs does not become the usual.

**Heading for a limit.** Once a day the platform draws a straight line through the middle values of the past days (the Theil-Sen method) and
only goes on if there is clearly a trend (the Mann-Kendall test). It leaves out what was before the last sudden step back, such as a
filter change. The limit is the one of an alarm rule for this reading; a battery without a rule is measured against 15%. It looks at most 60
days ahead, and at most twice as far ahead as there are days to look back on. The likely range beside the date held the true day in at least nine of
ten invented cases. They wear at a steady speed, which real equipment often does not.

**Unchanged.** At least 20 of the last 24 hours have readings and all of them are the same, though this reading normally moves in nearly
every hour.

## How well it works on invented buildings

`PYTHONPATH=backend:. python -m simulator.trial 60` invents 60 readings of each kind over 70 days, with busy and quiet days, a holiday, late
evenings and slow seasonal change, and puts faults into copies of them.

| | |
|---|---|
| False warnings, energy | 0.03 for each meter and month |
| False warnings, water | 0.12 for each meter and month |
| False warnings, temperature and vibration | none |
| Leak of 0.25 m³/h | 90% found within a week, usually after 3 hours |
| Air conditioning left on at night | all found, usually after 3 hours |
| A machine that takes 50% more | 95% found, usually after 14 hours |
| A machine that takes 15% more | 25% found |
| Supply air 3 °C too warm, bearing 10 °C hotter, vibration doubled | all found after 3 hours |
| Steady wear, two weeks or less before its limit | all found; the middle forecast is 0.4 days wrong |
| Wear that began halfway through the weeks looked at | 98% found; the middle forecast is 2.1 days wrong |

The same people wrote the checks and the invented buildings, and the wear in them follows a straight line. Expect more false warnings and later
finds at real sites, and tune `WATCHED` with the first ones.

## What it cannot do

- **Find a fault that was there from the first day.** The device's own past is all it knows. Use alarm rules for that.
- **Say anything in the first two weeks.** The comparison of whole days takes three.
- **Know the calendar.** Ramadan hours, school holidays or a festival look unusual. Answer them with "Not a problem".
- **Say what is wrong.** It says which reading is odd, since when and by how much.
- **Replace safety devices** or the inspections a maker or a regulation asks for.
- Weekends are Friday and Saturday everywhere; a site with another weekend needs `WEEKEND` in `patterns.py` changed.

## In the demo

A freshly started demo invents five weeks of history for two devices: the booster pump, whose vibration has been rising for
three weeks towards a limit (also invented), and the irrigation water meter, which has counted a leak for two days. A demo that was started
before this feature stays as it was.
