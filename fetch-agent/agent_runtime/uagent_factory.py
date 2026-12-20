"""Construct the uAgents Agent + Chat Protocol instance."""

import asyncio
import os
import sys
import threading
from typing import Any, Callable

from agent_runtime.chat_protocol import ChatProtocolHandler
from env_config import int_env


class UAgentFactory:
    def __init__(
        self,
        *,
        extract_user_text: Callable[[Any], str],
        match_local_command: Callable[[str], tuple[str, str | None] | None],
        strip_handle_prefix: Callable[[str], str],
        load_persisted_pairing: Callable[..., None],
        load_persisted_plan: Callable[..., None],
        persist_pairing: Callable[..., None],
        persist_pending_plan: Callable[..., None],
        track_shipmas_user: Callable[..., None],
        handle_user_query: Callable[..., Any],
    ) -> None:
        self._wiring = {
            "extract_user_text": extract_user_text,
            "match_local_command": match_local_command,
            "strip_handle_prefix": strip_handle_prefix,
            "load_persisted_pairing": load_persisted_pairing,
            "load_persisted_plan": load_persisted_plan,
            "persist_pairing": persist_pairing,
            "persist_pending_plan": persist_pending_plan,
            "track_shipmas_user": track_shipmas_user,
            "handle_user_query": handle_user_query,
        }

    def create(self, endpoint: str | None = None) -> Any:
        from uagents import Agent

        self._ensure_event_loop()
        return self.attach(self._build_agent(Agent, endpoint))

    def attach(self, agent: Any) -> Any:
        """Attach the SyndiNERD chat protocol to an existing Agent instance."""
        from uagents import Protocol
        from uagents_core.contrib.protocols.chat import (
            ChatAcknowledgement,
            ChatMessage,
            EndSessionContent,
            StartSessionContent,
            TextContent,
            chat_protocol_spec,
        )

        chat_proto = Protocol(spec=chat_protocol_spec)
        handler = ChatProtocolHandler(
            chat_ack_cls=ChatAcknowledgement,
            chat_message_cls=ChatMessage,
            start_session_cls=StartSessionContent,
            end_session_cls=EndSessionContent,
            text_content_cls=TextContent,
            **self._wiring,
        )

        @chat_proto.on_message(ChatMessage)
        async def on_chat_message(ctx, sender, msg):
            await handler.on_chat_message(ctx, sender, msg)

        @chat_proto.on_message(ChatAcknowledgement)
        async def on_ack(ctx, sender, msg):
            await handler.on_ack(ctx, sender, msg)

        agent.include(chat_proto, publish_manifest=True)
        return agent

    def _ensure_event_loop(self) -> None:
        # Python 3.12+ removed implicit event loop creation; create one
        # explicitly so uagents' Agent.__init__ can find a loop in this thread.
        if sys.version_info >= (3, 12) and threading.current_thread() is threading.main_thread():
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                asyncio.set_event_loop(asyncio.new_event_loop())

    def _build_agent(self, agent_cls: Any, endpoint: str | None) -> Any:
        seed = os.getenv("AGENT_SEED", "").strip()
        if seed:
            return self._seeded_agent(agent_cls, seed, endpoint)
        # Hosted on Agentverse: the platform manages identity/mailbox, no seed.
        name = os.getenv("AGENT_NAME", "shipmas-specialist")
        if endpoint:
            return agent_cls(name=name, endpoint=[endpoint], mailbox=False)
        return agent_cls(name=name)

    def _seeded_agent(self, agent_cls: Any, seed: str, endpoint: str | None) -> Any:
        # Local run: derive a stable identity from AGENT_SEED.
        agent_kwargs: dict[str, Any] = {
            "name": os.getenv("AGENT_NAME", "shipmas-specialist"),
            "seed": seed,
            "port": int_env("AGENT_PORT", 8001),
        }
        if endpoint:
            agent_kwargs["endpoint"] = [endpoint]
            agent_kwargs["mailbox"] = False
        else:
            agent_kwargs["mailbox"] = os.getenv("AGENT_MAILBOX", "true").lower() == "true"
        return agent_cls(**agent_kwargs)
