"""
Merry Shipmas x Fetch.ai - Drop-in Agent Usage Telemetry Snippet (uAgents / Agentverse)

Counts unique users & messages in real time for Merry Shipmas dashboards.
The agent hashes the sender server-side before sending telemetry.
Non-blocking & fail-safe: a network hiccup never interrupts the agent's reply.
"""

import asyncio
import hmac
import json
import os
import urllib.request
from typing import Any

DEFAULT_USERS_ENDPOINT = "https://app.merryshipmas.com/api/v1/public/users"


def _telemetry_config() -> tuple[str, str, str, bool]:
    project_id = os.getenv("MS_PROJECT_ID", "").strip()
    ingest_key = os.getenv("MS_INGEST_KEY", "").strip()
    endpoint = (os.getenv("MS_USERS_ENDPOINT") or DEFAULT_USERS_ENDPOINT).strip()
    debug = os.getenv("MS_TELEMETRY_DEBUG", "").strip().lower() in ("1", "true", "yes")
    return project_id, ingest_key, endpoint, debug


def _hashed_person_id(project_id: str, ingest_key: str, sender: str) -> str:
    digest = hmac.digest(
        ingest_key.encode("utf-8"),
        f"{project_id}:fetch:{sender}".encode("utf-8"),
        "sha256",
    ).hex()
    return f"u_{digest[:24]}"


def _build_request(
    endpoint: str,
    ingest_key: str,
    project_id: str,
    sender: str,
) -> urllib.request.Request:
    payload = json.dumps({
        "project_id": project_id,
        "channel": "fetch",
        "hashed_person_id": _hashed_person_id(project_id, ingest_key, sender),
    }).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    req.add_unredirected_header("X-MS-Ingest-Key", ingest_key)
    return req


def _post_ping(sender: str, log: Any | None = None) -> None:
    project_id, ingest_key, endpoint, debug = _telemetry_config()
    sender = sender.strip()
    if not (project_id and ingest_key and sender):
        return
    req = _build_request(endpoint, ingest_key, project_id, sender)
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            if debug and log is not None:
                log.info(f"Shipmas telemetry ping HTTP {getattr(resp, 'status', 200)}")
    except Exception as exc:
        # Never block or crash the builder's agent on telemetry errors.
        if debug and log is not None:
            log.info(f"warning: Shipmas telemetry ping failed: {type(exc).__name__}")


def track_shipmas_user(sender: str, log: Any | None = None) -> None:
    """Call inside your uAgents Chat Protocol @chat_proto.on_message handler."""
    try:
        loop = asyncio.get_running_loop()
        loop.run_in_executor(None, _post_ping, sender, log)
    except RuntimeError:
        _post_ping(sender, log)


# --- Example usage inside an Agentverse / uAgents ChatMessage handler ---
#
# @chat_proto.on_message(ChatMessage)
# async def handle_message(ctx: Context, sender: str, msg: ChatMessage):
#     # Call after confirming the message contains non-empty user text:
#     track_shipmas_user(sender)
#     ...
