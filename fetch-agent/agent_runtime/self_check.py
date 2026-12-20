"""Health probes for `self check`, `self check nebius` and `self check app`."""

import time
from datetime import datetime, timezone
from typing import Any, Callable

from agent_runtime.command_parser import LocalCommandParser
from agent_runtime.thread_probe import ThreadProbe
from llm_client import resolve_llm_config
from pairing import PairingStore


class SelfCheckService:
    def __init__(
        self,
        *,
        god: Any,
        pairings: PairingStore,
        pending_plans: dict[str, Any],
        complete_sync: Callable[..., dict[str, Any]],
        timeout_seconds: float,
        started_monotonic: float,
        probe: ThreadProbe | None = None,
        parser: LocalCommandParser | None = None,
    ) -> None:
        self.god = god
        self.pairings = pairings
        self.pending_plans = pending_plans
        self.complete_sync = complete_sync
        self.timeout_seconds = timeout_seconds
        self.started_monotonic = started_monotonic
        self.probe = probe or ThreadProbe()
        self.parser = parser or LocalCommandParser()

    def run(
        self,
        sender: str,
        service: str | None = None,
        log: Any | None = None,
    ) -> dict[str, Any]:
        target = (service or "").strip().lower() or None
        if target is not None and target not in ("nebius", "app"):
            return self._unknown_target(target)
        lines = self._health_lines(sender, target)
        status = "ok"
        if target == "nebius":
            ok, detail = self._probe_nebius()
            lines.append(f"- nebius: {detail}")
            status = self._status_for(ok)
        elif target == "app":
            ok, detail = self._probe_app(sender)
            lines.append(f"- app: {detail}")
            status = self._status_for(ok)
        return {
            "text": "\n".join(lines),
            "actions": self._actions(target),
            "model": "syndinerd-agent",
            "status": status,
        }

    def _unknown_target(self, target: str) -> dict[str, Any]:
        return {
            "text": (
                f"Unknown self check target `{target}`. "
                "Use `self check`, `self check nebius` or `self check app`."
            ),
            "actions": ["`self check` for the local-only health probe."],
            "model": "syndinerd-agent",
            "status": "ok",
        }

    def _health_lines(self, sender: str, target: str | None) -> list[str]:
        uptime = max(0, int(time.monotonic() - self.started_monotonic))
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return [
            self._headline(target),
            "",
            f"- time: {stamp}",
            f"- uptime: {uptime}s",
            f"- god: {'configured' if self.god.configured else 'not configured'}",
            f"- llm: {self._llm_detail()}",
            f"- pairing: {self._pairing_detail(sender)}",
            f"- pending plan: {'yes' if sender in self.pending_plans else 'no'}",
        ]

    def _headline(self, target: str | None) -> str:
        if target is None:
            return (
                "**Agent is alive and kicking** — self check passed "
                "(answered locally, no God or LLM call)."
            )
        return f"**Agent is alive and kicking** — self check passed; probing {target}."

    def _llm_detail(self) -> str:
        cfg = resolve_llm_config()
        if cfg.get("api_key") and cfg.get("model_id"):
            return f"configured ({cfg.get('model_id')})"
        return "not configured"

    def _pairing_detail(self, sender: str) -> str:
        binding = self.pairings.get(sender)
        if not binding:
            return "not paired"
        code = self.parser.abbreviate_code(binding.code)
        return f"paired with {binding.town_name} (day {binding.day}, code {code})"

    def _status_for(self, ok: bool | None) -> str:
        if ok is None:
            return "not_configured"
        if not ok:
            return "service_unavailable"
        return "ok"

    def _actions(self, target: str | None) -> list[str]:
        if target:
            return ["`self check` for the local-only health probe."]
        return ["`whoami` to see your pairing.", "`status` to ask the God for the ledger."]

    def _unavailable_detail(self, error: str | None) -> str:
        text = (error or "").lower()
        if error == "timeout" or "timed out" in text or "timeout" in text:
            return (
                f"**service unavailable** — timed out after "
                f"{self.timeout_seconds:g}s"
            )
        return f"**service unavailable** — {(error or 'unreachable')[:160]}"

    def _probe_nebius(self) -> tuple[bool | None, str]:
        """Ask Nebius to say hello. Returns (ok, detail); ok=None = not configured."""
        cfg = resolve_llm_config()
        if not (cfg.get("api_key") and cfg.get("model_id")):
            return None, "not configured"
        value, elapsed, error = self.probe.run(
            lambda: self.complete_sync(
                "Say hello in one short sentence.",
                timeout_seconds=self.timeout_seconds,
            ),
            self.timeout_seconds,
        )
        if error:
            return False, self._unavailable_detail(error)
        result = value or {}
        reply = " ".join(str(result.get("text") or "").split())[:120]
        model = str(result.get("model") or cfg.get("model_id") or "")
        ms = max(1, int(elapsed * 1000))
        return True, f'ok — replied "{reply}" ({model}, {ms} ms)'

    def _probe_app(self, sender: str) -> tuple[bool | None, str]:
        """GET the app's agent door. Returns (ok, detail); ok=None = not configured."""
        if not self.god.configured:
            return None, "not configured"
        binding = self.pairings.get(sender)
        code = binding.code if binding else None
        value, elapsed, error = self.probe.run(
            lambda: self.god.ping(code, timeout=self.timeout_seconds),
            self.timeout_seconds,
        )
        if error:
            return False, self._unavailable_detail(error)
        result = value or {}
        if result.get("ok"):
            ms = int(result.get("latency_ms") or max(1, int(elapsed * 1000)))
            return True, f"ok — HTTP {result.get('status')} in {ms} ms"
        status = result.get("status")
        if status is not None:
            return False, f"**service unavailable** — HTTP {status}"
        return False, self._unavailable_detail(str(result.get("error") or "unreachable"))
