"""Resumable town planner: the live-loop surface.

The planner is a FUNCTION FROM STATE TO THE NEXT COMMAND:

    next(state) -> one command        (the loop then acts and re-reads state)

    GET /agent/state  ->  next(state)  ->  POST /agent command
          ^                                         |
          +---------------- refresh state <---------+

There is no table mapping a building to a command and no schedule. Each
candidate build leaf is checked AGAINST THE STATE, and the leaf whose
constraints the state currently satisfies is the next command:
  - placed/complete counts  -> is the wish already satisfied
  - started requirement     -> the wish's own `requires` lists are
    CONSTRAINTS on the state (a started building of that kind must exist),
    not transitions between buildings
  - free settlers           -> non-residential builds need staff
  - real credits            -> affordability
If nothing satisfies its constraints, the next command is "next day" (the
real God advances time) — or a stall, if observation says waiting changes
nothing. No simulation, no credit ledger, no income estimate: the planner
never guesses what the God will pay or place.

Wish counts are TOTALS (placed buildings count against them).

Per-instance memory (lost on resume, harmless: state carries progress):
  - which option each or-group resolved to (stable hash coin)
  - how many explicit next_day steps a leaf already emitted
  - a flat-credit stall guard: if waiting for credits and the REAL
    credits stay flat for FLAT_DAY_LIMIT day advances, the wish is
    unfundable in this economy and the planner stalls with a message.
"""

import hashlib
import math
from dataclasses import dataclass, field
from typing import Any

from simulator import ASSETS, BOATS_PER_DOCK, COMMAND_LABELS, TOURIST_SHIPS_PER_DOCK

# Residential buildings PROVIDE people (when complete); every other building
# NEEDS its people count as free settlers before its constraints are
# satisfiable (observed live: the God refuses a dock while the town has
# nobody free).
RESIDENTIAL = ("town_hall", "house")

# The rules GRAPH: state patterns -> command. One edge per build command.
# A pattern lists the buildings the state must contain (a started one of
# each); any number of OTHER buildings is always allowed:
#   []                       -> no buildings required (the founding edge)
#   ["town hall", *]         -> at least a town hall, 0+ other buildings
#   ["town hall", {1+}]      -> at least a town hall, 1+ other buildings
#   {1..3}                   -> 1 to 3 other buildings
# Rest of the state (credits, free settlers, day) is separate from the
# pattern and written on the edge as extra conditions:
#   staff    : free settlers the command needs (residential edges: 0)
#   max_per  : capacity rules (e.g. at most 4 boats per dock)
#   people_per (from ASSETS): the town may hold 1 + floor(max(0,
#     population - staff) / people_per) of the kind — the God's
#     blockedReason cap (farm 24, factory 20, mall 48; dock/yard/car_park
#     12, market 30, church 36).
# Deliberately ABSENT: ["town hall"] -> "build dock" (the dock edge also
# demands staff) and [] -> anything-but-town-hall (the founding edge).
RULES_GRAPH: dict[str, dict[str, Any]] = {
    f"build {COMMAND_LABELS[kind]}": {
        "requires": list(asset["requires"]),
        "staff": 0 if kind in RESIDENTIAL else int(asset["people"]),
        "max_per": ({"dock": BOATS_PER_DOCK} if kind == "fishboat"
                    else {"dock": TOURIST_SHIPS_PER_DOCK} if kind == "tourist_ship"
                    else {}),
    }
    for kind, asset in ASSETS.items()
}
# nexus-phase-1-industry edges (derived from ASSETS above):
#   build farm          requires town_hall (started), staff 4
#   build factory       requires farm (started),     staff 10
#   build shopping mall requires town_hall (started), staff 16
# Mall SALES additionally need a road-connected factory (god.ts; the
# simulator approximates that with a complete factory) — a placement rule,
# not a build edge, so it is not in RULES_GRAPH.
# nexus-phase-2-services edges (derived from ASSETS above):
#   build dentist       requires town_hall (started), staff 2
#   build hospital      requires town_hall (started), staff 8
#   build fire services requires town_hall (started), staff 3
#   build police        requires town_hall (started), staff 3
# Completed services add welfare; population = floor(base provides ×
# min(2, 1 + welfare / 20)) (see _read_state), so the planner reacts to
# the real state's welfare-scaled population.
# nexus-phase-3-leisure edges (derived from ASSETS above):
#   build park    requires town_hall (started), staff 0, peoplePer 24, welfare 1
#   build cinema  requires town_hall (started), staff 5, peoplePer 20
#   build stadium requires town_hall (started), staff 12, peoplePer 60
# Cinema/stadium leisure revenue is population-scaled (ledger, not a build
# edge); the park's welfare flows through the same population rule above.
# nexus-phase-4-waterfront edges (derived from ASSETS above):
#   build tourist ship  requires dock (started), staff 2, max 2 per dock
#   build car mechanic  requires car_park (started), staff 2, peoplePer 12
# Tourism revenue (20/day per complete ship) and repairs (15/day per
# complete mechanic while a complete car park stands) are ledger rules,
# not build edges.


@dataclass(frozen=True)
class NextCommand:
    """One step of the plan.

    command set      -> send it to the God, refresh state, call next() again
    done             -> the wish is already satisfied by the state
    otherwise        -> planning stalled from this state; message explains
    """
    command: str | None = None
    done: bool = False
    message: str = ""
    warnings: list[str] = field(default_factory=list)


def _stable_coin(*parts: str) -> int:
    """Deterministic 'coin toss': same inputs -> same choice."""
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


def _kind_of(node: dict[str, Any]) -> str | None:
    return node.get("kind") if node.get("t") == "build" else None


def _option_label(node: dict[str, Any]) -> str:
    kind = _kind_of(node)
    if kind:
        return COMMAND_LABELS.get(kind, kind)
    return node.get("t", "group")


def _wish_count(node: dict[str, Any]) -> int:
    """Main-pass count: MIN for ranges, else the plain count."""
    return int(node["min"]) if "min" in node else int(node.get("count", 1))


def _has_hall(tree: dict[str, Any]) -> bool:
    if _kind_of(tree) == "town_hall":
        return True
    return any(_kind_of(kid) == "town_hall" for kid in tree.get("kids", []))


def _collect_unknown(node: dict[str, Any], out: list[str]) -> None:
    if node["t"] == "unknown":
        out.append(str(node.get("text", "")))
    for kid in node.get("kids", []):
        _collect_unknown(kid, out)


class Planner:
    FLAT_DAY_LIMIT = 4  # consecutive credit-flat day advances before stalling

    def __init__(self, tree: dict[str, Any], code: str, canonical_plan: str = "") -> None:
        self.tree = tree
        self.code = code
        self.canonical_plan = canonical_plan
        self.resolved: dict[int, dict[str, Any]] = {}  # id(alt) -> chosen kid
        self.day_steps: dict[int, int] = {}  # id(next_day leaf) -> emitted
        self.warnings: list[str] = []
        self._warned: set[str] = set()
        unknown_texts: list[str] = []
        _collect_unknown(tree, unknown_texts)
        for text in unknown_texts:
            self._note(f'non-building wish ignored: "{text}"')
        # flat-credit stall guard
        self._credit_day: int | None = None
        self._credit_credits: int | None = None
        self._flat_days = 0
        # derived per next() call from the state the caller passes in
        self.day = 0
        self.credits = 0
        self.founded = False
        self.placed: dict[str, int] = {}
        self.start_days: dict[str, int] = {}
        self.buildings: list[dict[str, Any]] = []
        self.welfare = 0
        self.population = 0
        self.employed = 0
        self.free_people = 0

    def _note(self, warning: str) -> None:
        if warning not in self._warned:
            self._warned.add(warning)
            self.warnings.append(warning)

    def next(self, state: dict[str, Any]) -> NextCommand:
        self._read_state(state)
        if not self.founded and not _has_hall(self.tree):
            self._note("town is not founded: a founding step was prepended")
            foundation: dict[str, Any] = {"t": "build", "kind": "town_hall", "count": 1}
            self.tree = {"t": "seq", "kids": [foundation, self.tree]}

        leaf, block, reason = self._decide(self.tree, "root")
        if block == "done":
            return NextCommand(done=True, warnings=list(self.warnings))
        if leaf is None:
            if self._under_construction():
                # something is still being built; the next day may unblock
                return NextCommand(command="next day", warnings=list(self.warnings))
            return NextCommand(message=reason or "nothing in the plan can start right now",
                               warnings=list(self.warnings))
        if block == "credit":
            return self._wait_for_funding()
        if leaf["t"] == "next_day":
            self.day_steps[id(leaf)] = self.day_steps.get(id(leaf), 0) + 1
            return NextCommand(command="next day", warnings=list(self.warnings))
        # INVARIANT: a command leaves this planner ONLY if the rules graph
        # allows it at this exact state; anything else waits or stalls.
        ok, reason = self._can_build(leaf["kind"])
        if not ok:
            return NextCommand(message=f"internal rules mismatch: {reason}",
                               warnings=list(self.warnings))
        if self.credits < ASSETS[leaf["kind"]]["cost"]:
            return NextCommand(message="internal rules mismatch: unaffordable",
                               warnings=list(self.warnings))
        return NextCommand(command=f"build {COMMAND_LABELS.get(leaf['kind'], leaf['kind'])}",
                           warnings=list(self.warnings))

    def _read_state(self, state: dict[str, Any]) -> None:
        self.day = int(state.get("day") or 0)
        self.credits = int(state.get("credits") or 0)
        self.founded = bool(state.get("founded"))
        self.buildings = list(state.get("buildings") or [])
        self.placed = {}
        self.start_days = {}
        for building in self.buildings:
            kind = str(building.get("kind") or "")
            self.placed[kind] = self.placed.get(kind, 0) + 1
            if building.get("complete") or kind not in ASSETS:
                continue
            progress = float(building.get("progress") or 0)
            started = self.day - int(round(progress * ASSETS[kind]["build_days"]))
            current = self.start_days.get(kind)
            if current is None or started < current:
                self.start_days[kind] = started
        # people: residential PROVIDE base capacity when complete; completed
        # services add welfare and scale every home's capacity
        # (min(2, 1 + welfare/20)); every other placed building occupies its
        # staff (working or reserved)
        base_population = 0
        self.welfare = 0
        self.employed = 0
        for building in self.buildings:
            kind = str(building.get("kind") or "")
            if kind not in ASSETS:
                continue
            if kind in RESIDENTIAL:
                if building.get("complete"):
                    base_population += ASSETS[kind]["people"]
            else:
                if building.get("complete"):
                    self.welfare += int(ASSETS[kind].get("welfare") or 0)
                self.employed += ASSETS[kind]["people"]
        multiplier = min(2.0, 1.0 + self.welfare / 20.0)
        self.population = math.floor(base_population * multiplier)
        self.free_people = self.population - self.employed

    def _under_construction(self) -> bool:
        return any(b.get("complete") is False for b in self.buildings)

    def _decide(self, node: dict[str, Any], path: str) -> tuple[dict[str, Any] | None, str, str]:
        """Pick the next leaf. Returns (leaf, block, reason) with block one of
        done | ready | credit | blocked; leaf is None unless ready/credit."""
        kind = node["t"]
        if kind == "build":
            if self.placed.get(node["kind"], 0) >= _wish_count(node):
                return None, "done", ""
            ok, reason = self._can_build(node["kind"])
            if not ok:
                return None, "blocked", f"cannot build {COMMAND_LABELS.get(node['kind'], node['kind'])}: {reason}"
            if self.credits < ASSETS[node["kind"]]["cost"]:
                return node, "credit", "waiting for credits"
            return node, "ready", ""
        if kind == "next_day":
            if self.day_steps.get(id(node), 0) >= int(node.get("count", 1)):
                return None, "done", ""
            return node, "ready", ""
        if kind == "unknown":
            return None, "done", ""
        if kind == "alt":
            chosen = self.resolved.get(id(node))
            if chosen is None:
                chosen = self._resolve_alt(node, path)
                self.resolved[id(node)] = chosen
            return self._decide(chosen, f"{path}/chosen")
        if kind == "seq":
            for index, kid in enumerate(node.get("kids", [])):
                leaf, block, reason = self._decide(kid, f"{path}/seq{index}")
                if block != "done":
                    return leaf, block, reason
            return None, "done", ""
        if kind == "par":
            # priority IS buildability: the first branch that CAN be built
            # (plan order) wins; only when nothing is ready does the first
            # credit-waiting branch get its "next day".
            first_credit: tuple[dict[str, Any], str] | None = None
            blocked_reason = ""
            unfinished = False
            for index, kid in enumerate(node.get("kids", [])):
                leaf, block, reason = self._decide(kid, f"{path}/par{index}")
                if block == "done":
                    continue
                unfinished = True
                if block == "ready":
                    return leaf, block, reason
                if block == "credit" and first_credit is None:
                    first_credit = (leaf, reason)
                if leaf is None:
                    blocked_reason = reason
            if not unfinished:
                return None, "done", ""
            if first_credit is not None:
                return first_credit[0], "credit", first_credit[1]
            return None, "blocked", blocked_reason or "no branch of the group can start"
        raise ValueError(f"unknown plan node {kind!r}")

    def _can_build(self, kind: str) -> tuple[bool, str]:
        """Match the kind's edge in the rules graph against the state."""
        return self._edge_satisfied(kind, RULES_GRAPH[f"build {COMMAND_LABELS[kind]}"])

    def _edge_satisfied(self, kind: str, entry: dict[str, Any]) -> tuple[bool, str]:
        for requirement in entry["requires"]:
            if self.placed.get(requirement, 0) < 1:
                return False, f"requires a started {requirement.replace('_', ' ')}"
            enables_after = int(ASSETS[requirement].get("enables_after") or 0)
            if enables_after > 0:
                start = self.start_days.get(requirement)
                if start is None or self.day - start < enables_after:
                    return False, (f"requires {requirement.replace('_', ' ')} started "
                                   f"{enables_after} day(s) ago")
        if entry["staff"] > self.free_people:
            return False, (f"needs {entry['staff']} free settlers, town has {self.free_people} free "
                           f"({self.population} housed, {self.employed} working or reserved)")
        people_per = int(ASSETS[kind].get("people_per") or 0)
        if people_per > 0:
            need = int(ASSETS[kind]["people"])
            allowed = 1 + max(0, self.population - need) // people_per
            if self.placed.get(kind, 0) >= allowed:
                return False, (f"the town of {self.population} can support {allowed} "
                               f"{COMMAND_LABELS[kind]} (the next one at "
                               f"{need + allowed * people_per} people; it already holds "
                               f"{self.placed.get(kind, 0)})")
        for cap_kind, cap in entry["max_per"].items():
            if self.placed.get(kind, 0) >= cap * max(1, self.placed.get(cap_kind, 0)):
                return False, (f"at most {cap} {COMMAND_LABELS[kind]} per "
                               f"{COMMAND_LABELS[cap_kind]}")
        return True, ""

    def _resolve_alt(self, node: dict[str, Any], path: str) -> dict[str, Any]:
        """Pick one option: state validity first, deterministic coin on ties."""
        options = node.get("kids", [])
        if not options:
            raise ValueError("or-group with no options")

        def option_still_works(option: dict[str, Any]) -> bool:
            leaf, block, _ = self._decide(option, path)
            return leaf is not None and block in ("ready", "credit")

        valid = [option for option in options if option_still_works(option)]
        if not valid:
            self._note("no immediately valid alternative in an or-group; picking anyway "
                       "(the God may still accept it once earlier phases complete)")
            valid = options
        if len(valid) == 1:
            chosen = valid[0]
        else:
            chosen = valid[_stable_coin(self.code, path) % len(valid)]
        dropped = [_option_label(option) for option in options if option is not chosen]
        if dropped:
            self._note(f"or-group resolved: dropped {', '.join(dropped)}")
        return chosen

    def _wait_for_funding(self) -> NextCommand:
        """Credits cannot cover the next build: let the REAL God advance the
        day, but stall if the observed credits stay flat — that means this
        economy cannot fund the rest of the wish."""
        if self._credit_day is not None and self.day > self._credit_day:
            if self.credits <= (self._credit_credits or 0):
                self._flat_days += 1
            else:
                self._flat_days = 0
        self._credit_day, self._credit_credits = self.day, self.credits
        if self._flat_days >= self.FLAT_DAY_LIMIT:
            return NextCommand(
                message=(f"income cannot fund the rest of the wish "
                         f"(credits flat for {self._flat_days} days)"),
                warnings=list(self.warnings))
        return NextCommand(command="next day", warnings=list(self.warnings))
