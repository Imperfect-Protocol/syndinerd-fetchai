"""Tests for LLM telemetry (nebius-telemetry-badge)."""

import json
import os
import unittest
from unittest.mock import patch

import llm_client


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TelemetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_env = dict(os.environ)
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ.pop("NEBIUS_API_KEY", None)
        os.environ.pop("NEBIUS_MODEL_ID", None)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._orig_env)

    def test_telemetry_from_live_response(self) -> None:
        data = {
            "model": "nebius/live-model",
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        }
        telemetry = llm_client.telemetry_from_response(data, "fallback-model", 250)
        self.assertEqual(telemetry["model"], "nebius/live-model")
        self.assertEqual(telemetry["latency_ms"], 250)
        self.assertEqual(telemetry["prompt_tokens"], 10)
        self.assertEqual(telemetry["completion_tokens"], 20)
        self.assertEqual(telemetry["tokens_per_sec"], 80.0)

    def test_telemetry_falls_back_to_config_model(self) -> None:
        telemetry = llm_client.telemetry_from_response({"usage": {}}, "fallback-model", 100)
        self.assertEqual(telemetry["model"], "fallback-model")
        self.assertNotIn("tokens_per_sec", telemetry)

    def test_telemetry_omits_tps_without_completion_tokens(self) -> None:
        data = {"model": "m", "usage": {"prompt_tokens": 10}}
        telemetry = llm_client.telemetry_from_response(data, "fallback", 500)
        self.assertEqual(telemetry["completion_tokens"], 0)
        self.assertNotIn("tokens_per_sec", telemetry)

    def test_complete_sync_returns_real_telemetry(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "configured-model"
        payload = {
            "model": "nebius/response-model",
            "choices": [{"message": {"content": "Hello!"}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 30, "total_tokens": 42},
        }
        with patch("urllib.request.urlopen", return_value=_FakeResponse(payload)):
            result = llm_client.complete_sync("say hello")
        self.assertEqual(result["text"], "Hello!")
        telemetry = result["telemetry"]
        self.assertEqual(telemetry["model"], "nebius/response-model")
        self.assertGreaterEqual(telemetry["latency_ms"], 1)
        self.assertEqual(telemetry["prompt_tokens"], 12)
        self.assertEqual(telemetry["completion_tokens"], 30)
        expected_tps = round(30 / (telemetry["latency_ms"] / 1000.0), 1)
        self.assertEqual(telemetry["tokens_per_sec"], expected_tps)

    def test_stub_completion_has_no_telemetry(self) -> None:
        result = llm_client.complete_sync("hello")
        self.assertEqual(result["provider"], "local-stub")
        self.assertNotIn("telemetry", result)


if __name__ == "__main__":
    unittest.main()
