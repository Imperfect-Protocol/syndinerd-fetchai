"""Live build loop facade: drives Planner.next(state) against the God.

This module is the ONLY place that talks to the God while a wish is being
executed:

    GET /agent/state  ->  Planner.next(state)  ->  POST /agent command
          ^                                                  |
          +------------------- refresh state <---------------+

until the wish is done, the plan stalls, or the step/time budget runs out.
Implementation lives in the `live_loop` package.
"""

from typing import Any

from live_loop.coord_placer import CoordPlacer
from live_loop.loop_result import LoopResult
from live_loop.plan_runner import PlanRunner
from live_loop.progress import (
    COMMAND_TO_KIND,
    FATAL_GOD_ERRORS,
    MAX_COORD_TRIES,
    progressed as _progressed,
)
from live_loop.town_state import building_count as _building_count
from live_loop.town_state import town_state as _town_state


def _build_with_coords(
    god: Any,
    code: str,
    kind: str,
    state: dict[str, Any],
    executed: list[str],
    warnings: list[str],
    day: int | None,
    credits: int | None,
    deadline: float,
    emit: Any,
) -> tuple[str, dict[str, Any]] | LoopResult:
    """Pick a spot from the server maps and place the building by coords."""
    return CoordPlacer(
        god, code, kind, state, executed, warnings, day, credits, deadline, emit,
    ).build()


def run_plan(
    god: Any,
    code: str,
    tree: dict[str, Any],
    *,
    deadline: float | None = None,
    log: Any | None = None,
    state: dict[str, Any] | None = None,
) -> LoopResult:
    """Execute the wish tree against the live town until done or budget."""
    return PlanRunner().run(
        god, code, tree, deadline=deadline, log=log, state=state)
