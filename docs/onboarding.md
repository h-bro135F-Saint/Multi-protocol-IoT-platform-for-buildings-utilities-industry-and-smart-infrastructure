# A new customer, from contract to handover

## Before the visit

- [ ] Agreement signed, with the [service levels](templates/service-agreement.md) filled in
- [ ] [Saudi checks](saudi.md) done for this customer: hosting, permit, approval of each device
- [ ] List of devices: model, serial number, place, what it should measure, who owns the network it uses
- [ ] Every model checked in the [support matrix](support-matrix.md). **No model has been tested on real hardware yet.** Test one of each on a desk first
- [ ] The customer names one administrator, and who should hear of alarms at night

## Create the customer

On the server:

```
sudo docker compose exec api python -m app.manage add-customer --slug acme --name-en "Acme" --name-ar "أكمي" \
  --site-en "Head office" --site-ar "المقر الرئيسي" --admin-name "Sara" --admin-email sara@acme.example
```

It prints a link that works once, for 7 days. Send it to the administrator. The customer begins with one site and one alarm rule, for devices
that stop reporting. The operator of the server has no account in the customer's platform unless the customer invites them.

## With the customer's administrator

- [ ] Choose a password, turn on two-step sign-in and put the recovery codes somewhere safe
- [ ] Under People, require two-step sign-in for everybody
- [ ] Invite a second administrator, so that nobody is locked out when one leaves
- [ ] Invite operators, technicians and viewers with the smallest role that is enough
- [ ] Buildings, floors, rooms and equipment under Sites and assets

## On site

- [ ] Install by the guide on each model's page in the Catalogue, and add each device: [adding a device](device-onboarding.md)
- [ ] **Compare every meter with its own display** and write both down. A wrong factor is the most common mistake
- [ ] Unplug one device of each kind and see the "not reporting" alarm arrive
- [ ] Remote control stays off. Turn it on for one device at a time, with someone standing beside it

## Handover

- [ ] Alarm rules agreed with the people who will answer them, and each one tried once
- [ ] A technician has closed one work order on their own phone, also without signal
- [ ] Prices and air limits entered under Report settings
- [ ] The customer knows who to call, and when someone answers
- [ ] Pilot begins: use the [pilot report](templates/pilot-report.md)

## When a customer leaves

Download the reports they want to keep. Take their devices out of service and turn their accounts off. **There is no button yet that exports or deletes a whole
customer**; it is done by hand in the database, and backups still hold their data for up to 12 months. Say so in the agreement.
