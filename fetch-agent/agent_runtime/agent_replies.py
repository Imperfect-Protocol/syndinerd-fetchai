"""Deterministic reply shaping for the SyndiNERD agent."""

from typing import Any, Sequence

import answer
from town.assets import ASSETS, BOATS_PER_DOCK, COMMAND_LABELS


class AgentReplies:
    def format_structured_reply(
        self,
        *,
        title: str,
        summary: str,
        actions: Sequence[str] = (),
        model: str = "unconfigured",
        latency_ms: int = 0,
        status: str = "completed",
    ) -> str:
        """Build a crisp structured reply readable in ASI:One chat cards."""
        lines = [f"### {title}", "", summary.strip()]
        if actions:
            lines.extend(["", "**Next actions:**"])
            for idx, action in enumerate(actions, start=1):
                lines.append(f"{idx}. {action}")
        lines.extend([
            "",
            f"`status: {status} | model: {model} | latency: {latency_ms} ms`",
        ])
        return "\n".join(lines)

    def compress_commands(self, commands: list[str]) -> list[str]:
        """Collapse runs of identical commands: next day ×15."""
        runs: list[list[Any]] = []  # [command, count]
        for command in commands:
            if runs and runs[-1][0] == command:
                runs[-1][1] += 1
            else:
                runs.append([command, 1])
        return [
            command if count == 1 else f"{command} ×{count}"
            for command, count in runs
        ]

    def telemetry_badge(self, telemetry: Any) -> str:
        """One-line real runtime telemetry badge; empty when missing."""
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

    def god_error_result(self, err: str) -> dict[str, Any]:
        if err == "unauthorized":
            return self._god_error(
                "I can't reach the God (server key not accepted). Check SYNDINERD_API_KEY on the agent and server.",
                ["Verify SYNDINERD_API_KEY is set correctly.", "Retry `status` once the key is fixed."],
                "unauthorized",
            )
        if err == "unknown code" or err == "unknown_code":
            return self._god_error(
                "That code doesn't match a town. Check the 0x… code in the SyndiNERD navbar.",
                ["Paste the correct town code (0x...).", "Open your town and copy the code from the navbar."],
                "unknown_code",
            )
        if err.startswith("http_") or err == "bad_request":
            return self._god_error(
                "The God server didn't answer that request cleanly. Try again in a moment.",
                ["Retry `status`.", "Send the command again with a concrete request."],
                "god_error",
            )
        return self._god_error(
            "The God server didn't answer. Try again in a moment.",
            ["Retry `status`.", "Check SYNDINERD_AGENT_URL is reachable."],
            "god_error",
        )

    def _god_error(
        self,
        text: str,
        actions: list[str],
        status: str,
    ) -> dict[str, Any]:
        return {
            "text": text,
            "actions": actions,
            "model": "syndinerd-god",
            "status": status,
        }

    def rules_reply(self) -> dict[str, Any]:
        """Deterministic game-rules summary compiled from the live asset table."""
        lines = self._rules_intro() + ["- Buildings:"]
        for kind, asset in sorted(ASSETS.items()):
            lines.append(self._rule_line(kind, asset))
        return {
            "text": "\n".join(lines),
            "actions": ["Ask for `status`.", "Tell me what to build next."],
            "model": "syndinerd-agent",
            "status": "completed",
        }

    def _rules_intro(self) -> list[str]:
        return [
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
        ]

    def _rule_line(self, kind: str, asset: dict[str, Any]) -> str:
        label = str(COMMAND_LABELS.get(kind, kind))
        people = int(asset.get("people") or 0)
        requires = [str(r) for r in (asset.get("requires") or [])]
        req = f"; needs {', '.join(requires)} started" if requires else ""
        if kind in ("town_hall", "house"):
            return f"  - {label}: houses {people} settlers{req}"
        return f"  - {label}: staff {people}{req}"

    def ask_for_code(self) -> dict[str, Any]:
        return {
            "text": answer.ask_for_code(),
            "actions": [
                "Open your town and copy the `join 0x…` line from its console.",
                "Then ask for `status` or tell me what to build.",
            ],
            "model": "syndinerd-god",
            "status": "needs_code",
        }
