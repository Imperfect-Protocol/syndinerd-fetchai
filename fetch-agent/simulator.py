"""Batch town simulator facade: walks a plan expression against live state
and the rules graph, emitting the full command list for the SyndiNERD God
(including "next day" steps).

Pure simulation — no I/O; the caller fetches state and the God re-validates
every command at execution time. The live loop uses planner.py instead.
"""

from typing import Any

from simulation.alt_resolver import AltResolver
from simulation.plan_builder import PlanBuilder
from simulation.plan_walker import PlanWalker
from simulation.simulation import Simulation
from town.assets import (
    ASSETS,
    BOATS_PER_DOCK,
    CATCH_PER_BOAT,
    COMMAND_LABELS,
    FACTORY_CONVERTS,
    GOODS_PRICE,
    GRAIN_PER_FARM,
    MALL_SELLS,
    MARKET_REVENUE_PER_FISH,
    MARKET_SELLS,
    MAX_PLAN_DAYS,
    PRIORITY,
    TOURIST_SHIPS_PER_DOCK,
    YARD_REVENUE_BONUS,
)
from town.plan_tree import collect_unknown as _collect_unknown
from town.plan_tree import kind_of as _kind_of
from town.plan_tree import option_label as normalise_option_label
from town.plan_tree import wish_count as _leaf_min
from town.stable_coin import stable_coin as _stable_coin


def _resolve_alt(
    node: dict[str, Any],
    sim: Simulation,
    code: str,
    path: str,
    warnings: list[str],
) -> dict[str, Any]:
    return AltResolver().resolve(node, sim, code, path, warnings)


def make_plan(
    tree: dict[str, Any],
    state: dict[str, Any],
    code: str,
    canonical_plan: str = "",
) -> dict[str, Any]:
    """Run the simulation and return the command plan as a dict."""
    return PlanBuilder().build(tree, state, code, canonical_plan)
