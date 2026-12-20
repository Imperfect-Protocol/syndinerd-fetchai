"""Route a paired sender's message to local commands, plans or the God."""

import json
import re
from typing import Any, Callable

from agent_runtime.agent_replies import AgentReplies
from agent_runtime.pairing_memory import PairingMemory
from agent_runtime.pending_plans import PendingPlans, resume_word
from normalise import expr_to_string, shift_tree_for_additions

_LOCAL_HANDLERS = ("join", "leave", "whoami", "self_check", "help")


class GodTaskRunner:
    def __init__(
        self,
        *,
        god: Any,
        pairing_memory: PairingMemory,
        pending_plans: PendingPlans,
        replies: AgentReplies,
        normalise_letter: Callable[..., dict[str, Any]],
        run_local_command: Callable[..., dict[str, Any]],
        run_town_plan: Callable[..., dict[str, Any]],
        town_state: Callable[[Any], dict[str, Any] | None],
    ) -> None:
        self.god = god
        self.pairing_memory = pairing_memory
        self.pending_plans = pending_plans
        self.replies = replies
        self.normalise_letter = normalise_letter
        self.run_local_command = run_local_command
        self.run_town_plan = run_town_plan
        self.town_state = town_state

    def run(
        self,
        user_text: str,
        *,
        sender: str,
        log: Any | None = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        emit = log.info if log is not None else (lambda message: None)
        if not self.god.configured:
            return self._not_configured()
        command_text = (user_text or "").strip()
        code = self.pairing_memory.resolve_code(sender, user_text)
        if not code:
            return self._unpaired_dispatch(sender, command_text, log)
        resumed = self._resume_pending(code, sender, command_text, log, deadline)
        if resumed is not None:
            return resumed
        command_text = self._shortcut_command(command_text)
        if command_text is None:
            return self.replies.rules_reply()
        return self._handle_normalised(code, sender, command_text, log, deadline, emit)

    def _not_configured(self) -> dict[str, Any]:
        return {
            "text": "SyndiNERD God is not configured. Set SYNDINERD_AGENT_URL and SYNDINERD_API_KEY on the agent.",
            "actions": [
                "Set SYNDINERD_AGENT_URL + SYNDINERD_API_KEY in the agent's environment.",
                "Then `join 0x…` and send a command like `status`.",
            ],
            "model": "syndinerd-god",
            "status": "not_configured",
        }

    def _resume_pending(
        self,
        code: str,
        sender: str,
        command_text: str,
        log: Any | None,
        deadline: float | None,
    ) -> dict[str, Any] | None:
        pending = self.pending_plans.get(sender)
        if pending is not None and resume_word(command_text):
            self.pending_plans.pop(sender)
            return self.run_town_plan(
                god=self.god,
                code=code,
                tree=pending["tree"],
                sender=sender,
                canonical_plan=str(pending.get("plan") or ""),
                log=log,
                deadline=deadline,
            )
        # any other message cancels a pending plan: the next wish starts fresh
        self.pending_plans.pop(sender)
        return None

    def _shortcut_command(self, command_text: str) -> str | None:
        # Zero-LLM shortcuts: the most common one-word commands never see the
        # normaliser. Returns None when the rules reply should be returned.
        if re.match(r"^\s*rules\s*[.!]?\s*$", command_text, re.IGNORECASE):
            return None
        if re.match(r"^\s*status\s*[.!]?\s*$", command_text, re.IGNORECASE):
            return "status"  # straight to the God proxy below
        return command_text

    def _handle_normalised(
        self,
        code: str,
        sender: str,
        command_text: str,
        log: Any | None,
        deadline: float | None,
        emit: Any,
    ) -> dict[str, Any]:
        ledger = self.pairing_memory.budget_ledger(sender)
        normalised = self._normalise(command_text, ledger, log, emit)
        if ledger is not None:
            self.pairing_memory.save_budget(sender, ledger)
        op = normalised.get("op")
        if op == "error" and normalised.get("error") == "prompt_too_long":
            return self._prompt_too_long(normalised)
        if op == "local":
            kind = str(normalised.get("kind") or "")
            if kind in _LOCAL_HANDLERS:
                return self.run_local_command(kind, sender, normalised.get("arg"), log)
        if op == "rules":
            return self.replies.rules_reply()
        if op == "god_command":
            command_text = str(normalised.get("command") or command_text)
        if op == "plan_town":
            return self._run_plan_town(
                normalised, command_text, code, sender, log, deadline, emit)
        return self._proxy_god_command(command_text, code, log, emit)

    def _normalise(
        self,
        command_text: str,
        ledger: dict[str, int] | None,
        log: Any | None,
        emit: Any,
    ) -> dict[str, Any]:
        try:
            return self.normalise_letter(command_text, token_budget=ledger, log=log)
        except Exception as exc:
            emit(f"warning: normalise failed: {type(exc).__name__}")
            return {"op": "chat"}

    def _prompt_too_long(self, normalised: dict[str, Any]) -> dict[str, Any]:
        return {
            "text": str(normalised.get("message") or "That message is too long."),
            "actions": ["Split the wish into a shorter message (under 200 words)."],
            "model": "syndinerd-agent",
            "status": "prompt_too_long",
        }

    def _run_plan_town(
        self,
        normalised: dict[str, Any],
        command_text: str,
        code: str,
        sender: str,
        log: Any | None,
        deadline: float | None,
        emit: Any,
    ) -> dict[str, Any]:
        meta = normalised.get("meta") or {}
        tree, plan, start_state = self._prepare_plan(
            normalised["tree"], str(normalised.get("plan") or ""), meta, code)
        emit(json.dumps({
            "event": "normalised",
            "wish": command_text,
            "intent": meta.get("intent") or "add",
            "plan": plan,
        }, ensure_ascii=False))
        result = self.run_town_plan(
            god=self.god,
            code=code,
            tree=tree,
            sender=sender,
            canonical_plan=plan,
            log=log,
            state=start_state,
            deadline=deadline,
        )
        return self._append_badge(result, normalised.get("telemetry"))

    def _prepare_plan(
        self,
        tree: dict[str, Any],
        plan: str,
        meta: dict[str, Any],
        code: str,
    ) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
        if (meta.get("intent") or "add") != "add":
            return tree, plan, None
        start_state = self.town_state(self.god.state(code))
        if start_state is None:
            return tree, plan, None
        shifted = shift_tree_for_additions(tree, self._placed_counts(start_state))
        return shifted, expr_to_string(shifted), start_state

    def _append_badge(self, result: dict[str, Any], telemetry: Any) -> dict[str, Any]:
        badge = self.replies.telemetry_badge(telemetry)
        if badge:
            result["text"] = str(result.get("text") or "").rstrip() + "\n\n" + badge
        return result

    def _placed_counts(self, state: dict[str, Any]) -> dict[str, int]:
        placed: dict[str, int] = {}
        for building in state.get("buildings") or []:
            kind = building.get("kind")
            if kind:
                placed[kind] = placed.get(kind, 0) + 1
        return placed

    def _unpaired_dispatch(
        self,
        sender: str,
        command_text: str,
        log: Any | None,
    ) -> dict[str, Any]:
        """Unpaired senders can still trigger join/self check/help via normaliser."""
        try:
            normalised = self.normalise_letter(command_text, token_budget=None, log=log)
        except Exception:
            normalised = {"op": "chat"}
        if normalised.get("op") == "local" and normalised.get("kind") in ("join", "self_check", "help"):
            return self.run_local_command(
                str(normalised["kind"]), sender, normalised.get("arg"), log)
        fallback = self.replies.ask_for_code()
        return {"text": fallback["text"], "plain": True, "status": fallback["status"]}

    def _proxy_god_command(
        self,
        command_text: str,
        code: str,
        log: Any | None,
        emit: Any,
    ) -> dict[str, Any]:
        try:
            res = self.god.command(code, command_text)
        except Exception as exc:
            emit(f"warning: God request failed: {type(exc).__name__}")
            return {
                "text": "The God server didn't answer. Try again in a moment.",
                "actions": ["Retry `status`.", "Check SYNDINERD_AGENT_URL is reachable."],
                "model": "syndinerd-god",
                "status": "god_unreachable",
            }
        if isinstance(res, dict) and res.get("error"):
            return self.replies.god_error_result(str(res.get("error")))
        reply = str((res or {}).get("reply") or "").strip() if isinstance(res, dict) else ""
        if not reply:
            reply = "The God was silent. Try `status`."
        return {
            "text": reply,
            "actions": ["Ask for `status`.", "Tell me what to build next."],
            "model": "syndinerd-god",
            "status": "completed",
        }
