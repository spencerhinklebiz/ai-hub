# Farmers Market ordering app

Online ordering for a weekly organic market with pickup in Montezuma, Santa Teresa and Tambor.

- **Customers** (`/`): pick a pickup spot, browse the 6 farms, add items, check out with name + WhatsApp number. Pay at pickup, or (optional) a SINPE Móvil deposit or full prepayment. They get an order number and a page they can bookmark.
- **Admin** (`/admin`, password protected, built for an iPad):
  - **Orders**: every order for the market day, grouped by pickup location and sorted by name, with totals. Mark paid / cancelled, move to another location, WhatsApp the customer.
  - **Order from farms**: one order per farm, added up from customer orders (split by location). The office can add extras for the market table and a note, then **Place order on WhatsApp** (opens a ready message and records it as ordered) or **Mark as ordered** for orders made by phone. Then track it: **Farmer confirmed**, then **Delivery received** (enter what actually arrived; shortages are flagged). If customers change orders after the farm was ordered from, the changed rows turn orange with a **Send update** message. Printable.
  - **Packing**: choose a location (or all), tick each item as it goes in the bag, then **Mark packed**. A progress bar shows how many orders are packed; packed orders move to the bottom.
  - **Market day**: choose your location; shows who is still to collect (packed or not), how much to collect from each, and a **Picked up** button. Printable.
  - **Products & farms**: edit farms, farmer phone numbers, products, units, prices; hide items that are out of season.
  - **Settings**: market name, next market day, open/close ordering, currency (₡ or $), SINPE number, deposit %.

## Run locally

Needs Node 22.13 or newer. No other database to install (uses Node's built-in SQLite).

```
npm install
ADMIN_PASSWORD=pick-a-password npm start   # http://localhost:3000 and /admin
npm test
```

## Environment variables

| Name | What it does |
|---|---|
| `ADMIN_PASSWORD` | Password for `/admin`. **Set this.** Default is `changeme`. |
| `DB_PATH` | Where the SQLite file lives. Default `./data/market.db`. Must be on a persistent disk when hosted. |
| `PORT` | Default 3000. |

## Hosting

Any host that runs Node or Docker and gives a persistent disk works. Simplest: **Railway** or **Render** (paid "Starter" plan, ~US$7/mo, so the disk persists and it does not sleep):

1. New service from this repo, root directory `farmers-market`.
2. Add a volume/disk mounted at `/data`, set `DB_PATH=/data/market.db`.
3. Set `ADMIN_PASSWORD`.
4. Point a domain at it (optional), e.g. `order.<market>.com`.

A `Dockerfile` is included for Fly.io or any Docker host.

## Weekly routine

1. Ordering is open; customers order through the link (share it in the WhatsApp group / Instagram bio).
2. At the cutoff: Settings → Taking orders = No.
3. Order from farms → add any extras, tap **Place order on WhatsApp** for each farm; tap **Farmer confirmed** when they reply and **Delivery received** when it arrives.
4. Before market: Packing tab, pack each order and tap **Mark packed**.
5. At market: Market day tab, choose your location, tap **Picked up** as people collect.
6. After market: Settings → set the next market day, Taking orders = Yes.

The catalog ships with 6 **sample** farms and products. Replace them in Products & farms before going live.
