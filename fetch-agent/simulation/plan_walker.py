"""Walk a plan tree, emitting commands into a Simulation."""

from typing import Any

from simulation.alt_resolver import AltResolver
from town.assets import ASSETS, COMMAND_LABELS, MAX_PLAN_DAYS, PRIORITY
from town.plan_tree import kind_of, wish_count


class PlanWalker:
    def __init__(self, sim: Any, canonical_plan: str) -> None:
        self.sim = sim
        self.canonical_plan = canonical_plan
        self.commands: list[dict[str, Any]] = []
        self.done: dict[int, bool] = {}  # id(node) -> subtree finished
        self.built: dict[int, int] = {}  # id(build leaf) -> placed count
        self.day_steps: dict[int, int] = {}  # id(next_day leaf) -> emitted
        self.resolved: dict[int, dict[str, Any]] = {}  # id(alt) -> chosen kid
        self._alt_resolver = AltResolver()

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
            limit = self._limit(node, wish_count(node))
        while self.built.get(id(node), 0) < limit:
            if not self._try_place(node, kind, asset, fund_with_days):
                return

    def _try_place(
        self,
        node: dict[str, Any],
        kind: str,
        asset: dict[str, Any],
        fund_with_days: bool,
    ) -> bool:
        ok, reason = self.sim.can_build(kind)
        if not ok:
            if not fund_with_days:
                return False  # extension pass: skip what is not legal yet
            if not self.sim.can_ever_build(kind):
                raise RuntimeError(f"cannot build {COMMAND_LABELS[kind]}: {reason}")
            self._wait_one_day()
            return True
        if self.sim.credits < asset["cost"]:
            if not fund_with_days:
                return False  # extension pass: leftover credits only
            self._wait_one_day()
            return True
        self.sim.place(kind)
        self.built[id(node)] = self.built.get(id(node), 0) + 1
        self.emit(f"build {COMMAND_LABELS[kind]}", asset["cost"])
        return True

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
            return self.built.get(id(node), 0) >= self._limit(node, wish_count(node))
        if kind == "next_day":
            return self.day_steps.get(id(node), 0) >= int(node.get("count", 1))
        if kind == "unknown":
            return True
        return all(self.subtree_done(kid) for kid in node.get("kids", []))

    def run(self, node: dict[str, Any], path: str = "root") -> None:
        kind = node["t"]
        if kind == "seq":
            self._run_seq(node, path)
        elif kind == "par":
            self._run_par(node, path)
        elif kind == "alt":
            self._run_alt(node, path)
        elif kind == "build":
            self.build_leaf(node, path)
        elif kind == "next_day":
            self.next_day_leaf(node)
        elif kind == "unknown":
            return  # warning already recorded by the pre-pass in make_plan
        else:
            raise ValueError(f"unknown plan node {kind!r}")

    def _run_seq(self, node: dict[str, Any], path: str) -> None:
        for index, kid in enumerate(node.get("kids", [])):
            self.run(kid, f"{path}/seq{index}")

    def _run_par(self, node: dict[str, Any], path: str) -> None:
        while not self.subtree_done(node):
            ready = self._ready_leaves(node, path)
            if not ready:
                # nothing ready: advance time (builds complete, income accrues)
                self._wait_one_day()
            else:
                ready.sort(key=lambda pair: self._priority(pair[1]))
                _, leaf = ready[0]
                self._execute_leaf(leaf, path)

    def _ready_leaves(
        self,
        node: dict[str, Any],
        path: str,
    ) -> list[tuple[int, dict[str, Any]]]:
        ready: list[tuple[int, dict[str, Any]]] = []
        for index, kid in enumerate(node.get("kids", [])):
            if self.subtree_done(kid):
                continue
            leaf = self._first_ready_leaf(kid, f"{path}/par{index}")
            if leaf is not None:
                ready.append((index, leaf))
        return ready

    def _run_alt(self, node: dict[str, Any], path: str) -> None:
        if id(node) not in self.resolved:
            self.resolved[id(node)] = self._alt_resolver.resolve(
                node, self.sim, self.sim.code, path, self.sim.warnings)
        self.run(self.resolved[id(node)], f"{path}/chosen")

    def _priority(self, node: dict[str, Any]) -> int:
        kind = kind_of(node)
        if kind is None:
            return len(PRIORITY)
        return PRIORITY.index(kind) if kind in PRIORITY else len(PRIORITY)

    def _first_ready_leaf(self, node: dict[str, Any], path: str) -> dict[str, Any] | None:
        """Deepest-first: first leaf that can legally start right now."""
        kind = node["t"]
        if kind == "build":
            ok, _ = self.sim.can_build(node["kind"])
            return node if ok else None
        if kind == "next_day":
            return node
        if kind == "alt":
            if id(node) not in self.resolved:
                self.resolved[id(node)] = self._alt_resolver.resolve(
                    node, self.sim, self.sim.code, path, self.sim.warnings)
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
