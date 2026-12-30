# WoW Profession Cost Planner

**Milestone 8 — CraftLedger in-game addon for WoW Retail.** Import a Midnight Alchemy
plan, compare your bags with the required materials and tick off crafts as you play.
The existing web planner calculates prices and routes. Milestone 9 remains deployment
and production hardening.

## Install and test the addon

1. Exit WoW. Extract `CraftLedger.zip` into `World of Warcraft/_retail_/Interface/AddOns/`.
   From a source checkout, copy the [CraftLedger folder](addon/CraftLedger/) there instead.
   Verify that `AddOns/CraftLedger/CraftLedger.toc` exists without an extra nesting level.
2. Launch Retail, enable **CraftLedger** in **AddOns** on character selection, and log in.
   Type `/craftledger` or `/clp` in chat. Drag the panel to move it. Escape closes it.
3. If the package includes a sample, click **Try example** then **Import plan**.
   This uses a dated snapshot and hypothetical skill rules. No server is needed.
4. Open **Materials**. The first number is in bags and the second is required.
   A question mark means the client could not provide a count. The estimate covers
   all requested units, regardless of inventory or checkmarks.
5. Click a material to mark it complete. For conditional routes, use **Route** and
   check off steps in order. Click the most recently completed step to undo it.
   Ordinary plans show **Crafts** with a row for each selected recipe.
6. Type `/reload`, then `/clp`. The same plan and progress should reappear. WoW stores
   one plan per character. A successful import replaces that character's previous plan.

### Import your own plan

Open the web planner and choose **Export to WoW** under an estimate or successful route.
Click **Copy plan code** or select the text and copy manually. In the game, open
`/clp`, click **Import**, paste into the input box and select **Import plan**.
Keep the code out of public chat. The addon validates it before changing the saved plan.

Prices stay at the imported snapshot until you export again. Partial supply shows an
available subtotal and an unknown total. Each route remains conditional on your skill
rules. The addon has no credentials, external network calls, automatic purchases or
automated crafting. The web planner is optional after import.

### Compatibility and packaging

The manifest targets Retail 12.1.7 (interface 120107), based on the EU row of
[Blizzard's Retail version feed](https://eu.version.battle.net/v2/products/wow/versions).
For a client mismatch, check the installed version with `/dump select(4, GetBuildInfo())`.
The game client is required to confirm actual UI behaviour.

Run `python tools/package_addon.py` to create `dist/CraftLedger.zip`. To bundle a
**Try example** button, pass `--example plan.txt` with a single exported code. The
default build keeps example data out of source control. The CL1 format accepts at most
30,000 ASCII characters and 600 material and craft rows combined. Names are percent
encoded. Split larger lists into smaller plans. There is no export for a recipe with
no reported reagents or an unsolved route.

## Web planner

[Start FastAPI](#run-and-manually-test) and open the
[planner](http://127.0.0.1:8000/) on the same server. No separate frontend build is needed.

## Using the planner

- **[Recipes](http://127.0.0.1:8000/#recipes)** opens the first recipe in the catalogue
  view, with flasks and potions listed first. Search by name, filter by category or star
  favourites. Change the number of crafts to [reprice a recipe](#recipe-cost). Expand a
  reagent to inspect the units purchased at each price. The first estimate may take a
  moment while the server retrieves the regional commodity snapshot.
- **[Shopping list](http://127.0.0.1:8000/#shopping)** combines the recipes you add.
  Adding the same recipe again increases its craft count. Edit or remove a selection to
  [recalculate the whole list](#multi-recipe-shopping-list). Shared materials draw from
  one supply. A subtotal covers only available quantities. A recipe with no reported
  reagents has an unknown cost.
- **[Levelling planner](http://127.0.0.1:8000/#levelling)** loads the tier limits. Set a
  goal, add one or more rules and select **Find cheapest route**. Each rule needs a
  recipe, inclusive pre-craft skill range and assumed fixed gain. The
  [route and its shopping list](#conditional-levelling-routes) are **conditional on your
  rules**. The [skill-up data audit](docs/levelling.md) could not verify eligibility,
  gains or probabilities. You can also [check a goal](#levelling-goals) through the API.

The time next to Auction House is the snapshot time in UTC. Refresh requests the latest
estimate subject to the [server cache](#auction-snapshot-cache). Gold, silver and copper
coins display integer copper amounts from the API. Item illustrations are decorative.
Reloading clears favourites, selections and rules.

FastAPI serves the page at `/` and the files in `app/ui/` at `/assets/`. The browser
requests only same-origin API data and static assets. Credentials, Blizzard calls, pricing
and optimisation stay on the server. Existing API paths remain available in
[Swagger UI](http://127.0.0.1:8000/docs).

## Conditional levelling routes

`POST /api/professions/alchemy/midnight/levelling/route`

1. Get recipe IDs from `GET /api/professions/alchemy/midnight/recipes` and check the tier
   limits with [GET levelling](#levelling-goals).
2. Specify which recipes you can craft and the fixed number of skill points you assume
   each craft grants. Only the rules in this request apply. The server saves no rules.
3. Submit the scenario below with your own IDs, levels and gains. You can also use
   [Swagger UI](http://127.0.0.1:8000/docs) with the local server running.

This example uses synthetic recipe IDs and hypothetical gains. Save the edited request
as `route.json`.

```json
{
  "current_skill": 1,
  "target_skill": 3,
  "rules": [
    {"recipe_id": 10, "min_skill": 1, "max_skill": 1, "skill_gain": 1},
    {"recipe_id": 11, "min_skill": 2, "max_skill": 2, "skill_gain": 1}
  ]
}
```

```bash
curl -fsS -H "Content-Type: application/json" --data-binary @route.json \
  http://127.0.0.1:8000/api/professions/alchemy/midnight/levelling/route
```

```powershell
$url = "http://127.0.0.1:8000/api/professions/alchemy/midnight/levelling/route"
Invoke-RestMethod -Uri $url -Method Post -ContentType "application/json" -InFile route.json |
    ConvertTo-Json -Depth 12
```

Each rule applies when the skill **before** a craft is between `min_skill` and `max_skill`,
inclusive. Different recipes can compete at the same skill. Use disjoint intervals for
different gains on the same recipe. The route ends as soon as skill reaches or exceeds
the target. The last craft can overshoot the target up to the tier cap.

All fields are required. Use JSON integers, positive recipe IDs and gains, and ordered
skill ranges within the reported tier limits. Supply up to 128 rules. An empty array is
valid only if the target is already reached. Invalid requests return HTTP 422. A recipe
outside the catalogue returns HTTP 404, even if its rule would never be used.

### Reading the result

Every result echoes the `scenario` and includes `conditional: true` and
`rule_source: "user_supplied"`. For example, suppose each craft above needs one unit of
the same herb. With one unit at 100 copper and one at 200, the response includes

```json
{
  "conditional": true,
  "rule_source": "user_supplied",
  "status": "optimal",
  "steps": [
    {"recipe_id": 10, "recipe_name": "Potion 10", "skill_before": 1, "skill_after": 2, "cost_copper": 100},
    {"recipe_id": 11, "recipe_name": "Potion 11", "skill_before": 2, "skill_after": 3, "cost_copper": 200}
  ],
  "total_crafts": 2,
  "total_cost_copper": 300,
  "formatted_total_cost": "3s 0c"
}
```

The optimiser compares complete routes using one regional commodity snapshot. Each step
pays the additional cost after earlier purchases. A more expensive first craft can save
scarce reagents for later. The step costs sum to the [combined shopping list](#multi-recipe-shopping-list)
returned in `shopping_list`. Equal costs favour fewer crafts, then the lexicographically
smallest sequence of recipe IDs.

| Status | Meaning under the supplied assumptions |
| --- | --- |
| `optimal` | Cheapest fully supplied route among the eligible recipes with reported reagents. |
| `target_reached` | No crafts or purchases needed. Both totals are zero. |
| `missing_skill_bounds` | The catalogue lacks at least one skill limit. |
| `no_skill_path` | The rules cannot take the starting skill to the target. |
| `missing_reagents` | Every possible path needs a recipe without reported reagents. |
| `insufficient_supply` | No path with known reagents can be fully purchased from this snapshot. |
| `search_limit_reached` | The gap exceeds 500 points or the search needs more than 50,000 craft transitions. Try a smaller goal or fewer alternatives. |

For the last five statuses the API returns HTTP 200 with empty steps, null totals and
no shopping list. It never reports a partial search as optimal. Check
`recipes_without_reagents` for excluded recipes, even on success. The response includes
`catalogue_fetched_at` and, when pricing was needed, `auction_snapshot_fetched_at` in UTC.

## Levelling goals

`GET /api/professions/alchemy/midnight/levelling`

Omit both query parameters to inspect the tier's `minimum_skill_level` and
`maximum_skill_level`. Supply both `current_skill` and `target_skill` to check a goal.
Use non-negative integers within the reported limits, inclusive. A single parameter, a
decreasing goal, or a level outside a known limit returns HTTP 422.

With the local server running, try the following from PowerShell or Bash.

```powershell
$url = "http://127.0.0.1:8000/api/professions/alchemy/midnight/levelling"
Invoke-RestMethod -Uri $url
Invoke-RestMethod -Uri "${url}?current_skill=25&target_skill=50"
```

```bash
curl -fsS "http://127.0.0.1:8000/api/professions/alchemy/midnight/levelling?current_skill=25&target_skill=50"
```

For a valid goal of 25 to 50, the key response fields are

```json
{
  "current_skill": 25,
  "target_skill": 50,
  "status": "skill_up_data_unverified",
  "skill_points_needed": 25,
  "estimated_crafts": null
}
```

| Status | Meaning |
| --- | --- |
| `skill_up_data_unverified` | The tier limits are known. A supplied goal gives a skill-point gap. The craft estimate remains null. |
| `target_reached` | Both levels are valid and equal. Zero additional points and crafts are needed. |
| `missing_skill_bounds` | At least one tier limit is missing. Both estimates are null, even for equal inputs. |

The response also includes the profession, skill tier, region and UTC catalogue `fetched_at`.
This endpoint uses the existing profession cache. It never requests individual recipes or
auction data. Invalid or reversed upstream limits fail catalogue normalization with HTTP 502.
The [manual audit](docs/levelling.md#repeat-the-audit) inspects the full recipe catalogue
separately.

## Profession discovery and recipe data

Profession, skill-tier, and recipe IDs are not assumed to be stable. The service follows references
from Blizzard's official Game Data API:

1. `GET /data/wow/profession/index` and exact normalized name matching discover `Alchemy`.
2. `GET /data/wow/profession/{professionId}` discovers the exact `Midnight Alchemy` skill tier.
3. `GET /data/wow/profession/{professionId}/skill-tier/{skillTierId}` supplies categories and recipe
   references for the catalogue, plus the skill limits when available.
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

All prices and calculations use integer copper. One silver is 100 copper and one gold is 10,000
copper. Formatted strings such as `170g 0s 0c` are for display only.

## Recipe cost

`GET /api/professions/alchemy/midnight/recipes/{recipe_id}/cost?crafts=1`

| Parameter | Location | Meaning |
| --- | --- | --- |
| `recipe_id` | Path | Required positive integer from the current Midnight Alchemy catalogue. |
| `crafts` | Query | Positive integer number of crafting operations. Defaults to `1`. |

The planner assumes you need to buy every reported reagent. It combines duplicate item IDs,
then prices `quantity_per_craft × crafts` units of each item once against the same snapshot.
Each `price_levels_used` entry shows the quantity taken at that unit price and its subtotal.
The recipe's `crafted_quantity` is preserved as a fixed value, a range, or `null`. It has no
effect on reagent requirements.

| Recipe availability | Meaning | `total_cost_copper` |
| --- | --- | --- |
| `full` | Every required unit is available. | Sum of all reagent costs |
| `partial` | Some units can be purchased, but at least one unit is missing. | `null` |
| `unavailable` | No required units are available in this snapshot. | `null` |
| `no_reagents` | Blizzard reported no reagents. The auction lookup is skipped. | `null` |

Each reagent uses the first three states. Its `fulfilled_quantity` plus `missing_quantity` equals
`required_quantity`. The recipe's `known_subtotal_copper` covers only fulfilled units. It is zero
when nothing can be priced. Only `full` supplies both `total_cost_copper` and `formatted_total_cost`.
For `no_reagents`, the zero subtotal gives no evidence that crafting is free. A missing listing
alone tells us nothing about other ways to obtain the material.

`recipe_fetched_at` records when the app fetched the recipe detail. `auction_snapshot_fetched_at`
records when it fetched the commodity data and is null for `no_reagents`. Both timestamps use
UTC. They can differ because each cache has its own lifetime.

The endpoint returns HTTP 200 for all four states. Invalid parameters return 422. A recipe
outside the catalogue returns 404 before any auction lookup. Authentication failures, malformed
responses, and upstream service errors return 502. Blizzard timeouts return 504. A failed refresh
returns an error even if a previous snapshot exists.

## Multi-recipe shopping list

`POST /api/professions/alchemy/midnight/shopping-list`

Send a JSON object containing a nonempty `recipes` array. Each entry requires a positive integer
`recipe_id` from the catalogue. The optional positive integer `crafts` defaults to one. The
endpoint rejects extra fields, numeric strings, booleans and fractional values with HTTP 422.
An unknown recipe rejects the entire list with HTTP 404 before any recipe detail or auction
request. The server calculates the list on demand and does not save it.

This synthetic example requests three crafts of recipe 10 and one of recipe 11.

```json
{
  "recipes": [
    {"recipe_id": 10, "crafts": 2},
    {"recipe_id": 11},
    {"recipe_id": 10}
  ]
}
```

The planner adds repeated craft counts before loading each recipe once. It groups reagent
requirements by item ID and buys the combined quantity from one snapshot, cheapest first.
For example, suppose recipe 10 needs two herbs per craft and recipe 11 needs one. The list
requires seven herbs. With three at 100 copper and four at 125, the total is **800 copper**.
Adding the prices of two separate quotes could count the cheaper supply twice.

The response lists `recipes` by ID with their combined craft counts, reported yields,
`recipe_fetched_at` times and `has_reagents` flags. Each row in `reagents` shows the recipe
`contributions` and the purchase breakdown. Here is the reagent row for the example.

```json
{
  "item_id": 100,
  "item_name": "Shared Herb",
  "contributions": [
    {"recipe_id": 10, "quantity_per_craft": 2, "required_quantity": 6},
    {"recipe_id": 11, "quantity_per_craft": 1, "required_quantity": 1}
  ],
  "required_quantity": 7,
  "fulfilled_quantity": 7,
  "missing_quantity": 0,
  "availability": "full",
  "known_subtotal_copper": 800,
  "formatted_known_subtotal": "8s 0c",
  "price_levels_used": [
    {"unit_price_copper": 100, "quantity_taken": 3, "subtotal_copper": 300},
    {"unit_price_copper": 125, "quantity_taken": 4, "subtotal_copper": 500}
  ]
}
```

The list uses the [recipe cost](#recipe-cost) totals and availability states. If only five of
the seven herbs were available at those prices, the subtotal would be 550 copper, two units
would be missing and the total would be `null`. No supply is assigned to a particular recipe.

If a recipe has `has_reagents: false`, the full cost is unknown. The planner still quotes
reported materials and returns `partial` if any units are available or `unavailable` if none
are available. If every recipe lacks reagent data, the list returns `no_reagents` and skips the
auction lookup. Upstream failures return the same errors as the single-recipe endpoint.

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
- Blizzard API client credentials from the Blizzard Developer Portal for live requests.
  Automated tests run without credentials.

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

- Interactive planner: <http://127.0.0.1:8000/>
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
$recipeId = $catalogue.categories.recipes.recipe_id | Select-Object -First 1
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

The example IDs, names, prices and timestamps in this guide are synthetic.

### Estimate recipe costs

In PowerShell, use the `$recipeId` selected above. Omit `crafts` for a single craft.

```powershell
$recipes = "http://127.0.0.1:8000/api/professions/alchemy/midnight/recipes"
Invoke-RestMethod "$recipes/$recipeId/cost" | ConvertTo-Json -Depth 10
Invoke-RestMethod "$recipes/$recipeId/cost?crafts=3" | ConvertTo-Json -Depth 10
```

With curl in Bash, select the first recipe from a nonempty category using Python.

```bash
recipes="http://127.0.0.1:8000/api/professions/alchemy/midnight/recipes"
recipe_id=$(curl -fsS "$recipes" | python -c '
import json, sys
categories = json.load(sys.stdin)["categories"]
print(next(r["recipe_id"] for c in categories for r in c["recipes"]))
')
curl -fsS "$recipes/$recipe_id/cost?crafts=3"
```

**Full pricing.** Three crafts of the example potion require six herbs. Two cost 100 copper
each and the next four cost 125 copper each, for a total of 700 copper.

```json
{
  "recipe_id": 50000,
  "recipe_name": "Example Potion",
  "region": "eu",
  "crafts": 3,
  "crafted_quantity": {"value": 1, "minimum": null, "maximum": null},
  "availability": "full",
  "reagents": [
    {
      "item_id": 60000,
      "item_name": "Example Herb",
      "quantity_per_craft": 2,
      "required_quantity": 6,
      "fulfilled_quantity": 6,
      "missing_quantity": 0,
      "availability": "full",
      "known_subtotal_copper": 700,
      "formatted_known_subtotal": "7s 0c",
      "price_levels_used": [
        {"unit_price_copper": 100, "quantity_taken": 2, "subtotal_copper": 200},
        {"unit_price_copper": 125, "quantity_taken": 4, "subtotal_copper": 500}
      ]
    }
  ],
  "known_subtotal_copper": 700,
  "formatted_known_subtotal": "7s 0c",
  "total_cost_copper": 700,
  "formatted_total_cost": "7s 0c",
  "auction_snapshot_fetched_at": "2026-07-16T12:15:00Z",
  "recipe_fetched_at": "2026-07-16T12:00:00Z"
}
```

**Incomplete pricing.** Requesting `?crafts=4` against that same six-unit snapshot leaves two
herbs missing. Only the cost of the six available herbs is known.

```json
{
  "recipe_id": 50000,
  "recipe_name": "Example Potion",
  "region": "eu",
  "crafts": 4,
  "crafted_quantity": {"value": 1, "minimum": null, "maximum": null},
  "availability": "partial",
  "reagents": [
    {
      "item_id": 60000,
      "item_name": "Example Herb",
      "quantity_per_craft": 2,
      "required_quantity": 8,
      "fulfilled_quantity": 6,
      "missing_quantity": 2,
      "availability": "partial",
      "known_subtotal_copper": 700,
      "formatted_known_subtotal": "7s 0c",
      "price_levels_used": [
        {"unit_price_copper": 100, "quantity_taken": 2, "subtotal_copper": 200},
        {"unit_price_copper": 125, "quantity_taken": 4, "subtotal_copper": 500}
      ]
    }
  ],
  "known_subtotal_copper": 700,
  "formatted_known_subtotal": "7s 0c",
  "total_cost_copper": null,
  "formatted_total_cost": null,
  "auction_snapshot_fetched_at": "2026-07-16T12:15:00Z",
  "recipe_fetched_at": "2026-07-16T12:00:00Z"
}
```

### Request a combined shopping list

In PowerShell, use two distinct IDs from the catalogue fetched above.

```powershell
$midnight = "http://127.0.0.1:8000/api/professions/alchemy/midnight"
$ids = $catalogue.categories.recipes.recipe_id | Sort-Object -Unique | Select-Object -First 2
$body = @{
    recipes = @(
        @{ recipe_id = $ids[0]; crafts = 2 }
        @{ recipe_id = $ids[1] }
    )
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri "$midnight/shopping-list" -ContentType "application/json" `
    -Body $body | ConvertTo-Json -Depth 10
```

With curl in Bash, use the same catalogue to build the JSON request.

```bash
midnight="http://127.0.0.1:8000/api/professions/alchemy/midnight"
body=$(curl -fsS "$midnight/recipes" | python -c '
import json, sys
categories = json.load(sys.stdin)["categories"]
a, b = sorted({r["recipe_id"] for c in categories for r in c["recipes"]})[:2]
print(json.dumps({"recipes": [{"recipe_id": a, "crafts": 2}, {"recipe_id": b}]}))
')
curl -fsS -H "Content-Type: application/json" -d "$body" "$midnight/shopping-list"
```

### Quote a single commodity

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

Run these commands from the repository root with the development environment activated.
Tests use synthetic data and mocked clients and never contact Blizzard.

```powershell
python -m pytest
ruff check .
ruff format --check .
python -m pip check
git diff --check
```

### Addon checks

The optional addon tests run the ZIP's Lua files under Lua 5.1 with simulated WoW controls,
events and inventory. Follow the in-game steps above to verify your installed client.

```powershell
python -m pip install -e ".[dev,addon]"
python -m pytest addon_tests
```

### Browser checks

The optional browser suite opens Chromium with Playwright and routes requests to a local
FastAPI test client with synthetic data. It needs neither a running server nor Blizzard
credentials. Install the browser extra and use a system `chromium` executable or install
the Playwright browser as shown below.

```powershell
python -m pip install -e ".[dev,browser]"
python -m playwright install chromium
python -m pytest browser_tests
```

## Current limitations

- Routes assume each eligible craft always grants the supplied gain. They cannot predict
  random skill-ups or verify your unlocks. See [what remains unknown](docs/levelling.md#what-remains-unknown).
- The planner does not account for inventory, vendor prices, specialization, multicraft, or
  resourcefulness. It does not calculate a cost per finished item.
- Blizzard's recipe endpoint may omit crafted quantity or other in-game crafting details; no
  third-party source is used to fill gaps.
- Category IDs are null when Blizzard does not supply them.
- Commodity item IDs outside Blizzard recipe reagent data are not enriched with names.
- Prices are current-snapshot estimates rather than reservations or guarantees.
- Both caches are per process and have no persistence, history, Redis, or scheduled refresh.
- Connected-realm non-commodity auctions are outside this milestone.
- The planner requires JavaScript. It has no database, application-user authentication,
  cross-session storage or deployment configuration.

## Manual live-data verification

Automated tests are fully mocked and do not contact Blizzard. For an optional live check, activate
the local environment, start Uvicorn, and run the profession requests above. Choose a recipe with
reagents and compare its costs for one and three crafts. Required quantities should triple.
Prices may change across levels. Check that both requests used the same auction timestamp and
that incomplete estimates have null totals. For a shopping list, check that each item's required
quantity equals the sum of its contributions and each price level is consumed only once.
Do not print the local `.env`, access tokens, or complete raw Blizzard payloads.

If Blizzard's live response differs structurally, stop rather than broadening the implementation.
Record only the endpoint, HTTP status, and the names/types of the smallest relevant fields (never
credentials, tokens, or a full payload), then adjust only the affected normalizer.
