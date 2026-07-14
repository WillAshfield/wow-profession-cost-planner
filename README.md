# WoW Profession Cost Planner

This portfolio project will eventually estimate the materials and live Auction House cost
needed to level Alchemy in *World of Warcraft: Midnight* on the EU region.

Milestone 1 is deliberately smaller: it provides a secure, tested connection to Blizzard's EU
commodity Auction House API. It does **not** include profession recipes, cost calculations, a
database, or a frontend. Auction House prices will be live estimates and can change at any time.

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

## Run and manually test

Start the development server:

```powershell
uvicorn app.main:app --reload
```

Then open these local pages:

- Health check: <http://127.0.0.1:8000/health>
- Auction availability summary: <http://127.0.0.1:8000/api/auctions/status>
- Interactive FastAPI documentation: <http://127.0.0.1:8000/docs>

The health check is local and never contacts Blizzard. The auction status route authenticates with
Blizzard and fetches commodity auctions, but returns only the region and auction count.

## Quality checks

Run the complete mocked test suite (it never makes a real Blizzard request):

```powershell
pytest
```

Run the linter and formatter check:

```powershell
ruff check .
ruff format --check .
```
