"""Deterministic tie-break coin shared by simulator and live planner."""

import hashlib


def stable_coin(*parts: str) -> int:
    """Deterministic 'coin toss': same inputs -> same choice."""
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return int(digest[:16], 16)
