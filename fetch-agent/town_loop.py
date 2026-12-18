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
import os
import time
from dataclasses import dataclass, field
from typing import Any

import placement
from god_client import GodClient
from llm_client import _float_env
from planner import Planner
from simulator import COMMAND_LABELS

COMMAND_TO_KIND = {f"build {label}": kind for kind, label in COMMAND_LABELS.items()}

# Map-chosen spots tried per build step before the loop gives up. The God
# re-validates every spot; a refusal means "try the next deterministic
# candidate", not a plan failure — until the candidates run out.
MAX_COORD_TRIES = 20

# Errors that mean the agent itself cannot proceed (auth/unknown town):
# exit immediately, never retry.
FATAL_GOD_ERRORS = {"unauthorized", "unknown code"}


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
        # coords form: "build <label> at X Y facing F"
        kind = COMMAND_TO_KIND.get(command.split(" at ")[0].strip())
    if kind is None:
        return True  # command text outside the build vocabulary: trust the reply
    return _building_count(after, kind) > _building_count(before, kind)


def _build_with_coords(
    god: GodClient,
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
    """Pick a spot from the server maps and place the building by coords.

    Spots are drawn by weighted random from the maps' heat pipeline:
    accumulate the distance-scores (x), normalise in place by the plot's
    mean heat (totalheat/2304), curve in place
    y = 1/((h - MIN_HEAT)²+1) with MIN_HEAT = 0.2, then draw — invalid
    squares carry zero weight. The agent never assumes the server
    auto-places: a refused spot moves to the next weighted-random draw
    (bounded); a fatal God error (auth/unknown town/transport) exits
    immediately.
    """
    label = COMMAND_LABELS.get(kind, kind)
    try:
        maps = god.maps(code)
    except Exception as exc:  # transport failure: fatal, no retries
        return LoopResult(
            "error", executed, warnings,
            f"building {label}: the God did not answer the maps request ({type(exc).__name__})",
            day=day, credits=credits)
    if not isinstance(maps, dict) or maps.get("error") or "roadsmap" not in maps:
        err = str((maps or {}).get("error") or "unreadable maps")
        return LoopResult(
            "error", executed, warnings,
            f"building {label}: could not read the town maps ({err})",
            day=day, credits=credits)

    picker = placement.HeatPicker(kind, maps, state)
    # maps go to files (AGENT_LOG_MAPS_DIR), never to the log
    maps_dir = os.environ.get("AGENT_LOG_MAPS_DIR", "").strip()
    maps_path = placement.write_maps_file(maps_dir, kind, picker) if maps_dir else None
    if maps_path is not None:
        emit(f"placement maps written: {maps_path}")
    if not picker.by_tile:
        diagnosis = placement.find_spot(kind, maps, state)
        reason = (diagnosis or {}).get("reason") or "every placement is invalid"
        return LoopResult(
            "error", executed, warnings,
            f"building {label}: no valid spot on the maps ({reason})",
            day=day, credits=credits)

    tried: set[tuple[int, int, int]] = set()
    last_reply = ""
    tries = 0
    for attempt in range(MAX_COORD_TRIES):
        if time.monotonic() >= deadline:
            return LoopResult(
                "budget", executed, warnings,
                "reply budget reached part-way; say continue",
                day=day, credits=credits)
        spot = picker.pick(exclude=tried, attempt=attempt)
        if spot is None:
            break
        tries += 1
        tried.add((spot["i"], spot["j"], spot["rot"]))
        command = f"build {label} at {spot['x']} {spot['y']} facing {spot['facing']}"
        emit(json.dumps({"event": "plan_try", "attempt": attempt + 1,
                         "spot": f"{spot['x']},{spot['y']}",
                         "local": f"{spot['i']},{spot['j']}",
                         "facing": spot['facing']}, ensure_ascii=False))
        try:
            res = god.command(code, command)
        except Exception as exc:  # transport failure: fatal, no retries
            return LoopResult(
                "error", executed, warnings,
                f"the God did not answer '{command}' ({type(exc).__name__})",
                day=day, credits=credits)
        if isinstance(res, dict) and res.get("error"):
            err = str(res.get("error"))
            if err in FATAL_GOD_ERRORS:
                return LoopResult(
                    "error", executed, warnings,
                    f"the God rejected '{command}': {err}",
                    day=day, credits=credits)
            last_reply = err
            continue  # God-side refusal: try the next candidate
        effects = res.get("effects") or {} if isinstance(res, dict) else {}
        reply = str(res.get("reply") or "").strip() if isinstance(res, dict) else ""
        if effects.get("placed"):
            if maps_path is not None:
                with open(maps_path, "a", encoding="utf-8") as fh:
                    fh.write(f"local={spot['i']},{spot['j']}\n")
            return command, res
        last_reply = reply  # refused / pending / unexpected: next candidate

    noun = "spot" if tries == 1 else "spots"
    detail = f"Last refusal: {last_reply}" if last_reply else "the God gave no refusal detail"
    return LoopResult(
        "error", executed, warnings,
        f"building {label}: the God refused all {tries} map-chosen {noun}; {detail}",
        day=day, credits=credits)


def run_plan(
    god: GodClient,
    code: str,
    tree: dict[str, Any],
    *,
    deadline: float | None = None,
    log: Any | None = None,
    state: dict[str, Any] | None = None,
) -> LoopResult:
    """Execute the wish tree against the live town, step by step, until
    the absolute time budget expires or no more steps remain.

    `deadline` is an absolute `time.monotonic()` timestamp (the request's
    entry time plus the reply SLA, minus a safety margin, threaded from
    the chat handler). When omitted the loop takes its own timestamp and
    adds the SLA. `state` optionally provides a freshly read town snapshot
    (used when the caller already fetched state to bake additive wishes
    into the tree), so the loop starts from exactly that state instead of
    fetching a second one."""
    # hosted ctx.logger has only single-string .info; no logger -> silent
    # (ctx.logger is the only logging channel — never stderr)
    emit = log.info if log is not None else (lambda message: None)
    planner = Planner(tree, code)
    executed: list[str] = []
    warnings: list[str] = []
    seen: set[str] = set()
    if deadline is None:
        deadline = time.monotonic() + _float_env("AGENT_SLA_SECONDS", 15.0)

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

    if state is not None:
        state = copy.deepcopy(state)  # snapshot: callers may hold older versions
        if not isinstance(state.get("buildings") or [], list):
            state = None  # malformed snapshot: fall back to a fresh fetch
    if state is None:
        state = _town_state(god.state(code))
    if state is None:
        return LoopResult("error", message="could not read the town state from the God")
    emit(json.dumps({"event": "plan_start", "day": state.get("day"),
                     "credits": state.get("credits"), "founded": state.get("founded")},
                    ensure_ascii=False))

    while True:
        day, credits = snapshot(state)
        if time.monotonic() >= deadline:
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
        kind = COMMAND_TO_KIND.get(command)
        emit(json.dumps({"event": "plan_step", "step": len(executed) + 1,
                         "command": command, "day": day, "credits": credits},
                        ensure_ascii=False))
        if kind is not None:
            outcome = _build_with_coords(god, code, kind, state, executed,
                                         warnings, day, credits, deadline, emit)
            if isinstance(outcome, LoopResult):
                return outcome
            command, res = outcome
        else:
            try:
                res = god.command(code, command)
            except Exception as exc:  # transport failure: fatal, no retries
                return LoopResult(
                    "error", executed, warnings,
                    f"the God did not answer '{command}' ({type(exc).__name__})",
                    day=day, credits=credits)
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
