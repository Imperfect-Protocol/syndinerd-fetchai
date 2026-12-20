"""Read and snapshot town state payloads from the God."""

import copy
from typing import Any


def town_state(raw: Any) -> dict[str, Any] | None:
    """Unwrap {city:{state:{...}}} from GET /agent/state; None when unreadable."""
    if not isinstance(raw, dict) or raw.get("error"):
        return None
    city = raw.get("city")
    state = city.get("state") if isinstance(city, dict) else None
    if not isinstance(state, dict):
        return None
    if not isinstance(state.get("buildings") or [], list):
        return None
    return copy.deepcopy(state)  # snapshot: callers may hold older versions


def building_count(state: dict[str, Any], kind: str) -> int:
    return sum(1 for b in state.get("buildings") or [] if b.get("kind") == kind)
