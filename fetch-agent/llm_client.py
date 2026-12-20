"""LLM client facade (Nebius Token Factory / OpenAI-compatible).

Uses Nebius Token Factory when NEBIUS_API_KEY is set, or falls back to
OPENAI_API_KEY / OPENAI_MODEL for Fetch-only builders. Never hardcodes
retired Nebius models and enforces a hard HTTP timeout.
"""

from typing import Any

from env_config import float_env
from llm.chat_client import ChatClient
from llm.config import (
    DEFAULT_NEBIUS_BASE_URL,
    DEFAULT_OPENAI_BASE_URL,
    DEFAULT_OPENAI_MODEL,
    DEFAULT_SYSTEM_PROMPT,
    _PLACEHOLDERS,
    LlmConfigResolver,
)
from llm.telemetry import is_reasoning_model, telemetry_from_response

_RESOLVER = LlmConfigResolver()
_CLIENT = ChatClient(_RESOLVER)


def _clean_env(name: str, default: str = "") -> str:
    return _RESOLVER.clean_env(name, default)


def _float_env(name: str, default: float) -> float:
    return float_env(name, default)


def resolve_llm_config() -> dict[str, str]:
    return _RESOLVER.resolve()


def resolve_nebius_config() -> dict[str, str]:
    """Backward-compatible alias for resolve_llm_config()."""
    return resolve_llm_config()


def _is_reasoning_model(model_id: str) -> bool:
    return is_reasoning_model(model_id)


def complete_sync(
    user_text: str,
    *,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    history: list[dict[str, str]] | None = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Run a chat completion and return text + telemetry."""
    return _CLIENT.complete_sync(
        user_text,
        system_prompt=system_prompt,
        history=history,
        timeout_seconds=timeout_seconds,
    )
