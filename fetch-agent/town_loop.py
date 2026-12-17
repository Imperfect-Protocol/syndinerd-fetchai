"""Live build loop: drives Planner.next(state) against the SyndiNERD God.

This module is the ONLY place that talks to the God while a wish is being
executed:

    GET /agent/state  ->  Planner.next(state)  ->  POST /agent command
          ^                                                  |
          +------------------- refresh state <---------------+

    until the wish is done, the plan stalls, or the step/time budget
    runs out.

Rules (WORK.md, town-planner-loop):
  - Every decision is made from the God's REAL state (no estimate drift):
    the planner re-derives from freshly fetched state before each command.
  - On ANY problem (God rejection, transport error, unreadable state, a
    command that changed nothing) the loop exits immediately with a
    structured result - no blind retries, no continue.
  - Budget exhaustion returns status "budget" with progress; the agent
    can resume later by calling run_plan again with the same tree: the
    planner is memoryless, the state carries all progress.
"""

import copy
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from god_client import GodClient
from planner import Planner
from simulator import COMMAND_LABELS

LOGGER = logging.getLogger("shipmas.town_loop")

COMMAND_TO_KIND = {f"build {label}": kind for kind, label in COMMAND_LABELS.items()}


@dataclass(frozen=True)
class LoopResult:
    """Outcome of a live build run.

    status:
      done     -> the wish is satisfied (executed may be empty when the
                  town already fulfilled it)
      stalled  -> the plan cannot continue from the current state
      budget   -> step/time budget reached mid-plan; safe to resume
      error    -> God problem; nothing was retried
    """
    status: str
    executed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    message: str = ""
    day: int | None = None
    credits: int | None = None


def _town_state(raw: Any) -> dict[str, Any] | None:
    """Unwrap {city:{state:{...}}} from GET /agent/state; None when unreadable."""
    if not isinstance(raw, dict) or raw.get("error"):
        return None
    city = raw.get("city")
    state = city.get("state") if isinstance(city, dict) else None
    if not isinstance(state, dict):
        return None
    if not isinstance(state.get("buildings") or [], list):
        return None
    return copy.deepcopy(state)  # snapshot: callers may hold older versions


def _building_count(state: dict[str, Any], kind: str) -> int:
    return sum(1 for b in state.get("buildings") or [] if b.get("kind") == kind)


def _progressed(before: dict[str, Any], after: dict[str, Any], command: str) -> bool:
    """Did the God actually apply the command? Guards against silent no-ops
    (accepted reply, unchanged state) so the loop never spins."""
    if command == "next day":
        return int(after.get("day") or 0) > int(before.get("day") or 0)
    kind = COMMAND_TO_KIND.get(command)
    if kind is None:
        return True  # command text outside the build vocabulary: trust the reply
    return _building_count(after, kind) > _building_count(before, kind)


def run_plan(
    god: GodClient,
    code: str,
    tree: dict[str, Any],
    *,
    max_steps: int = 50,
    time_budget_seconds: float = 6.0,
    log: Any | None = None,
) -> LoopResult:
    """Execute the wish tree against the live town, step by step."""
    # hosted ctx.logger has only single-string .info; local default is DEBUG
    emit = log.info if log is not None else (lambda message: LOGGER.debug(message))
    planner = Planner(tree, code)
    executed: list[str] = []
    warnings: list[str] = []
    seen: set[str] = set()
    deadline = time.monotonic() + time_budget_seconds

    def note(step_warnings: list[str]) -> None:
        for warning in step_warnings:
            if warning not in seen:
                seen.add(warning)
                warnings.append(warning)

    def snapshot(state: dict[str, Any]) -> tuple[int | None, int | None]:
        return (
            int(state["day"]) if state.get("day") is not None else None,
            int(state["credits"]) if state.get("credits") is not None else None,
        )

    state = _town_state(god.state(code))
    if state is None:
        return LoopResult("error", message="could not read the town state from the God")
    emit(json.dumps({"event": "plan_start", "day": state.get("day"),
                     "credits": state.get("credits"), "founded": state.get("founded")},
                    ensure_ascii=False))

    while True:
        day, credits = snapshot(state)
        if len(executed) >= max_steps or time.monotonic() >= deadline:
            return LoopResult("budget", executed, warnings,
                              "reply budget reached part-way; say continue",
                              day=day, credits=credits)
        step = planner.next(state)
        note(step.warnings)
        if step.done:
            message = "the wish is satisfied" if executed else \
                "the wish is already satisfied by your town"
            return LoopResult("done", executed, warnings, message, day=day, credits=credits)
        if step.command is None:
            return LoopResult("stalled", executed, warnings, step.message,
                              day=day, credits=credits)

        command = step.command
        emit(json.dumps({"event": "plan_step", "step": len(executed) + 1,
                         "command": command, "day": day, "credits": credits},
                        ensure_ascii=False))
        res = god.command(code, command)
        if isinstance(res, dict) and res.get("error"):
            return LoopResult(
                "error", executed, warnings,
                f"the God rejected '{command}': {res.get('error')}",
                day=day, credits=credits)
        reply = str(res.get("reply") or "").strip() if isinstance(res, dict) else ""

        after = _town_state(god.state(code))
        if after is None:
            return LoopResult(
                "error", executed, warnings,
                f"lost the town state after '{command}'",
                day=day, credits=credits)
        if not _progressed(state, after, command):
            detail = f": {reply}" if reply else ""
            return LoopResult(
                "error", executed, warnings,
                f"the God accepted '{command}' but the town did not change{detail}",
                day=day, credits=credits)
        state = after
        executed.append(command)
