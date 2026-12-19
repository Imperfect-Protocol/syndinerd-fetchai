"""Automated smoke tests for the SyndiNERD Fetch.ai agent proxy."""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import threading
import time
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# The wasmer-agent package provides wasmer_agent.py (Custom mode + admin endpoints).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "wasmer-agent"))

import agent
import fetch_users_ping


class _MockServer:
    def __init__(self) -> None:
        self.ingest_calls: list[dict] = []
        self.god_calls: list[dict] = []
        self.identity_calls: list[dict] = []
        self.identity_response: dict = {
            "ok": True,
            "code": "0xabc123def456",
            "playerName": "Merry Shipmas",
            "day": 3,
            "founded": True,
            "credits": 10443,
            "population": 24,
        }
        self.god_response: dict = {
            "ok": True,
            "reply": "Day 3. Treasury: 10443 credits. Population 4. Fish 0.",
            "effects": {},
        }
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:
                return

            def _read_json(self) -> dict:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                return json.loads(raw or "{}")

            def _send_json(self, status: int, payload: dict) -> None:
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                body = self._read_json()

                if self.path == "/api/v1/public/users":
                    raw = json.dumps(body)
                    parent.ingest_calls.append(
                        {
                            "ingest_key": self.headers.get("X-MS-Ingest-Key"),
                            "body": body,
                            "raw": raw,
                        }
                    )
                    self._send_json(200, {"ok": True})
                    return

                if self.path == "/agent":
                    parent.god_calls.append(
                        {
                            "path": self.path,
                            "auth": self.headers.get("Authorization"),
                            "body": body,
                        }
                    )
                    resp = parent.god_response
                    status = 401 if resp.get("error") == "unauthorized" else 404 if resp.get("error") in ("unknown code", "unknown_code") else 200
                    self._send_json(status, resp)
                    return

                self._send_json(404, {"error": "not_found"})

            def do_GET(self) -> None:
                if self.path.startswith("/agent/identity"):
                    parent.identity_calls.append({"path": self.path, "auth": self.headers.get("Authorization")})
                    if "0xbad" in self.path:
                        self._send_json(404, {"error": "unknown code"})
                    else:
                        self._send_json(200, parent.identity_response)
                    return
                if self.path.startswith("/agent/maps"):
                    parent.god_calls.append({"path": self.path, "auth": self.headers.get("Authorization")})
                    size = 48
                    self._send_json(200, {
                        "ok": True,
                        "code": "0xabc123def456",
                        "seed": 1,
                        "originI": 0,
                        "originJ": 0,
                        "founded": True,
                        "day": 1,
                        "serverheightmap": {"width": 49, "height": 49, "format": "float32-row-major",
                                            "values": [0.5] * (49 * 49)},
                        "roadsmap": {"width": size, "height": size, "format": "u8-row-major",
                                     "values": [3] * (size * size)},
                        "buildingsmap": {"width": size, "height": size, "format": "u8-row-major",
                                         "values": [0] * (size * size)},
                        "indexmap": {"width": size, "height": size, "format": "i16-row-major",
                                     "values": [0] * (size * size)},
                        "buildingsById": {},
                        "labels": {"tiles": "roadsmap values are painted tile ids"},
                    })
                    return
                if self.path.startswith("/agent/state"):
                    parent.god_calls.append({"path": self.path, "auth": self.headers.get("Authorization")})
                    self._send_json(200, {"ok": True, "city": {"state": {"day": 3, "credits": 10443}}})
                    return
                self._send_json(404, {"error": "not_found"})
        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class FetchAgentSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        agent.reset_state()
        self.mock = _MockServer()
        self._orig_env = dict(os.environ)
        os.environ["SYNDINERD_AGENT_URL"] = self.mock.base_url
        os.environ["SYNDINERD_API_KEY"] = "test-god-key"
        os.environ.pop("SYNDINERD_CODE", None)  # no default town, ever
        os.environ["MS_USERS_ENDPOINT"] = f"{self.mock.base_url}/api/v1/public/users"
        os.environ["MS_PROJECT_ID"] = "proj_fetch_smoke"
        os.environ["MS_INGEST_KEY"] = "test-ingest-key"
        # ensure no real LLM is required
        os.environ.pop("NEBIUS_API_KEY", None)
        os.environ.pop("OPENAI_API_KEY", None)
        # GOD is instantiated at import time; refresh to pick up test env.
        agent.GOD = agent.GodClient()

    def tearDown(self) -> None:
        self.mock.close()
        os.environ.clear()
        os.environ.update(self._orig_env)

    def test_end_to_end_query_proxies_to_god_and_pings(self) -> None:
        sender = "agent1qtestuser0001"
        # pair the sender first (as a real player would)
        agent.PAIRINGS.bind(sender, agent.Binding(code="0xabc123def456", town_name="Merry Shipmas", day=3, founded=True))
        reply = asyncio.run(
            agent.handle_user_query(
                "status",
                sender=sender,
                sla_seconds=5.0,
            )
        )
        self.assertIn("### SyndiNERD God", reply)
        self.assertIn("Treasury: 10443 credits", reply)
        self.assertIn("status: completed", reply)
        self.assertIn("syndinerd-god", reply)

        self.assertEqual(len(self.mock.god_calls), 1)
        call = self.mock.god_calls[0]
        self.assertEqual(call["path"], "/agent")
        self.assertEqual(call["auth"], "Bearer test-god-key")
        self.assertEqual(call["body"], {"code": "0xabc123def456", "command": "status"})

        self.assertEqual(len(self.mock.ingest_calls), 1)
        ping = self.mock.ingest_calls[0]
        self.assertNotIn(sender, ping["raw"])
        self.assertEqual(ping["ingest_key"], "test-ingest-key")
        self.assertEqual(
            ping["body"],
            {
                "project_id": "proj_fetch_smoke",
                "channel": "fetch",
                "hashed_person_id": "u_a0eb0eec4d4e80f19fc410b5",
            },
        )

    def test_join_binds_sender_and_routes_followups(self) -> None:
        reply = asyncio.run(
            agent.handle_user_query(
                "@syndinerd join 0xabc123def456",
                sender="agent1qpair",
                sla_seconds=5.0,
                track_usage=False,
            )
        )
        self.assertIn("Paired with Merry Shipmas", reply)
        self.assertEqual(len(self.mock.identity_calls), 1)
        self.assertEqual(len(self.mock.god_calls), 0)  # join never proxies to the God

        # follow-up game command uses the bound code (now a deterministic
        # next_day plan: the live loop may batch several God calls)
        asyncio.run(agent.handle_user_query("advance day", sender="agent1qpair", sla_seconds=5.0, track_usage=False))
        self.assertGreaterEqual(len(self.mock.god_calls), 1)
        self.assertEqual({c["body"]["code"] for c in self.mock.god_calls if "body" in c}, {"0xabc123def456"})

    def test_join_tolerates_decorated_commands_from_peer_agents(self) -> None:
        decorated = [
            "join 0x41ebbced42084714.",        # trailing punctuation
            "```join 0x41ebbced42084714```",   # code fence
            "join `0x41ebbced42084714`",       # backticks
            '"join 0x41ebbced42084714"',       # quotes
            "please join 0x41ebbced42084714",  # polite sentence
            "Join 0X41EBBCED42084714 now",     # case + trailing word
        ]
        for text in decorated:
            local = agent.match_local_command(text)
            self.assertIsNotNone(local, f"no match for {text!r}")
            self.assertEqual(local[0], "join")
            self.assertEqual(local[1], "0x41ebbced42084714")
        # one hex token plus a join/pair/code keyword: pairing intent wins
        # (mirrors the bare-hex-is-a-join rule), but two hex tokens is
        # ambiguous and must never fire.
        self.assertEqual(agent.match_local_command("0x41ebbced42084714 was a code"), ("join", "0x41ebbced42084714"))
        self.assertIsNone(agent.match_local_command("compare 0x41ebbced42084714 and 0x41ebbced42084715"))

    def test_whoami_reports_town_without_echoing_full_code(self) -> None:
        asyncio.run(agent.handle_user_query("@syndinerd join 0xabc123def456", sender="agent1qwho", sla_seconds=5.0, track_usage=False))
        reply = asyncio.run(agent.handle_user_query("whoami", sender="agent1qwho", sla_seconds=5.0, track_usage=False))
        self.assertIn("Merry Shipmas", reply)
        self.assertNotIn("0xabc123def456", reply)  # full code is never echoed

    def test_self_check_is_local_and_reports_health(self) -> None:
        reply = asyncio.run(
            agent.handle_user_query(
                "self check",
                sender="agent1qselfcheck",
                sla_seconds=5.0,
                track_usage=True,  # must still not ping: self check stays local
            )
        )
        self.assertIn("Agent is alive and kicking", reply)
        self.assertIn("self check passed", reply)
        self.assertIn("god: configured", reply)
        self.assertIn("llm: not configured", reply)
        self.assertIn("pairing: not paired", reply)
        self.assertIn("pending plan: no", reply)
        self.assertIn("status: ok", reply)
        self.assertIn("syndinerd-agent", reply)
        # never leaves the agent: no God, no identity, no telemetry
        self.assertEqual(self.mock.god_calls, [])
        self.assertEqual(self.mock.identity_calls, [])
        self.assertEqual(self.mock.ingest_calls, [])

    def test_self_check_reports_llm_configured_without_calling_it(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        reply = asyncio.run(
            agent.handle_user_query("self check", sender="agent1qselfllm",
                                    sla_seconds=5.0, track_usage=False)
        )
        self.assertIn("llm: configured (test-model)", reply)
        self.assertEqual(self.mock.god_calls, [])

    def test_self_check_tolerates_handle_prefix_and_variants(self) -> None:
        for text in ("@syndinerd self check", "self-check", "self_check", "Self Check"):
            reply = asyncio.run(
                agent.handle_user_query(text, sender="agent1qvariant",
                                        sla_seconds=5.0, track_usage=False)
            )
            self.assertIn("Agent is alive and kicking", reply, text)
        self.assertEqual(self.mock.god_calls, [])

    def test_self_check_reports_pairing_without_full_code(self) -> None:
        agent.PAIRINGS.bind("agent1qselfpaired", agent.Binding(
            code="0xabc123def456", town_name="Merry Shipmas", day=3, founded=True))
        reply = asyncio.run(
            agent.handle_user_query("self check", sender="agent1qselfpaired",
                                    sla_seconds=5.0, track_usage=False)
        )
        self.assertIn("Merry Shipmas", reply)
        self.assertNotIn("0xabc123def456", reply)

    def test_self_check_timeout_constant_is_15s(self) -> None:
        self.assertEqual(agent.SELF_CHECK_TIMEOUT_SECONDS, 15.0)

    def test_self_check_unknown_target_returns_usage(self) -> None:
        reply = asyncio.run(
            agent.handle_user_query("self check weather", sender="agent1qselfunknown",
                                    sla_seconds=5.0, track_usage=False)
        )
        self.assertIn("Unknown self check target", reply)
        self.assertEqual(self.mock.god_calls, [])
        self.assertEqual(self.mock.ingest_calls, [])

    def test_self_check_nebius_says_hello(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        with patch.object(agent, "complete_sync",
                          return_value={"text": "Hello!", "model": "test-model",
                                        "provider": "nebius", "latency_ms": 12}) as call:
            reply = asyncio.run(
                agent.handle_user_query("self check nebius", sender="agent1qselfnebius",
                                        sla_seconds=5.0, track_usage=False)
            )
        self.assertIn("nebius: ok", reply)
        self.assertIn('replied "Hello!"', reply)
        self.assertIn("test-model", reply)
        self.assertIn("status: ok", reply)
        self.assertEqual(self.mock.god_calls, [])
        self.assertEqual(self.mock.ingest_calls, [])
        # the prompt asked Nebius to say hello, with the 15s timeout
        self.assertIn("hello", call.call_args.args[0].lower())
        self.assertEqual(call.call_args.kwargs["timeout_seconds"], 15.0)

    def test_self_check_nebius_not_configured(self) -> None:
        reply = asyncio.run(
            agent.handle_user_query("self check nebius", sender="agent1qselfnoconf",
                                    sla_seconds=5.0, track_usage=False)
        )
        self.assertIn("nebius: not configured", reply)
        self.assertIn("status: not_configured", reply)
        self.assertEqual(self.mock.god_calls, [])

    def test_self_check_nebius_times_out_as_service_unavailable(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"

        def slow_hello(*_args, **_kwargs):
            time.sleep(1.0)
            return {"text": "too late", "model": "test-model"}

        originals = agent.SELF_CHECK_TIMEOUT_SECONDS
        agent.SELF_CHECK_TIMEOUT_SECONDS = 0.25
        try:
            with patch.object(agent, "complete_sync", side_effect=slow_hello):
                # SLA guard is shorter than the probe timeout: the self check's
                # own timeout must win and return the structured reply
                reply = asyncio.run(
                    agent.handle_user_query("self check nebius", sender="agent1qselfnebtimeout",
                                            sla_seconds=0.1, track_usage=False)
                )
        finally:
            agent.SELF_CHECK_TIMEOUT_SECONDS = originals
        self.assertIn("service unavailable", reply)
        self.assertIn("timed out after 0.25s", reply)
        self.assertIn("status: service_unavailable", reply)
        self.assertNotIn("Fast Fallback", reply)

    def test_self_check_app_pings_the_app_get(self) -> None:
        reply = asyncio.run(
            agent.handle_user_query("self check app", sender="agent1qselfapp",
                                    sla_seconds=5.0, track_usage=False)
        )
        self.assertIn("app: ok", reply)
        self.assertIn("HTTP 200", reply)
        self.assertIn("status: ok", reply)
        # one GET to the app's agent door, never a God command or telemetry
        self.assertEqual(len(self.mock.identity_calls), 1)
        self.assertEqual(self.mock.god_calls, [])
        self.assertEqual(self.mock.ingest_calls, [])

    def test_self_check_app_times_out_as_service_unavailable(self) -> None:
        def slow_ping(*_args, **_kwargs):
            time.sleep(1.0)
            return {"ok": True, "status": 200, "latency_ms": 1}

        originals = agent.SELF_CHECK_TIMEOUT_SECONDS
        agent.SELF_CHECK_TIMEOUT_SECONDS = 0.25
        try:
            with patch.object(agent.GOD, "ping", side_effect=slow_ping):
                reply = asyncio.run(
                    agent.handle_user_query("self check app", sender="agent1qselfapptimeout",
                                            sla_seconds=5.0, track_usage=False)
                )
        finally:
            agent.SELF_CHECK_TIMEOUT_SECONDS = originals
        self.assertIn("service unavailable", reply)
        self.assertIn("timed out after 0.25s", reply)
        self.assertIn("status: service_unavailable", reply)

    def test_self_check_app_unreachable_is_service_unavailable(self) -> None:
        with patch.object(agent.GOD, "ping",
                          return_value={"ok": False, "status": None, "latency_ms": 3,
                                        "error": "URLError: Connection refused"}):
            reply = asyncio.run(
                agent.handle_user_query("self check app", sender="agent1qselfappdown",
                                        sla_seconds=5.0, track_usage=False)
            )
        self.assertIn("service unavailable", reply)
        self.assertIn("Connection refused", reply)
        self.assertIn("status: service_unavailable", reply)

    def test_join_unknown_code_refuses_without_binding(self) -> None:
        reply = asyncio.run(
            agent.handle_user_query("join 0xbad0000bad", sender="agent1qbad", sla_seconds=5.0, track_usage=False)
        )
        self.assertIn("doesn't match a town", reply.lower())
        # no binding: a follow-up command does not use the bad code
        asyncio.run(agent.handle_user_query("status", sender="agent1qbad", sla_seconds=5.0, track_usage=False))
        last = self.mock.god_calls[-1]["body"]["code"] if self.mock.god_calls else None
        self.assertNotEqual(last, "0xbad0000bad")

    def test_pairing_survives_hosted_global_reset(self) -> None:
        class FakeStorage:
            """Mimics ctx.storage: the only state that survives invocation resets."""

            def __init__(self) -> None:
                self.kv: dict[str, dict] = {}

            def get(self, key: str):
                return self.kv.get(key)

            def set(self, key: str, value: dict) -> None:
                self.kv[key] = value

            def remove(self, key: str) -> None:
                self.kv.pop(key, None)

        storage = FakeStorage()
        sender = "agent1qpersist"

        # invocation 1: join (fresh process, empty in-memory store)
        asyncio.run(agent.handle_user_query("join 0xabc123def456", sender=sender, sla_seconds=5.0, track_usage=False))
        agent.persist_pairing(storage, sender)
        agent.PAIRINGS.reset()  # hosted runner drops globals after the invocation

        # invocation 2: a game command must still use the paired code
        agent.load_persisted_pairing(storage, sender)
        asyncio.run(agent.handle_user_query("advance day", sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertGreaterEqual(len(self.mock.god_calls), 1)
        self.assertEqual({c["body"]["code"] for c in self.mock.god_calls if "body" in c}, {"0xabc123def456"})

        # invocation 3: leave clears the persisted binding too
        agent.load_persisted_pairing(storage, sender)
        asyncio.run(agent.handle_user_query("leave", sender=sender, sla_seconds=5.0, track_usage=False))
        agent.persist_pairing(storage, sender)
        self.assertNotIn(agent._pairing_key(sender), storage.kv)
        agent.PAIRINGS.reset()
        agent.load_persisted_pairing(storage, sender)
        self.assertIsNone(agent.PAIRINGS.get(sender))

    def test_leave_clears_binding(self) -> None:
        asyncio.run(agent.handle_user_query("join 0xabc123def456", sender="agent1qleave", sla_seconds=5.0, track_usage=False))
        reply = asyncio.run(agent.handle_user_query("leave", sender="agent1qleave", sla_seconds=5.0, track_usage=False))
        self.assertIn("unpaired", reply)
        reply2 = asyncio.run(agent.handle_user_query("whoami", sender="agent1qleave", sla_seconds=5.0, track_usage=False))
        self.assertIn("not paired", reply2.lower())

    def test_plan_reply_shows_nebius_telemetry_badge(self) -> None:
        from town_loop import LoopResult
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        telemetry = {"model": "nebius/live-model", "latency_ms": 321,
                     "prompt_tokens": 100, "completion_tokens": 50,
                     "tokens_per_sec": 155.8}
        sender = "agent1qbadge"
        agent.PAIRINGS.bind(sender, agent.Binding(code="0xabc123def456",
                                                  town_name="T", day=3, founded=True))
        with patch("normalise._llm_text_call", return_value=("build_house", 40, telemetry)), \
             patch.object(agent, "run_plan", return_value=LoopResult(
                 "done", ["build house"], [], "the wish is satisfied", day=3, credits=1000)):
            reply = asyncio.run(agent.handle_user_query(
                "Dear Artificial God, build a house", sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertIn("Nebius Token Factory | nebius/live-model | 321 ms | 155.8 tok/s", reply)
        self.assertEqual([c for c in self.mock.god_calls if c.get("path") == "/agent"], [])

    def test_badge_values_vary_with_telemetry(self) -> None:
        from town_loop import LoopResult
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        sender = "agent1qbadge2"
        agent.PAIRINGS.bind(sender, agent.Binding(code="0xabc123def456",
                                                  town_name="T", day=3, founded=True))
        telemetry = {"model": "nebius/other-model", "latency_ms": 88,
                     "prompt_tokens": 5, "completion_tokens": 20,
                     "tokens_per_sec": 227.3}
        with patch("normalise._llm_text_call", return_value=("build_house", 25, telemetry)), \
             patch.object(agent, "run_plan", return_value=LoopResult(
                 "done", ["build house"], [], "the wish is satisfied", day=3, credits=1000)):
            reply = asyncio.run(agent.handle_user_query(
                "Dear Artificial God, build a house", sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertIn("Nebius Token Factory | nebius/other-model | 88 ms | 227.3 tok/s", reply)
        self.assertNotIn("nebius/live-model", reply)

    def test_badge_omits_tps_and_is_silent_without_telemetry(self) -> None:
        from town_loop import LoopResult
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        sender = "agent1qbadge3"
        agent.PAIRINGS.bind(sender, agent.Binding(code="0xabc123def456",
                                                  town_name="T", day=3, founded=True))
        telemetry = {"model": "nebius/no-tps", "latency_ms": 120,
                     "prompt_tokens": 5, "completion_tokens": 0}
        with patch("normalise._llm_text_call", return_value=("build_house", 25, telemetry)), \
             patch.object(agent, "run_plan", return_value=LoopResult(
                 "done", ["build house"], [], "the wish is satisfied", day=3, credits=1000)):
            reply = asyncio.run(agent.handle_user_query(
                "Dear Artificial God, build a house", sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertIn("Nebius Token Factory | nebius/no-tps | 120 ms", reply)
        self.assertNotIn("tok/s", reply)
        # telemetry missing -> no badge line at all
        with patch("normalise._llm_text_call", return_value=("build_house", 25, None)), \
             patch.object(agent, "run_plan", return_value=LoopResult(
                 "done", ["build house"], [], "the wish is satisfied", day=3, credits=1000)):
            reply2 = asyncio.run(agent.handle_user_query(
                "Dear Artificial God, build a house", sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertNotIn("Nebius Token Factory", reply2)

    def test_unpaired_freeform_join_via_llm(self) -> None:
        """No join/pair/code keyword at all: only the LLM can read the intent."""
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        sender = "agent1qfreepair"
        with patch("normalise._llm_text_call", return_value=("(join 0xabc123def456)", 30, None)):
            reply = asyncio.run(agent.handle_user_query(
                "0xabc123def456 — I would like to connect that.",
                sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertIn("Paired with Merry Shipmas", reply)
        self.assertEqual(len(self.mock.identity_calls), 1)

    def test_freeform_status_proxies_clean_status(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        sender = "agent1qfreestatus"
        agent.PAIRINGS.bind(sender, agent.Binding(code="0xabc123def456",
                                                  town_name="T", day=3, founded=True))
        with patch("normalise._llm_text_call", return_value=("status", 20, None)):
            reply = asyncio.run(agent.handle_user_query(
                "so how is my town doing these days?",
                sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertEqual(len(self.mock.god_calls), 1)
        self.assertEqual(self.mock.god_calls[0]["body"]["command"], "status")
        self.assertIn("Treasury", reply)

    def test_rules_question_answers_locally_without_god_call(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        sender = "agent1qrules"
        agent.PAIRINGS.bind(sender, agent.Binding(code="0xabc123def456",
                                                  town_name="T", day=3, founded=True))
        with patch("normalise._llm_text_call", return_value=("rules", 20, None)):
            reply = asyncio.run(agent.handle_user_query(
                "how do people and profit work in this game?",
                sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertIn("How SyndiNERD works", reply)
        self.assertIn("houses 8 settlers", reply)
        self.assertEqual(len(self.mock.god_calls), 0)

    def test_direct_god_proxy_reply_has_no_badge(self) -> None:
        sender = "agent1qbadgedirect"
        agent.PAIRINGS.bind(sender, agent.Binding(code="0xabc123def456",
                                                  town_name="T", day=3, founded=True))
        # LLM not configured -> normalise returns llm_not_configured -> direct God proxy
        reply = asyncio.run(agent.handle_user_query(
            "status", sender=sender, sla_seconds=5.0, track_usage=False))
        self.assertIn("Treasury: 10443 credits", reply)
        self.assertNotIn("Nebius Token Factory", reply)

    def test_missing_code_asks_user(self) -> None:
        reply = asyncio.run(agent.handle_user_query("build a market", sender="agent1qnocode", track_usage=False))
        self.assertIn("join 0x", reply.lower())
        self.assertIn("syndinerd.imperfectprotocol.ie", reply)
        self.assertNotIn("status: needs_code", reply)  # plain Kitana-readable answer
        self.assertEqual(self.mock.god_calls, [])

    def test_unauthorized_is_reported_cleanly(self) -> None:
        agent.PAIRINGS.bind("agent1qauth", agent.Binding(code="0xabc123def456", town_name="T", day=1, founded=True))
        self.mock.god_response = {"error": "unauthorized"}
        reply = asyncio.run(agent.handle_user_query("status", sender="agent1qauth", track_usage=False))
        self.assertIn("not accepted", reply.lower())
        self.assertIn("status: unauthorized", reply)
        self.assertNotIn("test-god-key", reply)

    def test_unknown_code_is_reported_cleanly(self) -> None:
        agent.PAIRINGS.bind("agent1qbadcode", agent.Binding(code="0xabc123def456", town_name="T", day=1, founded=True))
        self.mock.god_response = {"error": "unknown code"}
        reply = asyncio.run(agent.handle_user_query("status", sender="agent1qbadcode", track_usage=False))
        self.assertIn("doesn't match a town", reply.lower())
        self.assertIn("status: unknown_code", reply)

    def test_maps_client_uses_bearer_header(self) -> None:
        agent.PAIRINGS.bind("agent1qmaps", agent.Binding(code="0xabc123def456", town_name="T", day=1, founded=True))
        maps = agent.GOD.maps("0xabc123def456")
        self.assertTrue(maps.get("ok"))
        self.assertEqual(len(maps["roadsmap"]["values"]), 48 * 48)
        call = self.mock.god_calls[-1]
        self.assertEqual(call["path"], "/agent/maps?code=0xabc123def456")
        self.assertEqual(call["auth"], "Bearer test-god-key")

    def test_session_control_frames_extract_empty_text_and_skip_telemetry(self) -> None:
        frames = [
            SimpleNamespace(type="start-session"),
            SimpleNamespace(type="end-session"),
            SimpleNamespace(type="text", text="   "),
        ]
        self.assertEqual(agent.extract_user_text(frames), "")
        reply = asyncio.run(agent.handle_user_query("   ", sender="agent1qempty", track_usage=True))
        self.assertEqual(reply, "")
        self.assertEqual(self.mock.ingest_calls, [])
        self.assertEqual(self.mock.god_calls, [])

    def test_placeholder_seed_detection(self) -> None:
        self.assertTrue(agent.is_placeholder_seed(""))
        self.assertTrue(agent.is_placeholder_seed("replace-with-a-unique-random-seed-phrase"))
        self.assertFalse(agent.is_placeholder_seed("9f86d081884c7d659a2feaa0c55ad015"))

    def test_sla_timeout_guard_returns_fast_fallback(self) -> None:
        async def slow_worker(_prompt: str) -> dict:
            await asyncio.sleep(2.0)
            return {"text": "too late", "model": "slow", "latency_ms": 2000}

        started = time.perf_counter()
        reply = asyncio.run(
            agent.handle_user_query(
                "Slow request",
                sender="agent1qslowtest",
                sla_seconds=0.15,
                worker=slow_worker,
                track_usage=False,
            )
        )
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 0.8)
        self.assertIn("Fast Fallback (SLA Guard Triggered)", reply)
        self.assertIn("status: fallback_timeout", reply)

    def test_telemetry_never_raises_on_network_failure(self) -> None:
        with patch("urllib.request.urlopen", side_effect=OSError("unreachable")) as request:
            fetch_users_ping._post_ping("agent1qunreachable")
        request.assert_called_once()

    def test_local_test_cli_does_not_track(self) -> None:
        agent.PAIRINGS.bind("local-tester", agent.Binding(code="0xabc123def456", town_name="T", day=1, founded=True))
        output = io.StringIO()
        with (
            patch("sys.argv", ["agent.py", "--local-test", "status"]),
            redirect_stdout(output),
        ):
            agent.main()
        self.assertIn("status: completed", output.getvalue())
        self.assertEqual(self.mock.ingest_calls, [])
        self.assertEqual(len(self.mock.god_calls), 1)

    def test_not_configured_returns_clear_message(self) -> None:
        os.environ.pop("SYNDINERD_AGENT_URL", None)
        os.environ.pop("SYNDINERD_API_KEY", None)
        agent.GOD = agent.GodClient()  # refresh config from env
        reply = asyncio.run(agent.handle_user_query("status", sender="agent1qcfg", track_usage=False))
        self.assertIn("not configured", reply.lower())
        self.assertIn("status: not_configured", reply)
        self.assertEqual(self.mock.god_calls, [])


if __name__ == "__main__":
    unittest.main()
