"""Real runtime telemetry extracted from a live completion response."""

from typing import Any


def is_reasoning_model(model_id: str) -> bool:
    return model_id.lower().startswith(("o1", "o3", "o4", "gpt-5"))


def telemetry_from_response(
    data: dict[str, Any],
    model_fallback: str,
    latency_ms: int,
) -> dict[str, Any]:
    """Never estimated or fabricated; tokens_per_sec only with completion tokens."""
    usage = data.get("usage") if isinstance(data, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    model = str(
        (data.get("model") if isinstance(data, dict) else "") or model_fallback or ""
    ).strip()
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    telemetry: dict[str, Any] = {
        "model": model,
        "latency_ms": max(1, int(latency_ms)),
        "prompt_tokens": int(prompt_tokens) if isinstance(prompt_tokens, (int, float)) else 0,
        "completion_tokens": (
            int(completion_tokens) if isinstance(completion_tokens, (int, float)) else 0
        ),
    }
    if telemetry["completion_tokens"] > 0:
        telemetry["tokens_per_sec"] = round(
            telemetry["completion_tokens"] / (telemetry["latency_ms"] / 1000.0), 1)
    return telemetry
