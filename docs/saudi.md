# Saudi checks before a real site

Read on 27 December 2026. **This is a reading of public pages by a non-lawyer, not legal advice.** English texts are translations; the Arabic counts. Have it
confirmed in writing before buying devices or signing with a customer.

## Ask first

These three answers change the cost or the plan. Ask CST, or a Saudi regulatory adviser:

1. **Do we need the permit for IoT services on licence-exempt frequencies?** The plan notes a fee of SAR 100,000 from CST's page (that page could not be opened again to check it). It
   also requires a general class licence.
2. **Is this exact gateway and sensor, on this band, approved?** Ask the supplier for the CST certificate of conformity of each model.
3. **May this customer's data be kept with the hosting provider we choose?** Ask the customer too: government bodies and critical infrastructure have stricter rules.

## Who may build a LoRaWAN network

From CST's [IoT Regulations](https://cyrilla.org/api/files/1732736943174dktu12le27e.pdf) (RT18, third version, July 2024):

| Plan | What the regulations say |
|---|---|
| Sell LoRaWAN coverage as a service, or cover outdoor areas | Only holders of a facilities-based unified licence or the permit above (5-6-1) |
| A network inside one property | Allowed without it if it is indoor, **for non-commercial purposes**, does not reach beyond the property, and is set up by the owner or a permit holder. Fenced farms, compounds and campuses count as indoor (5-6-2, 2-12) |
| Use a licensed operator's LoRaWAN network or SIM cards | The operator holds the licence. SIM cards have to come from a licensed Saudi operator (5-4) |
| Wired meters and controllers through a site collector | No radio network of our own. The rules for devices and data still apply |

*Not clear from the text:* whether a paying customer's own building counts as "non-commercial". That is question 1. **Until it is answered, the safest first
pilot uses wired Modbus or BACnet devices**, which this platform reads through the site collector.

The [rules for the permit](https://qanoniah.com/en/File/m9WMNVEaj5olRxx7eybYvQB6O-Regulations+of+the+Provision+of+the+IoT+Services+Using+License-Exempt+Frequency) ask for
a general class licence valid for at least six more months, a commercial registration, a description of the services and equipment, the addresses of the main
servers, and Saudi nationals as general manager and as contacts for CST.

## Devices and radio

- Every IoT device needs CST's approval and a certificate of conformity **before it is imported or used** (RT18, 4-2). CE or FCC marks do not replace it.
- The LoRa Alliance [lists for Saudi Arabia](https://lora-alliance.org/wp-content/uploads/2021/05/RP002-1.0.3-FINAL-1.pdf) 863 to 875.8 MHz with the EU868 plan,
  and 915 to 921 MHz with AS923-3. That is an industry list from 2021, not an approval. CST's own document on such devices is RI114. The platform is set to EU868.

## Personal data

The platform holds names, email addresses, sign-in times and addresses, photos and signatures of work done, and who did what. Readings from a home or an office can also say something about
people. The Personal Data Protection Law (PDPL) applies.

| Point | Today | Draft of October 2026 |
|---|---|---|
| Where data is kept | No general duty to keep it in the Kingdom; sending it abroad has its own rules | Must be stored in the Kingdom |
| Breach | SDAIA within 72 hours if it may harm people | Within 72 hours in every case |
| Registration of controllers | Under separate rules | Wider duty, also for anyone who sends data abroad |

Source: [Clyde & Co, 8 October 2026](https://www.clydeco.com/en/insights/2026/10/sdaia-publishes-draft-amendments-to-the-pdpl). One
[tracker](https://www.brainvire.com/sa/insights/pdpl-tracker/) found no final text by 16 December 2026. **Hosting in the Kingdom satisfies both columns, so plan for that.**

Still to write with a lawyer: a privacy notice in Arabic, and an agreement on processing data with each customer. For the customer's data the customer is usually the controller and we
are the processor.

What leaves the Kingdom even then: phone notifications go through Google, Apple or Mozilla (encrypted, they cannot read the text), and email goes through whichever
mail service is chosen. Choose one that suits.

## Cybersecurity

The National Cybersecurity Authority (NCA) has
[controls for private companies](https://www.bakermckenzie.com/en/insights/saudi-arabia-cybersecurity-controls-for-private-entities) outside critical infrastructure. Companies with 6 to 249 employees,
or SAR 3 to 200 million revenue, have 26 controls, some of them only recommended, larger ones 65. Government bodies and critical infrastructure follow the stricter
[ECC](https://cdn.nca.gov.sa/api/files/public/upload/86e09090-44e4-481f-bc28-355673607654_ECC--2024-EN.pdf), and industrial control systems the
[OTCC](https://www.nca.gov.sa/otcc_en.pdf). Such customers will ask for proof. What the platform already does is in [security](security.md).

## Where to host

| Provider | In the Kingdom |
|---|---|
| Google Cloud, Dammam | Yes, for Saudi customers [through CNTXT](https://docs.cloud.google.com/docs/dammam-region-access) |
| Oracle Cloud, Jeddah and Riyadh | Yes. Recommended for the first server: [why, cost and steps](oracle-cloud.md) |
| Alibaba Cloud (SCCC), Huawei Cloud, Riyadh | Yes |
| Local providers with managed servers | Yes, several |
| AWS, Riyadh | [Announced for December 2026](https://www.aboutamazon.com/news/aws/aws-cloud-region-saudi-arabia). Not yet listed as open on 1 December |
| Microsoft Azure, Saudi Arabia East | [Announced for November 2026](https://learn.microsoft.com/en-us/questions/6057674/when-will-microsoft-azure-saudi-arabia-east-be-off). Still "coming soon" on 13 December |

The first three rows are from a [local provider's overview](https://alskyline.com/kb/cloud-regions-saudi-arabia-2026-guide) of August 2026. The platform needs only one ordinary Linux server, so
any of them works (a [tracker](https://infraswift.com/insights/gcc-cloud-regions-data-residency-tracker) follows the last two), and so does a server in the customer's own building.
