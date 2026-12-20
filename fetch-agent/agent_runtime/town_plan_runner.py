"""Run the live build loop and shape the player's plan reply."""

import json
from typing import Any, Callable

from agent_runtime.agent_replies import AgentReplies
from agent_runtime.pending_plans import PendingPlans


class TownPlanRunner:
    def __init__(
        self,
        *,
        god: Any,
        run_plan_fn: Callable[..., Any],
        pending_plans: PendingPlans,
        replies: AgentReplies,
    ) -> None:
        self.god = god
        self.run_plan_fn = run_plan_fn
        self.pending_plans = pending_plans
        self.replies = replies

    def run(
        self,
        code: str,
        tree: dict[str, Any],
        sender: str,
        canonical_plan: str = "",
        log: Any | None = None,
        state: dict[str, Any] | None = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        emit = log.info if log is not None else (lambda message: None)
        loop = self.run_plan_fn(
            self.god, code, tree, log=log, state=state, deadline=deadline)
        self._emit_result(emit, loop, canonical_plan)
        progress = self._progress(loop.executed)
        tail = self._tail(loop)
        if loop.status == "done":
            return self._done_reply(loop, progress, tail)
        return self._non_done_reply(loop, tree, sender, canonical_plan, progress, tail)

    def _emit_result(self, emit: Any, loop: Any, canonical_plan: str) -> None:
        emit(json.dumps({
            "event": "plan_result",
            "status": loop.status,
            "plan": canonical_plan,
            "commands": loop.executed,
            "message": loop.message,
            "warnings": loop.warnings,
        }, ensure_ascii=False))

    def _progress(self, executed: list[str]) -> str:
        ran = self.replies.compress_commands(executed)
        return "\n".join(f"- {line}" for line in ran)

    def _tail(self, loop: Any) -> str:
        tail = (
            f"\nTown now: day {loop.day}, {loop.credits} credits."
            if loop.day is not None else ""
        )
        tail += "".join(f"\n(note: {warning})" for warning in loop.warnings)
        return tail

    def _done_reply(self, loop: Any, progress: str, tail: str) -> dict[str, Any]:
        summary = (
            "Your town already satisfies that wish - nothing to build."
            if not loop.executed
            else f"Done - I ran {len(loop.executed)} command(s) for you."
        )
        text = summary + (f"\n{progress}" if progress else "") + tail
        return {
            "text": text,
            "actions": ["Ask for `status`.", "Tell me what to build next."],
            "model": "syndinerd-god",
            "status": "completed",
        }

    def _non_done_reply(
        self,
        loop: Any,
        tree: dict[str, Any],
        sender: str,
        canonical_plan: str,
        progress: str,
        tail: str,
    ) -> dict[str, Any]:
        if loop.status == "budget":
            self.pending_plans.remember(sender, tree, canonical_plan)
        text, actions, status = self._status_reply(loop)
        if progress:
            text += f"\nSo far I did:\n{progress}"
        return {
            "text": text + tail,
            "actions": actions,
            "model": "syndinerd-god",
            "status": status,
        }

    def _status_reply(self, loop: Any) -> tuple[str, list[str], str]:
        if loop.status == "budget":
            return (
                "I ran out of reply budget part-way; say `continue` and I finish the rest.",
                ["Say `continue` to resume the plan."],
                "plan_progress",
            )
        if loop.status == "stalled":
            reason = loop.message or "the plan has no next step for the town's current state"
            return (
                f"Sorry, I stopped before finishing: {reason}",
                ["Ask for `status`.", "Rephrase what you want built."],
                "plan_stalled",
            )
        reason = loop.message or "no explanation came back from the God"
        return (
            f"Sorry, the plan could not finish: {reason}",
            ["Ask for `status`.", "Rephrase what you want built."],
            "plan_error",
        )
