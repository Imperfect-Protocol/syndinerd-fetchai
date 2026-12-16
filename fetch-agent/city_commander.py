"""
RETIRED: this local deterministic toy economy is no longer used by agent.py.
The authoritative economy is the SyndiNERD God (Convex) accessed via god_client.py.
Kept only as reference; do not import into the agent path.
"""

"""Deterministic harbour-city workflow for the Artificial God specialist.

The LLM may explain a city decision, but this module is authoritative for
quotes, construction, and the small city economy. It intentionally models one
48 by 48 coastal plot and a handful of legal assets.
"""

from __future__ import annotations

from dataclasses import dataclass, field


PLOT_SIZE = 48
STARTING_CREDITS = 1_000


@dataclass(frozen=True)
class AssetDefinition:
    key: str
    label: str
    cost: int
    upkeep: int
    requires: tuple[str, ...] = ()
    description: str = ""


ASSETS: dict[str, AssetDefinition] = {
    "town_hall": AssetDefinition("town_hall", "Town Hall", 200, 5, description="Unlocks civic construction."),
    "house": AssetDefinition("house", "House", 100, 2, ("town_hall",), "Adds room for four residents."),
    "dock": AssetDefinition("dock", "Dock", 150, 4, ("town_hall",), "Must be placed on the harbour shore."),
    "fishboat": AssetDefinition("fishboat", "Fishboat", 250, 5, ("dock",), "Catches fish when staffed."),
    "market": AssetDefinition("market", "Fish Market", 200, 5, ("town_hall",), "Sells fish to visiting traders."),
    "church": AssetDefinition("church", "Church", 150, 3, ("town_hall",), "Raises settlement appeal."),
}


@dataclass
class CityState:
    credits: int = STARTING_CREDITS
    day: int = 1
    plot_claimed: bool = False
    buildings: dict[str, int] = field(default_factory=dict)
    fish_in_storage: int = 0

    def count(self, key: str) -> int:
        return self.buildings.get(key, 0)

    def has(self, key: str) -> bool:
        return self.count(key) > 0

    def population(self) -> int:
        return 4 + self.count("house") * 4


class CityCommander:
    """Owns small, per-player city sessions for the ASI:One workflow."""

    def __init__(self) -> None:
        self._cities: dict[str, CityState] = {}

    def reset(self) -> None:
        self._cities.clear()

    def handle(self, sender: str, user_text: str) -> dict | None:
        normalized = self._normalize(user_text)
        if not normalized:
            return None
        if self._is_create_request(normalized):
            return self._create_city(sender)

        asset_key = self._find_asset(normalized)
        if self._is_quote_request(normalized) and asset_key:
            return self._quote(asset_key, self._cities.get(sender))
        if self._is_build_request(normalized) and asset_key:
            return self._build(sender, asset_key)
        if self._is_advance_request(normalized):
            return self._advance_day(sender)
        if normalized in {"status", "city status", "show city", "show status", "ledger"}:
            return self._status(sender)
        return None

    def _create_city(self, sender: str) -> dict:
        state = self._cities.setdefault(sender, CityState())
        if state.plot_claimed:
            return self._result(
                "Harbour city already claimed",
                f"Your {PLOT_SIZE} × {PLOT_SIZE} coastal plot is active with {state.credits} credits available.",
                ["Ask `how much for Town Hall?`", "Build the Town Hall to begin civic construction."],
            )
        state.plot_claimed = True
        return self._result(
            "Harbour city claimed",
            (
                f"I claimed a sheltered {PLOT_SIZE} × {PLOT_SIZE} coastal plot. Four pioneers have arrived with "
                f"{state.credits} credits. The coast is ready for a dock; inland tiles are buildable."
            ),
            ["Ask `how much for Town Hall?`", "Build Town Hall, then add a dock, fishboat, and market."],
        )

    def _quote(self, key: str, state: CityState | None) -> dict:
        asset = ASSETS[key]
        prerequisite_note = ""
        if asset.requires:
            prerequisite_note = f" Requires: {', '.join(ASSETS[item].label for item in asset.requires)}."
        credit_note = f"Your current balance is {state.credits} credits." if state else "Claim a city first to receive the founding budget."
        return self._result(
            f"Quote: {asset.label}",
            f"{asset.label} costs {asset.cost} credits and has {asset.upkeep} credits/day upkeep. "
            f"{asset.description}{prerequisite_note} {credit_note}",
            [f"Say `build {asset.label}` to approve construction."],
        )

    def _build(self, sender: str, key: str) -> dict:
        state = self._cities.get(sender)
        if not state or not state.plot_claimed:
            return self._result(
                "Choose a city location first",
                "I need a claimed coastal plot before I can place buildings.",
                ["Say `create a harbour city` to claim the first plot."],
                status="needs_city",
            )
        asset = ASSETS[key]
        if key == "town_hall" and state.has(key):
            return self._result(
                "Construction rejected",
                "Your city already has a Town Hall. The city needs only one civic centre.",
                ["Build a house, dock, market, church, or fishboat."],
                status="rejected",
            )
        missing = [ASSETS[item].label for item in asset.requires if not state.has(item)]
        if missing:
            return self._result(
                "Construction rejected",
                f"{asset.label} needs {', '.join(missing)} first.",
                [f"Build {', '.join(missing)} before trying again."],
                status="rejected",
            )
        if state.credits < asset.cost:
            return self._result(
                "Construction rejected",
                f"{asset.label} costs {asset.cost} credits, but the city has only {state.credits}.",
                ["Advance a day once the fishing market is operating.", "Ask for city status to review the ledger."],
                status="rejected",
            )
        state.credits -= asset.cost
        state.buildings[key] = state.count(key) + 1
        placement = "at the harbour edge" if key in {"dock", "fishboat"} else "on a buildable city tile"
        return self._result(
            f"Built: {asset.label}",
            f"{asset.label} is under construction {placement}. {asset.cost} credits were spent; "
            f"{state.credits} credits remain.",
            self._next_actions(state),
        )

    def _advance_day(self, sender: str) -> dict:
        state = self._cities.get(sender)
        if not state or not state.plot_claimed:
            return self._result(
                "No city to advance",
                "Claim a coastal plot before advancing the city clock.",
                ["Say `create a harbour city`."],
                status="needs_city",
            )
        state.day += 1
        caught = state.count("fishboat") * 24
        state.fish_in_storage += caught
        sold = state.fish_in_storage if state.has("market") else 0
        state.fish_in_storage -= sold
        revenue = sold * 8
        upkeep = sum(ASSETS[key].upkeep * count for key, count in state.buildings.items())
        state.credits += revenue - upkeep
        if sold:
            activity = f"Fishboats landed {caught} fish; the market sold {sold} fish for {revenue} credits."
        elif caught:
            activity = f"Fishboats landed {caught} fish, now held in storage until a Fish Market opens."
        else:
            activity = "No fish were sold because the city has no working fishboat."
        return self._result(
            f"Day {state.day} complete",
            f"{activity} Daily upkeep was {upkeep} credits. The treasury is now {state.credits} credits.",
            self._next_actions(state),
        )

    def _status(self, sender: str) -> dict:
        state = self._cities.get(sender)
        if not state or not state.plot_claimed:
            return self._result(
                "No city claimed",
                "There is no active city session for this conversation.",
                ["Say `create a harbour city` to begin."],
                status="needs_city",
            )
        buildings = ", ".join(
            f"{count} {ASSETS[key].label}{'' if count == 1 else 's'}"
            for key, count in state.buildings.items()
        ) or "no civic assets"
        upkeep = sum(ASSETS[key].upkeep * count for key, count in state.buildings.items())
        return self._result(
            f"City status: day {state.day}",
            f"Treasury: {state.credits} credits. Population: {state.population()}. Assets: {buildings}. "
            f"Fish in storage: {state.fish_in_storage}. Daily upkeep: {upkeep} credits.",
            self._next_actions(state),
        )

    def _next_actions(self, state: CityState) -> list[str]:
        if not state.has("town_hall"):
            return ["Build Town Hall to unlock the first harbour economy assets."]
        if not state.has("dock"):
            return ["Build a dock on the shoreline."]
        if not state.has("fishboat"):
            return ["Build a fishboat to create the first export good."]
        if not state.has("market"):
            return ["Build a Fish Market to sell stored fish and earn credits."]
        return ["Say `advance day` to run the city ledger.", "Ask for `status` to inspect the city."]

    @staticmethod
    def _normalize(value: str) -> str:
        return " ".join((value or "").lower().replace("-", " ").split())

    @staticmethod
    def _is_create_request(value: str) -> bool:
        return any(phrase in value for phrase in ("create", "start", "make", "found")) and any(
            phrase in value for phrase in ("city", "harbour", "harbor", "world")
        )

    @staticmethod
    def _is_quote_request(value: str) -> bool:
        return any(phrase in value for phrase in ("how much", "quote", "cost", "price"))

    @staticmethod
    def _is_build_request(value: str) -> bool:
        return any(phrase in value for phrase in ("build", "construct", "place", "buy"))

    @staticmethod
    def _is_advance_request(value: str) -> bool:
        return value in {"advance", "advance day", "next day", "run day", "run the day"}

    @staticmethod
    def _find_asset(value: str) -> str | None:
        aliases = {
            "town_hall": ("town hall",),
            "house": ("house", "homes", "home"),
            "dock": ("dock",),
            "fishboat": ("fishboat", "fish boat", "boat"),
            "market": ("fish market", "market"),
            "church": ("church",),
        }
        for key, names in aliases.items():
            if any(name in value for name in names):
                return key
        return None

    @staticmethod
    def _result(title: str, summary: str, actions: list[str], status: str = "completed") -> dict:
        return {
            "title": title,
            "text": summary,
            "actions": actions,
            "model": "city-commander-tool",
            "provider": "deterministic-city-workflow",
            "latency_ms": 1,
            "status": status,
        }


CITY_COMMANDER = CityCommander()
