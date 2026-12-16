"""Automated smoke tests for the SyndiNERD Fetch.ai agent proxy."""

from __future__ import annotations

import asyncio
import io
import json
import os
import threading
import time
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import agent
import fetch_users_ping


class _MockServer:
    def __init__(self) -> None:
        self.ingest_calls: list[dict] = []
        self.god_calls: list[dict] = []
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
                if self.path.startswith("/agent/state") or self.path.startswith("/agent/identity"):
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
        os.environ["SYNDINERD_CODE"] = "0xabc123def456"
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

    def test_code_only_message_binds_and_fetches_status(self) -> None:
        os.environ.pop("SYNDINERD_CODE", None)
        reply = asyncio.run(
            agent.handle_user_query(
                "code 0xabc123def456",
                sender="agent1qbind",
                sla_seconds=5.0,
                track_usage=False,
            )
        )
        self.assertIn("Code linked", reply)
        self.assertEqual(len(self.mock.god_calls), 1)
        self.assertEqual(self.mock.god_calls[0]["body"]["command"], "status")

        # follow-up uses remembered code
        asyncio.run(agent.handle_user_query("advance day", sender="agent1qbind", sla_seconds=5.0, track_usage=False))
        self.assertEqual(len(self.mock.god_calls), 2)
        self.assertEqual(self.mock.god_calls[1]["body"]["code"], "0xabc123def456")
        self.assertEqual(self.mock.god_calls[1]["body"]["command"], "advance day")

    def test_missing_code_asks_user(self) -> None:
        os.environ.pop("SYNDINERD_CODE", None)
        agent.GOD = agent.GodClient()  # refresh default_code from env
        reply = asyncio.run(agent.handle_user_query("build a market", sender="agent1qnocode", track_usage=False))
        self.assertIn("town code", reply.lower())
        self.assertIn("status: needs_code", reply)
        self.assertEqual(self.mock.god_calls, [])

    def test_unauthorized_is_reported_cleanly(self) -> None:
        self.mock.god_response = {"error": "unauthorized"}
        reply = asyncio.run(agent.handle_user_query("status", sender="agent1qauth", track_usage=False))
        self.assertIn("not accepted", reply.lower())
        self.assertIn("status: unauthorized", reply)
        self.assertNotIn("test-god-key", reply)

    def test_unknown_code_is_reported_cleanly(self) -> None:
        self.mock.god_response = {"error": "unknown code"}
        reply = asyncio.run(agent.handle_user_query("status", sender="agent1qbadcode", track_usage=False))
        self.assertIn("doesn't match a town", reply.lower())
        self.assertIn("status: unknown_code", reply)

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
