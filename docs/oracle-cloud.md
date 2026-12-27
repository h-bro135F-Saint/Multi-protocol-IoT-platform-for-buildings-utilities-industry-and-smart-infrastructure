# The first server: free, at Oracle in Riyadh

The first server is the one that Oracle gives away for good, its **Always Free** server, in Riyadh. Every step below costs nothing. Checked on 28 December 2026 in Oracle's
documents. **These steps have not been tried on a real account.** The platform itself is started, backed up and restored on a machine with the same kind of processor (Arm) after every change to its code.

It is good for demonstrations and a first pilot. **Before a customer pays and depends on it, move to a paid server**: this one comes without a promise that it stays up, and Oracle can stop it or change
the offer, as it did in June 2026 when it halved the size. Moving is a [restore](runbooks.md#restore-on-a-new-server).

## What is free, and what to choose

From Oracle's [list of free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm):

| | Free, in the home region only | Choose |
|---|---|---|
| Server `VM.Standard.A1.Flex` (Arm) | 2 OCPU and 12 GB memory in total | **2 OCPU, 4 GB** (why: [below](#two-things-that-can-go-wrong)) |
| Disk | 200 GB in total | 100 GB |
| Object Storage, for copies of the backups | 20 GB and 50,000 requests a month | One bucket |
| Traffic to the internet | 10 TB a month | |

## So that nothing is ever charged

- **Never press "Upgrade" or "Pay As You Go" in Oracle's console.** Oracle [charges the card only after an upgrade](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm). It asks for a card to check who you are, and
  may hold a small amount for a while. Prepaid and virtual cards are not accepted.
- For the first 30 days the account also has 300 dollars of credit. Leave it. **Take only what is labelled "Always Free-eligible"**, because the rest is taken away when the credit ends.
- **Never make Arm servers larger than 2 OCPU and 12 GB together.** If there is more at the end of the 30 days, Oracle switches off all of them and later deletes them.
- **Keep less than 20 GB in Object Storage.** If there is more at the end of the 30 days, Oracle deletes everything in it.

## Two things that can go wrong

**There may be no server left.** Oracle then answers "out of host capacity". Riyadh has [only one data centre area](https://docs.oracle.com/iaas/Content/General/Concepts/regions.htm), so there is no other to switch to. Try another fault domain, then 1 OCPU, then
again at other hours. It can take days. How often it happens in Riyadh is not known to us. Do not follow Oracle's advice to upgrade.

**Oracle may stop a server that it finds idle**: when for 7 days processor, network *and* memory all stay under 20%. The platform hardly uses the processor, so memory decides.
With its own programs a new platform took about 0.5 GB in the check on Arm, and with Ubuntu and Docker we expect about 1 GB. Of 12 GB that is under 20%, of 4 GB it is above. **So take 4 GB**, and raise it in the console when the
platform needs more, up to 12. How exactly Oracle counts the memory is not known to us: look at Memory utilization on the server's page after some days. Do not run programs only to look busy.
Users [report](https://broadband.forum/threads/oracle-clouds-lifetime-free-services-2-vps-more.209828/page-15) that the server is stopped and not deleted, and that an email says so. Start it again under
Compute > Instances. The address stays the same. That is also why the copies of the backups and the outside monitor below matter.

## What only you can do

1. Open an account at [oracle.com/sa/cloud/free](https://www.oracle.com/sa/cloud/free/). One free account per person.
2. **Choose Saudi Arabia Central (Riyadh) as the home region. [It can never be changed](https://docs.oracle.com/iaas/Content/Identity/Tasks/managingregions.htm)**, and only there are things free. If Riyadh is not offered, take Saudi Arabia West (Jeddah).
3. Turn on two-step sign-in, and keep its recovery codes in a safe place.
4. **A name for the server:** sign in at [duckdns.org](https://www.duckdns.org) and make a free one, such as `my-iot.duckdns.org`. You enter the server's address there later.
5. **A mail account for sending:** make a new Gmail account only for the platform, turn on two-step sign-in and make an [app password](https://support.google.com/accounts/answer/185833). It can send to about 500 people a day.
   These emails pass through Google, outside the Kingdom.

Never send the card, a password or a key in a chat, and never put them in GitHub.

## Make the server

1. **Your key.** On your own computer (on Windows in PowerShell): `ssh-keygen -t ed25519`. It makes two files in the folder `.ssh`. Only the one that ends with `.pub` may leave your computer.
2. **Network.** In Oracle's console, use the wizard "Create VCN with Internet Connectivity". Then, in the network's default security list, allow incoming TCP 80, 443, 8883 and 8884 from `0.0.0.0/0`. Change the rule for port 22 so
   that it allows only your own address, followed by `/32`. If your address at home changes, change the rule.
3. **Server.** Compute > Instances > Create instance:
   - Image: Canonical Ubuntu 24.04. Shape: Ampere, `VM.Standard.A1.Flex`, 2 OCPU, 4 GB memory. Both must say "Always Free-eligible".
   - Network: the one from step 2, its **public** subnet, with a public IPv4 address.
   - SSH keys: upload the `.pub` file.
   - Boot volume: 100 GB. Leave its speed as it is.
   - Advanced options: require an authorization header (version 2 of the metadata service).
4. **Name.** Enter the server's public address at DuckDNS. It stays the same as long as the server is not deleted, also when it is stopped and started.
5. **Do not use `ufw`.** [Oracle warns](https://docs.oracle.com/iaas/Content/Compute/References/bestpracticescompute.htm#Essential) that the server may not start again. Its image has its own firewall rules. Leave them.
   Docker adds what it needs. If a port stays closed although the security list is right, run `sudo systemctl restart docker` and look at `sudo iptables -L FORWARD -n --line-numbers`:
   Docker's lines must come before the line with `REJECT`.

## Put the platform on it

1. Sign in from your computer: `ssh ubuntu@my-iot.duckdns.org`. Then:

   ```
   sudo apt-get update && sudo apt-get -y upgrade
   curl -fsSL https://get.docker.com | sudo sh
   sudo ssh-keygen -t ed25519 -N "" -f /root/.ssh/id_ed25519
   sudo cat /root/.ssh/id_ed25519.pub
   ```

2. The last line shows a key. Add it in this repository on GitHub under Settings > Deploy keys, **without** write access. Then, with the address from the repository's Code > SSH:

   ```
   sudo git clone git@github.com:OWNER/REPOSITORY.git /srv/iot
   ```

3. Follow [deployment](deployment.md#set-it-up) from its step 2, with the DuckDNS name. The mail settings at the end of `.env` are:

   ```
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_SECURITY=starttls
   SMTP_USERNAME=the new address
   SMTP_PASSWORD=the app password, without spaces
   MAIL_FROM=the new address
   ```

4. **Outside monitor:** make a free account at [UptimeRobot](https://uptimerobot.com) and let it open `https://my-iot.duckdns.org/status` every 5 minutes. It tells you when the server has been stopped.

## Copy the backups away from the server

1. Create a private bucket `iot-backups` in Object Storage, standard tier, with versioning off.
2. Add a [retention rule](https://docs.oracle.com/iaas/Content/Object/Tasks/usingretentionrules.htm) of 14 days: nobody can change or delete a backup before then. Do not lock the rule. **A locked rule can never be taken back.**
3. Add a lifecycle rule that deletes files after 30 days. That stays below 20 GB as long as one backup is smaller than 600 MB. For 50 devices that report every 5 minutes we expect that
   to last most of a year (reckoned from the demo's data, about 2 MB more each day). Look at the size once a month, and shorten the 30 days when it grows.
4. Create a pre-authenticated request for the bucket that permits **object writes only**, for one year. Oracle shows its link once. On the server:

   ```
   sudo install -m 600 /dev/null /etc/iot-copy-link
   sudo nano /etc/iot-copy-link        # paste the link, which ends with /o/
   sudo sh /srv/iot/infrastructure/production/copy-away.sh /srv/iot-backups /etc/iot-copy-link
   echo '0 4 * * * root sh /srv/iot/infrastructure/production/copy-away.sh /srv/iot-backups /etc/iot-copy-link 2>&1 | logger -t iot-copy' | sudo tee /etc/cron.d/iot-copy
   ```

5. Once a week look in the bucket for last night's file. **The platform does not yet warn you when this copy fails.** Put a reminder in your calendar a month before the link expires.

This link can add files but not read or delete them, so someone who breaks into the server cannot destroy the copies. But the bucket is in the same account. **Download one backup a week to your own computer**,
because a free account can be lost as a whole. Without the private key of the backups nobody can read the file.

## Personal data

Names, email addresses and phone numbers of your customers' people will be stored at Oracle. The server, its disk and the bucket stay in the Kingdom. Oracle's support and the account's own records are another matter:
ask for Oracle's data processing agreement and read where its staff may work from. See [Saudi checks](saudi.md).

## Later, with a paying customer

A paid server at Oracle in Riyadh with 2 OCPU of the kind `VM.Standard.E5.Flex`, 16 GB memory and 150 GB disk was about 76 dollars a month without VAT in [Oracle's price list](https://www.oracle.com/sa/cloud/price-list/) of 10 December 2026.
Oracle is [registered with CST in class C](https://blogs.oracle.com/cloud-infrastructure/oci-achieves-cst-class-c-in-saudi-arabia). Google in Dammam sells to Saudi customers [through CNTXT](https://docs.cloud.google.com/docs/dammam-region-access).
A government customer may set its own conditions, so ask before you sign with one.
