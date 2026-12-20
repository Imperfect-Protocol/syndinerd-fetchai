"""Agent-local commands: join, leave, whoami and help."""

from typing import Any

import answer
from agent_runtime.command_parser import LocalCommandParser
from env_config import int_env
from pairing import Binding, PairingStore


class LocalCommandHandler:
    def __init__(self, god: Any, pairings: PairingStore, parser: LocalCommandParser) -> None:
        self.god = god
        self.pairings = pairings
        self.parser = parser

    def run(
        self,
        kind: str,
        sender: str,
        arg: str | None,
        log: Any | None = None,
    ) -> dict[str, Any]:
        handlers = {
            "join": self._join,
            "leave": self._leave,
            "whoami": self._whoami,
            "help": self._help,
        }
        return handlers[kind](sender, arg, log)

    def _join(self, sender: str, code: str | None, log: Any | None) -> dict[str, Any]:
        """Validate a town code via the God's identity endpoint, then bind it."""
        emit = log.info if log is not None else (lambda message: None)
        clean = (code or "").strip().lower()
        if not self.god.configured:
            return self._join_error(
                answer.join_not_configured(),
                ["Retry `join 0x…` once the agent is configured."],
                "not_configured",
            )
        try:
            res = self.god.identity(clean)
        except Exception as exc:
            emit(f"warning: identity request failed: {type(exc).__name__}")
            res = {"error": "unreachable"}
        err = str((res or {}).get("error") or "") if isinstance(res, dict) else "unreachable"
        if err:
            return self._identity_error(err)
        binding = self._binding(clean, res)
        self.pairings.bind(sender, binding)
        return {
            "text": answer.paired(binding.town_name, binding.day, binding.founded),
            "actions": ["`status` for the ledger.", "`build town hall` on a fresh map."],
            "model": "syndinerd-agent",
            "status": "paired",
        }

    def _identity_error(self, err: str) -> dict[str, Any]:
        if "unknown" in err:
            return self._join_error(
                answer.join_unknown_code(),
                ["Copy the `join 0x…` line from the SyndiNERD console.",
                 "Send it here exactly as shown."],
                "unknown_code",
            )
        if "unauthorized" in err:
            return self._join_error(
                answer.join_unauthorized(), ["Retry `join 0x…` later."], "unauthorized")
        return self._join_error(
            answer.join_unreachable(), ["Retry `join 0x…`."], "god_unreachable")

    def _join_error(
        self,
        text: str,
        actions: list[str],
        status: str,
    ) -> dict[str, Any]:
        return {
            "text": text,
            "actions": actions,
            "model": "syndinerd-agent",
            "status": status,
        }

    def _binding(self, clean: str, res: dict[str, Any]) -> Binding:
        return Binding(
            code=clean,
            town_name=str(res.get("playerName") or "your town"),
            day=int(res.get("day") or 0),
            founded=bool(res.get("founded")),
            remaining_tokens=int_env("PAIRING_TOKEN_BUDGET", 20_000),
        )

    def _leave(self, sender: str, _code: str | None, log: Any | None) -> dict[str, Any]:
        had = self.pairings.unbind(sender)
        return {
            "text": answer.left(had),
            "actions": ["`join 0x…` to pair a town."],
            "model": "syndinerd-agent",
            "status": "unpaired" if had else "not_paired",
        }

    def _whoami(self, sender: str, _code: str | None, log: Any | None) -> dict[str, Any]:
        binding = self.pairings.get(sender)
        if binding:
            return {
                "text": answer.whoami_paired(
                    binding.town_name, binding.day,
                    self.parser.abbreviate_code(binding.code), binding.founded),
                "actions": ["`status` for the ledger.", "`leave` to unpair."],
                "model": "syndinerd-agent",
                "status": "completed",
            }
        return {
            "text": answer.whoami_unpaired(),
            "actions": [
                "Open your town at syndinerd.imperfectprotocol.ie.",
                "Send the `join 0x…` line shown in its console.",
            ],
            "model": "syndinerd-agent",
            "status": "not_paired",
        }

    def _help(self, sender: str, _code: str | None, log: Any | None) -> dict[str, Any]:
        """Frozen, actionable help — no LLM."""
        return {
            "text": answer.help_text(),
            "model": "syndinerd-agent",
            "status": "completed",
        }
