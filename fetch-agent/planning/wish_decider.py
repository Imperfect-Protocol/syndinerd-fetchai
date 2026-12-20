"""Pick the next leaf of a wish tree from the current planner snapshot."""

from typing import Any

from town.assets import ASSETS, COMMAND_LABELS
from town.plan_tree import wish_count


class WishDecider:
    def __init__(self, planner: Any) -> None:
        self._planner = planner

    def decide(self, node: dict[str, Any], path: str) -> tuple[dict[str, Any] | None, str, str]:
        """Return (leaf, block, reason) with block done|ready|credit|blocked."""
        kind = node["t"]
        if kind == "build":
            return self._decide_build(node)
        if kind == "next_day":
            return self._decide_next_day(node)
        if kind == "unknown":
            return None, "done", ""
        if kind == "alt":
            return self._decide_alt(node, path)
        if kind == "seq":
            return self._decide_seq(node, path)
        if kind == "par":
            return self._decide_par(node, path)
        raise ValueError(f"unknown plan node {kind!r}")

    def _decide_build(self, node: dict[str, Any]) -> tuple[dict[str, Any] | None, str, str]:
        planner = self._planner
        kind = node["kind"]
        if planner.placed.get(kind, 0) >= wish_count(node):
            return None, "done", ""
        ok, reason = planner._can_build(kind)
        if not ok:
            label = COMMAND_LABELS.get(kind, kind)
            return None, "blocked", f"cannot build {label}: {reason}"
        if planner.credits < ASSETS[kind]["cost"]:
            return node, "credit", "waiting for credits"
        return node, "ready", ""

    def _decide_next_day(self, node: dict[str, Any]) -> tuple[dict[str, Any] | None, str, str]:
        planner = self._planner
        if planner.day_steps.get(id(node), 0) >= int(node.get("count", 1)):
            return None, "done", ""
        return node, "ready", ""

    def _decide_alt(self, node: dict[str, Any], path: str) -> tuple[dict[str, Any] | None, str, str]:
        planner = self._planner
        chosen = planner.resolved.get(id(node))
        if chosen is None:
            chosen = planner._resolve_alt(node, path)
            planner.resolved[id(node)] = chosen
        return planner._decide(chosen, f"{path}/chosen")

    def _decide_seq(self, node: dict[str, Any], path: str) -> tuple[dict[str, Any] | None, str, str]:
        for index, kid in enumerate(node.get("kids", [])):
            leaf, block, reason = self._planner._decide(kid, f"{path}/seq{index}")
            if block != "done":
                return leaf, block, reason
        return None, "done", ""

    def _decide_par(self, node: dict[str, Any], path: str) -> tuple[dict[str, Any] | None, str, str]:
        # priority IS buildability: the first branch that CAN be built
        # (plan order) wins; only when nothing is ready does the first
        # credit-waiting branch get its "next day".
        first_credit: tuple[dict[str, Any], str] | None = None
        blocked_reason = ""
        unfinished = False
        for index, kid in enumerate(node.get("kids", [])):
            leaf, block, reason = self._planner._decide(kid, f"{path}/par{index}")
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
