"""Batch town simulator: walks a plan expression against live state
and the rules graph, emitting the full command list for the SyndiNERD God
(including "next day" steps). Pure simulation — no I/O; the caller fetches
state and the God re-validates every command at execution time.

The live loop does NOT use this module directly: it drives the resumable
planner in planner.py (Planner.next(state)), which re-runs this simulator
under the hood. Keeping the batch walk separate keeps the runtime surface
small and lets the simulator change without touching the live loop.

Semantics (TOWN_PLANNER.md):
  (A then B)  B's frontier opens only after A's subtree is done
  (A and B)   all required now; the rules graph picks which leaf goes first
  (A or B)    resolve once when reached: state filters valid options, a
              deterministic coin (hash of code+plan+path) breaks ties
  build leaf  count builds; ranges build MIN in the main pass and extend
              toward MAX with leftover credits at the end
  next_day    emits N "next day" commands at that point in the plan

The credit ledger is an ESTIMATE (roads/haulage/commutes and placement
success are only known to the God); every emitted command is re-validated
by POST /agent at execution time.
"""

import hashlib
import math
from typing import Any

# Rules graph — MIRROR of god.ts ASSETS (verify when god.ts changes).
# cost, buildDays, upkeep, requires, people, notes.
# people: for town_hall/house = residents PROVIDED when complete; for every
# other building = staff it NEEDS as free settlers to START (observed live
# 2026-12-17: the God refuses a build while nobody is free).
# enables_after: days after a build STARTS before it unlocks dependents
# (default 0: starting a building is enough; completion is only needed for
# people and profit — hall/houses for population, dock/yard/market/boats
# for revenue).
ASSETS: dict[str, dict[str, Any]] = {
    "town_hall": {"cost": 1_000, "build_days": 7, "upkeep": 5, "requires": [], "people": 4, "enables_after": 0},
    "house": {"cost": 500, "build_days": 2, "upkeep": 2, "requires": ["town_hall"], "people": 8, "enables_after": 0},
    "dock": {"cost": 800, "build_days": 1, "upkeep": 4, "requires": ["town_hall"], "people": 2, "people_per": 12, "enables_after": 0},
    "fishboat": {"cost": 1_200, "build_days": 3, "upkeep": 5, "requires": ["dock"], "people": 4, "enables_after": 0},
    "yard": {"cost": 600, "build_days": 5, "upkeep": 3, "requires": ["town_hall"], "people": 2, "people_per": 12, "enables_after": 0},
    "market": {"cost": 1_500, "build_days": 5, "upkeep": 5, "requires": ["town_hall"], "people": 12, "people_per": 30, "enables_after": 0},
    "church": {"cost": 1_000, "build_days": 12, "upkeep": 3, "requires": ["town_hall"], "people": 8, "people_per": 36, "enables_after": 0},
    "car_park": {"cost": 300, "build_days": 2, "upkeep": 1, "requires": ["town_hall"], "people": 1, "people_per": 12, "enables_after": 0},
    # nexus-phase-1-industry: the grain -> goods -> shopping mall chain
    "farm": {"cost": 1_800, "build_days": 6, "upkeep": 4, "requires": ["town_hall"], "people": 4, "people_per": 24, "enables_after": 0},
    "factory": {"cost": 2_500, "build_days": 8, "upkeep": 8, "requires": ["farm"], "people": 10, "people_per": 20, "enables_after": 0},
    "shopping_mall": {"cost": 3_000, "build_days": 10, "upkeep": 10, "requires": ["town_hall"], "people": 16, "people_per": 48, "enables_after": 0},
    # nexus-phase-2-services: civic services — welfare grows the population cap
    "dentist": {"cost": 400, "build_days": 2, "upkeep": 2, "requires": ["town_hall"], "people": 2, "people_per": 12, "welfare": 1, "enables_after": 0},
    "hospital": {"cost": 2_000, "build_days": 8, "upkeep": 8, "requires": ["town_hall"], "people": 8, "people_per": 20, "welfare": 2, "enables_after": 0},
    "fire_services": {"cost": 600, "build_days": 3, "upkeep": 3, "requires": ["town_hall"], "people": 3, "people_per": 15, "welfare": 1, "enables_after": 0},
    "police": {"cost": 500, "build_days": 3, "upkeep": 3, "requires": ["town_hall"], "people": 3, "people_per": 15, "welfare": 1, "enables_after": 0},
    # nexus-phase-3-leisure: park (welfare), cinema/stadium (leisure revenue)
    "park": {"cost": 300, "build_days": 2, "upkeep": 1, "requires": ["town_hall"], "people": 0, "people_per": 24, "welfare": 1, "enables_after": 0},
    "cinema": {"cost": 900, "build_days": 4, "upkeep": 4, "requires": ["town_hall"], "people": 5, "people_per": 20, "leisure": 3, "leisure_cap": 30, "enables_after": 0},
    "stadium": {"cost": 5_000, "build_days": 14, "upkeep": 12, "requires": ["town_hall"], "people": 12, "people_per": 60, "leisure": 1, "enables_after": 0},
    # nexus-phase-4-waterfront: tourist ship (tourism) and car mechanic (repairs)
    "tourist_ship": {"cost": 1_800, "build_days": 4, "upkeep": 6, "requires": ["dock"], "people": 2, "tourism": 20, "enables_after": 0},
    "car_mechanic": {"cost": 700, "build_days": 3, "upkeep": 3, "requires": ["car_park"], "people": 2, "people_per": 12, "repairs": 15, "enables_after": 0},
}

CATCH_PER_BOAT = 24
MARKET_SELLS = 40
MARKET_REVENUE_PER_FISH = 4
YARD_REVENUE_BONUS = 0.10
BOATS_PER_DOCK = 4
TOURIST_SHIPS_PER_DOCK = 2
# nexus-phase-1-industry: farm produces grain, factory converts it to
# goods, mall sells goods at 6 credits (up to 60/day).
GRAIN_PER_FARM = 20
FACTORY_CONVERTS = 20
MALL_SELLS = 60
GOODS_PRICE = 6
MAX_PLAN_DAYS = 400

# Rules-graph priority: income-unlocking first, pure appeal last.
PRIORITY = ["dock", "yard", "fishboat", "tourist_ship", "market", "farm", "factory",
            "shopping_mall", "house", "dentist", "hospital", "fire_services", "police",
            "park", "cinema", "stadium", "car_park", "car_mechanic", "church", "town_hall"]

COMMAND_LABELS = {
    "town_hall": "town hall",
    "house": "house",
    "dock": "dock",
    "fishboat": "boat",
    "market": "market",
    "church": "church",
    "yard": "yard",
    "car_park": "car park",
    "farm": "farm",
    "factory": "factory",
    "shopping_mall": "shopping mall",
    "dentist": "dentist",
    "hospital": "hospital",
    "fire_services": "fire services",
    "police": "police",
    "park": "park",
    "cinema": "cinema",
    "stadium": "stadium",
    "tourist_ship": "tourist ship",
    "car_mechanic": "car mechanic",
}


def _kind_of(node: dict[str, Any]) -> str | None:
    return node.get("kind") if node.get("t") == "build" else None


def _stable_coin(*parts: str) -> int:
    """Deterministic 'coin toss': same inputs -> same choice."""
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


class Simulation:
    """Credit/day ledger over the player's town with the plan applied."""

    def __init__(self, state: dict[str, Any], code: str, warnings: list[str]) -> None:
        self.code = code
        self.warnings = warnings
        self.day = int(state.get("day") or 0)
        self.credits = int(state.get("credits") or 0)
        self.founded = bool(state.get("founded"))
        existing: dict[str, int] = {}
        self.existing_complete: dict[str, int] = {}
        for building in state.get("buildings") or []:
            kind = str(building.get("kind") or "")
            existing[kind] = existing.get(kind, 0) + 1
            if building.get("complete"):
                self.existing_complete[kind] = self.existing_complete.get(kind, 0) + 1
        self.existing_total = existing
        # earliest day each kind was (or was estimated to be) STARTED
        self.earliest_start_day: dict[str, int] = {}
        for building in state.get("buildings") or []:
            kind = str(building.get("kind") or "")
            if building.get("complete") or kind not in ASSETS:
                continue  # complete buildings satisfy everything anyway
            progress = float(building.get("progress") or 0)
            started = self.day - int(round(progress * ASSETS[kind]["build_days"]))
            current = self.earliest_start_day.get(kind)
            if current is None or started < current:
                self.earliest_start_day[kind] = started
        # new buildings placed by this plan: kind -> {"placed": n, "complete_day": {...}}
        self.new_placed: dict[str, int] = {kind: 0 for kind in ASSETS}
        self.new_complete: dict[str, int] = {kind: 0 for kind in ASSETS}
        self.completion_days: list[tuple[int, str]] = []  # (day, kind)

    def total(self, kind: str) -> int:
        """Total placed (existing + planned so far)."""
        return self.existing_total.get(kind, 0) + self.new_placed.get(kind, 0)

    def complete(self, kind: str) -> int:
        """Completed (existing complete + planned completed)."""
        return self.existing_complete.get(kind, 0) + self.new_complete.get(kind, 0)

    def welfare(self) -> int:
        """Welfare points from COMPLETED services (the God's welfare())."""
        return sum(int(ASSETS[kind].get("welfare") or 0) * self.complete(kind)
                   for kind in ASSETS)

    def capacity_multiplier(self) -> float:
        """Housing capacity multiplier: +5% per welfare point, capped 2×."""
        return min(2.0, 1.0 + self.welfare() / 20.0)

    def housed_population(self) -> int:
        """Settlers the completed homes house (the God's population():
        floor(base provides × the welfare multiplier))."""
        base = sum(ASSETS[kind]["people"] * self.complete(kind)
                   for kind in ("town_hall", "house"))
        return math.floor(base * self.capacity_multiplier())

    def can_build(self, kind: str) -> tuple[bool, str]:
        asset = ASSETS[kind]
        for requirement in asset["requires"]:
            if not self._requirement_satisfied(requirement):
                enables = int(ASSETS[requirement].get("enables_after") or 0)
                detail = "" if enables <= 0 else f" (unlocks {enables} day(s) after it starts)"
                return False, f"requires a started {requirement.replace('_', ' ')}{detail}"
        people_per = int(asset.get("people_per") or 0)
        if people_per > 0:
            need = int(asset["people"])
            allowed = 1 + max(0, self.housed_population() - need) // people_per
            if self.total(kind) >= allowed:
                return False, (f"the town can support {allowed} {COMMAND_LABELS[kind]} "
                               f"(next one at {need + allowed * people_per} people)")
        if kind == "fishboat" and self.total("fishboat") >= BOATS_PER_DOCK * max(1, self.total("dock")):
            return False, f"at most {BOATS_PER_DOCK} boats per dock"
        if kind == "tourist_ship" and self.total("tourist_ship") >= TOURIST_SHIPS_PER_DOCK * max(1, self.total("dock")):
            return False, f"at most {TOURIST_SHIPS_PER_DOCK} tourist ships per dock"
        return True, ""

    def _requirement_satisfied(self, requirement: str) -> bool:
        """A started building unlocks its dependents (completion is only
        needed for people and profit). enables_after adds a delay."""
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
        if (
            kind == "fishboat"
            and self.total("fishboat") >= BOATS_PER_DOCK * max(1, self.total("dock"))
            and self.new_placed["dock"] == 0
        ):
            return False
        if (
            kind == "tourist_ship"
            and self.total("tourist_ship") >= TOURIST_SHIPS_PER_DOCK * max(1, self.total("dock"))
            and self.new_placed["dock"] == 0
        ):
            return False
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
        extra = 0
        for kind, count in self.new_complete.items():
            extra += count * ASSETS[kind]["people"]
        return extra

    def estimated_net_income(self) -> int:
        """Daily net for the WHOLE town (existing + newly completed), so the
        credit ledger tracks real credits across "next day" steps."""
        population = self.housed_population()
        demand_fish = population
        yards = self.complete("yard")
        markets = self.complete("market")
        capacity = markets * MARKET_SELLS * (1 + YARD_REVENUE_BONUS * yards)
        supply_fish = min(self.complete("fishboat") * CATCH_PER_BOAT, capacity)
        if markets < 1 or self.complete("dock") < 1 or yards < 1:
            supply_fish = 0  # market sells nothing without dock + yard by road
        fish_revenue = min(demand_fish, supply_fish) * MARKET_REVENUE_PER_FISH
        # nexus-phase-1-industry: farm grain -> factory goods -> mall sales.
        # Grain surplus and unsold goods rot (no storage in v1). The mall's
        # road-connected factory is approximated (like market's dock+yard)
        # by requiring a complete factory.
        grain = self.complete("farm") * GRAIN_PER_FARM
        factories = self.complete("factory")
        goods = min(grain, factories * FACTORY_CONVERTS)
        malls = self.complete("shopping_mall")
        goods_sold = 0
        if malls >= 1 and factories >= 1:
            goods_sold = min(population, malls * MALL_SELLS, goods)
        goods_revenue = goods_sold * GOODS_PRICE
        # nexus-phase-3-leisure: one leisure unit per 4 settlers; a cinema
        # earns its rate per unit up to its cap, a stadium its rate uncapped
        # (credits only, no new resource).
        leisure_units = population // 4
        cinemas = self.complete("cinema")
        cinema_rate = int(ASSETS["cinema"].get("leisure") or 0)
        cinema_cap = ASSETS["cinema"].get("leisure_cap")
        cinema_units = leisure_units if cinema_cap is None else min(leisure_units, int(cinema_cap))
        stadiums = self.complete("stadium")
        stadium_rate = int(ASSETS["stadium"].get("leisure") or 0)
        leisure_revenue = (cinemas * cinema_rate * cinema_units
                           + stadiums * stadium_rate * leisure_units)
        # nexus-phase-4-waterfront: each complete tourist ship earns its
        # tourism rate; each complete car mechanic earns repairs while a
        # complete car park stands.
        tourism_revenue = self.complete("tourist_ship") * int(ASSETS["tourist_ship"].get("tourism") or 0)
        car_mechanics = self.complete("car_mechanic")
        mechanic_revenue = (car_mechanics * int(ASSETS["car_mechanic"].get("repairs") or 0)
                            if self.complete("car_park") >= 1 else 0)
        revenue = fish_revenue + goods_revenue + leisure_revenue + tourism_revenue + mechanic_revenue
        upkeep = sum(ASSETS[kind]["upkeep"] * self.complete(kind) for kind in ASSETS)
        return revenue - upkeep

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


def _resolve_alt(node: dict[str, Any], sim: Simulation, code: str, path: str, warnings: list[str]) -> dict[str, Any]:
    """Pick one option: state validity first, deterministic coin on ties."""
    options = node.get("kids", [])
    if not options:
        raise ValueError("or-group with no options")

    def option_valid(option: dict[str, Any]) -> bool:
        first = option
        while first.get("t") in ("seq", "par", "alt"):
            first = first["kids"][0]
        kind = _kind_of(first)
        if kind is None:
            return True
        ok, _ = sim.can_build(kind)
        return ok

    valid = [option for option in options if option_valid(option)]
    if not valid:
        valid = options
        warnings.append(
            "no immediately valid alternative in an or-group; picking anyway "
            "(the God may still accept it once earlier phases complete)"
        )
    if len(valid) == 1:
        chosen = valid[0]
    else:
        chosen = valid[_stable_coin(code, path) % len(valid)]
    dropped = [normalise_option_label(o) for o in options if o is not chosen]
    if dropped:
        warnings.append(f"or-group resolved: dropped {', '.join(dropped)}")
    return chosen


def normalise_option_label(node: dict[str, Any]) -> str:
    kind = _kind_of(node)
    if kind:
        return COMMAND_LABELS.get(kind, kind)
    return node.get("t", "group")


def _leaf_min(node: dict[str, Any]) -> int:
    """Main-pass count: MIN for ranges, else the plain count."""
    return int(node["min"]) if "min" in node else int(node.get("count", 1))


class PlanWalker:
    def __init__(self, sim: Simulation, canonical_plan: str) -> None:
        self.sim = sim
        self.canonical_plan = canonical_plan
        self.commands: list[dict[str, Any]] = []
        self.done: dict[int, bool] = {}  # id(node) -> subtree finished
        self.built: dict[int, int] = {}  # id(build leaf) -> placed count
        self.day_steps: dict[int, int] = {}  # id(next_day leaf) -> emitted
        self.resolved: dict[int, dict[str, Any]] = {}  # id(alt) -> chosen kid

    def emit(self, command: str, cost: int = 0) -> None:
        self.commands.append({
            "seq": len(self.commands) + 1,
            "command": command,
            "day": self.sim.day,
            "cost": cost,
            "credits_after": self.sim.credits,
        })

    def build_leaf(
        self,
        node: dict[str, Any],
        path: str,
        limit: int | None = None,
        fund_with_days: bool = True,
    ) -> None:
        kind = node["kind"]
        asset = ASSETS[kind]
        if limit is None:
            limit = self._limit(node, _leaf_min(node))
        while self.built.get(id(node), 0) < limit:
            ok, reason = self.sim.can_build(kind)
            if not ok:
                if not fund_with_days:
                    return  # extension pass: skip what is not legal yet
                if not self.sim.can_ever_build(kind):
                    raise RuntimeError(f"cannot build {COMMAND_LABELS[kind]}: {reason}")
                self._wait_one_day()
                continue
            if self.sim.credits < asset["cost"]:
                if not fund_with_days:
                    return  # extension pass: leftover credits only, no day waiting
                self._wait_one_day()
                continue
            self.sim.place(kind)
            self.built[id(node)] = self.built.get(id(node), 0) + 1
            self.emit(f"build {COMMAND_LABELS[kind]}", asset["cost"])

    def _limit(self, node: dict[str, Any], cap: int) -> int:
        """Wishes state the TOTAL wanted, so already-placed ones count against it."""
        return max(0, cap - self.sim.existing_total.get(node["kind"], 0))

    def _wait_one_day(self) -> None:
        self.emit("next day")
        self.sim.advance_day()
        if self.sim.day > MAX_PLAN_DAYS:
            raise RuntimeError("plan exceeded the day horizon — income cannot fund it")

    def next_day_leaf(self, node: dict[str, Any]) -> None:
        for _ in range(int(node.get("count", 1))):
            self.emit("next day")
            self.sim.advance_day()

    def subtree_done(self, node: dict[str, Any]) -> bool:
        kind = node["t"]
        if kind == "build":
            return self.built.get(id(node), 0) >= self._limit(node, _leaf_min(node))
        if kind == "next_day":
            return self.day_steps.get(id(node), 0) >= int(node.get("count", 1))
        if kind == "unknown":
            return True
        return all(self.subtree_done(kid) for kid in node.get("kids", []))

    def run(self, node: dict[str, Any], path: str = "root") -> None:
        kind = node["t"]
        if kind == "seq":
            for index, kid in enumerate(node.get("kids", [])):
                self.run(kid, f"{path}/seq{index}")
        elif kind == "par":
            while not self.subtree_done(node):
                ready: list[tuple[int, dict[str, Any]]] = []
                for index, kid in enumerate(node.get("kids", [])):
                    if self.subtree_done(kid):
                        continue
                    leaf = self._first_ready_leaf(kid, f"{path}/par{index}")
                    if leaf is not None:
                        ready.append((index, leaf))
                if not ready:
                    # nothing ready: advance time (builds complete, income accrues)
                    self._wait_one_day()
                else:
                    ready.sort(key=lambda pair: self._priority(pair[1]))
                    _, leaf = ready[0]
                    self._execute_leaf(leaf, path)
        elif kind == "alt":
            if id(node) not in self.resolved:
                self.resolved[id(node)] = _resolve_alt(node, self.sim, self.sim.code, path, self.sim.warnings)
            self.run(self.resolved[id(node)], f"{path}/chosen")
        elif kind == "build":
            self.build_leaf(node, path)
        elif kind == "next_day":
            self.next_day_leaf(node)
        elif kind == "unknown":
            return  # warning already recorded by the pre-pass in make_plan
        else:
            raise ValueError(f"unknown plan node {kind!r}")

    def _priority(self, node: dict[str, Any]) -> int:
        kind = _kind_of(node)
        if kind is None:
            return len(PRIORITY)
        return PRIORITY.index(kind) if kind in PRIORITY else len(PRIORITY)

    def _first_ready_leaf(self, node: dict[str, Any], path: str) -> dict[str, Any] | None:
        """Deepest-first: descend the subtree and return the first leaf that
        can legally start right now (prereqs complete), else None."""
        kind = node["t"]
        if kind == "build":
            ok, _ = self.sim.can_build(node["kind"])
            return node if ok else None
        if kind == "next_day":
            return node
        if kind == "alt":
            if id(node) not in self.resolved:
                self.resolved[id(node)] = _resolve_alt(node, self.sim, self.sim.code, path, self.sim.warnings)
            return self._first_ready_leaf(self.resolved[id(node)], path)
        for kid in node.get("kids", []):
            if self.subtree_done(kid):
                continue
            leaf = self._first_ready_leaf(kid, path)
            if leaf is not None:
                return leaf
        return None

    def _execute_leaf(self, node: dict[str, Any], path: str) -> None:
        kind = node["t"]
        if kind == "build":
            self.build_leaf(node, path)
        elif kind == "next_day":
            self.next_day_leaf(node)

    def ranged_leaves(self, node: dict[str, Any]) -> list[dict[str, Any]]:
        """Ranged build leaves (min/max), for the credit-extension pass."""
        out: list[dict[str, Any]] = []
        stack = [node]
        while stack:
            cur = stack.pop(0)
            if cur["t"] == "build" and "max" in cur:
                out.append(cur)
            stack.extend(cur.get("kids", []))
        return out


def make_plan(tree: dict[str, Any], state: dict[str, Any], code: str, canonical_plan: str = "") -> dict[str, Any]:
    """Run the simulation and return the command plan as a dict."""
    warnings: list[str] = []
    sim = Simulation(state, code, warnings)
    planner = PlanWalker(sim, canonical_plan)

    if not sim.founded:
        has_hall = _kind_of(tree) == "town_hall" or any(
            _kind_of(kid) == "town_hall" for kid in tree.get("kids", [])
        )
        if not has_hall:
            warnings.append("town is not founded: a founding step was prepended")
            foundation = {"t": "build", "kind": "town_hall", "count": 1}
            tree = {"t": "seq", "kids": [foundation, tree]}

    unknown_texts: list[str] = []
    _collect_unknown(tree, unknown_texts)
    for text in unknown_texts:
        warnings.append(f'non-building wish ignored: "{text}"')

    try:
        planner.run(tree)
    except RuntimeError as exc:
        return {
            "op": "plan",
            "ok": False,
            "error": "planning_stalled",
            "message": str(exc),
            "commands": planner.commands,
            "warnings": warnings,
        }

    # range extension pass: fill MAX with leftover credits (no day-waiting)
    for node in planner.ranged_leaves(tree):
        planner.build_leaf(
            node,
            "extend",
            limit=planner._limit(node, int(node["max"])),
            fund_with_days=False,
        )

    total_cost = sum(cmd["cost"] for cmd in planner.commands)
    done = not planner.commands
    if done:
        _satisfied_labels(planner, tree, warnings)
    return {
        "op": "plan",
        "ok": True,
        "done": done,
        "plan": canonical_plan or tree.get("plan", ""),
        "start": {
            "day": sim.day if not planner.commands else planner.commands[0]["day"],
            "credits": sim.credits + total_cost,
            "founded": sim.founded,
        },
        "commands": planner.commands,
        "total_days": (planner.commands[-1]["day"] - planner.commands[0]["day"] + 1) if planner.commands else 0,
        "estimated_spent": total_cost,
        "warnings": warnings,
    }


def _collect_unknown(node: dict[str, Any], out: list[str]) -> None:
    if node["t"] == "unknown":
        out.append(str(node.get("text", "")))
    for kid in node.get("kids", []):
        _collect_unknown(kid, out)


def _satisfied_labels(planner: PlanWalker, node: dict[str, Any], out: list[str]) -> None:
    """Explain which build wishes the town already satisfies (no commands due)."""
    kind = node["t"]
    if kind == "build":
        cap = _leaf_min(node)
        if planner._limit(node, cap) == 0:
            have = planner.sim.existing_total.get(node["kind"], 0)
            label = COMMAND_LABELS[node["kind"]]
            out.append(f"{label}: already have {have} (wish {cap}) - nothing to build")
        return
    if kind == "alt":
        chosen = planner.resolved.get(id(node))
        if chosen is not None:
            _satisfied_labels(planner, chosen, out)
        else:
            # the or-group finished without resolving: every option is satisfied
            for kid in node.get("kids", []):
                _satisfied_labels(planner, kid, out)
        return
    for kid in node.get("kids", []):
        _satisfied_labels(planner, kid, out)
