"""Drive Planner.next(state) against the live God until done/budget/error."""

import copy
import json
import time
from typing import Any

from env_config import float_env
from live_loop.coord_placer import CoordPlacer
from live_loop.loop_result import LoopResult
from live_loop.progress import COMMAND_TO_KIND, progressed
from live_loop.town_state import town_state
from planning.planner import Planner


class PlanRunner:
    """State-machine loop: GET state -> Planner.next -> POST command -> refresh."""

    def run(
        self,
        god: Any,
        code: str,
        tree: dict[str, Any],
        *,
        deadline: float | None = None,
        log: Any | None = None,
        state: dict[str, Any] | None = None,
    ) -> LoopResult:
        self.god = god
        self.code = code
        self.emit = log.info if log is not None else (lambda message: None)
        self.planner = Planner(tree, code)
        self.executed: list[str] = []
        self.warnings: list[str] = []
        self.seen: set[str] = set()
        if deadline is None:
            deadline = time.monotonic() + float_env("AGENT_SLA_SECONDS", 15.0)
        self.deadline = deadline
        initial = self._initial_state(state)
        if isinstance(initial, LoopResult):
            return initial
        self._emit_start(initial)
        return self._loop(initial)

    def _initial_state(
        self,
        state: dict[str, Any] | None,
    ) -> dict[str, Any] | LoopResult:
        if state is not None:
            state = copy.deepcopy(state)  # snapshot: callers may hold older versions
            if not isinstance(state.get("buildings") or [], list):
                state = None  # malformed snapshot: fall back to a fresh fetch
        if state is None:
            state = town_state(self.god.state(self.code))
        if state is None:
            return LoopResult(
                "error", message="could not read the town state from the God")
        return state

    def _emit_start(self, state: dict[str, Any]) -> None:
        self.emit(json.dumps({
            "event": "plan_start",
            "day": state.get("day"),
            "credits": state.get("credits"),
            "founded": state.get("founded"),
        }, ensure_ascii=False))

    def _loop(self, state: dict[str, Any]) -> LoopResult:
        while True:
            outcome = self._step(state)
            if isinstance(outcome, LoopResult):
                return outcome
            state = outcome

    def _step(self, state: dict[str, Any]) -> LoopResult | dict[str, Any]:
        day, credits = self._snapshot(state)
        if time.monotonic() >= self.deadline:
            return self._budget(day, credits)
        step = self.planner.next(state)
        self._note(step.warnings)
        if step.done:
            return self._done(day, credits)
        if step.command is None:
            return LoopResult(
                "stalled", self.executed, self.warnings, step.message,
                day=day, credits=credits)
        command = step.command
        self._emit_step(command, day, credits)
        result = self._execute(command, state, day, credits)
        if isinstance(result, LoopResult):
            return result
        command, res = result
        return self._verify(state, command, res, day, credits)

    def _execute(
        self,
        command: str,
        state: dict[str, Any],
        day: int | None,
        credits: int | None,
    ) -> tuple[str, Any] | LoopResult:
        kind = COMMAND_TO_KIND.get(command)
        if kind is not None:
            return CoordPlacer(
                self.god, self.code, kind, state, self.executed,
                self.warnings, day, credits, self.deadline, self.emit,
            ).build()
        try:
            res = self.god.command(self.code, command)
        except Exception as exc:  # transport failure: fatal, no retries
            return LoopResult(
                "error", self.executed, self.warnings,
                f"the God did not answer '{command}' ({type(exc).__name__})",
                day=day, credits=credits)
        if isinstance(res, dict) and res.get("error"):
            return LoopResult(
                "error", self.executed, self.warnings,
                f"the God rejected '{command}': {res.get('error')}",
                day=day, credits=credits)
        return command, res

    def _verify(
        self,
        before: dict[str, Any],
        command: str,
        res: Any,
        day: int | None,
        credits: int | None,
    ) -> dict[str, Any] | LoopResult:
        reply = str(res.get("reply") or "").strip() if isinstance(res, dict) else ""
        after = town_state(self.god.state(self.code))
        if after is None:
            return LoopResult(
                "error", self.executed, self.warnings,
                f"lost the town state after '{command}'",
                day=day, credits=credits)
        if not progressed(before, after, command):
            detail = f": {reply}" if reply else ""
            return LoopResult(
                "error", self.executed, self.warnings,
                f"the God accepted '{command}' but the town did not change{detail}",
                day=day, credits=credits)
        self.executed.append(command)
        return after

    def _snapshot(self, state: dict[str, Any]) -> tuple[int | None, int | None]:
        day = int(state["day"]) if state.get("day") is not None else None
        credits = int(state["credits"]) if state.get("credits") is not None else None
        return day, credits

    def _note(self, step_warnings: list[str]) -> None:
        for warning in step_warnings:
            if warning not in self.seen:
                self.seen.add(warning)
                self.warnings.append(warning)

    def _emit_step(self, command: str, day: int | None, credits: int | None) -> None:
        self.emit(json.dumps({
            "event": "plan_step",
            "step": len(self.executed) + 1,
            "command": command,
            "day": day,
            "credits": credits,
        }, ensure_ascii=False))

    def _budget(self, day: int | None, credits: int | None) -> LoopResult:
        return LoopResult(
            "budget", self.executed, self.warnings,
            "reply budget reached part-way; say continue",
            day=day, credits=credits)

    def _done(self, day: int | None, credits: int | None) -> LoopResult:
        message = (
            "the wish is satisfied" if self.executed
            else "the wish is already satisfied by your town"
        )
        return LoopResult(
            "done", self.executed, self.warnings, message,
            day=day, credits=credits)
