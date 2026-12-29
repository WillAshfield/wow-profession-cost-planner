"""The manual audit has machine-readable results and safe failure messages."""

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest

from app import audit_levelling
from app.core.config import Settings
from app.exceptions import BlizzardTimeoutError
from app.services.levelling_audit import LevellingAudit


@pytest.fixture
def audit(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    monkeypatch.setattr(audit_levelling, "Settings", Mock(return_value=settings))
    monkeypatch.setattr(audit_levelling, "BlizzardClient", Mock(return_value=AsyncMock()))
    run = AsyncMock()
    monkeypatch.setattr(audit_levelling, "audit_levelling", run)
    return run


@pytest.mark.parametrize(("review", "exit_code"), [(False, 0), (True, 2)])
async def test_audit_reports_unverified_even_when_no_fields_changed(
    audit: AsyncMock, capsys: pytest.CaptureFixture[str], review: bool, exit_code: int
) -> None:
    audit.return_value = LevellingAudit(
        region="eu",
        profession_id=1,
        skill_tier_id=2,
        minimum_skill_level=1,
        maximum_skill_level=35,
        recipes_checked=3,
        tier_requires_review=review,
        recipe_ids_requiring_review=(),
        status="skill_up_data_unverified",
        fetched_at=datetime(2026, 7, 16, tzinfo=UTC),
    )
    assert await audit_levelling.main() == exit_code
    output = capsys.readouterr()
    assert not output.err
    body = json.loads(output.out)
    assert body["status"] == "skill_up_data_unverified"
    assert body["requires_review"] is review
    assert body["fetched_at"] == "2026-07-16T00:00:00Z"


async def test_audit_error_does_not_emit_partial_results_or_upstream_contents(
    audit: AsyncMock, capsys: pytest.CaptureFixture[str]
) -> None:
    audit.side_effect = BlizzardTimeoutError("private details")
    assert await audit_levelling.main() == 1
    output = capsys.readouterr()
    assert not output.out
    assert "BlizzardTimeoutError" in output.err
    assert "private details" not in output.err


@pytest.mark.parametrize("region", ["us", None])
async def test_wrong_region_or_missing_configuration_skips_the_audit(
    region: str | None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("BLIZZARD_CLIENT_ID", raising=False)
    monkeypatch.delenv("BLIZZARD_CLIENT_SECRET", raising=False)
    if region:
        monkeypatch.setenv("BLIZZARD_CLIENT_ID", "fake-id")
        monkeypatch.setenv("BLIZZARD_CLIENT_SECRET", "fake-secret")
        monkeypatch.setenv("BLIZZARD_REGION", region)
    client = Mock()
    monkeypatch.setattr(audit_levelling, "BlizzardClient", client)
    assert await audit_levelling.main() == 1
    client.assert_not_called()
    output = capsys.readouterr()
    assert not output.out
    assert output.err and "fake-" not in output.err
