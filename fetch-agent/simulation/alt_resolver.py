"""Resolve an `alt` (or-group) node once: validity first, then coin."""

from typing import Any

from town.plan_tree import kind_of, option_label
from town.stable_coin import stable_coin


class AltResolver:
    """Pick one option of an or-group deterministically."""

    def resolve(
        self,
        node: dict[str, Any],
        sim: Any,
        code: str,
        path: str,
        warnings: list[str],
    ) -> dict[str, Any]:
        options = node.get("kids", [])
        if not options:
            raise ValueError("or-group with no options")
        valid = [option for option in options if self._option_valid(option, sim)]
        if not valid:
            valid = options
            warnings.append(
                "no immediately valid alternative in an or-group; picking anyway "
                "(the God may still accept it once earlier phases complete)"
            )
        chosen = self._choose(valid, code, path)
        dropped = [option_label(option) for option in options if option is not chosen]
        if dropped:
            warnings.append(f"or-group resolved: dropped {', '.join(dropped)}")
        return chosen

    def _option_valid(self, option: dict[str, Any], sim: Any) -> bool:
        first = self._first_leaf(option)
        kind = kind_of(first)
        if kind is None:
            return True
        ok, _ = sim.can_build(kind)
        return ok

    def _first_leaf(self, node: dict[str, Any]) -> dict[str, Any]:
        while node.get("t") in ("seq", "par", "alt"):
            node = node["kids"][0]
        return node

    def _choose(self, valid: list[dict[str, Any]], code: str, path: str) -> dict[str, Any]:
        if len(valid) == 1:
            return valid[0]
        return valid[stable_coin(code, path) % len(valid)]
