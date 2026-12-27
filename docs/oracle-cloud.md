# The first server in Oracle Cloud, Riyadh

The first real server will run in a Saudi cloud data centre. **Oracle Cloud in Riyadh is the recommendation**, checked on 27 December 2026. Nothing has been ordered, and
these steps have not been tried on a real account. The platform needs only an ordinary Linux server, so it can move to another provider with a [restore](runbooks.md#restore-on-a-new-server).

## Why this one

| Provider | Who can start | |
|---|---|---|
| **Oracle, Riyadh and Jeddah** | Anyone with a card, on its website | Two places in the Kingdom, so a copy of the backups can later go to the other one. [Registered with CST in class C](https://blogs.oracle.com/cloud-infrastructure/oci-achieves-cst-class-c-in-saudi-arabia). Prices are public |
| Google, Dammam | Saudi customers [only through the reseller CNTXT](https://docs.cloud.google.com/docs/dammam-region-access) | Also class C. A good second choice if you want a local company to talk to |
| AWS, Riyadh | [Not listed as open on 1 December](https://infraswift.com/insights/gcc-cloud-regions-data-residency-tracker) | Announced for December 2026 |
| Microsoft, Saudi Arabia East | [Still "coming soon" on 13 December](https://infraswift.com/insights/gcc-cloud-regions-data-residency-tracker) | |
| Alibaba (SCCC), Huawei, local providers | Not compared in detail | Take one of these if a customer asks for it |

A government customer may set its own conditions. Ask before you sign with one.

## What it costs

From [Oracle's price list](https://www.oracle.com/sa/cloud/price-list/) of 10 December 2026, for a month of 730 hours, in US dollars, **without VAT**:

| | Price | Month |
|---|---|---|
| Server `VM.Standard.E5.Flex` with 2 OCPU (4 virtual processors) | 2 × 0.030 an hour | 43.80 |
| 16 GB memory | 16 × 0.002 an hour | 23.36 |
| 150 GB disk, balanced | 150 × 0.0425 | 6.38 |
| 100 GB of backups in Object Storage | 90 × 0.0255, the first 10 GB are free | 2.30 |
| Traffic to the internet | The first 10 TB are free | 0 |
| **Together** | | **about 76, or SAR 285** |

With 8 GB memory it is about 64 dollars. The size is an estimate, not a load test. Memory and processors can be changed later with a restart.
The mail service, the domain name and the outside monitor cost extra.

## What only you can do

1. Open an account at [oracle.com/sa/cloud/free](https://www.oracle.com/sa/cloud/free/) in the company's name, with a company card. Read the contract, and see the note on personal data below.
2. **Choose Saudi Arabia Central (Riyadh) as the home region. [It can never be changed](https://docs.oracle.com/iaas/Content/Identity/Tasks/managingregions.htm)**, and it holds the account's users.
3. Turn on two-step sign-in for the account, and add a second administrator so that one lost phone does not lock you out.
4. Move to a paid account (Pay As You Go) before a customer depends on it. The free trial ends after 30 days.
5. Set a budget with a warning by email, for example at 100 dollars a month.
6. Buy or choose the domain name, and a mail provider.

Never send the card, the password or a key in a chat or put them in GitHub.

## Make the server

1. **Network:** create a network with the wizard "VCN with Internet Connectivity". In a network security group allow incoming TCP 80, 443, 8883 and 8884 from anywhere, and 22 from your own address
   only. Remove the rule for port 22 from anywhere in the default security list, because the wizard puts it there and it would still count.
2. **Server:** Ubuntu 24.04, shape `VM.Standard.E5.Flex`, 2 OCPU, 16 GB, boot volume 150 GB. Use your own SSH key. Allow only version 2 of the metadata service (under the advanced options).
   If Oracle answers "out of host capacity", try another fault domain or the E4 shape.
3. **Address:** give it a reserved public IP, so that it stays the same, and point the domain name to it.
4. **Do not use `ufw`.** [Oracle warns](https://docs.oracle.com/iaas/Content/Compute/References/bestpracticescompute.htm#Essential) that the server may not start again. Its image has its own firewall rules. Leave them.
   Docker adds what it needs. If a port stays closed although the security group is right, run `sudo systemctl restart docker` and look at `sudo iptables -L FORWARD -n --line-numbers`:
   Docker's lines must come before the line with `REJECT`.
5. **Mail:** Oracle [blocks port 25](https://docs.oracle.com/iaas/releasenotes/changes/f7e95770-9844-43db-916c-6ccbaf2cfe24). Use port 587 or 465 of your mail provider.

Then follow [deployment](deployment.md) from "Set it up".

## Copy the backups away from the server

1. Create a private bucket `iot-backups` in Object Storage, with versioning off.
2. Add a [retention rule](https://docs.oracle.com/iaas/Content/Object/Tasks/usingretentionrules.htm) of 30 days: nobody can change or delete a backup before then. Do not lock the rule until all of this has worked for some weeks.
   **A locked rule can never be taken back.**
3. Add a lifecycle rule that deletes files after 400 days.
4. Create a pre-authenticated request for the bucket that permits **object writes only**, for one year. Oracle shows its link once. On the server:

   ```
   sudo install -m 600 /dev/null /etc/iot-copy-link
   sudo nano /etc/iot-copy-link        # paste the link, which ends with /o/
   sudo sh /srv/iot/infrastructure/production/copy-away.sh /srv/iot-backups /etc/iot-copy-link
   echo '0 4 * * * root sh /srv/iot/infrastructure/production/copy-away.sh /srv/iot-backups /etc/iot-copy-link 2>&1 | logger -t iot-copy' | sudo tee /etc/cron.d/iot-copy
   ```

5. Once a week look in the bucket for last night's file. **The platform does not yet warn you when this copy fails.** Put a reminder in your calendar a month before the link expires.

This link can add files but not read or delete them, so someone who breaks into the server cannot destroy the copies. The bucket is in the same city and the same account. Against the loss of the whole account, also
download one backup a month to a computer of your own.

## Personal data

Names, email addresses and phone numbers of your customers' people will be stored at Oracle. The server, its disk and the bucket stay in Riyadh. Oracle's support and the account's own records are another matter:
ask for Oracle's data processing agreement and read where its staff may work from. See [Saudi checks](saudi.md).
