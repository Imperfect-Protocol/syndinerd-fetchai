"""Deterministic RNG seeding from observable town state."""

import hashlib
from typing import Any


def _pick_seed(maps: dict[str, Any], state: dict[str, Any], kind: str, attempt: int) -> int:
    """Deterministic seed: same maps/day/kind/attempt -> same pick."""
    payload = f"{maps.get('seed')}|{maps.get('day', state.get('day'))}|{kind}|{attempt}"
    return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest()[:8], "big")
