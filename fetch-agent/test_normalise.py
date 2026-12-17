"""Unit tests for LLM-driven TownRequest normalisation."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

import normalise


class NormaliseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_env = dict(os.environ)
        os.environ.pop("NEBIUS_API_KEY", None)
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ.pop("NEBIUS_MODEL_ID", None)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._orig_env)

    def test_no_llm_returns_error(self) -> None:
        req = normalise.normalise_letter("build 3 houses and a church")
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "llm_not_configured")

    def test_empty_returns_chat(self) -> None:
        self.assertEqual(normalise.normalise_letter("   "), {"op": "chat"})

    def test_validate_unknown_preserved(self) -> None:
        req = normalise.validate_town_request(
            {
                "op": "plan_town",
                "items": [
                    {"kind": "house", "count": 2},
                    {"kind": "dragon", "count": 1, "verbatim": "a dragon"},
                    {"kind": "unknown", "count": 1, "verbatim": "happiness"},
                ],
            }
        )
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["items"][0], {"kind": "house", "count": 2})
        self.assertEqual(req["items"][1]["kind"], "unknown")
        self.assertEqual(req["items"][1]["verbatim"], "a dragon")
        self.assertEqual(req["items"][2]["verbatim"], "happiness")

    def test_validate_accepts_normalised_tokens_and_placement(self) -> None:
        # LLM is responsible for synonym->token mapping; validator accepts normalised tokens.
        req = normalise.validate_town_request(
            {
                "op": "plan_town",
                "items": [
                    {
                        "kind": "house",
                        "count": 10,
                        "placement": [
                            {"area": "lake", "count": 5},
                            {"area": "hill", "count": 3},
                        ],
                    },
                    {"kind": "market", "count": 1},
                    {"kind": "fishboat", "count": 3},
                ],
                "meta": {"tone": "letter", "raw_length": 123},
            }
        )
        self.assertEqual(req["items"][0]["kind"], "house")
        self.assertEqual(req["items"][0]["count"], 10)
        self.assertEqual(req["items"][0]["placement"], [{"area": "lake", "count": 5}, {"area": "hill", "count": 3}])
        self.assertEqual(req["items"][1]["kind"], "market")
        self.assertEqual(req["items"][2]["kind"], "fishboat")

    def test_validate_non_token_kind_becomes_unknown(self) -> None:
        req = normalise.validate_town_request(
            {"op": "plan_town", "items": [{"kind": "market place", "count": 1}]}
        )
        self.assertEqual(req["items"][0]["kind"], "unknown")
        self.assertEqual(req["items"][0]["verbatim"], "market place")

    def test_validate_chat_op(self) -> None:
        self.assertEqual(normalise.validate_town_request({"op": "chat"}), {"op": "chat"})

    def test_llm_path_parses_json(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        llm_payload = {
            "op": "plan_town",
            "items": [
                {"kind": "house", "count": 10, "placement": [{"area": "lake", "count": 5}, {"area": "hill", "count": 3}]},
                {"kind": "market", "count": 1},
                {"kind": "yard", "count": 2},
                {"kind": "fishboat", "count": 3},
                {"kind": "church", "count": 1},
            ],
            "meta": {"tone": "letter", "raw_length": 214},
        }
        with patch("normalise._llm_json_call", return_value=json.dumps(llm_payload)) as mock_call:
            req = normalise.normalise_letter("Dear Artificial God, build me a town...")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(len(req["items"]), 5)
        self.assertEqual(req["items"][0]["placement"][0]["area"], "lake")
        mock_call.assert_called_once()

    def test_llm_parse_fail_then_repair_retry_succeeds(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        good = json.dumps({"op": "plan_town", "items": [{"kind": "church", "count": 1}]})
        with patch("normalise._llm_json_call", side_effect=["not json", good]) as mock_call:
            req = normalise.normalise_letter("please build a church for my town")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["items"][0]["kind"], "church")
        self.assertEqual(mock_call.call_count, 2)
        self.assertIn("repair_error", mock_call.call_args.kwargs)
        self.assertIsNotNone(mock_call.call_args.kwargs["repair_error"])

    def test_llm_parse_fail_returns_structured_error(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        with patch("normalise._llm_json_call", side_effect=["{bad", "still bad"]):
            req = normalise.normalise_letter("build 2 houses and 1 dock")
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "normalise_failed")

    def test_llm_exception_returns_structured_error(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        with patch("normalise._llm_json_call", side_effect=RuntimeError("boom")):
            req = normalise.normalise_letter("Dear Artificial God, build me a town with 10 houses and a church. Cheers")
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "normalise_failed")
        self.assertIn("rephrase", req["message"].lower())

    def test_llm_chat_fallback(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        with patch("normalise._llm_json_call", return_value='{"op":"chat"}'):
            req = normalise.normalise_letter("hello, how are you?")
        self.assertEqual(req, {"op": "chat"})


if __name__ == "__main__":
    unittest.main()
