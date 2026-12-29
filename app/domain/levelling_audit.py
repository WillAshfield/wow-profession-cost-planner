"""Reviewed EU field shapes, used only by the explicit levelling data audit.

This is a change detector for the fields documented in docs/levelling.md. Additional
fields or changed types need human review before they can support a skill-up model.
The profession normalizers remain responsible for required fields and valid values.
"""

_LINK = {"href": str}
_REFERENCE = {"id": int, "name": str, "key": _LINK}
_TIER = {
    "_links": {"self": _LINK},
    "id": int,
    "name": str,
    "minimum_skill_level": int,
    "maximum_skill_level": int,
    "categories": [{"id": int, "name": str, "recipes": [_REFERENCE]}],
}
_RECIPE = {
    "_links": {"self": _LINK},
    "id": int,
    "name": str,
    "description": str,
    "media": {"id": int, "key": _LINK},
    "reagents": [{"reagent": _REFERENCE, "quantity": int}],
    "crafted_quantity": {"value": int, "minimum": int, "maximum": int},
    "modified_crafting_slots": [{"display_order": int, "slot_type": _REFERENCE}],
}


def _reviewed(value: object, shape: object) -> bool:
    """Check observed keys and types without retaining or emitting upstream values."""

    if isinstance(shape, dict):
        return isinstance(value, dict) and all(
            key in shape and _reviewed(child, shape[key]) for key, child in value.items()
        )
    if isinstance(shape, list):
        return isinstance(value, list) and all(_reviewed(item, shape[0]) for item in value)
    return type(value) is shape


def tier_needs_review(document: dict[str, object]) -> bool:
    return not _reviewed(document, _TIER)


def recipe_needs_review(document: dict[str, object]) -> bool:
    return not _reviewed(document, _RECIPE)
