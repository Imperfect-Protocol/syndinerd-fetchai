"""Outcome value object for a live build run."""

from dataclasses import dataclass, field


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
