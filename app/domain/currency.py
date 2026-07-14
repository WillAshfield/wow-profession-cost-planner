"""Copper-only currency formatting."""


def format_copper(amount_copper: int) -> str:
    """Format a non-negative integer copper amount as gold, silver, and copper."""

    if type(amount_copper) is not int or amount_copper < 0:
        raise ValueError("amount_copper must be a non-negative integer")

    gold, remainder = divmod(amount_copper, 10_000)
    silver, copper = divmod(remainder, 100)
    if gold:
        return f"{gold}g {silver}s {copper}c"
    if silver:
        return f"{silver}s {copper}c"
    return f"{copper}c"
