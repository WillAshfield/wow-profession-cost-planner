# Repository instructions

- Never read, modify, print, copy, or expose `.env`.
- Never commit or push changes.
- Keep HTTP API, business logic, and persistence separate.
- Represent all currency and Auction House prices as integer copper amounts.
- Add or update tests with every behavioural change.
- Run the complete pytest suite and Ruff before declaring work complete.
- Do not silently expand a milestone's scope.
- Prefer official Blizzard documentation over assumptions.
- Report any uncertain Blizzard API behaviour instead of guessing.
- Keep pricing and auction normalisation logic independent from FastAPI and HTTP clients.
- Use controllable clocks in time-based tests; never wait for real cache delays.
- Do not retain raw Auction House payloads after building a normalised snapshot.
- Discover Blizzard profession, skill-tier, and recipe IDs from official API relationships.
- Keep profession normalisation independent from FastAPI and HTTPX.
- Keep static profession cache state separate from Auction House cache state.
- Validate recipe details against the Midnight Alchemy catalogue.
- Do not scrape third-party game-data websites.
