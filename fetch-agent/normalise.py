"""Normalise free-form player letters into a plan expression via LLM.

Facade kept for the stable top-level import surface: the implementation
lives in the `normalisation` package. `_llm_text_call` stays patchable here.
"""

from typing import Any

from normalisation.llm_call import PlanLlmCaller
from normalisation.plan_normaliser import PlanNormaliser, strip_fences
from normalisation.plan_parser import (
    PlanExpressionParser,
    _TOKEN_RE,
    _norm_space,
)
from normalisation.plan_renderer import PlanRenderer
from normalisation.plan_serializer import PlanSerializer
from normalisation.prompts import (
    KINDS,
    MAX_PROMPT_WORDS,
    REPAIR_PROMPT,
    SYSTEM_PROMPT,
    _COMBINATOR_NODES,
)
from normalisation.quick_plan import (
    _QUICK_DAY_COUNT_WORDS,
    _QUICK_DAY_FILLERS,
    _QUICK_DAY_RE,
    _QUICK_DAY_VERBS,
    _QUICK_NUMBERS,
    _QUICK_POLITE,
    _QUICK_SYNONYMS,
    _QUICK_TOTAL_MARKERS,
    QuickPlanParser,
)
from normalisation.special_forms import (
    _ADD_MARK_RE,
    _JOIN_FORM_RE,
    _LOCAL_FORM_RES,
    special_form as _special_form,
)
from normalisation.transcript import (
    _COLLAB_MARKER_RE,
    _COLLAB_SPEAKER_RE,
    _COLLAB_TRAILER_RE,
    TranscriptExtractor,
)
from town.plan_tree import (
    has_actions as _has_actions,
    shift_tree_for_additions,
    validate_plan_tree,
)

_QUICK = QuickPlanParser()
_TRANSCRIPT = TranscriptExtractor()
_SERIALIZER = PlanSerializer()
_RENDERER = PlanRenderer()
_NORMALISER = PlanNormaliser()
_LLM_CALLER = PlanLlmCaller()


def _quick_fragment(fragment: str) -> str | None:
    """One wish fragment -> 'build_kind [times N]' | 'next_day [times N]'."""
    return _QUICK.fragment(fragment)


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text or "")


def deterministic_expression(user_text: str) -> tuple[str, str] | None:
    """Quick-parse a simple wish into (expression, intent) with no LLM."""
    return _QUICK.parse(user_text)


def latest_message_text(user_text: str) -> str:
    """Return only the latest message from a collaboration transcript."""
    return _TRANSCRIPT.latest_message_text(user_text)


def parse_plan_expression(text: str) -> dict[str, Any]:
    """Parse a plan expression string into an AST."""
    return PlanExpressionParser().parse(text)


def expr_to_string(tree: dict[str, Any]) -> str:
    """Canonical serialisation: deterministic, same tree -> same string."""
    return _SERIALIZER.to_expression(tree)


def render_plan(node: dict[str, Any]) -> str:
    """Human-readable plan with ordered lines and braced alternatives."""
    return _RENDERER.render(node)


def _strip_fences(text: str) -> str:
    return strip_fences(text)


def _llm_text_call(
    user_text: str,
    *,
    timeout_seconds: float,
    repair_error: str | None = None,
) -> tuple[str, int, dict[str, Any]]:
    return _LLM_CALLER.call(
        user_text, timeout_seconds=timeout_seconds, repair_error=repair_error)


def normalise_letter(
    user_text: str,
    *,
    timeout_seconds: float | None = None,
    token_budget: dict[str, int] | None = None,
    log: Any | None = None,
) -> dict[str, Any]:
    """Return a plan dict, chat dict or a structured error dict."""
    return _NORMALISER.normalise(
        user_text,
        timeout_seconds=timeout_seconds,
        token_budget=token_budget,
        log=log,
        llm_call=_llm_text_call,
    )
