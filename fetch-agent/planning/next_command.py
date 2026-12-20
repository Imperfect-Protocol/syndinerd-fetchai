"""Value object returned by Planner.next(state)."""

from dataclasses import dataclass, field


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
