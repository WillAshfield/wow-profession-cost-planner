# WoW Profession Cost Planner

This portfolio project will eventually estimate the materials and live Auction House cost needed
to level Alchemy in *World of Warcraft: Midnight* on the EU region.

Milestone 2 turns Blizzard's regional commodity auctions into a normalized, quantity-aware pricing
snapshot. It can quote the estimated cost of purchasing a requested quantity of one item by using
the cheapest available units first and continuing through more expensive price levels when needed.

This milestone does **not** include profession recipes, item-name enrichment, a database, historical
prices, or a frontend.

## How pricing works

Auction listings are grouped by Blizzard item ID and unit price. Listings at the same price are
combined into one price level containing their total quantity and listing count. Price levels are
stored from cheapest to most expensive.

For example, if an item has five units at 10 gold and twenty units at 12 gold, a request for fifteen
units uses all five 10-gold units and ten 12-gold units. The estimated total is 170 gold. If the
snapshot contains fewer units than requested, the quote is `partial`; if it contains none, the quote
is `unavailable`.

All prices and calculations use integer copper amounts. Floating-point currency is never used.

## Auction snapshot cache

The commodity dataset is large, so API requests share an in-memory normalized snapshot rather than
fetching Blizzard data for every quote. The default cache lifetime is 300 seconds (five minutes).
An asynchronous lock ensures simultaneous requests trigger only one refresh.

The cache exists only inside the running application process. It has no background scheduler and is
lost when the server restarts. A failed refresh returns a sanitized API error and does not overwrite
the last successfully built snapshot.

Quotes are estimates based on the snapshot's `fetched_at` time. Auction House supply and prices may
change before an in-game purchase is completed.

## Requirements

- Python 3.12
- Blizzard API client credentials from the Blizzard Developer Portal

## Windows setup

From PowerShell in the repository root, create and activate a virtual environment:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Copy the safe configuration template, then replace its placeholder values locally:

```powershell
Copy-Item .env.example .env
```

The `.env` file contains credentials and must never be committed, shared, printed, or copied into
logs. It is ignored by Git. Keep `.env.example` limited to placeholder values.

Available settings are:

```text
BLIZZARD_CLIENT_ID=replace_with_your_client_id
BLIZZARD_CLIENT_SECRET=replace_with_your_client_secret
BLIZZARD_REGION=eu
BLIZZARD_LOCALE=en_GB
AUCTION_CACHE_TTL_SECONDS=300
```

`AUCTION_CACHE_TTL_SECONDS` is optional and must be a positive integer.

## Run and manually test

Start the development server:

```powershell
uvicorn app.main:app --reload
```

Then open these local pages:

- Health check: <http://127.0.0.1:8000/health>
- Auction snapshot summary: <http://127.0.0.1:8000/api/auctions/status>
- Interactive FastAPI documentation: <http://127.0.0.1:8000/docs>

Request a quote by Blizzard item ID and positive quantity:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/auctions/items/12345/quote?quantity=15" |
    ConvertTo-Json -Depth 5
```

Item IDs are used because item-name enrichment is not implemented yet. Replace `12345` with a
commodity item ID that exists in the current regional snapshot.

An illustrative full quote has this shape:

```json
{
  "item_id": 12345,
  "requested_quantity": 15,
  "fulfilled_quantity": 15,
  "missing_quantity": 0,
  "availability": "full",
  "total_cost_copper": 1700000,
  "formatted_total_cost": "170g 0s 0c",
  "region": "eu",
  "fetched_at": "2026-07-14T20:00:00Z",
  "price_levels_used": [
    {
      "unit_price_copper": 100000,
      "quantity_taken": 5,
      "subtotal_copper": 500000
    },
    {
      "unit_price_copper": 120000,
      "quantity_taken": 10,
      "subtotal_copper": 1200000
    }
  ]
}
```

The status and quote routes may contact Blizzard when the cache is empty or expired. They return
only safe summaries and calculated quote data, never the complete Auction House dataset.

## Quality checks

The test suite uses fake credentials and mocked HTTP calls; it never makes real Blizzard requests:

```powershell
pytest
ruff check .
ruff format --check .
```

## Current limitations

- Commodity item IDs are not enriched with names.
- Midnight Alchemy professions, recipes, reagents, and leveling routes are not implemented.
- Prices are current-snapshot estimates rather than reservations or guarantees.
- The cache is per process and has no persistence, history, Redis, or scheduled refresh.
- Connected-realm non-commodity auctions are outside this milestone.
- There is no database, frontend, application-user authentication, or deployment configuration.
