"""Derived view of one raw town state for a planner step."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TownSnapshot:
    day: int = 0
    credits: int = 0
    founded: bool = False
    buildings: list[dict[str, Any]] = field(default_factory=list)
    placed: dict[str, int] = field(default_factory=dict)
    start_days: dict[str, int] = field(default_factory=dict)
    welfare: int = 0
    population: int = 0
    employed: int = 0
    free_people: int = 0
