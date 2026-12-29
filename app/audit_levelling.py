"""Run the optional live EU skill-up data audit with python -m app.audit_levelling."""

import asyncio
import json
import sys
from dataclasses import asdict

from pydantic import ValidationError

from app.clients.blizzard import BlizzardClient
from app.core.config import Settings
from app.exceptions import BlizzardError, ProfessionDataError
from app.services.levelling_audit import audit_levelling


async def main() -> int:
    try:
        settings = Settings(_env_file=None)
    except ValidationError:
        print("Check the Blizzard runtime environment variables.", file=sys.stderr)
        return 1
    if settings.blizzard_region != "eu" or settings.blizzard_locale != "en_GB":
        print("The reviewed tier and recipe fields are for EU en_GB only.", file=sys.stderr)
        return 1
    try:
        async with BlizzardClient(settings) as client:
            report = await audit_levelling(client)
    except (BlizzardError, ProfessionDataError) as error:
        print(f"Levelling audit failed ({type(error).__name__}).", file=sys.stderr)
        return 1

    data = asdict(report)
    data["fetched_at"] = report.fetched_at.isoformat().replace("+00:00", "Z")
    data["requires_review"] = report.requires_review
    print(json.dumps(data, indent=2))
    return 2 if report.requires_review else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
