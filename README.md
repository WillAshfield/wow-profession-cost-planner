# WoW Profession Cost Planner

This portfolio project will eventually estimate the materials and live Auction House cost needed
to level Alchemy in *World of Warcraft: Midnight* on the EU region.

Milestone 3 adds a normalized profession-data layer that dynamically discovers Alchemy and its
Midnight Alchemy skill tier, lists the tier's recipe catalogue, and returns individual recipe and
reagent details. Milestone 2's regional commodity auctions remain available as a normalized,
quantity-aware pricing snapshot.

This milestone does **not** combine recipes with Auction House prices or calculate a leveling route,
shopping list, recommended craft sequence, skill-up probability, or cheapest path.

## Profession discovery and recipe data

Profession, skill-tier, and recipe IDs are not assumed to be stable. The service follows references
from Blizzard's official Game Data API:

1. `GET /data/wow/profession/index` and exact normalized name matching discover `Alchemy`.
2. `GET /data/wow/profession/{professionId}` discovers the exact `Midnight Alchemy` skill tier.
3. `GET /data/wow/profession/{professionId}/skill-tier/{skillTierId}` supplies categories and recipe
   references for the catalogue.
4. `GET /data/wow/recipe/{recipeId}` supplies one selected recipe's description, reagents, and any
   crafted-quantity information Blizzard includes.

These are static game-data calls using `namespace=static-eu` and `locale=en_GB`. Commodity Auction
House calls use the separate `dynamic-eu` namespace. Catalogue normalization preserves Blizzard's
category structure, de-duplicates recipes by recipe ID, retains all category memberships, and sorts
categories, recipes, and reagents deterministically. Complete upstream documents are not retained.

Blizzard skill-tier categories have been observed without category IDs, so `category_id` is nullable
and is never fabricated. Recipe `crafted_quantity` has been observed as either `{"value": n}` or
`{"minimum": n, "maximum": n}`; it is optional, and the application does not invent a value when
Blizzard omits it.

Before an individual recipe is requested, its ID is verified against the cached Midnight Alchemy
catalogue. Blizzard's global recipe endpoint alone is not evidence that a recipe belongs to the
target tier.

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

## Profession-data cache

The normalized catalogue and each successfully retrieved recipe detail use a separate in-memory
cache with a default lifetime of 86,400 seconds (24 hours). Locking coalesces concurrent refreshes;
recipe IDs are cached independently. The cache is per application process and has no persistence or
background refresh.

If an expired refresh fails, the error is returned safely and the failed candidate is not installed.
The previous valid object remains available only for diagnostics and is not silently served stale;
the next request retries the refresh. Profession cache state never enters the Auction House snapshot.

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
PROFESSION_CACHE_TTL_SECONDS=86400
```

Both TTL settings are optional positive integers. `PROFESSION_CACHE_TTL_SECONDS` controls only the
static profession catalogue and recipe details.

## Run and manually test

Start the development server:

```powershell
uvicorn app.main:app --reload
```

Then open these local pages:

- Health check: <http://127.0.0.1:8000/health>
- Auction snapshot summary: <http://127.0.0.1:8000/api/auctions/status>
- Interactive FastAPI documentation: <http://127.0.0.1:8000/docs>

Request the dynamically discovered Midnight Alchemy summary and catalogue:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/professions/alchemy/midnight" |
    ConvertTo-Json -Depth 5
$catalogue = Invoke-RestMethod `
    "http://127.0.0.1:8000/api/professions/alchemy/midnight/recipes"
$catalogue | ConvertTo-Json -Depth 10
```

Select a recipe ID from the returned catalogue, then request its detail:

```powershell
$recipeId = $catalogue.categories[0].recipes[0].recipe_id
Invoke-RestMethod `
    "http://127.0.0.1:8000/api/professions/alchemy/midnight/recipes/$recipeId" |
    ConvertTo-Json -Depth 10
```

The summary response has this shape:

```json
{
  "profession_id": 171,
  "profession_name": "Alchemy",
  "skill_tier_id": 3000,
  "skill_tier_name": "Midnight Alchemy",
  "region": "eu",
  "category_count": 1,
  "recipe_count": 1,
  "fetched_at": "2026-07-16T12:00:00Z",
  "cache_ttl_seconds": 86400
}
```

An abbreviated catalogue response has this shape:

```json
{
  "profession_id": 171,
  "profession_name": "Alchemy",
  "skill_tier_id": 3000,
  "skill_tier_name": "Midnight Alchemy",
  "region": "eu",
  "categories": [
    {
      "category_id": null,
      "category_name": "Potions",
      "recipes": [
        {
          "recipe_id": 50000,
          "recipe_name": "Example Potion",
          "category_memberships": [
            {"category_id": null, "category_name": "Potions"}
          ]
        }
      ]
    }
  ],
  "recipe_count": 1,
  "fetched_at": "2026-07-16T12:00:00Z"
}
```

An individual recipe response has this shape:

```json
{
  "recipe_id": 50000,
  "recipe_name": "Example Potion",
  "description": null,
  "reagents": [
    {"item_id": 60000, "item_name": "Example Herb", "quantity": 2}
  ],
  "crafted_quantity": {"value": 1, "minimum": null, "maximum": null},
  "region": "eu",
  "fetched_at": "2026-07-16T12:00:00Z"
}
```

IDs and names above are illustrative response shapes, not hard-coded implementation data.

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

- Recipe reagents are not connected to Auction House quotes or aggregated into a shopping list.
- No leveling route, recommended recipe sequence, craft-count model, or skill-up probability exists.
- Blizzard's recipe endpoint may omit crafted quantity or other in-game crafting details; no
  third-party source is used to fill gaps.
- Category IDs are null when Blizzard does not supply them.
- Commodity item IDs outside Blizzard recipe reagent data are not enriched with names.
- Prices are current-snapshot estimates rather than reservations or guarantees.
- Both caches are per process and have no persistence, history, Redis, or scheduled refresh.
- Connected-realm non-commodity auctions are outside this milestone.
- There is no database, frontend, application-user authentication, or deployment configuration.

## Manual live-data verification

Automated tests are fully mocked and do not contact Blizzard. For an optional live check, activate
the local environment, start Uvicorn, and run the three profession requests above. Do not print the
local `.env`, access tokens, or complete raw Blizzard payloads.

If Blizzard's live response differs structurally, stop rather than broadening the implementation.
Record only the endpoint, HTTP status, and the names/types of the smallest relevant fields (never
credentials, tokens, or a full payload), then adjust only the affected normalizer.
