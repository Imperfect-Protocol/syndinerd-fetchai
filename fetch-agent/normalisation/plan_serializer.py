"""Canonical serialisation of a plan tree back to expression text."""

from typing import Any


class PlanSerializer:
    def to_expression(self, tree: dict[str, Any]) -> str:
        """Canonical serialisation: deterministic, same tree -> same string."""
        kind = tree["t"]
        if kind == "build":
            return self._build_expression(tree)
        if kind == "next_day":
            return self._next_day_expression(tree)
        if kind == "unknown":
            return f'(unknown "{tree["text"]}")'
        joiner = {"seq": " then ", "par": " and ", "alt": " or "}[kind]
        kids = (self.to_expression(kid) for kid in tree["kids"])
        return "(" + joiner.join(kids) + ")"

    def _build_expression(self, tree: dict[str, Any]) -> str:
        base = f"build_{tree['kind']}"
        if "max" in tree:
            return f"({base} times ({tree['min']} to {tree['max']}))"
        if tree.get("count", 1) == 1:
            return base  # bare action: build_market, not (build_market)
        return f"({base} times {tree['count']})"

    def _next_day_expression(self, tree: dict[str, Any]) -> str:
        if tree.get("count", 1) == 1:
            return "next_day"
        return f"(next_day times {tree['count']})"
