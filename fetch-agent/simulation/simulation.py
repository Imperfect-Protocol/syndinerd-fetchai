"""Credit/day ledger over a town state with a plan being applied.

This is an ESTIMATE for previews: roads/haulage/commutes and placement
success are only known to the God; every emitted command is re-validated
by POST /agent at execution time.
"""

import math
from typing import Any

from town.assets import (
    ASSETS,
    BOATS_PER_DOCK,
    CATCH_PER_BOAT,
    COMMAND_LABELS,
    FACTORY_CONVERTS,
    GOODS_PRICE,
    GRAIN_PER_FARM,
    MALL_SELLS,
    MARKET_REVENUE_PER_FISH,
    MARKET_SELLS,
    TOURIST_SHIPS_PER_DOCK,
    YARD_REVENUE_BONUS,
)


class Simulation:
    """Credit/day ledger over the player's town with the plan applied."""

    def __init__(self, state: dict[str, Any], code: str, warnings: list[str]) -> None:
        self.code = code
        self.warnings = warnings
        self.day = int(state.get("day") or 0)
        self.credits = int(state.get("credits") or 0)
        self.founded = bool(state.get("founded"))
        self.existing_total, self.existing_complete = self._index_existing(state)
        self.earliest_start_day = self._index_start_days(state)
        self.new_placed: dict[str, int] = {kind: 0 for kind in ASSETS}
        self.new_complete: dict[str, int] = {kind: 0 for kind in ASSETS}
        self.completion_days: list[tuple[int, str]] = []  # (day, kind)

    def _index_existing(self, state: dict[str, Any]) -> tuple[dict[str, int], dict[str, int]]:
        total: dict[str, int] = {}
        complete: dict[str, int] = {}
        for building in state.get("buildings") or []:
            kind = str(building.get("kind") or "")
            total[kind] = total.get(kind, 0) + 1
            if building.get("complete"):
                complete[kind] = complete.get(kind, 0) + 1
        return total, complete

    def _index_start_days(self, state: dict[str, Any]) -> dict[str, int]:
        """Earliest day each unfinished kind was (or was estimated) started."""
        starts: dict[str, int] = {}
        for building in state.get("buildings") or []:
            kind = str(building.get("kind") or "")
            if building.get("complete") or kind not in ASSETS:
                continue  # complete buildings satisfy everything anyway
            progress = float(building.get("progress") or 0)
            started = self.day - int(round(progress * ASSETS[kind]["build_days"]))
            current = starts.get(kind)
            if current is None or started < current:
                starts[kind] = started
        return starts

    def total(self, kind: str) -> int:
        """Total placed (existing + planned so far)."""
        return self.existing_total.get(kind, 0) + self.new_placed.get(kind, 0)

    def complete(self, kind: str) -> int:
        """Completed (existing complete + planned completed)."""
        return self.existing_complete.get(kind, 0) + self.new_complete.get(kind, 0)

    def welfare(self) -> int:
        """Welfare points from COMPLETED services (the God's welfare())."""
        return sum(
            int(ASSETS[kind].get("welfare") or 0) * self.complete(kind)
            for kind in ASSETS
        )

    def capacity_multiplier(self) -> float:
        """Housing capacity multiplier: +5% per welfare point, capped 2×."""
        return min(2.0, 1.0 + self.welfare() / 20.0)

    def housed_population(self) -> int:
        """Settlers the completed homes house (the God's population())."""
        base = sum(
            ASSETS[kind]["people"] * self.complete(kind)
            for kind in ("town_hall", "house")
        )
        return math.floor(base * self.capacity_multiplier())

    def can_build(self, kind: str) -> tuple[bool, str]:
        asset = ASSETS[kind]
        ok, reason = self._requirements_met(kind, asset)
        if not ok:
            return False, reason
        ok, reason = self._people_cap_allows(kind, asset)
        if not ok:
            return False, reason
        return self._berth_cap_allows(kind)

    def _requirements_met(self, kind: str, asset: dict[str, Any]) -> tuple[bool, str]:
        for requirement in asset["requires"]:
            if self._requirement_satisfied(requirement):
                continue
            enables = int(ASSETS[requirement].get("enables_after") or 0)
            detail = "" if enables <= 0 else f" (unlocks {enables} day(s) after it starts)"
            label = requirement.replace("_", " ")
            return False, f"requires a started {label}{detail}"
        return True, ""

    def _people_cap_allows(self, kind: str, asset: dict[str, Any]) -> tuple[bool, str]:
        people_per = int(asset.get("people_per") or 0)
        if people_per <= 0:
            return True, ""
        need = int(asset["people"])
        allowed = 1 + max(0, self.housed_population() - need) // people_per
        if self.total(kind) < allowed:
            return True, ""
        message = (
            f"the town can support {allowed} {COMMAND_LABELS[kind]} "
            f"(next one at {need + allowed * people_per} people)"
        )
        return False, message

    def _berth_cap_allows(self, kind: str) -> tuple[bool, str]:
        if kind == "fishboat":
            cap = BOATS_PER_DOCK * max(1, self.total("dock"))
            if self.total("fishboat") >= cap:
                return False, f"at most {BOATS_PER_DOCK} boats per dock"
        if kind == "tourist_ship":
            cap = TOURIST_SHIPS_PER_DOCK * max(1, self.total("dock"))
            if self.total("tourist_ship") >= cap:
                return False, f"at most {TOURIST_SHIPS_PER_DOCK} tourist ships per dock"
        return True, ""

    def _requirement_satisfied(self, requirement: str) -> bool:
        """A started building unlocks its dependents; enables_after delays it."""
        if self.complete(requirement) >= 1:
            return True
        if self.total(requirement) < 1:
            return False
        enables_after = int(ASSETS[requirement].get("enables_after") or 0)
        if enables_after <= 0:
            return True
        start = self.earliest_start_day.get(requirement)
        return start is not None and self.day - start >= enables_after

    def can_ever_build(self, kind: str) -> bool:
        """Could this become buildable once pending placements/completions land?"""
        for requirement in ASSETS[kind]["requires"]:
            if self._requirement_satisfied(requirement):
                continue
            if self.total(requirement) >= 1:
                continue  # started: only an enables_after delay left
            return False
        return self._berth_cap_can_grow(kind)

    def _berth_cap_can_grow(self, kind: str) -> bool:
        if kind == "fishboat":
            at_cap = self.total("fishboat") >= BOATS_PER_DOCK * max(1, self.total("dock"))
            return not (at_cap and self.new_placed["dock"] == 0)
        if kind == "tourist_ship":
            at_cap = self.total("tourist_ship") >= TOURIST_SHIPS_PER_DOCK * max(1, self.total("dock"))
            return not (at_cap and self.new_placed["dock"] == 0)
        return True

    def place(self, kind: str) -> None:
        asset = ASSETS[kind]
        self.credits -= asset["cost"]
        self.new_placed[kind] += 1
        current_start = self.earliest_start_day.get(kind)
        if current_start is None or self.day < current_start:
            self.earliest_start_day[kind] = self.day
        completion = self.day + asset["build_days"]
        self.completion_days.append((completion, kind))

    def population_delta(self) -> int:
        return sum(
            count * ASSETS[kind]["people"]
            for kind, count in self.new_complete.items()
        )

    def estimated_net_income(self) -> int:
        """Daily net for the WHOLE town (existing + newly completed)."""
        population = self.housed_population()
        revenue = (
            self._fish_revenue(population)
            + self._goods_revenue(population)
            + self._leisure_revenue(population)
            + self._waterfront_revenue()
        )
        upkeep = sum(ASSETS[kind]["upkeep"] * self.complete(kind) for kind in ASSETS)
        return revenue - upkeep

    def _fish_revenue(self, population: int) -> int:
        yards = self.complete("yard")
        markets = self.complete("market")
        capacity = markets * MARKET_SELLS * (1 + YARD_REVENUE_BONUS * yards)
        supply = min(self.complete("fishboat") * CATCH_PER_BOAT, capacity)
        if markets < 1 or self.complete("dock") < 1 or yards < 1:
            supply = 0  # market sells nothing without dock + yard by road
        return min(population, supply) * MARKET_REVENUE_PER_FISH

    def _goods_revenue(self, population: int) -> int:
        grain = self.complete("farm") * GRAIN_PER_FARM
        factories = self.complete("factory")
        goods = min(grain, factories * FACTORY_CONVERTS)
        malls = self.complete("shopping_mall")
        if malls < 1 or factories < 1:
            return 0
        return min(population, malls * MALL_SELLS, goods) * GOODS_PRICE

    def _leisure_revenue(self, population: int) -> int:
        leisure_units = population // 4
        cinemas = self.complete("cinema")
        cinema_rate = int(ASSETS["cinema"].get("leisure") or 0)
        cinema_cap = ASSETS["cinema"].get("leisure_cap")
        cinema_units = leisure_units if cinema_cap is None else min(leisure_units, int(cinema_cap))
        stadiums = self.complete("stadium")
        stadium_rate = int(ASSETS["stadium"].get("leisure") or 0)
        return cinemas * cinema_rate * cinema_units + stadiums * stadium_rate * leisure_units

    def _waterfront_revenue(self) -> int:
        tourism = self.complete("tourist_ship") * int(ASSETS["tourist_ship"].get("tourism") or 0)
        mechanics = self.complete("car_mechanic")
        repairs = int(ASSETS["car_mechanic"].get("repairs") or 0)
        mechanic_revenue = mechanics * repairs if self.complete("car_park") >= 1 else 0
        return tourism + mechanic_revenue

    def advance_day(self) -> None:
        self.day += 1
        still_pending: list[tuple[int, str]] = []
        for completion, kind in self.completion_days:
            if completion <= self.day:
                self.new_complete[kind] += 1
            else:
                still_pending.append((completion, kind))
        self.completion_days = still_pending
        self.credits += self.estimated_net_income()
