# Security: what is in place, and what is not

A review of our own work in December 2026. **No outside party has tested it.** Have a penetration test done before the first paying customer.

## In place

| Plan | How |
|---|---|
| Encrypted connections | https for people, MQTT over TLS for collectors and devices. The server renews its own certificate |
| A credential for each device | LoRaWAN keys, a certificate for each collector, a login for each MQTT device. Each can be replaced or cancelled alone |
| Roles | Administrator, manager, operator, technician, viewer. Tests try what each may not do |
| Customers kept apart, twice | Every query names the customer. If one forgets, the database itself (row-level security) shows only the signed-in customer's rows |
| Sign-in | Passwords stored with Argon2, at least 12 characters. Two-step sign-in with an authenticator app, which a customer can require. Limits on wrong passwords and codes. Signing out ends the session on the server |
| Secrets at rest | Two-step secrets are encrypted with `DATA_KEY`. Links and sessions are stored as hashes only. Backups are encrypted to a key that is not on the server |
| Commands | Off for each device until an administrator turns them on. Checked against limits, need a reason, are logged and confirmed |
| Record of who did what | Sign-ins, people, settings, commands, exports, alarms. The part that serves people can add to the record but not change or delete it |
| Web pages | A strict content security policy, no foreign scripts, no embedding in other sites |
| The server | The website, API, worker and https entrance run without special rights on read-only file systems. The database is not reachable from outside |
| Updates | GitHub proposes updates weekly, and checks every change for known weaknesses |

## Not in place, on purpose or not yet

- **The wall between customers does not stop SQL injection.** It catches a forgotten filter. Against injection, every value is passed separately from the query text.
- **LoRaWAN join keys** are kept by ChirpStack in its own database, not encrypted there. Backups of them are.
- **A replaced collector's certificate** still opens a connection until it expires, but nothing it sends is accepted.
- **Whoever controls the server controls everything**, including `.env`. Protect its access with a key, and give it to as few people as possible.
- **No scan of uploaded files for viruses.** Photos are decoded and saved anew, which drops anything hidden in them. Other file types are refused.
- **LoRaWAN gateways** have no encrypted way in yet, so none can connect from outside. It comes with the first real gateway.
- **One server.** No second one takes over when it fails. See [restore](runbooks.md#restore-on-a-new-server).
- **Known and accepted:** CVE-2026-137940 in the image library Pillow has no fixed version yet. It is in a part (ImageMath) that the platform does not use.

## Report a weakness

Do not open a public issue. Write to the person who runs the platform.
