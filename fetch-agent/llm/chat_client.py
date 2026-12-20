"""OpenAI-compatible chat completion client (Nebius Token Factory/OpenAI)."""

import json
import time
import urllib.error
import urllib.request
from typing import Any

from env_config import float_env
from llm.config import DEFAULT_SYSTEM_PROMPT, LlmConfigResolver
from llm.telemetry import is_reasoning_model, telemetry_from_response


class ChatClient:
    def __init__(self, resolver: LlmConfigResolver | None = None) -> None:
        self._resolver = resolver or LlmConfigResolver()

    def complete_sync(
        self,
        user_text: str,
        *,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        history: list[dict[str, str]] | None = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Run a chat completion and return text + telemetry."""
        started = time.perf_counter()
        cfg = self._resolver.resolve()
        timeout = (
            timeout_seconds if timeout_seconds is not None
            else float_env("LLM_TIMEOUT_SECONDS", 12.0)
        )
        clean_prompt = (user_text or "").strip()
        if not cfg["api_key"] or not cfg["model_id"]:
            return self._stub_result(cfg, clean_prompt, started)
        return self._live_result(cfg, system_prompt, history, clean_prompt, timeout)

    def _live_result(
        self,
        cfg: dict[str, str],
        system_prompt: str,
        history: list[dict[str, str]] | None,
        clean_prompt: str,
        timeout: float,
    ) -> dict[str, Any]:
        messages = self._messages(system_prompt, history, clean_prompt or "hello")
        req = self._request(cfg, self._body(cfg, messages))
        api_started = time.perf_counter()
        raw = self._send(req, timeout, cfg["provider"])
        # latency around the actual API call only (not queue/parse overhead)
        latency_ms = max(1, int((time.perf_counter() - api_started) * 1000))
        data = json.loads(raw)
        content = self._content(data)
        telemetry = telemetry_from_response(data, cfg["model_id"], latency_ms)
        return {
            "text": content or "Done. Reply with a follow-up task if you need another step.",
            "model": telemetry["model"],
            "provider": cfg["provider"],
            "latency_ms": latency_ms,
            "telemetry": telemetry,
        }

    def _stub_result(
        self,
        cfg: dict[str, str],
        clean_prompt: str,
        started: float,
    ) -> dict[str, Any]:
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

    def _messages(
        self,
        system_prompt: str,
        history: list[dict[str, str]] | None,
        prompt: str,
    ) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": prompt})
        return messages

    def _body(self, cfg: dict[str, str], messages: list[dict[str, str]]) -> dict[str, Any]:
        body: dict[str, Any] = {"model": cfg["model_id"], "messages": messages}
        if cfg["provider"] == "openai" and is_reasoning_model(cfg["model_id"]):
            body["max_completion_tokens"] = 320
        else:
            body["temperature"] = 0.2
            body["max_tokens"] = 320
        return body

    def _request(self, cfg: dict[str, str], body: dict[str, Any]) -> urllib.request.Request:
        return urllib.request.Request(
            f'{cfg["base_url"]}/chat/completions',
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f'Bearer {cfg["api_key"]}',
            },
            method="POST",
        )

    def _send(self, req: urllib.request.Request, timeout: float, provider: str) -> str:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            raise RuntimeError(f"LLM HTTP {exc.code} ({provider}): {err_body}") from exc

    def _content(self, data: dict[str, Any]) -> str:
        choices = data.get("choices") or []
        if not choices:
            return ""
        return ((choices[0].get("message") or {}).get("content") or "").strip()
