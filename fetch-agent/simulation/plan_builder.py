"""Build the batch simulation result dict for make_plan()."""

from typing import Any

from simulation.plan_walker import PlanWalker
from simulation.simulation import Simulation
from town.assets import COMMAND_LABELS
from town.plan_tree import collect_unknown, has_hall, kind_of, wish_count


class PlanBuilder:
    """Run a plan tree through a Simulation and shape the plan result."""

    def build(
        self,
        tree: dict[str, Any],
        state: dict[str, Any],
        code: str,
        canonical_plan: str = "",
    ) -> dict[str, Any]:
        warnings: list[str] = []
        sim = Simulation(state, code, warnings)
        walker = PlanWalker(sim, canonical_plan)
        tree = self._prepare_tree(tree, sim, warnings)
        try:
            walker.run(tree)
        except RuntimeError as exc:
            return self._stalled_result(walker, warnings, str(exc))
        self._extend_ranges(walker, tree)
        return self._finished_result(walker, sim, tree, canonical_plan, warnings)

    def _prepare_tree(
        self,
        tree: dict[str, Any],
        sim: Simulation,
        warnings: list[str],
    ) -> dict[str, Any]:
        if not sim.founded and not has_hall(tree):
            warnings.append("town is not founded: a founding step was prepended")
            foundation = {"t": "build", "kind": "town_hall", "count": 1}
            tree = {"t": "seq", "kids": [foundation, tree]}
        unknown_texts: list[str] = []
        collect_unknown(tree, unknown_texts)
        for text in unknown_texts:
            warnings.append(f'non-building wish ignored: "{text}"')
        return tree

    def _extend_ranges(self, walker: PlanWalker, tree: dict[str, Any]) -> None:
        # range extension pass: fill MAX with leftover credits (no day-waiting)
        for node in walker.ranged_leaves(tree):
            walker.build_leaf(
                node,
                "extend",
                limit=walker._limit(node, int(node["max"])),
                fund_with_days=False,
            )

    def _stalled_result(
        self,
        walker: PlanWalker,
        warnings: list[str],
        message: str,
    ) -> dict[str, Any]:
        return {
            "op": "plan",
            "ok": False,
            "error": "planning_stalled",
            "message": message,
            "commands": walker.commands,
            "warnings": warnings,
        }

    def _finished_result(
        self,
        walker: PlanWalker,
        sim: Simulation,
        tree: dict[str, Any],
        canonical_plan: str,
        warnings: list[str],
    ) -> dict[str, Any]:
        total_cost = sum(cmd["cost"] for cmd in walker.commands)
        done = not walker.commands
        if done:
            self._report_satisfied(walker, tree, warnings)
        commands = walker.commands
        return {
            "op": "plan",
            "ok": True,
            "done": done,
            "plan": canonical_plan or tree.get("plan", ""),
            "start": {
                "day": sim.day if not commands else commands[0]["day"],
                "credits": sim.credits + total_cost,
                "founded": sim.founded,
            },
            "commands": commands,
            "total_days": (commands[-1]["day"] - commands[0]["day"] + 1) if commands else 0,
            "estimated_spent": total_cost,
            "warnings": warnings,
        }

    def _report_satisfied(
        self,
        walker: PlanWalker,
        node: dict[str, Any],
        out: list[str],
    ) -> None:
        """Explain which build wishes the town already satisfies."""
        kind = node["t"]
        if kind == "build":
            self._report_build_satisfied(walker, node, out)
            return
        if kind == "alt":
            chosen = walker.resolved.get(id(node))
            targets = [chosen] if chosen is not None else node.get("kids", [])
            for kid in targets:
                self._report_satisfied(walker, kid, out)
            return
        for kid in node.get("kids", []):
            self._report_satisfied(walker, kid, out)

    def _report_build_satisfied(
        self,
        walker: PlanWalker,
        node: dict[str, Any],
        out: list[str],
    ) -> None:
        cap = wish_count(node)
        if walker._limit(node, cap) != 0:
            return
        have = walker.sim.existing_total.get(node["kind"], 0)
        label = COMMAND_LABELS[node["kind"]]
        out.append(f"{label}: already have {have} (wish {cap}) - nothing to build")
