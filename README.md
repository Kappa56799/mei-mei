# Mei Mei · PC Parts Watch

A Discord bot that watches Irish prices for **desktop DDR5 RAM**, the **Radeon RX 9070 XT**, **GeForce RTX 5080** and **RTX 5070 Ti**, and two **Ryzen 7 X3D CPUs**, and tells you when something drops below your target.

- **Price dashboard:** one message that stays up to date, with Amazon and other stores listed separately
- **Deal alerts:** a card in your channel when a price beats your target
- **Only decent RAM:** kits are rated Good or Mid for Ryzen, and slower ones are hidden
- **Fake button:** hide a bad listing and delete its alert after the next scan
- **Block sellers:** hide every listing from an Amazon seller you don't trust, from an alert card or with `/block-seller`

## Quick start

You need Linux or macOS, and [uv](https://docs.astral.sh/uv/), which installs the right Python and libraries for you.

### 1. Create the Discord bot

1. Create an application with a bot user and invite it to your server with the `bot` and `applications.commands` scopes. ([Discord guide](https://docs.discord.com/developers/quick-start/getting-started))
2. In your alerts channel, give it **View Channel**, **Send Messages** and **Embed Links**.
3. Turn on Developer Mode in Discord, then right-click the channel and choose **Copy Channel ID**. ([How to find IDs](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID))

### 2. Add your settings

Create a `.env` file in the project folder. It is ignored by Git, so keep your token there.

```sh
DISCORD_BOT_TOKEN=your-bot-token
DISCORD_CHANNEL_ID=your-channel-id
```

### 3. Run it

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh   # skip if you already have uv
git clone https://github.com/Kappa56799/mei-mei.git
cd mei-mei
# create your .env file here
uv run --no-dev --env-file .env meimei
```

The bot scans straight away, then every 5 minutes. The dashboard appears after the first scan.

### Updating

Stop the bot, then:

```sh
git pull
uv run --no-dev --env-file .env meimei
```

## Using it in Discord

### Dashboard

The bot keeps one **Price Dashboard** message in your channel and edits it after each scan. It shows the cheapest in-stock listing in each group:

| Section | What's in it |
|---|---|
| 📦 Amazon | RAM and CPU listings from Ireland, Germany, Spain, France, Italy and the UK |
| 🏬 Other stores | RAM and CPU listings from every other store |
| 🎮 GPU | RX 9070 XT, RTX 5080 and RTX 5070 Ti, Amazon next to other stores |
| 🧠 CPU | Ryzen 7 9850X3D and 9800X3D, Amazon next to other stores |

| Symbol | Meaning |
|---|---|
| 🟢 | Good RAM |
| 🟡 | Mid RAM |
| ✅ | Under your target |
| ≈ | Converted from pounds |

If an Amazon check fails, the dashboard says so, and may show an earlier price with the time it was seen.

### Alerts

When an in-stock listing is below your target, the bot posts a card with the price, the store and how far under target it is.

Some listings are also watched directly, and get a **🔔 back in stock** card at any price whenever they return. They're listed in `WATCHED` in `meimei/stores/fetch.py`. Right now that's the [XFX Swift RX 9070 XT White](https://www.amazon.ie/dp/B0GVFW17D8) on Amazon IE.

- **Open listing** takes you to the product.
- **Fake** hides that listing from alerts, `/deals` and the dashboard from the next scan, then deletes the announcement after that scan updates. Press **Undo** on the same card before the next scan to keep the announcement and restore the listing.
- **Block seller** (Amazon only) hides everything that seller is selling, on every Amazon store, from the next scan. The card stays up, and **Undo** on it unblocks them.

Amazon cards say who is selling the listing. To find out, the bot opens the product page of any Amazon listing that's about to alert. While any sellers are blocked, it also checks the cheapest Amazon listings on the dashboard, in price order, until it finds one that isn't from a blocked seller. It opens at most 20 pages per scan, and it remembers each seller for 12 hours, or until the price changes. If the seller can't be read, the alert is still posted, without the seller or the Block seller button.

A listing alerts once. It can alert again after its price goes back up to the target or it goes out of stock.

### Commands

Replies are only visible to you, and the commands work in the alerts channel.

| Command | Shows |
|---|---|
| `/current-best` | The dashboard |
| `/deals` | The cheapest listing under each of your targets |
| `/status` | When the last scan ran, whether it worked, and your targets |
| `/scan-settings` | A menu to turn stores and parts (RAM, each GPU, CPUs) on or off, and to unblock Amazon sellers |
| `/block-seller` | Blocks an Amazon seller you type: their name, their seller ID, or a link to their seller page |

`/block-seller` takes whatever is easiest to copy from Amazon:

- **A link** to the seller's page, such as the one behind their name under **Sold by** on a product page (it contains `seller=A…`)
- **A seller ID**, such as `A7P7EAUWU945G`
- **A name**, such as `Realphone`, which blocks any seller shown with exactly that name, ignoring capitals

A link or ID is the safest choice, because names aren't unique.

`/scan-settings` changes take effect from the next scan. Blocked sellers appear in a third menu, and unticking one unblocks it. A store that's turned off isn't contacted at all, which helps if a site starts blocking you. The dashboard lists anything that's turned off. Anyone who can use the bot's commands can change these settings. To limit that, go to **Server Settings → Integrations** in Discord and restrict the command to certain roles or members.

## RAM tiers

| Tier | Speed | CAS latency | Example |
|---|---|---|---|
| 🟢 Good | 6000 MT/s or faster | CL36 or lower | 6000 CL30 |
| 🟡 Mid | 5600 MT/s or faster | CL40 or lower | 5600 CL40 |

Everything else is hidden, **including listings whose title doesn't state both speed and CL**. Laptop (SO-DIMM) memory is always excluded. Sizes are for the whole kit, so 2×16 GB counts as 32 GB. The dashboard shows 8, 16, 24, 32, 48, 64 and 96 GB kits, plus any other size you give a target in `alerts.json`.

## Price targets

An alert fires when a price is **below** the target. The defaults are:

| Item | Target |
|---|---|
| RX 9070 XT | €850 |
| RTX 5080 | €1300 |
| RTX 5070 Ti | €1100 |
| 16 GB RAM | €150 |
| 32 GB RAM | €300 |
| 64 GB RAM | €600 |
| 8, 24, 48 and 96 GB RAM | None: shown on the dashboard, but no alerts |
| Ryzen 7 9850X3D | €350 |
| Ryzen 7 9800X3D | €300 |

To change them, create `~/.config/ram-gpu-watch/alerts.json` (or under `$XDG_CONFIG_HOME` if you set it):

```json
{
  "gpu_under_eur": 850,
  "rtx_5080_under_eur": 1300,
  "rtx_5070_ti_under_eur": 1100,
  "ram_under_eur": { "16": 150, "32": 300, "64": 600 },
  "cpu_under_eur": { "9850X3D": 350, "9800X3D": 300 }
}
```

- Use whole euros. Good and Mid RAM share the target for their size.
- Leave a RAM size out to turn off its alerts.
- Leave a model out of `cpu_under_eur` to turn off its alerts.
- Set `gpu_under_eur` (RX 9070 XT), `rtx_5080_under_eur` or `rtx_5070_ti_under_eur` to `null` to turn off that card's alerts.

## Stores and delivery

Where the delivery cost to Ireland is known, it's included in the price. Otherwise the alert says **check delivery at checkout**.

| Store | Delivery in price? | Details |
|---|---|---|
| Paradigit | Yes, €9.95 | [Shipping policy](https://www.paradigit.ie/customer-service/order-delivery/shipping-methods/) |
| MemoryC | Yes, as shown on the listing | [Irish catalog](https://www.memoryc.ie/computer-memory/ddr5/c-251?fc=IE) |
| Elara | Yes, €5.95 under €250 and free over (unknown at exactly €250) | [Delivery policy](https://www.elara.ie/delivery.aspx) |
| Amazon IE, DE, ES, FR, IT, UK | No | [Amazon UK import charges](https://digprjsurvey.amazon.co.uk/csad/help/node/G8VRJ7Y8Z3T5WPV3) |
| Caseking | No | [Delivery costs](https://www.caseking.de/en/cp/shipping_costs/cp_000014.html) |
| Overclockers UK | No | [Delivery to Ireland](https://help.overclockers.co.uk/hc/en-gb/articles/25405437428125-Do-you-deliver-to-Ireland) |
| Scan UK | No | [Delivery to Europe](https://www.scan.co.uk/help/orders/delivery/delivery-europe) |

For stores marked **No**, enter your Irish address at checkout to confirm they deliver and to see shipping, VAT and any import charges.

UK prices are converted to euros with the latest [ECB reference rate](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html), so treat them as estimates.

## Options

Add these to the end of the run command, for example `uv run --no-dev --env-file .env meimei --interval 10`.

| Option | Default | What it does |
|---|---|---|
| `--interval <minutes>` | 5 | Time between scans |
| `--pages <number>` | 3 | Most catalog pages to read per category at each store |

Scan UK always reads one page. Amazon runs its own searches instead: one per GPU and eight RAM searches (general, 8, 16, 24, 32, 48, 64 and 96 GB), reading 3 results pages of each, plus one page for each CPU target. A blocked Amazon page skips only the rest of its own search.

To scan once, post any alerts and exit:

```sh
uv run --no-dev --env-file .env meimei --check
```

## Troubleshooting

| Message or problem | What to do |
|---|---|
| `Amazon search results unavailable` | Amazon probably blocked that request. It's retried on the next scan. If it keeps happening, the page layout may have changed. |
| `Partial refresh` | Some pages loaded but others didn't. The results that did load are still used. |
| Slash commands don't appear | Check the bot was invited with the `applications.commands` scope. |
| No dashboard or alerts | Check the bot has **View Channel**, **Send Messages** and **Embed Links**. |
| Buttons don't respond | Make sure the bot is running. |

## Where data is saved

Price history, alert history, hidden listings, blocked sellers and the sellers already looked up are kept in `~/.local/state/ram-gpu-watch/` (or under `$XDG_STATE_HOME`). Alert history, hidden listings and blocked sellers are separate for each channel.

## Development

| Folder | What it does |
|---|---|
| `meimei/stores/` | Downloads store pages and the exchange rate, and reads the prices |
| `meimei/scan/` | Runs a scan, ranks listings, decides what to alert on and saves the results |
| `meimei/bot/` | Alert cards, the dashboard, commands, and the Fake and Block seller buttons |

```sh
uv run ruff format .
uv run ruff check --fix .
uv run python -m unittest discover -s tests
```

Run the first two before you push, because nothing formats the code for you. GitHub Actions then runs the checks on every pull request. It fails any pull request that adds or changes a `.env` file, and warns when `.gitignore` changes. None of the checks need a bot token or contact live stores.

Dependabot opens a weekly pull request for library and action updates.
