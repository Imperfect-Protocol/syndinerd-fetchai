"""Core async query handler enforcing the <15s SLA guard and telemetry."""

import asyncio
import time
from typing import Any, Awaitable, Callable

from agent_runtime.agent_replies import AgentReplies
from agent_runtime.command_parser import LocalCommandParser
from agent_runtime.config import LOOP_MARGIN_SECONDS
from agent_runtime.conversation import ConversationHistory
from env_config import float_env
from llm_client import resolve_llm_config


class UserQueryHandler:
    def __init__(
        self,
        *,
        history: ConversationHistory,
        parser: LocalCommandParser,
        replies: AgentReplies,
        track_shipmas_user: Callable[..., None],
        run_specialist_task: Callable[..., Awaitable[dict]],
        self_check_timeout: float,
    ) -> None:
        self.history = history
        self.parser = parser
        self.replies = replies
        self.track_shipmas_user = track_shipmas_user
        self.run_specialist_task = run_specialist_task
        self.self_check_timeout = self_check_timeout

    async def handle(
        self,
        user_text: str,
        *,
        sender: str = "local-tester",
        sla_seconds: float | None = None,
        worker: Callable[[str], Awaitable[dict]] | None = None,
        track_usage: bool = True,
        log: Any | None = None,
    ) -> str:
        request_started = time.monotonic()  # the request's entry timestamp
        clean_text = (user_text or "").strip()
        if not clean_text:
            return ""
        emit = log.info if log is not None else (lambda message: None)
        local = self.parser.match_local_command(
            self.parser.strip_handle_prefix(clean_text))
        self._track_usage(track_usage, local, sender, log)
        deadline = (
            float_env("AGENT_SLA_SECONDS", 15.0)
            if sla_seconds is None else sla_seconds
        )
        wait_seconds = self._wait_seconds(deadline, local)
        started = time.perf_counter()
        cfg = resolve_llm_config()
        history = self.history.get(sender)
        try:
            result = await self._run(clean_text, worker, sender, log, history,
                                     request_started, deadline, wait_seconds)
            return self._format_result(result, clean_text, sender, cfg)
        except asyncio.TimeoutError:
            return self._timeout_reply(started, deadline, emit)
        except Exception as exc:
            return self._error_reply(started, exc, emit)

    def _track_usage(
        self,
        track_usage: bool,
        local: tuple[str, str | None] | None,
        sender: str,
        log: Any | None,
    ) -> None:
        # `self check` must not leave the agent: skip the usage ping too.
        if track_usage and not (local and local[0] == "self_check"):
            self.track_shipmas_user(sender, log=log)

    def _wait_seconds(
        self,
        deadline: float,
        local: tuple[str, str | None] | None,
    ) -> float:
        # A service self check has its own hard probe timeout; let it finish
        # and return structured "service unavailable" instead of the SLA race.
        probe_target = bool(
            local and local[0] == "self_check" and local[1] in ("nebius", "app"))
        extra = self.self_check_timeout + 1.0 if probe_target else 0.0
        return deadline + extra

    async def _run(
        self,
        clean_text: str,
        worker: Callable[[str], Awaitable[dict]] | None,
        sender: str,
        log: Any | None,
        history: list[dict[str, str]],
        request_started: float,
        deadline: float,
        wait_seconds: float,
    ) -> dict:
        if worker is not None:
            return await asyncio.wait_for(worker(clean_text), timeout=wait_seconds)
        return await asyncio.wait_for(
            self.run_specialist_task(
                clean_text,
                history=history,
                sender=sender,
                log=log,
                deadline=request_started + deadline - LOOP_MARGIN_SECONDS,
            ),
            timeout=wait_seconds,
        )

    def _format_result(
        self,
        result: dict,
        clean_text: str,
        sender: str,
        cfg: dict[str, str],
    ) -> str:
        reply_summary = str(result.get("text", "")).strip()
        status = str(result.get("status", "completed"))
        # Kitana-readable local replies: plain human sentence, no scaffolding.
        if result.get("plain"):
            self.history.append(sender, clean_text, reply_summary)
            return reply_summary
        title = "SyndiNERD God" if status == "completed" else "SyndiNERD Agent"
        actions = result.get("actions") or ["Ask for `status`.", "Tell me what to build next."]
        model = str(result.get("model", cfg["model_id"] or "syndinerd-god"))
        self.history.append(sender, clean_text, reply_summary)
        return self.replies.format_structured_reply(
            title=title,
            summary=reply_summary,
            actions=[str(action) for action in actions],
            model=model,
            latency_ms=int(result.get("latency_ms", 0)),
            status=status,
        )

    def _timeout_reply(self, started: float, deadline: float, emit: Any) -> str:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        emit(f"warning: SLA timeout after {elapsed_ms} ms (deadline={deadline:.1f}s)")
        return self.replies.format_structured_reply(
            title="Fast Fallback (SLA Guard Triggered)",
            summary=(
                "The God request exceeded the agent's reply deadline, "
                "so I returned early instead of hanging."
            ),
            actions=[
                "Retry with `status`.",
                "Send a single build/advance command.",
            ],
            model="syndinerd-god",
            latency_ms=elapsed_ms,
            status="fallback_timeout",
        )

    def _error_reply(self, started: float, exc: Exception, emit: Any) -> str:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        emit(f"warning: specialist task failed after {elapsed_ms} ms: {type(exc).__name__}: {exc}")
        return self.replies.format_structured_reply(
            title="Temporary Tool Error",
            summary=f"Could not complete that request right now ({type(exc).__name__}).",
            actions=["Try again in a few seconds with a concrete command like `status`."],
            model="syndinerd-god",
            latency_ms=elapsed_ms,
            status="fallback_error",
        )
