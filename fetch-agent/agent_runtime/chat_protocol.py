"""uAgents Chat Protocol message handler for the SyndiNERD agent."""

import asyncio
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4


class ChatProtocolHandler:
    def __init__(
        self,
        *,
        chat_ack_cls: Any,
        chat_message_cls: Any,
        start_session_cls: Any,
        end_session_cls: Any,
        text_content_cls: Any,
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
        self.chat_ack_cls = chat_ack_cls
        self.chat_message_cls = chat_message_cls
        self.start_session_cls = start_session_cls
        self.end_session_cls = end_session_cls
        self.text_content_cls = text_content_cls
        self.extract_user_text = extract_user_text
        self.match_local_command = match_local_command
        self.strip_handle_prefix = strip_handle_prefix
        self.load_persisted_pairing = load_persisted_pairing
        self.load_persisted_plan = load_persisted_plan
        self.persist_pairing = persist_pairing
        self.persist_pending_plan = persist_pending_plan
        self.track_shipmas_user = track_shipmas_user
        self.handle_user_query = handle_user_query

    async def on_chat_message(self, ctx: Any, sender: str, msg: Any) -> None:
        await self._acknowledge(ctx, sender, msg)
        self._log_session_frames(ctx, msg)
        user_text = self.extract_user_text(msg.content)
        if not user_text:
            return
        ctx.logger.info(f"Handling inbound text ({len(user_text)} chars)")
        await self._rehydrate(ctx, sender)
        self._track_usage(ctx, sender, user_text)
        reply_text = await self.handle_user_query(
            user_text, sender=sender, track_usage=False, log=ctx.logger)
        await self._persist(ctx, sender)
        await self._send_reply(ctx, sender, reply_text)

    async def on_ack(self, ctx: Any, sender: str, msg: Any) -> None:
        ctx.logger.debug(f"Ack for {msg.acknowledged_msg_id}")

    async def _acknowledge(self, ctx: Any, sender: str, msg: Any) -> None:
        # Immediate acknowledgement so ASI:One knows the agent is alive.
        try:
            await asyncio.wait_for(
                ctx.send(
                    sender,
                    self.chat_ack_cls(
                        timestamp=datetime.now(timezone.utc),
                        acknowledged_msg_id=msg.msg_id,
                    ),
                ),
                timeout=10.0,
            )
        except asyncio.TimeoutError:
            ctx.logger.info("warning: acknowledgement send timed out (10s)")

    def _log_session_frames(self, ctx: Any, msg: Any) -> None:
        for item in msg.content:
            if isinstance(item, self.start_session_cls):
                ctx.logger.info(f"Chat session started (msg_id={msg.msg_id})")
            elif isinstance(item, self.end_session_cls):
                ctx.logger.info(f"Chat session ended (msg_id={msg.msg_id})")

    async def _rehydrate(self, ctx: Any, sender: str) -> None:
        # Hosted runners reset globals between invocations: storage calls run
        # in a worker thread under a timeout so a wedged platform storage
        # never blocks the event loop and stalls the envelope queue.
        try:
            await asyncio.wait_for(
                asyncio.to_thread(
                    self.load_persisted_pairing, ctx.storage, sender, ctx.logger),
                timeout=5.0,
            )
            await asyncio.wait_for(
                asyncio.to_thread(
                    self.load_persisted_plan, ctx.storage, sender, ctx.logger),
                timeout=5.0,
            )
        except asyncio.TimeoutError:
            ctx.logger.info("warning: storage rehydration timed out (5s); continuing cold")

    def _track_usage(self, ctx: Any, sender: str, user_text: str) -> None:
        # Non-blocking Merry Shipmas usage ping (only for real user text
        # messages; `self check` stays strictly local — no external calls).
        local = self.match_local_command(self.strip_handle_prefix(user_text.strip()))
        if not (local and local[0] == "self_check"):
            self.track_shipmas_user(sender, log=ctx.logger)

    async def _persist(self, ctx: Any, sender: str) -> None:
        try:
            await asyncio.wait_for(
                asyncio.to_thread(
                    self.persist_pairing, ctx.storage, sender, ctx.logger),
                timeout=5.0,
            )
            await asyncio.wait_for(
                asyncio.to_thread(
                    self.persist_pending_plan, ctx.storage, sender, ctx.logger),
                timeout=5.0,
            )
        except asyncio.TimeoutError:
            ctx.logger.info("warning: storage persist timed out (5s); skipping")

    async def _send_reply(self, ctx: Any, sender: str, reply_text: str) -> None:
        # Reply send also gets a timeout: never let a wedged mailbox stall
        # the envelope queue for every later sender.
        try:
            await asyncio.wait_for(
                ctx.send(
                    sender,
                    self.chat_message_cls(
                        timestamp=datetime.now(timezone.utc),
                        msg_id=uuid4(),
                        content=[self.text_content_cls(type="text", text=reply_text)],
                    ),
                ),
                timeout=10.0,
            )
        except asyncio.TimeoutError:
            ctx.logger.info("warning: reply send timed out (10s)")
