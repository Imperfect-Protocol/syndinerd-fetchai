"""Route one message: local commands first, then the God proxy."""

import asyncio
from typing import Any, Awaitable, Callable

from agent_runtime.command_parser import LocalCommandParser


class SpecialistRouter:
    def __init__(
        self,
        *,
        parser: LocalCommandParser,
        run_local_command: Callable[..., dict[str, Any]],
        run_god_task: Callable[..., dict[str, Any]],
    ) -> None:
        self.parser = parser
        self.run_local_command = run_local_command
        self.run_god_task = run_god_task

    async def route(
        self,
        user_text: str,
        *,
        history: list[dict[str, str]] | None = None,
        sender: str = "local-tester",
        log: Any | None = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        text = self.parser.strip_handle_prefix((user_text or "").strip())
        local = self.parser.match_local_command(text)
        if local:
            kind, arg = local
            return await asyncio.to_thread(
                self.run_local_command, kind, sender, arg, log)
        return await asyncio.to_thread(
            self.run_god_task, text, sender=sender, log=log, deadline=deadline)
