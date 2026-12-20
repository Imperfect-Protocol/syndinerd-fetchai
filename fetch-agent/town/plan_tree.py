"""Helpers over the small s-expression plan-tree vocabulary.

Nodes are plain dicts (the tests and persisted plans depend on that shape):
  build, next_day, unknown, seq, par, alt.
"""

from typing import Any

from town.assets import COMMAND_LABELS


def kind_of(node: dict[str, Any]) -> str | None:
    return node.get("kind") if node.get("t") == "build" else None


def wish_count(node: dict[str, Any]) -> int:
    """Main-pass count: MIN for ranges, else the plain count."""
    return int(node["min"]) if "min" in node else int(node.get("count", 1))


def option_label(node: dict[str, Any]) -> str:
    kind = kind_of(node)
    if kind:
        return COMMAND_LABELS.get(kind, kind)
    return node.get("t", "group")


def has_hall(tree: dict[str, Any]) -> bool:
    if kind_of(tree) == "town_hall":
        return True
    return any(kind_of(kid) == "town_hall" for kid in tree.get("kids", []))


def collect_unknown(node: dict[str, Any], out: list[str]) -> None:
    if node["t"] == "unknown":
        out.append(str(node.get("text", "")))
    for kid in node.get("kids", []):
        collect_unknown(kid, out)


def has_actions(tree: dict[str, Any]) -> bool:
    if tree["t"] in ("build", "next_day", "unknown"):
        return tree["t"] != "unknown"
    return any(has_actions(kid) for kid in tree["kids"])


def validate_plan_tree(tree: dict[str, Any]) -> dict[str, Any]:
    """Structural validation beyond the grammar: ranges sane, non-empty."""
    if tree["t"] in ("seq", "par", "alt") and not tree.get("kids"):
        raise ValueError("combinator with no children")
    for kid in tree.get("kids", []):
        validate_plan_tree(kid)
    return tree


def shift_tree_for_additions(tree: dict[str, Any], placed: dict[str, int]) -> dict[str, Any]:
    """Bake an ADDITIVE wish into TOTAL targets.

    Every build leaf's count (or min/max range) grows by what the town
    already has, so the memoryless planner — which compares counts against
    placed buildings — sees a plain totals wish. Returns a new tree; the
    original is kept for the canonical plan string.
    """
    kind = tree.get("t")
    if kind == "build":
        return _shift_build_leaf(tree, placed)
    if kind in ("seq", "par", "alt"):
        kids = [shift_tree_for_additions(kid, placed) for kid in tree.get("kids") or []]
        return {**tree, "kids": kids}
    return dict(tree)  # next_day / unknown: unchanged


def _shift_build_leaf(tree: dict[str, Any], placed: dict[str, int]) -> dict[str, Any]:
    added = placed.get(tree.get("kind") or "", 0)
    node = dict(tree)
    if not added:
        return node
    if "max" in node:
        node["min"] = node.get("min", 1) + added
        node["max"] = node.get("max", 1) + added
    else:
        node["count"] = node.get("count", 1) + added
    return node
