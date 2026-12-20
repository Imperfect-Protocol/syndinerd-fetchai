"""
Merry Shipmas Fetch.ai uAgents / Agentverse Starter.

Features:
- Immediate ChatAcknowledgement on every inbound ChatMessage
- Non-blocking Merry Shipmas telemetry via fetch_users_ping.track_shipmas_user(sender)
  (only on non-empty user text messages, never on empty session control frames)
- Hard 15-second SLA guard (asyncio.wait_for) with clean structured fallback
- Bounded in-memory per-sender town-code memory (no economy state)
- Proxies commands to the SyndiNERD God HTTP API (deterministic economy lives server-side)

This module is the stable composition root and import facade: implementation
lives in the `agent_runtime` package. Module globals kept here (GOD,
SELF_CHECK_TIMEOUT_SECONDS, normalise_letter, run_plan, complete_sync, PAIRINGS,
_pending_plans) are resolved at call time so tests can patch them.
"""

import sys
import time
from typing import Any, Awaitable, Callable, Sequence

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

import answer
from agent_runtime.agent_replies import AgentReplies
from agent_runtime.cli import CliApplication
from agent_runtime.command_parser import LocalCommandParser
from agent_runtime.config import (
    LOOP_MARGIN_SECONDS,
    SELF_CHECK_TIMEOUT_SECONDS as _DEFAULT_SELF_CHECK_TIMEOUT,
    _PLACEHOLDER_SEEDS,
    is_placeholder_seed as _is_placeholder_seed,
)
from agent_runtime.conversation import ConversationHistory
from agent_runtime.god_task import GodTaskRunner
from agent_runtime.local_handler import LocalCommandHandler
from agent_runtime.pairing_memory import (
    PairingMemory,
    pairing_key as _pairing_key_impl,
)
from agent_runtime.pending_plans import (
    PendingPlans,
    _MAX_PENDING_PLANS,
    _RESUME_WORDS,
    plan_key as _plan_key_impl,
    resume_word as _resume_word_impl,
)
from agent_runtime.query_handler import UserQueryHandler
from agent_runtime.self_check import SelfCheckService
from agent_runtime.specialist_router import SpecialistRouter
from agent_runtime.thread_probe import ThreadProbe
from agent_runtime.town_plan_runner import TownPlanRunner
from agent_runtime.uagent_factory import UAgentFactory
from env_config import float_env as _float_env
from env_config import int_env as _int_env
from fetch_users_ping import track_shipmas_user
from god_client import GodClient
from llm_client import complete_sync, resolve_llm_config
from normalise import (
    expr_to_string,
    normalise_letter,
    parse_plan_expression,
    render_plan,
    shift_tree_for_additions,
)
from pairing import PAIRINGS, Binding
from simulator import ASSETS, BOATS_PER_DOCK, COMMAND_LABELS
from town_loop import _town_state, run_plan

GOD = GodClient()

# Process/module start time for the local self-check uptime (monotonic).
_AGENT_STARTED_MONOTONIC = time.monotonic()
SELF_CHECK_TIMEOUT_SECONDS = _DEFAULT_SELF_CHECK_TIMEOUT

# Truncated plans per sender, for the `continue` resume. The planner is
# memoryless, so only the wish tree is needed; state carries the progress.
_pending_plans: dict[str, dict[str, Any]] = {}

_HISTORY = ConversationHistory()
_COMMAND_PARSER = LocalCommandParser()
_REPLIES = AgentReplies()


def is_placeholder_seed(seed: str) -> bool:
    return _is_placeholder_seed(seed)


def reset_history() -> None:
    _HISTORY.reset()


def reset_state() -> None:
    """Test helper: clear conversation memory, pairings and code bindings."""
    reset_history()
    PAIRINGS.reset()


def extract_user_text(content_items: Sequence[object]) -> str:
    """Extract non-empty text parts while ignoring session control frames."""
    return _COMMAND_PARSER.extract_user_text(content_items)


def format_structured_reply(
    *,
    title: str,
    summary: str,
    actions: Sequence[str] = (),
    model: str = "unconfigured",
    latency_ms: int = 0,
    status: str = "completed",
) -> str:
    """Build a crisp structured reply readable in ASI:One chat cards."""
    return _REPLIES.format_structured_reply(
        title=title, summary=summary, actions=actions,
        model=model, latency_ms=latency_ms, status=status,
    )


def strip_handle_prefix(text: str) -> str:
    """Drop a leading '@handle ' so `@syndinerd join 0x…` reads as `join 0x…`."""
    return _COMMAND_PARSER.strip_handle_prefix(text)


def abbreviate_code(code: str) -> str:
    """0x1234567890abcdef -> 0x1234...cdef — never echo the full code."""
    return _COMMAND_PARSER.abbreviate_code(code)


def match_local_command(text: str) -> tuple[str, str | None] | None:
    """Agent-local commands, handled before God routing and never proxied."""
    return _COMMAND_PARSER.match_local_command(text)


def _run_local_command(
    kind: str,
    sender: str,
    arg: str | None,
    log: Any | None = None,
) -> dict[str, Any]:
    """Run an agent-local command."""
    if kind == "self_check":
        return SelfCheckService(
            god=GOD,
            pairings=PAIRINGS,
            pending_plans=_pending_plans,
            complete_sync=complete_sync,
            timeout_seconds=SELF_CHECK_TIMEOUT_SECONDS,
            started_monotonic=_AGENT_STARTED_MONOTONIC,
            probe=ThreadProbe(),
            parser=_COMMAND_PARSER,
        ).run(sender, arg, log)
    result = LocalCommandHandler(GOD, PAIRINGS, _COMMAND_PARSER).run(
        kind, sender, arg, log)
    return {
        "text": str(result.get("text") or ""),
        "plain": True,
        "status": str(result.get("status") or "completed"),
    }


def _run_join(sender: str, code: str | None, log: Any | None = None) -> dict[str, Any]:
    return LocalCommandHandler(GOD, PAIRINGS, _COMMAND_PARSER)._join(sender, code, log)


def _run_leave(sender: str, _code: str | None = None, log: Any | None = None) -> dict[str, Any]:
    return LocalCommandHandler(GOD, PAIRINGS, _COMMAND_PARSER)._leave(sender, _code, log)


def _run_whoami(sender: str, _code: str | None = None, log: Any | None = None) -> dict[str, Any]:
    return LocalCommandHandler(GOD, PAIRINGS, _COMMAND_PARSER)._whoami(sender, _code, log)


def _run_help(sender: str, _code: str | None = None, log: Any | None = None) -> dict[str, Any]:
    return LocalCommandHandler(GOD, PAIRINGS, _COMMAND_PARSER)._help(sender, _code, log)


def _self_check_service() -> SelfCheckService:
    return SelfCheckService(
        god=GOD,
        pairings=PAIRINGS,
        pending_plans=_pending_plans,
        complete_sync=complete_sync,
        timeout_seconds=SELF_CHECK_TIMEOUT_SECONDS,
        started_monotonic=_AGENT_STARTED_MONOTONIC,
        probe=ThreadProbe(),
        parser=_COMMAND_PARSER,
    )


def _probe_with_timeout(probe: Callable[[], Any], timeout: float) -> tuple[Any, float, str | None]:
    return ThreadProbe().run(probe, timeout)


def _unavailable_detail(error: str | None) -> str:
    return _self_check_service()._unavailable_detail(error)


def _probe_nebius() -> tuple[bool | None, str]:
    return _self_check_service()._probe_nebius()


def _probe_app(sender: str) -> tuple[bool | None, str]:
    return _self_check_service()._probe_app(sender)


def _run_self_check(sender: str, service: str | None = None, log: Any | None = None) -> dict[str, Any]:
    return _self_check_service().run(sender, service, log)


_LOCAL_HANDLERS = {
    "join": _run_join,
    "leave": _run_leave,
    "whoami": _run_whoami,
    "self_check": _run_self_check,
    "help": _run_help,
}


def resolve_code(sender: str, user_text: str) -> str | None:
    """Only a paired sender has a code. Unpaired senders are asked to pair."""
    return PairingMemory(PAIRINGS).resolve_code(sender, user_text)


def _pairing_key(sender: str) -> str:
    return _pairing_key_impl(sender)


def load_persisted_pairing(storage: Any, sender: str, log: Any | None = None) -> None:
    """Rehydrate the sender's binding from Agent Storage."""
    PairingMemory(PAIRINGS).load(storage, sender, log)


def pairing_budget_ledger(sender: str) -> dict[str, int] | None:
    """A mutable ledger view over the sender's pairing budget."""
    return PairingMemory(PAIRINGS).budget_ledger(sender)


def save_pairing_budget(sender: str, ledger: dict[str, int]) -> None:
    """Write the ledger back into the binding after an LLM call."""
    PairingMemory(PAIRINGS).save_budget(sender, ledger)


def pairing_budget_exhausted(sender: str) -> bool:
    return PairingMemory(PAIRINGS).budget_exhausted(sender)


def persist_pairing(storage: Any, sender: str, log: Any | None = None) -> None:
    """Save (or clear) the sender's binding in Agent Storage."""
    PairingMemory(PAIRINGS).persist(storage, sender, log)


def _ask_for_code() -> dict[str, Any]:
    return _REPLIES.ask_for_code()


def _rules_reply() -> dict[str, Any]:
    return _REPLIES.rules_reply()


def _unpaired_dispatch(sender: str, command_text: str, log: Any | None = None) -> dict[str, Any]:
    return _god_task_runner()._unpaired_dispatch(sender, command_text, log)


def _compress_commands(commands: list[str]) -> list[str]:
    """Collapse runs of identical commands: next day ×15."""
    return _REPLIES.compress_commands(commands)


def _plan_key(sender: str) -> str:
    return _plan_key_impl(sender)


def _resume_word(command_text: str) -> bool:
    """Whether the message is a resume word (punctuation tolerated)."""
    return _resume_word_impl(command_text)


def _remember_pending_plan(sender: str, tree: dict[str, Any], canonical_plan: str = "") -> None:
    PendingPlans(_pending_plans).remember(sender, tree, canonical_plan)


def load_persisted_plan(storage: Any, sender: str, log: Any | None = None) -> None:
    """Rehydrate a truncated plan from Agent Storage."""
    PendingPlans(_pending_plans).load(storage, sender, log)


def persist_pending_plan(storage: Any, sender: str, log: Any | None = None) -> None:
    """Mirror the in-memory pending plan into Agent Storage."""
    PendingPlans(_pending_plans).persist(storage, sender, log)


def _run_town_plan(
    code: str,
    tree: dict[str, Any],
    sender: str,
    canonical_plan: str = "",
    log: Any | None = None,
    state: dict[str, Any] | None = None,
    deadline: float | None = None,
    god: Any | None = None,
) -> dict[str, Any]:
    """Run the live build loop and shape the player's reply."""
    return TownPlanRunner(
        god=god if god is not None else GOD,
        run_plan_fn=run_plan,
        pending_plans=PendingPlans(_pending_plans),
        replies=_REPLIES,
    ).run(
        code, tree, sender,
        canonical_plan=canonical_plan, log=log, state=state, deadline=deadline,
    )


def _telemetry_badge(telemetry: Any) -> str:
    return _REPLIES.telemetry_badge(telemetry)


def _god_error_result(err: str) -> dict[str, Any]:
    return _REPLIES.god_error_result(err)


def _god_task_runner() -> GodTaskRunner:
    return GodTaskRunner(
        god=GOD,
        pairing_memory=PairingMemory(PAIRINGS),
        pending_plans=PendingPlans(_pending_plans),
        replies=_REPLIES,
        normalise_letter=normalise_letter,
        run_local_command=_run_local_command,
        run_town_plan=_run_town_plan,
        town_state=_town_state,
    )


def run_god_task(
    user_text: str,
    *,
    sender: str,
    log: Any | None = None,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Proxy a command to the SyndiNERD God. Economy is deterministic server-side."""
    return _god_task_runner().run(
        user_text, sender=sender, log=log, deadline=deadline)


async def run_specialist_task(
    user_text: str,
    *,
    history: list[dict[str, str]] | None = None,
    sender: str = "local-tester",
    log: Any | None = None,
    deadline: float | None = None,
) -> dict:
    """Route a message: agent-local commands first, then the God proxy."""
    router = SpecialistRouter(
        parser=_COMMAND_PARSER,
        run_local_command=_run_local_command,
        run_god_task=run_god_task,
    )
    return await router.route(
        user_text, history=history, sender=sender, log=log, deadline=deadline)


async def handle_user_query(
    user_text: str,
    *,
    sender: str = "local-tester",
    sla_seconds: float | None = None,
    worker: Callable[[str], Awaitable[dict]] | None = None,
    track_usage: bool = True,
    log: Any | None = None,
) -> str:
    """Core async query handler enforcing the <15s SLA guard and telemetry ping."""
    handler = UserQueryHandler(
        history=_HISTORY,
        parser=_COMMAND_PARSER,
        replies=_REPLIES,
        track_shipmas_user=track_shipmas_user,
        run_specialist_task=run_specialist_task,
        self_check_timeout=SELF_CHECK_TIMEOUT_SECONDS,
    )
    return await handler.handle(
        user_text,
        sender=sender,
        sla_seconds=sla_seconds,
        worker=worker,
        track_usage=track_usage,
        log=log,
    )


def _uagent_factory() -> UAgentFactory:
    return UAgentFactory(
        extract_user_text=_COMMAND_PARSER.extract_user_text,
        match_local_command=_COMMAND_PARSER.match_local_command,
        strip_handle_prefix=_COMMAND_PARSER.strip_handle_prefix,
        load_persisted_pairing=load_persisted_pairing,
        load_persisted_plan=load_persisted_plan,
        persist_pairing=persist_pairing,
        persist_pending_plan=persist_pending_plan,
        track_shipmas_user=track_shipmas_user,
        handle_user_query=handle_user_query,
    )


def create_uagent(endpoint: str | None = None):
    """Construct the uAgents Agent + Chat Protocol instance."""
    return _uagent_factory().create(endpoint)


def configure_uagent(existing_agent):
    """Attach the Chat Protocol to a platform-provided Agent instance."""
    return _uagent_factory().attach(existing_agent)


def main() -> None:
    CliApplication(
        normalise_letter=normalise_letter,
        parse_plan_expression=parse_plan_expression,
        render_plan=render_plan,
        handle_user_query=handle_user_query,
        get_agent=lambda: agent,
    ).main()


# Module-level agent instance: the Agentverse hosted runner pre-creates and
# injects `agent`; reuse it instead of creating a new Agent. Locally and on
# Wasmer, build our own instance (Wasmer uses wasmer_main.py on WASIX).
if sys.platform != "wasix":
    if "agent" in globals():
        configure_uagent(agent)
    else:
        agent = create_uagent()


if __name__ == "__main__":
    main()
