"""Read raw God state into a TownSnapshot (placed, starts, people, welfare)."""

import math
from typing import Any

from planning.rules_graph import RESIDENTIAL
from planning.town_snapshot import TownSnapshot
from town.assets import ASSETS


class StateReader:
    def read(self, state: dict[str, Any]) -> TownSnapshot:
        day = int(state.get("day") or 0)
        buildings = list(state.get("buildings") or [])
        placed, start_days = self._index_buildings(buildings, day)
        welfare, employed, base_population = self._people_stats(buildings)
        multiplier = min(2.0, 1.0 + welfare / 20.0)
        population = math.floor(base_population * multiplier)
        return TownSnapshot(
            day=day,
            credits=int(state.get("credits") or 0),
            founded=bool(state.get("founded")),
            buildings=buildings,
            placed=placed,
            start_days=start_days,
            welfare=welfare,
            population=population,
            employed=employed,
            free_people=population - employed,
        )

    def _index_buildings(
        self,
        buildings: list[dict[str, Any]],
        day: int,
    ) -> tuple[dict[str, int], dict[str, int]]:
        placed: dict[str, int] = {}
        start_days: dict[str, int] = {}
        for building in buildings:
            kind = str(building.get("kind") or "")
            placed[kind] = placed.get(kind, 0) + 1
            if building.get("complete") or kind not in ASSETS:
                continue
            progress = float(building.get("progress") or 0)
            started = day - int(round(progress * ASSETS[kind]["build_days"]))
            current = start_days.get(kind)
            if current is None or started < current:
                start_days[kind] = started
        return placed, start_days

    def _people_stats(
        self,
        buildings: list[dict[str, Any]],
    ) -> tuple[int, int, int]:
        """Return (welfare, employed, base population from completed homes)."""
        welfare = 0
        employed = 0
        base_population = 0
        for building in buildings:
            kind = str(building.get("kind") or "")
            if kind not in ASSETS:
                continue
            if kind in RESIDENTIAL:
                if building.get("complete"):
                    base_population += ASSETS[kind]["people"]
            else:
                if building.get("complete"):
                    welfare += int(ASSETS[kind].get("welfare") or 0)
                employed += ASSETS[kind]["people"]
        return welfare, employed, base_population
