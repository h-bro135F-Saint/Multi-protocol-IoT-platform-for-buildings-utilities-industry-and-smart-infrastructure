# Try it in the browser, for free

GitHub can run the whole demo on one of its own computers and show it in your browser. Nothing is installed on yours. It is called a *codespace*.

## Start

1. Open [this link](https://codespaces.new/h-bro135F-Saint/Multi-protocol-IoT-platform-for-buildings-utilities-industry-and-smart-infrastructure?quickstart=1), signed in to GitHub, and press the green button. If it asks for a machine, take **2-core**.
2. Wait. An editor opens, and a window at the bottom of it shows the progress. The first time takes about MINUTES minutes.
3. When it says "The platform is running", hold Ctrl and click the address below it. If GitHub asks whether you want to continue, say yes.
4. Sign in with `admin@demo.example` and the password `demo-password`. The [README](../README.md#run-it) lists the other users and what to watch.

If the platform did not start, type `bash .devcontainer/start.sh` in the window at the bottom.

## Stop

Open [github.com/codespaces](https://github.com/codespaces), press the three dots beside it and choose **Stop codespace**. Closing the browser is not enough: it then goes on for another 30 minutes.
Next time, open it from the same page. It starts in about AGAIN and still has your data.

It also stops by itself when nothing has happened **in the editor** for 30 minutes. Clicking in the platform does not count. For a longer demonstration, raise the time to at most 4 hours at
[github.com/settings/codespaces](https://github.com/settings/codespaces). That counts for codespaces made afterwards.

## What is free

GitHub [gives](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces) a free personal account 120 hours a month, which a 2-core machine uses twice as fast: **60 hours a month**. It also gives 15 GB of storage, and this
codespace takes about SIZE GB. **Without a payment method in your GitHub account nothing can be charged**: when the free part is used up, codespaces stop until the next month. If a card is saved there, look at
[your budgets](https://github.com/settings/billing/budgets) first and set Codespaces to 0 dollars.

Keep only one codespace. GitHub deletes one that has not been opened for 30 days, with its data.

## Show it to someone else

Only you can open the address. To let others in, choose the tab **Ports** in the editor, right-click port 3000 and set Port Visibility to **Public**. Everyone with the address can then reach the sign-in page, and the demo password is
simple, so set it back to Private afterwards. Enter no real names or data.

It is for demonstrations. Real devices cannot connect to it, and it does not run all day. For that, see [the free server](oracle-cloud.md).
