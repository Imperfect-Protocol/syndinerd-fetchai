"""LLM HTTP call for the plan normaliser (OpenAI-compatible chat)."""

import json
import time
import urllib.error
import urllib.request
from typing import Any

from llm_client import resolve_llm_config, telemetry_from_response
from normalisation.prompts import REPAIR_PROMPT, SYSTEM_PROMPT


class PlanLlmCaller:
    def call(
        self,
        user_text: str,
        *,
        timeout_seconds: float,
        repair_error: str | None = None,
    ) -> tuple[str, int, dict[str, Any]]:
        cfg = resolve_llm_config()
        if not cfg["api_key"] or not cfg["model_id"]:
            raise RuntimeError("llm_not_configured")
        system = self._system_prompt(repair_error)
        body = self._body(cfg["model_id"], system, user_text)
        req = self._request(cfg, body)
        api_started = time.perf_counter()
        raw = self._send(req, timeout_seconds)
        # latency around the actual API call only (not queue/parse overhead)
        latency_ms = max(1, int((time.perf_counter() - api_started) * 1000))
        data = json.loads(raw)
        content = self._content(data)
        usage = data.get("usage") or {}
        telemetry = telemetry_from_response(data, cfg["model_id"], latency_ms)
        return content, int(usage.get("total_tokens") or 0), telemetry

    def _system_prompt(self, repair_error: str | None) -> str:
        if not repair_error:
            return SYSTEM_PROMPT
        return SYSTEM_PROMPT + "\n\n" + REPAIR_PROMPT.format(error=repair_error[:300])

    def _body(self, model_id: str, system: str, user_text: str) -> dict[str, Any]:
        return {
            "model": model_id,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_text},
            ],
            "temperature": 0,
            "max_tokens": 5000,  # generous for reasoning models
        }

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

    def _send(self, req: urllib.request.Request, timeout_seconds: float) -> str:
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                return resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body_text = ""
            try:
                body_text = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise RuntimeError(f"http_{exc.code}: {body_text[:200]}") from exc

    def _content(self, data: dict[str, Any]) -> str:
        choices = data.get("choices") or []
        if not choices:
            return ""
        return ((choices[0].get("message") or {}).get("content") or "").strip()
