"""
Nebius Token Factory / OpenAI-compatible client for the Fetch.ai starter.
Uses Nebius Token Factory when NEBIUS_API_KEY is set, or falls back to
OPENAI_API_KEY / OPENAI_MODEL for Fetch-only builders. Never hardcodes retired
Nebius models and enforces a hard HTTP timeout.
"""


import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

DEFAULT_NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_SYSTEM_PROMPT = (
    "You are a fast, specialized Agentverse agent on ASI:One. "
    "Complete the user's request with concrete steps or structured output in under 120 words."
)

_PLACEHOLDERS = {
    "your-nebius-api-key",
    "your-active-nebius-model-id",
    "your-openai-api-key",
}


def _clean_env(name: str, default: str = "") -> str:
    val = os.getenv(name, "").strip()
    if not val or val in _PLACEHOLDERS:
        return default
    return val


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def resolve_llm_config() -> dict[str, str]:
    nebius_key = _clean_env("NEBIUS_API_KEY")
    openai_key = _clean_env("OPENAI_API_KEY")

    if nebius_key:
        base_url = _clean_env("NEBIUS_BASE_URL", DEFAULT_NEBIUS_BASE_URL).rstrip("/")
        model_id = _clean_env("NEBIUS_MODEL_ID") or _clean_env("NEBIUS_MODEL")
        return {
            "provider": "nebius-token-factory",
            "api_key": nebius_key,
            "base_url": base_url,
            "model_id": model_id,
        }

    if openai_key:
        base_url = _clean_env("OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL).rstrip("/")
        model_id = _clean_env("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
        return {
            "provider": "openai",
            "api_key": openai_key,
            "base_url": base_url,
            "model_id": model_id,
        }

    return {
        "provider": "local-stub",
        "api_key": "",
        "base_url": DEFAULT_NEBIUS_BASE_URL,
        "model_id": _clean_env("NEBIUS_MODEL_ID") or _clean_env("NEBIUS_MODEL") or _clean_env("OPENAI_MODEL"),
    }


def resolve_nebius_config() -> dict[str, str]:
    """Backward-compatible alias for resolve_llm_config()."""
    return resolve_llm_config()


def _is_reasoning_model(model_id: str) -> bool:
    lower = model_id.lower()
    return lower.startswith(("o1", "o3", "o4", "gpt-5"))


def telemetry_from_response(data: dict[str, Any], model_fallback: str, latency_ms: int) -> dict[str, Any]:
    """Real runtime telemetry from a live completion response only — never
    estimated or fabricated. `tokens_per_sec` is present only when the
    response reported completion tokens."""
    usage = data.get("usage") if isinstance(data, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    model = str((data.get("model") if isinstance(data, dict) else "") or model_fallback or "").strip()
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    telemetry: dict[str, Any] = {
        "model": model,
        "latency_ms": max(1, int(latency_ms)),
        "prompt_tokens": int(prompt_tokens) if isinstance(prompt_tokens, (int, float)) else 0,
        "completion_tokens": int(completion_tokens) if isinstance(completion_tokens, (int, float)) else 0,
    }
    if telemetry["completion_tokens"] > 0:
        telemetry["tokens_per_sec"] = round(
            telemetry["completion_tokens"] / (telemetry["latency_ms"] / 1000.0), 1)
    return telemetry


def complete_sync(
    user_text: str,
    *,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    history: list[dict[str, str]] | None = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Run a chat completion against Nebius Token Factory or OpenAI and return text + telemetry."""
    started = time.perf_counter()
    cfg = resolve_llm_config()
    timeout = timeout_seconds if timeout_seconds is not None else _float_env("LLM_TIMEOUT_SECONDS", 12.0)
    clean_prompt = (user_text or "").strip()

    if not cfg["api_key"] or not cfg["model_id"]:
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        return {
            "text": (
                f'Stub reply for "{clean_prompt or "hello"}". '
                "Set NEBIUS_API_KEY + NEBIUS_MODEL_ID (or OPENAI_API_KEY) in .env to run live inference."
            ),
            "model": cfg["model_id"] or "unconfigured (set NEBIUS_MODEL_ID or OPENAI_API_KEY)",
            "provider": "local-stub",
            "latency_ms": latency_ms,
        }

    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": clean_prompt or "hello"})

    body: dict[str, Any] = {
        "model": cfg["model_id"],
        "messages": messages,
    }
    if cfg["provider"] == "openai" and _is_reasoning_model(cfg["model_id"]):
        body["max_completion_tokens"] = 320
    else:
        body["temperature"] = 0.2
        body["max_tokens"] = 320

    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f'{cfg["base_url"]}/chat/completions',
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f'Bearer {cfg["api_key"]}',
        },
        method="POST",
    )

    api_started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        raise RuntimeError(f"LLM HTTP {exc.code} ({cfg['provider']}): {err_body}") from exc
    # latency around the actual API call only (not queue/parse overhead)
    latency_ms = max(1, int((time.perf_counter() - api_started) * 1000))
    data = json.loads(raw)
    choices = data.get("choices") or []
    content = ""
    if choices:
        content = ((choices[0].get("message") or {}).get("content") or "").strip()
    telemetry = telemetry_from_response(data, cfg["model_id"], latency_ms)

    return {
        "text": content or "Done. Reply with a follow-up task if you need another step.",
        "model": telemetry["model"],
        "provider": cfg["provider"],
        "latency_ms": latency_ms,
        "telemetry": telemetry,
    }
