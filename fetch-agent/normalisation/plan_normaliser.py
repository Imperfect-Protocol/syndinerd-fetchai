"""Orchestrate quick parse, prompt guard, LLM call and repair retry."""

import re
from typing import Any, Callable

from env_config import float_env
from llm_client import resolve_llm_config
from normalisation.plan_parser import PlanExpressionParser
from normalisation.plan_serializer import PlanSerializer
from normalisation.prompts import MAX_PROMPT_WORDS
from normalisation.quick_plan import QuickPlanParser
from normalisation.special_forms import _ADD_MARK_RE, special_form
from normalisation.transcript import TranscriptExtractor
from town.plan_tree import has_actions, validate_plan_tree


class PlanNormaliser:
    def __init__(self) -> None:
        self._transcript = TranscriptExtractor()
        self._quick = QuickPlanParser()
        self._serializer = PlanSerializer()

    def normalise(
        self,
        user_text: str,
        *,
        timeout_seconds: float | None = None,
        token_budget: dict[str, int] | None = None,
        log: Any | None = None,
        llm_call: Callable[..., tuple[str, int, Any]] | None = None,
    ) -> dict[str, Any]:
        """Return a plan dict, chat dict or structured error dict."""
        if llm_call is None:
            from normalisation.llm_call import PlanLlmCaller
            llm_call = PlanLlmCaller().call
        raw = self._transcript.latest_message_text((user_text or "").strip())
        if not raw:
            return {"op": "chat"}
        quick = self._quick_result(raw)
        if quick is not None:
            return quick
        guard = self._guard(raw, token_budget)
        if guard is not None:
            return guard
        timeout = self._timeout(timeout_seconds)
        return self._attempt_loop(raw, timeout, token_budget, log, llm_call)

    def _quick_result(self, raw: str) -> dict[str, Any] | None:
        quick = self._quick.parse(raw)
        if quick is None:
            return None
        expression, quick_intent = quick
        try:
            tree = validate_plan_tree(self._parse(expression))
        except Exception:
            tree = None
        if tree is None or not has_actions(tree):
            return None
        return {
            "op": "plan_town",
            "plan": self._serializer.to_expression(tree),
            "tree": tree,
            "meta": {
                "raw_length": len(raw),
                "intent": quick_intent,
                "parser": "deterministic",
            },
            "telemetry": None,
        }

    def _parse(self, expression: str) -> dict[str, Any]:
        return PlanExpressionParser().parse(expression)

    def _guard(
        self,
        raw: str,
        token_budget: dict[str, int] | None,
    ) -> dict[str, Any] | None:
        return (
            self._word_guard(raw)
            or self._budget_guard(token_budget)
            or self._config_guard()
        )

    def _word_guard(self, raw: str) -> dict[str, Any] | None:
        word_count = len(raw.split())
        if word_count <= MAX_PROMPT_WORDS:
            return None
        return {
            "op": "error",
            "error": "prompt_too_long",
            "message": (
                f"That message is {word_count} words — I read wishes up to "
                f"{MAX_PROMPT_WORDS} words. Split it and send the first part."
            ),
        }

    def _budget_guard(self, token_budget: dict[str, int] | None) -> dict[str, Any] | None:
        if token_budget is None or token_budget.get("remaining", 0) > 0:
            return None
        return {
            "op": "error",
            "error": "token_budget_exhausted",
            "message": (
                "This pairing has spent its LLM token budget. Send `leave` "
                "and `join 0x…` again to start a fresh one."
            ),
        }

    def _config_guard(self) -> dict[str, Any] | None:
        cfg = resolve_llm_config()
        if cfg["api_key"] and cfg["model_id"]:
            return None
        return {
            "op": "error",
            "error": "llm_not_configured",
            "message": (
                "LLM normalisation is not configured. Set NEBIUS_API_KEY + "
                "NEBIUS_MODEL_ID (or OPENAI_API_KEY) so I can understand your letter."
            ),
        }

    def _timeout(self, timeout_seconds: float | None) -> float:
        if timeout_seconds is not None:
            return timeout_seconds
        return min(float_env("LLM_TIMEOUT_SECONDS", 12.0), 10.0)

    def _attempt_loop(
        self,
        raw: str,
        timeout: float,
        token_budget: dict[str, int] | None,
        log: Any | None,
        llm_call: Callable[..., tuple[str, int, Any]] | None,
    ) -> dict[str, Any]:
        last_error = "unknown parse error"
        for attempt in range(2):  # initial + one repair retry
            try:
                return self._attempt(
                    raw, timeout, token_budget, log, llm_call, attempt, last_error)
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if log is not None:
                    log.debug(f"Town normalise attempt {attempt + 1} failed: {last_error}")
        return self._failed_result()

    def _failed_result(self) -> dict[str, Any]:
        return {
            "op": "error",
            "error": "normalise_failed",
            "message": (
                "I couldn't understand that as a town plan. Please rephrase it as a "
                "simple list of buildings (for example: 10 houses, 1 market, "
                "2 yards, 3 boats, 1 church)."
            ),
        }

    def _attempt(
        self,
        raw: str,
        timeout: float,
        token_budget: dict[str, int] | None,
        log: Any | None,
        llm_call: Callable[..., tuple[str, int, Any]] | None,
        attempt: int,
        last_error: str,
    ) -> dict[str, Any]:
        repair_error = None if attempt == 0 else last_error
        if log is not None:
            log.debug(f"Town normalise LLM prompt (attempt {attempt + 1}): user={raw}")
        content, used_tokens, telemetry = llm_call(
            raw, timeout_seconds=timeout, repair_error=repair_error)
        if log is not None:
            log.debug(f"Town normalise LLM output (attempt {attempt + 1}): {content}")
        if token_budget is not None:
            token_budget["remaining"] = token_budget.get("remaining", 0) - used_tokens
        return self._parse_llm_output(raw, content, telemetry)

    def _parse_llm_output(
        self,
        raw: str,
        content: str,
        telemetry: Any,
    ) -> dict[str, Any]:
        expression = strip_fences(content)
        if expression.lower() == "nothing":
            return {"op": "chat"}
        special = special_form(expression)
        if special is not None:
            if telemetry:
                special["telemetry"] = telemetry
            return special
        intent, expression = self._intent(raw, expression)
        tree = validate_plan_tree(self._parse(expression))
        if not has_actions(tree):
            return {"op": "chat"}
        return {
            "op": "plan_town",
            "plan": self._serializer.to_expression(tree),
            "tree": tree,
            "meta": {"raw_length": len(raw), "intent": intent},
            "telemetry": telemetry,
        }

    def _intent(self, raw: str, expression: str) -> tuple[str, str]:
        intent = "add"
        prefix = re.match(r"\s*(add|total)\b", expression, re.IGNORECASE)
        if prefix:
            intent = prefix.group(1).lower()
            expression = expression[prefix.end():].lstrip()
        elif _ADD_MARK_RE.search(raw):
            intent = "add"
        return intent, expression


def strip_fences(text: str) -> str:
    clean = (text or "").strip()
    # some models wrap the expression in code fences or reasoning blocks
    clean = re.sub(r"^```[a-z]*\s*|\s*```$", "", clean).strip()
    open_tag = chr(60) + "think" + chr(62)
    close_tag = chr(60) + "/think" + chr(62)
    clean = re.sub(open_tag + ".*?" + close_tag, "", clean, flags=re.DOTALL).strip()
    return clean
