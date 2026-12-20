"""Resumable town planner: the live-loop surface.

The planner is a FUNCTION FROM STATE TO THE NEXT COMMAND:

    next(state) -> one command        (the loop then acts and re-reads state)

There is no table mapping a building to a command and no schedule. Each
candidate build leaf is checked AGAINST THE STATE, and the leaf whose
constraints the state currently satisfies is the next command. If nothing
satisfies its constraints, the next command is "next day" (the real God
advances time) — or a stall, if observation says waiting changes nothing.
No simulation, no credit ledger, no income estimate: the planner never
guesses what the God will pay or place.

Wish counts are TOTALS (placed buildings count against them).

Per-instance memory (lost on resume, harmless: state carries progress):
  - which option each or-group resolved to (stable hash coin)
  - how many explicit next_day steps a leaf already emitted
  - a flat-credit stall guard (see FundingGuard)
"""

from typing import Any

from planning.alt_resolver import AltResolver
from planning.funding_guard import FundingGuard
from planning.next_command import NextCommand
from planning.rule_checker import RuleChecker
from planning.state_reader import StateReader
from planning.wish_decider import WishDecider
from town.assets import ASSETS, COMMAND_LABELS
from town.plan_tree import collect_unknown, has_hall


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
        collect_unknown(tree, unknown_texts)
        for text in unknown_texts:
            self._note(f'non-building wish ignored: "{text}"')
        self._funding_guard = FundingGuard()
        self._state_reader = StateReader()
        self._decider = WishDecider(self)
        self._alt_resolver = AltResolver(self)
        self._rules = RuleChecker(
            day=0, placed={}, start_days={}, population=0, employed=0, free_people=0)
        self._reset_snapshot_fields()

    def _reset_snapshot_fields(self) -> None:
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
        if not self.founded and not has_hall(self.tree):
            self._note("town is not founded: a founding step was prepended")
            foundation: dict[str, Any] = {"t": "build", "kind": "town_hall", "count": 1}
            self.tree = {"t": "seq", "kids": [foundation, self.tree]}

        leaf, block, reason = self._decide(self.tree, "root")
        if block == "done":
            return NextCommand(done=True, warnings=list(self.warnings))
        if leaf is None:
            return self._blocked_command(reason)
        if block == "credit":
            return self._wait_for_funding()
        if leaf["t"] == "next_day":
            self.day_steps[id(leaf)] = self.day_steps.get(id(leaf), 0) + 1
            return NextCommand(command="next day", warnings=list(self.warnings))
        return self._build_command(leaf)

    def _blocked_command(self, reason: str) -> NextCommand:
        if self._under_construction():
            # something is still being built; the next day may unblock
            return NextCommand(command="next day", warnings=list(self.warnings))
        message = reason or "nothing in the plan can start right now"
        return NextCommand(message=message, warnings=list(self.warnings))

    def _build_command(self, leaf: dict[str, Any]) -> NextCommand:
        # INVARIANT: a command leaves this planner ONLY if the rules graph
        # allows it at this exact state; anything else waits or stalls.
        kind = leaf["kind"]
        ok, reason = self._can_build(kind)
        if not ok:
            return NextCommand(message=f"internal rules mismatch: {reason}",
                               warnings=list(self.warnings))
        if self.credits < ASSETS[kind]["cost"]:
            return NextCommand(message="internal rules mismatch: unaffordable",
                               warnings=list(self.warnings))
        label = COMMAND_LABELS.get(kind, kind)
        return NextCommand(command=f"build {label}", warnings=list(self.warnings))

    def _read_state(self, state: dict[str, Any]) -> None:
        snapshot = self._state_reader.read(state)
        self.day = snapshot.day
        self.credits = snapshot.credits
        self.founded = snapshot.founded
        self.buildings = snapshot.buildings
        self.placed = snapshot.placed
        self.start_days = snapshot.start_days
        self.welfare = snapshot.welfare
        self.population = snapshot.population
        self.employed = snapshot.employed
        self.free_people = snapshot.free_people
        self._rules = RuleChecker(
            day=self.day,
            placed=self.placed,
            start_days=self.start_days,
            population=self.population,
            employed=self.employed,
            free_people=self.free_people,
        )

    def _under_construction(self) -> bool:
        return any(b.get("complete") is False for b in self.buildings)

    def _decide(self, node: dict[str, Any], path: str) -> tuple[dict[str, Any] | None, str, str]:
        return self._decider.decide(node, path)

    def _can_build(self, kind: str) -> tuple[bool, str]:
        """Match the kind's edge in the rules graph against the state."""
        return self._rules.can_build(kind)

    def _resolve_alt(self, node: dict[str, Any], path: str) -> dict[str, Any]:
        """Pick one option: state validity first, deterministic coin on ties."""
        return self._alt_resolver.resolve(node, path)

    def _wait_for_funding(self) -> NextCommand:
        """Credits cannot cover the next build: let the REAL God advance the
        day, but stall if the observed credits stay flat — that means this
        economy cannot fund the rest of the wish."""
        flat_days = self._funding_guard.observe(self.day, self.credits)
        if self._funding_guard.stalled:
            return NextCommand(
                message=(f"income cannot fund the rest of the wish "
                         f"(credits flat for {flat_days} days)"),
                warnings=list(self.warnings))
        return NextCommand(command="next day", warnings=list(self.warnings))
