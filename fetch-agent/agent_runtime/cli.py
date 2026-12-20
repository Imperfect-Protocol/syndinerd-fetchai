"""Command-line entry point for local tests, normalisation and the agent."""

import argparse
import asyncio
import json
import os
from typing import Any, Callable

from agent_runtime.stdout_logger import StdoutLogger


class CliApplication:
    def __init__(
        self,
        *,
        normalise_letter: Callable[..., dict[str, Any]],
        parse_plan_expression: Callable[[str], dict[str, Any]],
        render_plan: Callable[[dict[str, Any]], str],
        handle_user_query: Callable[..., Any],
        get_agent: Callable[[], Any],
    ) -> None:
        self.normalise_letter = normalise_letter
        self.parse_plan_expression = parse_plan_expression
        self.render_plan = render_plan
        self.handle_user_query = handle_user_query
        self.get_agent = get_agent

    def main(self) -> None:
        args = self._parser().parse_args()
        if args.log_maps:
            os.environ["AGENT_LOG_MAPS_DIR"] = args.log_maps
        cli_log = StdoutLogger() if args.debug else None
        if self._run_mode(args, cli_log):
            return
        self._start_agent()

    def _parser(self) -> argparse.ArgumentParser:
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
        return parser

    def _run_mode(self, args: argparse.Namespace, cli_log: Any) -> bool:
        if args.normalise_only is not None:
            result = self.normalise_letter(args.normalise_only, log=cli_log)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return True
        if args.plan_only is not None:
            self._plan_only(args.plan_only, cli_log)
            return True
        if args.local_test is not None:
            output = asyncio.run(
                self.handle_user_query(args.local_test, track_usage=False, log=cli_log))
            print(output)
            return True
        return False

    def _plan_only(self, text: str, cli_log: Any) -> None:
        raw = text.strip()
        try:
            if raw.startswith("("):
                tree = self.parse_plan_expression(raw)
            else:
                normalised = self.normalise_letter(raw, log=cli_log)
                if normalised.get("op") != "plan_town":
                    print(json.dumps(normalised, ensure_ascii=False, indent=2))
                    return
                tree = normalised["tree"]
            print(self.render_plan(tree))
        except Exception as exc:
            print(json.dumps({
                "op": "plan",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }, indent=2))

    def _start_agent(self) -> None:
        agent = self.get_agent()
        print(f"Starting Fetch.ai agent: {agent.name}")
        print(f"Agentverse address: {agent.address}")
        print(f"Agentverse profile: https://agentverse.ai/agents/details/{agent.address}/profile")
        agent.run()
