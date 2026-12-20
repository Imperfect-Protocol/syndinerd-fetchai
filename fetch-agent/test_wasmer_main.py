"""Tests for the Wasmer entry (wasmer_main.py): Custom mode, admin
REST endpoints, inspector URL. Uses the fully wired wasmer_main.agent —
agent.py itself is platform-neutral and knows nothing about Wasmer."""

import asyncio
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "wasmer-agent"))

import wasmer_main


class WasmerMainTests(unittest.TestCase):
    def setUp(self) -> None:
        os.environ.pop("ADMIN_APIKEY", None)

    def tearDown(self) -> None:
        os.environ.pop("ADMIN_APIKEY", None)

    def test_admin_stop_and_start_rest_endpoints(self) -> None:
        from types import SimpleNamespace
        ua = wasmer_main.agent
        runs = {"count": 0}

        class FakeMailbox:
            async def run(self):
                runs["count"] += 1

                async def _check_mailbox_loop():
                    await asyncio.sleep(60)

                asyncio.get_running_loop().create_task(_check_mailbox_loop())

        async def no_status(_active):
            return None

        async def scenario():
            stop0 = await ua.handle_rest("POST", "/admin/stop", SimpleNamespace(token=""))
            start = await ua.handle_rest("POST", "/admin/start", SimpleNamespace(token=""))
            start_again = await ua.handle_rest("POST", "/admin/start", SimpleNamespace(token=""))
            stop = await ua.handle_rest("POST", "/admin/stop", SimpleNamespace(token=""))
            stop_again = await ua.handle_rest("POST", "/admin/stop", SimpleNamespace(token=""))
            return stop0, start, start_again, stop, stop_again

        orig_mailbox = ua._mailbox_client
        orig_update = ua._update_agent_status
        ua._mailbox_client = FakeMailbox()
        ua._update_agent_status = no_status
        try:
            stop0, start, start_again, stop, stop_again = asyncio.run(scenario())
        finally:
            ua._mailbox_client = orig_mailbox
            ua._update_agent_status = orig_update
        self.assertEqual(stop0.status, "already_stopped")
        self.assertEqual(start.status, "started")
        self.assertEqual(start_again.status, "already_started")
        self.assertEqual(runs["count"], 1)
        self.assertEqual(stop.status, "stopped")
        self.assertEqual(stop_again.status, "already_stopped")

    def test_wasmer_agent_custom_endpoint_modes(self) -> None:
        import wasmer_agent
        orig = dict(os.environ)
        try:
            for key in ("AGENT_CUSTOM_ENDPOINT", "AGENT_CONNECTION", "AGENT_PUBLIC_URL"):
                os.environ.pop(key, None)
            # outside WASIX custom is opt-in
            self.assertIsNone(wasmer_agent.custom_endpoint())
            os.environ["AGENT_CONNECTION"] = "custom"
            # Custom mode requires an explicit public URL
            self.assertIsNone(wasmer_agent.custom_endpoint())
            os.environ["AGENT_PUBLIC_URL"] = "https://example.test/"
            self.assertEqual(wasmer_agent.custom_endpoint(), "https://example.test/submit")
            os.environ["AGENT_CUSTOM_ENDPOINT"] = "https://direct.test/submit"
            self.assertEqual(wasmer_agent.custom_endpoint(), "https://direct.test/submit")
            os.environ["AGENT_CONNECTION"] = "mailbox"
            os.environ.pop("AGENT_CUSTOM_ENDPOINT", None)
            self.assertIsNone(wasmer_agent.custom_endpoint())
        finally:
            os.environ.clear()
            os.environ.update(orig)

    def test_remote_connect_patch_installed(self) -> None:
        from uagents.asgi import ASGIServer
        self.assertTrue(getattr(ASGIServer.__call__, "_wasmer_remote_connect", False))

    def test_inspector_endpoint_returns_wasmer_inspector_url(self) -> None:
        ua = wasmer_main.agent
        orig = os.environ.get("AGENT_PUBLIC_URL")
        os.environ["AGENT_PUBLIC_URL"] = "https://example.test"
        try:
            response = asyncio.run(ua.handle_rest("GET", "/inspector", None))
            self.assertIn("https://agentverse.ai/inspect/?uri=https%3A//example.test",
                          response.url)
            self.assertIn(ua.address, response.url)
            root = asyncio.run(ua.handle_rest("GET", "/", None))
            self.assertEqual(root.status, "ok")
            self.assertEqual(root.inspector, response.url)
        finally:
            if orig is None:
                os.environ.pop("AGENT_PUBLIC_URL", None)
            else:
                os.environ["AGENT_PUBLIC_URL"] = orig

    def test_admin_stop_start_without_mailbox_custom_mode(self) -> None:
        from types import SimpleNamespace
        ua = wasmer_main.agent
        orig_mailbox = ua._mailbox_client
        orig_update = ua._update_agent_status
        seen = []

        async def record_status(active):
            seen.append(active)

        async def scenario():
            stop = await ua.handle_rest("POST", "/admin/stop", SimpleNamespace(apikey="", token=""))
            start = await ua.handle_rest("POST", "/admin/start", SimpleNamespace(apikey="", token=""))
            return stop, start

        ua._mailbox_client = None
        ua._update_agent_status = record_status
        try:
            stop, start = asyncio.run(scenario())
        finally:
            ua._mailbox_client = orig_mailbox
            ua._update_agent_status = orig_update
        self.assertEqual(stop.status, "stopped")
        self.assertEqual(stop.mailbox, "none")
        self.assertEqual(start.status, "started")
        self.assertEqual(start.mailbox, "none")
        self.assertEqual(seen, [False, True])

    def test_admin_endpoints_respect_admin_apikey(self) -> None:
        from types import SimpleNamespace
        ua = wasmer_main.agent
        orig_update = ua._update_agent_status

        async def no_status(_active):
            return None

        ua._update_agent_status = no_status
        orig_mailbox = ua._mailbox_client
        ua._mailbox_client = object()
        os.environ["ADMIN_APIKEY"] = "secret"
        try:
            async def scenario():
                bad = await ua.handle_rest("POST", "/admin/stop",
                                           SimpleNamespace(apikey="wrong", token=""))
                good = await ua.handle_rest("POST", "/admin/stop",
                                            SimpleNamespace(apikey="secret", token=""))
                token_ok = await ua.handle_rest("POST", "/admin/stop",
                                                SimpleNamespace(apikey="", token="secret"))
                return bad, good, token_ok

            bad, good, token_ok = asyncio.run(scenario())
        finally:
            ua._update_agent_status = orig_update
            ua._mailbox_client = orig_mailbox
            os.environ.pop("ADMIN_APIKEY", None)
        self.assertEqual(bad.status, "unauthorized")
        self.assertEqual(good.status, "already_stopped")
        self.assertEqual(token_ok.status, "already_stopped")


if __name__ == "__main__":
    unittest.main()
