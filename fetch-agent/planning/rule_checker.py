"""Match a build kind's rules-graph edge against the current snapshot."""

from typing import Any

from planning.rules_graph import RULES_GRAPH
from town.assets import ASSETS, COMMAND_LABELS


class RuleChecker:
    def __init__(
        self,
        *,
        day: int,
        placed: dict[str, int],
        start_days: dict[str, int],
        population: int,
        employed: int,
        free_people: int,
    ) -> None:
        self.day = day
        self.placed = placed
        self.start_days = start_days
        self.population = population
        self.employed = employed
        self.free_people = free_people

    def can_build(self, kind: str) -> tuple[bool, str]:
        entry = RULES_GRAPH[f"build {COMMAND_LABELS[kind]}"]
        return self._edge_satisfied(kind, entry)

    def _edge_satisfied(self, kind: str, entry: dict[str, Any]) -> tuple[bool, str]:
        ok, reason = self._requirements_met(entry)
        if not ok:
            return False, reason
        ok, reason = self._staff_available(entry)
        if not ok:
            return False, reason
        ok, reason = self._people_cap_allows(kind)
        if not ok:
            return False, reason
        return self._max_per_allows(kind, entry)

    def _requirements_met(self, entry: dict[str, Any]) -> tuple[bool, str]:
        for requirement in entry["requires"]:
            if self.placed.get(requirement, 0) < 1:
                return False, f"requires a started {requirement.replace('_', ' ')}"
            enables_after = int(ASSETS[requirement].get("enables_after") or 0)
            if enables_after <= 0:
                continue
            start = self.start_days.get(requirement)
            if start is None or self.day - start < enables_after:
                label = requirement.replace("_", " ")
                return False, f"requires {label} started {enables_after} day(s) ago"
        return True, ""

    def _staff_available(self, entry: dict[str, Any]) -> tuple[bool, str]:
        if entry["staff"] <= self.free_people:
            return True, ""
        message = (
            f"needs {entry['staff']} free settlers, town has {self.free_people} free "
            f"({self.population} housed, {self.employed} working or reserved)"
        )
        return False, message

    def _people_cap_allows(self, kind: str) -> tuple[bool, str]:
        people_per = int(ASSETS[kind].get("people_per") or 0)
        if people_per <= 0:
            return True, ""
        need = int(ASSETS[kind]["people"])
        allowed = 1 + max(0, self.population - need) // people_per
        held = self.placed.get(kind, 0)
        if held < allowed:
            return True, ""
        message = (
            f"the town of {self.population} can support {allowed} "
            f"{COMMAND_LABELS[kind]} (the next one at "
            f"{need + allowed * people_per} people; it already holds "
            f"{held})"
        )
        return False, message

    def _max_per_allows(self, kind: str, entry: dict[str, Any]) -> tuple[bool, str]:
        for cap_kind, cap in entry["max_per"].items():
            limit = cap * max(1, self.placed.get(cap_kind, 0))
            if self.placed.get(kind, 0) < limit:
                continue
            message = (
                f"at most {cap} {COMMAND_LABELS[kind]} per "
                f"{COMMAND_LABELS[cap_kind]}"
            )
            return False, message
        return True, ""
