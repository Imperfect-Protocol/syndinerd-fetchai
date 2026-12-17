"""Resumable town planner: the live-loop surface.

The planner holds only the wish tree. next(state) returns the single next
command to send to the SyndiNERD God; after executing it, the caller
refreshes the state and calls next() again. No planner-side memory is
needed between calls: wishes count TOTALS (already-placed buildings count
against them) and or-choices are a deterministic hash coin, so the live
state alone carries all progress.

The full batch walk lives in simulator.py; next() re-runs it from the
current state and returns its first command. That keeps every step
adaptive: real credits, real placements and real day count override the
simulation's estimates at each step.
"""

from dataclasses import dataclass, field
from typing import Any

from simulator import make_plan


@dataclass(frozen=True)
class NextCommand:
    """One step of the plan.

    command set      -> send it to the God, refresh state, call next() again
    done             -> the wish is already satisfied by the state
    otherwise        -> planning stalled from this state; message explains
    """
    command: str | None = None
    done: bool = False
    message: str = ""
    warnings: list[str] = field(default_factory=list)


class Planner:
    def __init__(self, tree: dict[str, Any], code: str, canonical_plan: str = "") -> None:
        self.tree = tree
        self.code = code
        self.canonical_plan = canonical_plan

    def next(self, state: dict[str, Any]) -> NextCommand:
        result = make_plan(self.tree, state, self.code, self.canonical_plan)
        warnings = list(result.get("warnings", []))
        if not result.get("ok"):
            return NextCommand(message=result.get("message", "planning stalled"),
                               warnings=warnings)
        commands = result.get("commands", [])
        if not commands:
            return NextCommand(done=True, warnings=warnings)
        first = commands[0]
        return NextCommand(command=first["command"], warnings=warnings)
