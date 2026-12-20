"""
Merry Shipmas Fetch.ai uAgents / Agentverse Starter.

Features:
- Immediate ChatAcknowledgement on every inbound ChatMessage
- Non-blocking Merry Shipmas telemetry via fetch_users_ping.track_shipmas_user(sender)
  (only on non-empty user text messages, never on empty session control frames)
- Hard 15-second SLA guard (asyncio.wait_for) with clean structured fallback
- Bounded in-memory per-sender town-code memory (no economy state)
- Proxies commands to the SyndiNERD God HTTP API (deterministic economy lives server-side)
"""


import argparse
import asyncio
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import answer
from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Sequence
from uuid import uuid4

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from fetch_users_ping import track_shipmas_user
from god_client import GodClient
from llm_client import complete_sync, resolve_llm_config
from normalise import expr_to_string, normalise_letter, parse_plan_expression, render_plan, shift_tree_for_additions
from pairing import PAIRINGS, Binding
from simulator import ASSETS, BOATS_PER_DOCK, COMMAND_LABELS
from town_loop import _town_state, run_plan

GOD = GodClient()

# The build loop's deadline ends this many seconds before the reply SLA:
# the margin covers the reply send plus one in-flight step (a maps fetch
# and a command) so the handler's SLA guard never fires mid-loop.
LOOP_MARGIN_SECONDS = 3.0
_CODE_RE = re.compile(r"\b(0x[0-9a-fA-F]{8,64})\b")
_CODE_ONLY_RE = re.compile(r"^\s*(?:use\s+)?code\s*:?\s*(0x[0-9a-fA-F]{8,64})\s*$", re.IGNORECASE)
_HEX_ONLY_RE = re.compile(r"^\s*(0x[0-9a-fA-F]{8,64})\s*$")
_JOIN_CODE_SEARCH = re.compile(r"0[xX][0-9a-fA-F]{8,64}")
_HANDLE_PREFIX_RE = re.compile(r"^\s*@[a-z0-9_.-]+\s+", re.IGNORECASE)
_JOIN_RE = re.compile(r"^\s*(?:join|pair)\s+(0x[0-9a-fA-F]{8,64})\s*$", re.IGNORECASE)
_LEAVE_RE = re.compile(r"^\s*(?:leave|unpair|disconnect)\s*[.!]?\s*$", re.IGNORECASE)
_WHOAMI_RE = re.compile(r"^\s*(?:whoami|who\s+am\s+i|which\s+town\s+am\s+i\s+commanding)\s*[.!]?\s*$", re.IGNORECASE)
_HELP_RE = re.compile(r"^\s*(?:help|what\s+can\s+you\s+do|i'?m\s+stuck)\s*[.!]?\s*$", re.IGNORECASE)
_WHOAMI_RE = re.compile(r"^\s*whoami\s*$", re.IGNORECASE)
_SELF_CHECK_RE = re.compile(
    r"^\s*self[\s_-]*check(?:\s+([A-Za-z][A-Za-z0-9_-]*))?\s*$", re.IGNORECASE)

# Process/module start time for the local self-check uptime (monotonic).
_AGENT_STARTED_MONOTONIC = time.monotonic()

# Hard wall-clock timeout for the `self check nebius` / `self check app`
# service probes (the outer SLA guard is extended to let the probe finish).
SELF_CHECK_TIMEOUT_SECONDS = 15.0

_PLACEHOLDER_SEEDS = {
    "",
    "replace-with-a-unique-random-seed-phrase",
    "replace-with-a-random-seed-phrase",
    "shipmas-dev-seed-change-me",
}

_MAX_HISTORY_TURNS = 4
_MAX_HISTORY_SENDERS = 256
_HISTORY_TTL_SECONDS = 1800.0
_CONVERSATION_HISTORY: OrderedDict[str, tuple[float, list[dict[str, str]]]] = OrderedDict()


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def is_placeholder_seed(seed: str) -> bool:
    cleaned = (seed or "").strip()
    return cleaned in _PLACEHOLDER_SEEDS or cleaned.startswith("replace-with-")


def _get_history(sender: str) -> list[dict[str, str]]:
    now = time.monotonic()
    entry = _CONVERSATION_HISTORY.get(sender)
    if not entry:
        return []
    ts, turns = entry
    if now - ts > _HISTORY_TTL_SECONDS:
        _CONVERSATION_HISTORY.pop(sender, None)
        return []
    _CONVERSATION_HISTORY.move_to_end(sender)
    return list(turns)


def _append_history(sender: str, user_text: str, reply_text: str) -> None:
    if not sender:
        return
    now = time.monotonic()
    turns = _get_history(sender)
    turns.append({"role": "user", "content": user_text[:600]})
    turns.append({"role": "assistant", "content": reply_text[:600]})
    turns = turns[-(2 * _MAX_HISTORY_TURNS) :]
    _CONVERSATION_HISTORY[sender] = (now, turns)
    _CONVERSATION_HISTORY.move_to_end(sender)
    while len(_CONVERSATION_HISTORY) > _MAX_HISTORY_SENDERS:
        _CONVERSATION_HISTORY.popitem(last=False)


def reset_history() -> None:
    _CONVERSATION_HISTORY.clear()


def reset_state() -> None:
    """Test helper: clear conversation memory, pairings and code bindings."""
    reset_history()
    PAIRINGS.reset()


def extract_user_text(content_items: Sequence[object]) -> str:
    """Extract non-empty text parts while ignoring session control frames."""
    text_parts: list[str] = []
    for item in content_items:
        item_type = getattr(item, "type", "")
        text = getattr(item, "text", None)
        if item_type == "text" and isinstance(text, str) and text.strip():
            text_parts.append(text.strip())
    return "\n".join(text_parts).strip()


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
    lines = [
        f"### {title}",
        "",
        summary.strip(),
    ]
    if actions:
        lines.append("")
        lines.append("**Next actions:**")
        for idx, action in enumerate(actions, start=1):
            lines.append(f"{idx}. {action}")
    lines.append("")
    lines.append(f"`status: {status} | model: {model} | latency: {latency_ms} ms`")
    return "\n".join(lines)


def strip_handle_prefix(text: str) -> str:
    """Drop a leading '@handle ' so `@syndinerd join 0x…` reads as `join 0x…`."""
    return _HANDLE_PREFIX_RE.sub("", text, count=1)


def abbreviate_code(code: str) -> str:
    """0x1234567890abcdef -> 0x1234...cdef — never echo the full code."""
    clean = (code or "").strip()
    if len(clean) > 12:
        return f"{clean[:6]}...{clean[-4:]}"
    return clean


def match_local_command(text: str) -> tuple[str, str | None] | None:
    """Agent-local commands, handled before God routing and never proxied."""
    self_match = _SELF_CHECK_RE.match(text)
    if self_match:
        service = self_match.group(1)
        return ("self_check", service.lower() if service else None)
    join_match = _JOIN_RE.match(text) or _CODE_ONLY_RE.match(text) or _HEX_ONLY_RE.match(text)
    if join_match:
        return ("join", join_match.group(1))
    if _WHOAMI_RE.match(text):
        return ("whoami", None)
    if _HELP_RE.match(text):
        return ("help", None)
    # Tolerant fallback: peer agents often decorate the command (code
    # fences, backticks, quotes, trailing punctuation, or a sentence
    # around it). Accept the pairing intent when the text names join,
    # pair or code and carries exactly one code-shaped hex token.
    if re.search(r"\b(?:join|pair|code)\b", text, re.IGNORECASE):
        codes = _JOIN_CODE_SEARCH.findall(text)
        if len(codes) == 1:
            return ("join", codes[0].lower())
    if _LEAVE_RE.match(text):
        return ("leave", None)
    if _WHOAMI_RE.match(text):
        return ("whoami", None)
    return None


def _run_local_command(kind: str, sender: str, arg: str | None,
                       log: Any | None = None) -> dict[str, Any]:
    """Run an agent-local command. Plain `self check` keeps its
    structured format (and stays strictly local: no LLM, no network).
    Every other local reply comes from answer.py — frozen, human-friendly
    sentences: plain text, no scaffolding, no status footer."""
    result = _LOCAL_HANDLERS[kind](sender, arg, log)
    if kind == "self_check":
        return result
    return {"text": str(result.get("text") or ""), "plain": True,
            "status": str(result.get("status") or "completed")}

def _run_join(sender: str, code: str | None, log: Any | None = None) -> dict[str, Any]:
    """Validate a town code via the God's identity endpoint, then bind it."""
    emit = log.info if log is not None else (lambda message: None)
    clean = (code or "").strip().lower()
    if not GOD.configured:
        return {
            "text": answer.join_not_configured(),
            "actions": ["Retry `join 0x…` once the agent is configured."],
            "model": "syndinerd-agent",
            "status": "not_configured",
        }
    try:
        res = GOD.identity(clean)
    except Exception as exc:
        emit(f"warning: identity request failed: {type(exc).__name__}")
        res = {"error": "unreachable"}
    err = str((res or {}).get("error") or "") if isinstance(res, dict) else "unreachable"
    if err:
        if "unknown" in err:
            return {
                "text": answer.join_unknown_code(),
                "actions": ["Copy the `join 0x…` line from the SyndiNERD console.", "Send it here exactly as shown."],
                "model": "syndinerd-agent",
                "status": "unknown_code",
            }
        if "unauthorized" in err:
            return {
                "text": answer.join_unauthorized(),
                "actions": ["Retry `join 0x…` later."],
                "model": "syndinerd-agent",
                "status": "unauthorized",
            }
        return {
            "text": answer.join_unreachable(),
            "actions": ["Retry `join 0x…`."],
            "model": "syndinerd-agent",
            "status": "god_unreachable",
        }
    binding = Binding(
        code=clean,
        town_name=str(res.get("playerName") or "your town"),
        day=int(res.get("day") or 0),
        founded=bool(res.get("founded")),
        remaining_tokens=_int_env("PAIRING_TOKEN_BUDGET", 20_000),
    )
    PAIRINGS.bind(sender, binding)
    return {
        "text": answer.paired(binding.town_name, binding.day, binding.founded),
        "actions": ["`status` for the ledger.", "`build town hall` on a fresh map."],
        "model": "syndinerd-agent",
        "status": "paired",
    }


def _run_leave(sender: str, _code: str | None = None, log: Any | None = None) -> dict[str, Any]:
    had = PAIRINGS.unbind(sender)
    return {
        "text": answer.left(had),
        "actions": ["`join 0x…` to pair a town."],
        "model": "syndinerd-agent",
        "status": "unpaired" if had else "not_paired",
    }


def _run_whoami(sender: str, _code: str | None = None, log: Any | None = None) -> dict[str, Any]:
    binding = PAIRINGS.get(sender)
    if binding:
        return {
            "text": answer.whoami_paired(binding.town_name, binding.day,
                                         abbreviate_code(binding.code), binding.founded),
            "actions": ["`status` for the ledger.", "`leave` to unpair."],
            "model": "syndinerd-agent",
            "status": "completed",
        }
    return {
        "text": answer.whoami_unpaired(),
        "actions": ["Open your town at syndinerd.imperfectprotocol.ie.", "Send the `join 0x…` line shown in its console."],
        "model": "syndinerd-agent",
        "status": "not_paired",
    }


def _run_help(sender: str, _code: str | None = None, log: Any | None = None) -> dict[str, Any]:
    """Frozen, actionable help — no LLM."""
    return {"text": answer.help_text(), "model": "syndinerd-agent", "status": "completed"}


def _probe_with_timeout(probe: Callable[[], Any], timeout: float) -> tuple[Any, float, str | None]:
    """Run `probe` in a daemon thread and wait at most `timeout` seconds.
    Returns (value, elapsed_seconds, error) — error is "timeout" or the
    exception text; the daemon thread never blocks the agent."""
    box: dict[str, Any] = {}

    def runner() -> None:
        try:
            box["value"] = probe()
        except Exception as exc:
            box["error"] = f"{type(exc).__name__}: {exc}"

    worker = threading.Thread(target=runner, daemon=True)
    started = time.monotonic()
    worker.start()
    worker.join(timeout)
    elapsed = time.monotonic() - started
    if worker.is_alive():
        return None, elapsed, "timeout"
    if "error" in box:
        return None, elapsed, box["error"]
    return box.get("value"), elapsed, None


def _unavailable_detail(error: str | None) -> str:
    text = (error or "").lower()
    if error == "timeout" or "timed out" in text or "timeout" in text:
        return f"**service unavailable** — timed out after {SELF_CHECK_TIMEOUT_SECONDS:g}s"
    return f"**service unavailable** — {(error or 'unreachable')[:160]}"


def _probe_nebius() -> tuple[bool | None, str]:
    """Ask Nebius to say hello. Returns (ok, detail); ok=None = not configured."""
    cfg = resolve_llm_config()
    if not (cfg.get("api_key") and cfg.get("model_id")):
        return None, "not configured"
    value, elapsed, error = _probe_with_timeout(
        lambda: complete_sync("Say hello in one short sentence.",
                              timeout_seconds=SELF_CHECK_TIMEOUT_SECONDS),
        SELF_CHECK_TIMEOUT_SECONDS,
    )
    if error:
        return False, _unavailable_detail(error)
    result = value or {}
    reply = " ".join(str(result.get("text") or "").split())[:120]
    model = str(result.get("model") or cfg.get("model_id") or "")
    ms = max(1, int(elapsed * 1000))
    return True, f'ok — replied "{reply}" ({model}, {ms} ms)'


def _probe_app(sender: str) -> tuple[bool | None, str]:
    """GET the app's agent door. Returns (ok, detail); ok=None = not configured."""
    if not GOD.configured:
        return None, "not configured"
    binding = PAIRINGS.get(sender)
    code = binding.code if binding else None
    value, elapsed, error = _probe_with_timeout(
        lambda: GOD.ping(code, timeout=SELF_CHECK_TIMEOUT_SECONDS),
        SELF_CHECK_TIMEOUT_SECONDS,
    )
    if error:
        return False, _unavailable_detail(error)
    result = value or {}
    if result.get("ok"):
        ms = int(result.get("latency_ms") or max(1, int(elapsed * 1000)))
        return True, f"ok — HTTP {result.get('status')} in {ms} ms"
    status = result.get("status")
    if status is not None:
        return False, f"**service unavailable** — HTTP {status}"
    return False, _unavailable_detail(str(result.get("error") or "unreachable"))


def _run_self_check(sender: str, service: str | None = None, log: Any | None = None) -> dict[str, Any]:
    """Health probe. Plain `self check` stays entirely inside the agent (no
    God, no LLM, no network). `self check nebius` also asks Nebius to say
    hello; `self check app` also GETs the app's agent door; both probes have
    a hard 15s timeout and report service unavailable on failure."""
    target = (service or "").strip().lower() or None
    if target is not None and target not in ("nebius", "app"):
        return {
            "text": (f"Unknown self check target `{target}`. "
                     "Use `self check`, `self check nebius` or `self check app`."),
            "actions": ["`self check` for the local-only health probe."],
            "model": "syndinerd-agent",
            "status": "ok",
        }
    uptime = max(0, int(time.monotonic() - _AGENT_STARTED_MONOTONIC))
    llm_cfg = resolve_llm_config()
    llm_ok = bool(llm_cfg.get("api_key") and llm_cfg.get("model_id"))
    llm_detail = f"configured ({llm_cfg.get('model_id')})" if llm_ok else "not configured"
    god_detail = "configured" if GOD.configured else "not configured"
    binding = PAIRINGS.get(sender)
    if binding:
        pairing_detail = (f"paired with {binding.town_name} (day {binding.day}, "
                          f"code {abbreviate_code(binding.code)})")
    else:
        pairing_detail = "not paired"
    pending_detail = "yes" if sender in _pending_plans else "no"
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if target is None:
        headline = ("**Agent is alive and kicking** — self check passed "
                    "(answered locally, no God or LLM call).")
    else:
        headline = f"**Agent is alive and kicking** — self check passed; probing {target}."
    lines = [
        headline,
        "",
        f"- time: {stamp}",
        f"- uptime: {uptime}s",
        f"- god: {god_detail}",
        f"- llm: {llm_detail}",
        f"- pairing: {pairing_detail}",
        f"- pending plan: {pending_detail}",
    ]
    status = "ok"
    if target == "nebius":
        ok, detail = _probe_nebius()
        lines.append(f"- nebius: {detail}")
        if ok is None:
            status = "not_configured"
        elif not ok:
            status = "service_unavailable"
    elif target == "app":
        ok, detail = _probe_app(sender)
        lines.append(f"- app: {detail}")
        if ok is None:
            status = "not_configured"
        elif not ok:
            status = "service_unavailable"
    return {
        "text": "\n".join(lines),
        "actions": (["`self check` for the local-only health probe."] if target
                    else ["`whoami` to see your pairing.", "`status` to ask the God for the ledger."]),
        "model": "syndinerd-agent",
        "status": status,
    }


_LOCAL_HANDLERS = {
    "join": _run_join,
    "leave": _run_leave,
    "whoami": _run_whoami,
    "self_check": _run_self_check,
    "help": _run_help,
}


def resolve_code(sender: str, user_text: str) -> str | None:
    """Only a paired sender has a code. Unpaired senders are asked to pair."""
    binding = PAIRINGS.get(sender)
    return binding.code if binding else None


def _pairing_key(sender: str) -> str:
    return f"syndinerd/pairing/{sender}"


def load_persisted_pairing(storage: Any, sender: str, log: Any | None = None) -> None:
    """Hosted agents reset globals between invocations: rehydrate the
    sender's binding from Agent Storage before handling a message."""
    try:
        data = storage.get(_pairing_key(sender))
    except Exception as exc:
        if log is not None:
            log.info(f"warning: pairing load failed: {type(exc).__name__}")
        return
    if isinstance(data, dict) and data.get("code"):
        PAIRINGS.bind(
            sender,
            Binding(
                code=str(data["code"]),
                town_name=str(data.get("town_name") or "your town"),
                day=int(data.get("day") or 0),
                founded=bool(data.get("founded")),
                remaining_tokens=int(data.get("remaining_tokens") or _int_env("PAIRING_TOKEN_BUDGET", 20_000)),
            ),
        )


def pairing_budget_ledger(sender: str) -> dict[str, int] | None:
    """A mutable ledger view over the sender's pairing budget, for
    normalise_letter(token_budget=...). None when the sender is unpaired
    (unpaired senders never reach the LLM: they are asked to pair)."""
    binding = PAIRINGS.get(sender)
    if binding is None:
        return None
    return {"remaining": binding.remaining_tokens}


def save_pairing_budget(sender: str, ledger: dict[str, int]) -> None:
    """Write the ledger back into the binding after an LLM call."""
    binding = PAIRINGS.get(sender)
    if binding is None:
        return
    PAIRINGS.bind(sender, replace(binding, remaining_tokens=max(0, ledger.get("remaining", 0))))


def pairing_budget_exhausted(sender: str) -> bool:
    binding = PAIRINGS.get(sender)
    return binding is not None and binding.remaining_tokens <= 0


def persist_pairing(storage: Any, sender: str, log: Any | None = None) -> None:
    """Save (or clear) the sender's binding in Agent Storage after handling."""
    key = _pairing_key(sender)
    binding = PAIRINGS.get(sender)
    try:
        if binding:
            storage.set(
                key,
                {
                    "code": binding.code,
                    "town_name": binding.town_name,
                    "day": binding.day,
                    "founded": binding.founded,
                    "remaining_tokens": binding.remaining_tokens,
                },
            )
        else:
            storage.remove(key)
    except Exception as exc:
        if log is not None:
            log.info(f"warning: pairing persist failed: {type(exc).__name__}")


def _ask_for_code() -> dict[str, Any]:
    return {
        "text": answer.ask_for_code(),
        "actions": ["Open your town and copy the `join 0x…` line from its console.", "Then ask for `status` or tell me what to build."],
        "model": "syndinerd-god",
        "status": "needs_code",
    }


def _rules_reply() -> dict[str, Any]:
    """Deterministic game-rules summary, compiled from the live asset
    table — never an LLM answer, so it can't drift from the real rules."""
    lines = [
        "**How SyndiNERD works**",
        "- Founding: `build town hall` starts your town; everything else comes after.",
        "- People: the town hall houses 4 settlers, each house 8 — they count once finished. "
        "Every other building needs staff, paid from settlers not already working.",
        "- Unlocks: a building only needs to START for dependent buildings to unlock; "
        "completion is what brings the people or the profit.",
        "- Profit: dock, boat, yard and market earn credits when they finish; "
        "`next day` moves time forward.",
        f"- Boats: up to {BOATS_PER_DOCK} per dock, on water within reach of it.",
        "- Placement: I choose the spots from the game maps; you can also say "
        "`build house at 45 20 facing south`.",
        "- Buildings:",
    ]
    for kind, asset in sorted(ASSETS.items()):
        label = str(COMMAND_LABELS.get(kind, kind))
        people = int(asset.get("people") or 0)
        requires = [str(r) for r in (asset.get("requires") or [])]
        req = f"; needs {', '.join(requires)} started" if requires else ""
        if kind in ("town_hall", "house"):
            lines.append(f"  - {label}: houses {people} settlers{req}")
        else:
            lines.append(f"  - {label}: staff {people}{req}")
    return {
        "text": "\n".join(lines),
        "actions": ["Ask for `status`.", "Tell me what to build next."],
        "model": "syndinerd-agent",
        "status": "completed",
    }


def _unpaired_dispatch(sender: str, command_text: str, log: Any | None = None) -> dict[str, Any]:
    """Unpaired senders can't run town commands, but a free-form pairing
    request must still work: normalise it and run join / self check."""
    try:
        normalised = normalise_letter(command_text, token_budget=None, log=log)
    except Exception:
        normalised = {"op": "chat"}
    if normalised.get("op") == "local" and normalised.get("kind") in ("join", "self_check", "help"):
        return _run_local_command(str(normalised["kind"]), sender, normalised.get("arg"), log)
    fallback = _ask_for_code()
    return {"text": fallback["text"], "plain": True, "status": fallback["status"]}


def _compress_commands(commands: list[str]) -> list[str]:
    """Collapse runs of identical commands: next day ×15."""
    runs: list[list[Any]] = []  # [command, count]
    for command in commands:
        if runs and runs[-1][0] == command:
            runs[-1][1] += 1
        else:
            runs.append([command, 1])
    return [command if count == 1 else f"{command} ×{count}" for command, count in runs]


# Truncated plans per sender, for the `continue` resume. The planner is
# memoryless, so only the wish tree is needed; state carries the progress.
_pending_plans: dict[str, dict[str, Any]] = {}
_MAX_PENDING_PLANS = 50

_RESUME_WORDS = ("continue", "go on", "keep going", "go ahead", "resume")


def _plan_key(sender: str) -> str:
    return f"syndinerd/plan/{sender}"


def _resume_word(command_text: str) -> bool:
    """Whether the message is a resume word (whitespace/punctuation
    tolerated: `continue!`, `continue.`, ` Continue ` all match)."""
    return (command_text or "").lower().strip(" \t\n.,!?;:'\"") in _RESUME_WORDS


def _remember_pending_plan(sender: str, tree: dict[str, Any], canonical_plan: str = "") -> None:
    if len(_pending_plans) >= _MAX_PENDING_PLANS:
        _pending_plans.pop(next(iter(_pending_plans)))
    _pending_plans[sender] = {"tree": tree, "plan": canonical_plan}


def load_persisted_plan(storage: Any, sender: str, log: Any | None = None) -> None:
    """Hosted agents reset globals between invocations: rehydrate a
    truncated plan from Agent Storage so `continue` can resume it."""
    if storage is None:
        return
    try:
        data = storage.get(_plan_key(sender))
    except Exception as exc:
        if log is not None:
            log.info(f"warning: plan load failed: {type(exc).__name__}")
        return
    if isinstance(data, dict) and data.get("tree") and sender not in _pending_plans:
        _pending_plans[sender] = {"tree": data["tree"], "plan": str(data.get("plan") or "")}


def persist_pending_plan(storage: Any, sender: str, log: Any | None = None) -> None:
    """Mirror the in-memory pending plan into Agent Storage at the end of
    the invocation (removed when the memory entry is gone)."""
    if storage is None:
        return
    pending = _pending_plans.get(sender)
    try:
        if pending:
            storage.set(_plan_key(sender), {
                "tree": pending["tree"],
                "plan": pending.get("plan") or "",
            })
        else:
            storage.remove(_plan_key(sender))
    except Exception as exc:
        if log is not None:
            log.info(f"warning: plan persist failed: {type(exc).__name__}")


def _run_town_plan(code: str, tree: dict[str, Any], sender: str,
                   canonical_plan: str = "", log: Any | None = None,
                   state: dict[str, Any] | None = None,
                   deadline: float | None = None) -> dict[str, Any]:
    """Run the live build loop and shape the player's reply."""
    emit = log.info if log is not None else (lambda message: None)
    loop = run_plan(GOD, code, tree, log=log, state=state, deadline=deadline)
    emit(json.dumps({"event": "plan_result", "status": loop.status,
                     "plan": canonical_plan, "commands": loop.executed,
                     "message": loop.message, "warnings": loop.warnings},
                    ensure_ascii=False))
    ran = _compress_commands(loop.executed)
    progress = "\n".join(f"- {line}" for line in ran)
    tail = f"\nTown now: day {loop.day}, {loop.credits} credits." if loop.day is not None else ""
    tail += "".join(f"\n(note: {warning})" for warning in loop.warnings)

    if loop.status == "done":
        summary = ("Your town already satisfies that wish - nothing to build."
                   if not loop.executed else f"Done - I ran {len(loop.executed)} command(s) for you.")
        text = summary + (f"\n{progress}" if progress else "") + tail
        return {
            "text": text,
            "actions": ["Ask for `status`.", "Tell me what to build next."],
            "model": "syndinerd-god",
            "status": "completed",
        }

    if loop.status == "budget":
        _remember_pending_plan(sender, tree, canonical_plan)
        text = "I ran out of reply budget part-way; say `continue` and I finish the rest."
        actions = ["Say `continue` to resume the plan."]
        status = "plan_progress"
    elif loop.status == "stalled":
        reason = loop.message or "the plan has no next step for the town's current state"
        text = f"Sorry, I stopped before finishing: {reason}"
        actions = ["Ask for `status`.", "Rephrase what you want built."]
        status = "plan_stalled"
    else:
        reason = loop.message or "no explanation came back from the God"
        text = f"Sorry, the plan could not finish: {reason}"
        actions = ["Ask for `status`.", "Rephrase what you want built."]
        status = "plan_error"
    if progress:
        text += f"\nSo far I did:\n{progress}"
    text += tail
    return {"text": text, "actions": actions, "model": "syndinerd-god", "status": status}


def _telemetry_badge(telemetry: Any) -> str:
    """One-line real runtime telemetry badge for LLM-backed replies;
    empty string when telemetry is missing (never fabricated)."""
    if not isinstance(telemetry, dict):
        return ""
    model = str(telemetry.get("model") or "").strip()
    latency = telemetry.get("latency_ms")
    if not model or not isinstance(latency, (int, float)) or latency <= 0:
        return ""
    parts = ["Nebius Token Factory", model, f"{int(latency)} ms"]
    tps = telemetry.get("tokens_per_sec")
    if isinstance(tps, (int, float)) and tps > 0:
        parts.append(f"{float(tps):.1f} tok/s")
    return " | ".join(parts)


def _god_error_result(err: str) -> dict[str, Any]:
    if err == "unauthorized":
        return {
            "text": "I can't reach the God (server key not accepted). Check SYNDINERD_API_KEY on the agent and server.",
            "actions": ["Verify SYNDINERD_API_KEY is set correctly.", "Retry `status` once the key is fixed."],
            "model": "syndinerd-god",
            "status": "unauthorized",
        }
    if err == "unknown code" or err == "unknown_code":
        return {
            "text": "That code doesn't match a town. Check the 0x… code in the SyndiNERD navbar.",
            "actions": ["Paste the correct town code (0x...).", "Open your town and copy the code from the navbar."],
            "model": "syndinerd-god",
            "status": "unknown_code",
        }
    if err.startswith("http_") or err == "bad_request":
        return {
            "text": "The God server didn't answer that request cleanly. Try again in a moment.",
            "actions": ["Retry `status`.", "Send the command again with a concrete request."],
            "model": "syndinerd-god",
            "status": "god_error",
        }
    return {
        "text": "The God server didn't answer. Try again in a moment.",
        "actions": ["Retry `status`.", "Check SYNDINERD_AGENT_URL is reachable."],
        "model": "syndinerd-god",
        "status": "god_error",
    }


def run_god_task(user_text: str, *, sender: str, log: Any | None = None,
                 deadline: float | None = None) -> dict[str, Any]:
    """Proxy a command to the SyndiNERD God. Economy is deterministic server-side."""
    emit = log.info if log is not None else (lambda message: None)
    if not GOD.configured:
        return {
            "text": "SyndiNERD God is not configured. Set SYNDINERD_AGENT_URL and SYNDINERD_API_KEY on the agent.",
            "actions": ["Set SYNDINERD_AGENT_URL + SYNDINERD_API_KEY in the agent's environment.", "Then `join 0x…` and send a command like `status`."],
            "model": "syndinerd-god",
            "status": "not_configured",
        }

    command_text = (user_text or "").strip()

    code = resolve_code(sender, user_text)
    if not code:
        # Not paired yet: a free-form pairing request must still work.
        return _unpaired_dispatch(sender, command_text, log)

    # resume a truncated plan before anything else
    pending = _pending_plans.get(sender)
    if pending is not None and _resume_word(command_text):
        del _pending_plans[sender]
        return _run_town_plan(code, pending["tree"], sender,
                              canonical_plan=str(pending.get("plan") or ""), log=log,
                              deadline=deadline)
    # any other message cancels a pending plan: the next wish starts fresh
    # (the storage copy is dropped by the end-of-invocation persist)
    _pending_plans.pop(sender, None)

    # Zero-LLM shortcuts: the most common one-word commands never see the
    # normaliser (the LLM is for turning free-form wishes into plans).
    if re.match(r"^\s*rules\s*[.!]?\s*$", command_text, re.IGNORECASE):
        return _rules_reply()
    if re.match(r"^\s*status\s*[.!]?\s*$", command_text, re.IGNORECASE):
        command_text = "status"  # straight to the God proxy below

    # letters first: normalise the wish; build wishes run the live loop
    ledger = pairing_budget_ledger(sender)
    try:
        normalised = normalise_letter(command_text, token_budget=ledger, log=log)
    except Exception as exc:
        emit(f"warning: normalise failed: {type(exc).__name__}")
        normalised = {"op": "chat"}
    if ledger is not None:
        save_pairing_budget(sender, ledger)
    op = normalised.get("op")
    if op == "error" and normalised.get("error") == "prompt_too_long":
        return {
            "text": str(normalised.get("message") or "That message is too long."),
            "actions": ["Split the wish into a shorter message (under 200 words)."],
            "model": "syndinerd-agent",
            "status": "prompt_too_long",
        }
    if op == "local":
        kind = str(normalised.get("kind") or "")
        if kind in _LOCAL_HANDLERS:
            # plain frozen answer: no telemetry badge appended
            return _run_local_command(kind, sender, normalised.get("arg"), log)
    if op == "rules":
        # deterministic rules summary — not LLM-backed, no badge
        return _rules_reply()
    if op == "god_command":
        command_text = str(normalised.get("command") or command_text)
    if op == "plan_town":
        meta = normalised.get("meta") or {}
        tree = normalised["tree"]
        plan = str(normalised.get("plan") or "")
        start_state = None
        if (meta.get("intent") or "add") == "add":
            # additive wish (the default): bake the town's current counts
            # into the tree so the planner's totals become "3 more", not
            # "already have 3"
            start_state = _town_state(GOD.state(code))
            if start_state is not None:
                placed: dict[str, int] = {}
                for building in start_state.get("buildings") or []:
                    kind = building.get("kind")
                    if kind:
                        placed[kind] = placed.get(kind, 0) + 1
                tree = shift_tree_for_additions(tree, placed)
                plan = expr_to_string(tree)
        emit(json.dumps({"event": "normalised", "wish": command_text,
                         "intent": meta.get("intent") or "add",
                         "plan": plan}, ensure_ascii=False))
        result = _run_town_plan(code, tree, sender,
                                canonical_plan=plan, log=log, state=start_state,
                                deadline=deadline)
        badge = _telemetry_badge(normalised.get("telemetry"))
        if badge:
            result["text"] = str(result.get("text") or "").rstrip() + "\n\n" + badge
        return result
    # chat, LLM hiccups, exhausted budget: direct God proxy as before

    try:
        res = GOD.command(code, command_text)
    except Exception as exc:
        emit(f"warning: God request failed: {type(exc).__name__}")
        return {
            "text": "The God server didn't answer. Try again in a moment.",
            "actions": ["Retry `status`.", "Check SYNDINERD_AGENT_URL is reachable."],
            "model": "syndinerd-god",
            "status": "god_unreachable",
        }

    if isinstance(res, dict) and res.get("error"):
        return _god_error_result(str(res.get("error")))

    reply = str((res or {}).get("reply") or "").strip() if isinstance(res, dict) else ""
    if not reply:
        reply = "The God was silent. Try `status`."

    return {
        "text": reply,
        "actions": ["Ask for `status`.", "Tell me what to build next."],
        "model": "syndinerd-god",
        "status": "completed",
    }


async def run_specialist_task(
    user_text: str,
    *,
    history: list[dict[str, str]] | None = None,
    sender: str = "local-tester",
    log: Any | None = None,
    deadline: float | None = None,
) -> dict:
    """
    Route a message: agent-local commands first (join/leave/whoami/self check,
    never proxied), then the God proxy. `@handle` prefixes are stripped either
    way. `log` is an optional hosted ctx.logger (single-string .info only).
    """
    text = strip_handle_prefix((user_text or "").strip())
    local = match_local_command(text)
    if local:
        kind, arg = local
        return await asyncio.to_thread(_run_local_command, kind, sender, arg, log)
    return await asyncio.to_thread(run_god_task, text, sender=sender, log=log,
                                   deadline=deadline)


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
    request_started = time.monotonic()  # the request's entry timestamp
    clean_text = (user_text or "").strip()
    if not clean_text:
        return ""

    emit = log.info if log is not None else (lambda message: None)

    # `self check` must not leave the agent: skip the usage ping too.
    local = match_local_command(strip_handle_prefix(clean_text))
    if track_usage and not (local and local[0] == "self_check"):
        track_shipmas_user(sender, log=log)

    deadline = _float_env("AGENT_SLA_SECONDS", 15.0) if sla_seconds is None else sla_seconds
    # A service self check has its own hard 15s probe timeout; let it finish
    # and return the structured "service unavailable" instead of the generic
    # SLA fallback racing it.
    probe_target = bool(local and local[0] == "self_check"
                        and local[1] in ("nebius", "app"))
    wait_seconds = deadline + (SELF_CHECK_TIMEOUT_SECONDS + 1.0 if probe_target else 0.0)
    started = time.perf_counter()
    cfg = resolve_llm_config()
    history = _get_history(sender)

    try:
        if worker is not None:
            result = await asyncio.wait_for(worker(clean_text), timeout=wait_seconds)
        else:
            result = await asyncio.wait_for(
                run_specialist_task(clean_text, history=history, sender=sender, log=log,
                                    deadline=request_started + deadline - LOOP_MARGIN_SECONDS),
                timeout=wait_seconds,
            )
        reply_summary = str(result.get("text", "")).strip()
        status = str(result.get("status", "completed"))
        # Kitana-readable local replies: plain human sentence, no scaffolding.
        if result.get("plain"):
            _append_history(sender, clean_text, reply_summary)
            return reply_summary
        title = "SyndiNERD God" if status == "completed" else "SyndiNERD Agent"
        actions = result.get("actions") or ["Ask for `status`.", "Tell me what to build next."]
        model = str(result.get("model", cfg["model_id"] or "syndinerd-god"))
        _append_history(sender, clean_text, reply_summary)
        return format_structured_reply(
            title=title,
            summary=reply_summary,
            actions=[str(a) for a in actions],
            model=model,
            latency_ms=int(result.get("latency_ms", 0)),
            status=status,
        )
    except asyncio.TimeoutError:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        emit(f"warning: SLA timeout after {elapsed_ms} ms (deadline={deadline:.1f}s)")
        return format_structured_reply(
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
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        emit(f"warning: specialist task failed after {elapsed_ms} ms: {type(exc).__name__}: {exc}")
        return format_structured_reply(
            title="Temporary Tool Error",
            summary=f"Could not complete that request right now ({type(exc).__name__}).",
            actions=["Try again in a few seconds with a concrete command like `status`."],
            model="syndinerd-god",
            latency_ms=elapsed_ms,
            status="fallback_error",
        )


def create_uagent(endpoint: str | None = None):
    """Construct the uAgents Agent + Chat Protocol instance.

    Platform-neutral: the Wasmer entry (wasmer-agent/wasmer_main.py) passes
    its Custom-mode endpoint; the Agentverse entry and local runs use the
    default mailbox behaviour.
    """
    from uagents import Agent, Context, Protocol
    from uagents_core.contrib.protocols.chat import (
        ChatAcknowledgement,
        ChatMessage,
        EndSessionContent,
        StartSessionContent,
        TextContent,
        chat_protocol_spec,
    )
    seed = os.getenv("AGENT_SEED", "").strip()

    # Python 3.12+ removed implicit event loop creation; create one explicitly
    # so uagents' Agent.__init__ can find a loop in this thread.
    if sys.version_info >= (3, 12) and threading.current_thread() is threading.main_thread():
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.set_event_loop(asyncio.new_event_loop())

    if seed:
        # Local run: derive a stable identity from AGENT_SEED.
        agent_kwargs = {
            "name": os.getenv("AGENT_NAME", "shipmas-specialist"),
            "seed": seed,
            "port": _int_env("AGENT_PORT", 8001),
        }
        if endpoint:
            agent_kwargs["endpoint"] = [endpoint]
            agent_kwargs["mailbox"] = False
        else:
            agent_kwargs["mailbox"] = os.getenv("AGENT_MAILBOX", "true").lower() == "true"
        agent = Agent(**agent_kwargs)
    else:
        # Hosted on Agentverse: the platform manages identity/mailbox, no seed.
        if endpoint:
            agent = Agent(name=os.getenv("AGENT_NAME", "shipmas-specialist"),
                          endpoint=[endpoint], mailbox=False)
        else:
            agent = Agent(name=os.getenv("AGENT_NAME", "shipmas-specialist"))

    chat_proto = Protocol(spec=chat_protocol_spec)

    @chat_proto.on_message(ChatMessage)
    async def on_chat_message(ctx: Context, sender: str, msg: ChatMessage):
        # 1. Immediate acknowledgement so ASI:One knows the agent is alive.
        #    Hosted mailbox sends can wedge forever; a timeout here keeps the
        #    handler (and the serial envelope queue) from stalling.
        try:
            await asyncio.wait_for(
                ctx.send(
                    sender,
                    ChatAcknowledgement(
                        timestamp=datetime.now(timezone.utc),
                        acknowledged_msg_id=msg.msg_id,
                    ),
                ),
                timeout=10.0,
            )
        except asyncio.TimeoutError:
            ctx.logger.info("warning: acknowledgement send timed out (10s)")

        # 2. Inspect session lifecycle frames and extract user text
        for item in msg.content:
            if isinstance(item, StartSessionContent):
                ctx.logger.info(f"Chat session started (msg_id={msg.msg_id})")
            elif isinstance(item, EndSessionContent):
                ctx.logger.info(f"Chat session ended (msg_id={msg.msg_id})")

        user_text = extract_user_text(msg.content)
        if not user_text:
            return

        ctx.logger.info(f"Handling inbound text ({len(user_text)} chars)")

        # 3. Rehydrate this sender's pairing from Agent Storage (hosted
        #    runners reset globals between invocations). Storage calls run
        #    in a worker thread under a timeout: a wedged platform storage
        #    must never block the event loop and stall the envelope queue.
        try:
            await asyncio.wait_for(
                asyncio.to_thread(load_persisted_pairing, ctx.storage, sender, ctx.logger),
                timeout=5.0,
            )
            await asyncio.wait_for(
                asyncio.to_thread(load_persisted_plan, ctx.storage, sender, ctx.logger),
                timeout=5.0,
            )
        except asyncio.TimeoutError:
            ctx.logger.info("warning: storage rehydration timed out (5s); continuing cold")

        # 3. Rehydrate this sender's pairing from Agent Storage (hosted
        #    runners reset globals between invocations).
        load_persisted_pairing(ctx.storage, sender, log=ctx.logger)
        load_persisted_plan(ctx.storage, sender, log=ctx.logger)

        # 4. Non-blocking Merry Shipmas usage ping (only for real user text
        #    messages; `self check` stays strictly local — no external calls)
        local = match_local_command(strip_handle_prefix(user_text.strip()))
        if not (local and local[0] == "self_check"):
            track_shipmas_user(sender, log=ctx.logger)

        # 5. Run specialist workflow under the hard <15s SLA guard
        reply_text = await handle_user_query(
            user_text,
            sender=sender,
            track_usage=False,  # Already tracked in step 3
            log=ctx.logger,
        )

        # 6. Persist the (possibly new or cleared) pairing for next
        #    invocation — same timeout treatment as the loads.
        try:
            await asyncio.wait_for(
                asyncio.to_thread(persist_pairing, ctx.storage, sender, ctx.logger),
                timeout=5.0,
            )
            await asyncio.wait_for(
                asyncio.to_thread(persist_pending_plan, ctx.storage, sender, ctx.logger),
                timeout=5.0,
            )
        except asyncio.TimeoutError:
            ctx.logger.info("warning: storage persist timed out (5s); skipping")

        # Reply send also gets a timeout: never let a wedged mailbox stall
        # the envelope queue for every later sender.
        try:
            await asyncio.wait_for(
                ctx.send(
                    sender,
                    ChatMessage(
                        timestamp=datetime.now(timezone.utc),
                        msg_id=uuid4(),
                        content=[TextContent(type="text", text=reply_text)],
                    ),
                ),
                timeout=10.0,
            )
        except asyncio.TimeoutError:
            ctx.logger.info("warning: reply send timed out (10s)")

    @chat_proto.on_message(ChatAcknowledgement)
    async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
        ctx.logger.debug(f"Ack for {msg.acknowledged_msg_id}")

    agent.include(chat_proto, publish_manifest=True)
    return agent


def main() -> None:
    parser = argparse.ArgumentParser(description="Merry Shipmas Fetch.ai uAgent starter")
    parser.add_argument(
        "--local-test",
        type=str,
        default=None,
        help="Run a single query locally and print the structured reply without starting uAgents.",
    )
    parser.add_argument(
        "--normalise-only",
        type=str,
        default=None,
        help="Normalise a prompt with the LLM and print TownRequest JSON (no SyndiNERD/God calls, no telemetry).",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="CLI only: log diagnostics to stdout (the runtime logs via ctx.logger).",
    )
    parser.add_argument(
        "--log-maps",
        type=str,
        default=None,
        metavar="DIRECTORY",
        help="Write the placement maps (heat/cold/weights, 0x… uint8) into this directory; tools/maptopng.py renders them.",
    )
    parser.add_argument(
        "--plan-only",
        type=str,
        default=None,
        help="Print the plan for a letter or a plan expression as readable text. "
             "Pure simulation preview: no SyndiNERD app calls, no town state.",
    )
    args = parser.parse_args()

    if args.log_maps:
        os.environ["AGENT_LOG_MAPS_DIR"] = args.log_maps

    cli_log = None
    if args.debug:
        class _StdoutLog:
            def info(self, message: str) -> None:
                print(message)

            def debug(self, message: str) -> None:
                print(message)

        cli_log = _StdoutLog()

    if args.normalise_only is not None:
        result = normalise_letter(args.normalise_only, log=cli_log)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.plan_only is not None:
        raw = args.plan_only.strip()
        try:
            if raw.startswith("("):
                tree = parse_plan_expression(raw)
            else:
                normalised = normalise_letter(raw, log=cli_log)
                if normalised.get("op") != "plan_town":
                    print(json.dumps(normalised, ensure_ascii=False, indent=2))
                    return
                tree = normalised["tree"]
            print(render_plan(tree))
        except Exception as exc:
            print(json.dumps({"op": "plan", "ok": False,
                              "error": f"{type(exc).__name__}: {exc}"}, indent=2))
        return
    if args.local_test is not None:
        output = asyncio.run(handle_user_query(args.local_test, track_usage=False, log=cli_log))
        print(output)
        return

    print(f"Starting Fetch.ai agent: {agent.name}")
    print(f"Agentverse address: {agent.address}")
    print(f"Agentverse profile: https://agentverse.ai/agents/details/{agent.address}/profile")
    agent.run()


# Module-level agent instance: the Agentverse hosted runner detects this
# variable. Wasmer runs its own entry (wasmer-agent/wasmer_main.py), which
# builds its own instance — never on WASIX, so no stray agent there.
if sys.platform != "wasix":
    agent = create_uagent()


if __name__ == "__main__":
    main()

