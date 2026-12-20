"""Resolve a planner or-group once: validity first, deterministic coin on ties."""

from typing import Any

from town.plan_tree import option_label
from town.stable_coin import stable_coin


class AltResolver:
    def __init__(self, planner: Any) -> None:
        self._planner = planner

    def resolve(self, node: dict[str, Any], path: str) -> dict[str, Any]:
        options = node.get("kids", [])
        if not options:
            raise ValueError("or-group with no options")
        valid = [option for option in options if self._option_still_works(option, path)]
        if not valid:
            self._planner._note(
                "no immediately valid alternative in an or-group; picking anyway "
                "(the God may still accept it once earlier phases complete)"
            )
            valid = options
        chosen = self._choose(valid, path)
        dropped = [option_label(option) for option in options if option is not chosen]
        if dropped:
            self._planner._note(f"or-group resolved: dropped {', '.join(dropped)}")
        return chosen

    def _option_still_works(self, option: dict[str, Any], path: str) -> bool:
        leaf, block, _ = self._planner._decide(option, path)
        return leaf is not None and block in ("ready", "credit")

    def _choose(self, valid: list[dict[str, Any]], path: str) -> dict[str, Any]:
        if len(valid) == 1:
            return valid[0]
        return valid[stable_coin(self._planner.code, path) % len(valid)]
