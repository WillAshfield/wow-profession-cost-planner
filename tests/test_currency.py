"""Tests for deterministic copper display formatting."""

import pytest

from app.domain.currency import format_copper


@pytest.mark.parametrize(
    ("amount_copper", "expected"),
    [
        (0, "0c"),
        (99, "99c"),
        (100, "1s 0c"),
        (199, "1s 99c"),
        (10_000, "1g 0s 0c"),
        (125_034, "12g 50s 34c"),
        (1_000_000_099, "100000g 0s 99c"),
    ],
)
def test_format_copper(amount_copper: int, expected: str) -> None:
    assert format_copper(amount_copper) == expected


@pytest.mark.parametrize("invalid", [-1, 1.5, True])
def test_format_copper_rejects_invalid_values(invalid: object) -> None:
    with pytest.raises(ValueError):
        format_copper(invalid)  # type: ignore[arg-type]
