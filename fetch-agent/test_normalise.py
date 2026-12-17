"""Tests for the plan-expression normaliser (LLM as parser, Python as validator)."""

import json
import os
import unittest
from unittest.mock import patch

import normalise


class ExpressionParserTests(unittest.TestCase):
    def test_sequenced_plan_from_user_example(self) -> None:
        tree = normalise.parse_plan_expression(
            "(((build_house times 3) then (build_market and build_dock)) "
            "then (build_fishboat times 2)) then (next_day times 10)"
        )
        self.assertEqual(tree["t"], "seq")
        inner = tree["kids"][0]          # ( ((house) then (market and dock)) then (fishboat x2) )
        self.assertEqual(inner["t"], "seq")
        house_seq = inner["kids"][0]     # ( (house) then (market and dock) )
        self.assertEqual(house_seq["kids"][0]["kind"], "house")
        self.assertEqual(house_seq["kids"][0]["count"], 3)
        par = house_seq["kids"][1]
        self.assertEqual(par["t"], "par")
        self.assertEqual([kid["kind"] for kid in par["kids"]], ["market", "dock"])
        self.assertEqual(inner["kids"][1]["kind"], "fishboat")
        self.assertEqual(tree["kids"][1], {"t": "next_day", "count": 10})

    def test_concurrent_plan_from_user_example(self) -> None:
        tree = normalise.parse_plan_expression(
            "((build_house times 3) and build_market and build_dock and (build_fishboat times (2 to 3)))"
        )
        self.assertEqual(tree["t"], "par")
        boat = tree["kids"][-1]
        self.assertEqual(boat["kind"], "fishboat")
        self.assertEqual(boat["min"], 2)
        self.assertEqual(boat["max"], 3)

    def test_canonical_roundtrip(self) -> None:
        expression = "((build_house times 3) then ((build_market and build_dock) or (build_fishboat times (2 to 3)))) then (next_day times 10)"
        tree = normalise.parse_plan_expression(expression)
        canonical = normalise.expr_to_string(tree)
        reparsed = normalise.parse_plan_expression(canonical)
        self.assertEqual(normalise.expr_to_string(reparsed), canonical)

    def test_single_action_unwrapped(self) -> None:
        tree = normalise.parse_plan_expression("build_town_hall")
        self.assertEqual(tree, {"t": "build", "kind": "town_hall", "count": 1})
        self.assertEqual(normalise.expr_to_string(tree), "build_town_hall")

    def test_boat_alias_maps_to_fishboat(self) -> None:
        tree = normalise.parse_plan_expression("(build_boat times 2)")
        self.assertEqual(tree["kind"], "fishboat")
        self.assertEqual(normalise.expr_to_string(tree), "(build_fishboat times 2)")

    def test_unknown_wish_kept_verbatim(self) -> None:
        tree = normalise.parse_plan_expression('((build_house) and (unknown "a dragon"))')
        unknown = tree["kids"][1]
        self.assertEqual(unknown, {"t": "unknown", "text": "a dragon"})

    def test_mixed_connectives_use_precedence(self) -> None:
        # Precedence (loosest -> tightest): and, or, then. Matches English
        # and the GPT-verified reading of
        # "build a house and then dock and also market or maybe 3 boats":
        #   ((build_house then build_dock) and (build_market or (build_fishboat times 3)))
        tree = normalise.parse_plan_expression(
            "((build_house) then (build_dock) and (build_market or (build_fishboat times 3)))"
        )
        self.assertEqual(tree["t"], "par")  # the two top-level conjuncts
        phase = tree["kids"][0]
        self.assertEqual(phase["t"], "seq")  # house then dock
        self.assertEqual(phase["kids"][0]["kind"], "house")
        self.assertEqual(phase["kids"][1]["kind"], "dock")
        alt = tree["kids"][1]
        self.assertEqual(alt["t"], "alt")  # market or 3 fishboat
        self.assertEqual(alt["kids"][0]["kind"], "market")
        self.assertEqual(alt["kids"][1]["kind"], "fishboat")
        self.assertEqual(alt["kids"][1]["count"], 3)

    def test_unknown_kind_rejected(self) -> None:
        with self.assertRaises(ValueError):
            normalise.parse_plan_expression("(build_dragon times 2)")

    def test_bad_range_rejected(self) -> None:
        with self.assertRaises(ValueError):
            normalise.parse_plan_expression("(build_house times (5 to 2))")

    def test_trailing_tokens_rejected(self) -> None:
        with self.assertRaises(ValueError):
            normalise.parse_plan_expression("(build_house) build_dock")

    def test_render_plan_matches_spec(self) -> None:
        """The --plan-only output the user specified, exactly."""
        tree = normalise.parse_plan_expression(
            "((build_house then build_dock) and (build_market or (build_fishboat times 3)))")
        self.assertEqual(normalise.render_plan(tree), "\n".join([
            "build house",
            "build dock",
            "{",
            "  build market",
            "} or {",
            "  build boat",
            "  build boat",
            "  build boat",
            "}",
        ]))

    def test_render_plan_range_and_unknown(self) -> None:
        tree = normalise.parse_plan_expression(
            '((build_fishboat times (2 to 4)) and (unknown "a dragon"))')
        self.assertEqual(normalise.render_plan(tree), "\n".join([
            "build boat",
            "build boat",
            "# maybe up to 4",
            "# ignored: a dragon",
        ]))

    def test_no_actions_means_chat(self) -> None:
        tree = normalise.parse_plan_expression('(unknown "happiness")')
        self.assertFalse(normalise._has_actions(tree))


class NormaliseLetterTests(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"

    def tearDown(self) -> None:
        os.environ.pop("NEBIUS_API_KEY", None)
        os.environ.pop("NEBIUS_MODEL_ID", None)

    def test_llm_expression_becomes_plan(self) -> None:
        with patch("normalise._llm_text_call", return_value=("((build_house times 3) and build_market)", 40)):
            req = normalise.normalise_letter("Dear Artificial God, 3 houses and a market please.")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["plan"], "((build_house times 3) and build_market)")
        self.assertEqual(req["tree"]["t"], "par")

    def test_user_statement_house_then_dock_and_market_or_boats(self) -> None:
        """The user's exact statement. The LLM may emit mixed connectives;
        precedence must normalise it to the endorsed reading:
        house then dock, and (market or 3 boats)."""
        statement = "I would like you to build a house and then dock and also market or maybe 3 boats"
        # (plan, expected canonical) — explicit parens always win; precedence
        # resolves only UNPARENTHESISED mixed connectives (the real ambiguity).
        raw_variants = [
            # gpt-oss grouped explicitly: house, then (dock and choice)
            (
                "(build_house then (build_dock and (build_market or (build_fishboat times 3))))",
                "(build_house then (build_dock and (build_market or (build_fishboat times 3))))",
            ),
            # mixed connectives without parens (Qwen-style raw):
            # precedence (and loosest, or, then tightest) yields the endorsed
            # reading: house then dock, and (market or 3 boats)
            (
                "((build_house) then (build_dock) and (build_market or (build_fishboat times 3)))",
                "((build_house then build_dock) and (build_market or (build_fishboat times 3)))",
            ),
        ]
        for raw, expected in raw_variants:
            with patch("normalise._llm_text_call", return_value=(raw, 100)):
                req = normalise.normalise_letter(statement)
            self.assertEqual(req["op"], "plan_town")
            self.assertEqual(req["plan"], expected)

    def test_token_budget_deducted_from_usage(self) -> None:
        ledger = {"remaining": 1000}
        with patch("normalise._llm_text_call", return_value=("((build_dock))", 120)):
            req = normalise.normalise_letter("a dock", token_budget=ledger)
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(ledger["remaining"], 880)

    def test_token_budget_exhausted_blocks_llm(self) -> None:
        ledger = {"remaining": 0}
        with patch("normalise._llm_text_call") as mock_call:
            req = normalise.normalise_letter("a dock", token_budget=ledger)
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "token_budget_exhausted")
        mock_call.assert_not_called()

    def test_token_budget_can_go_negative_after_final_call(self) -> None:
        ledger = {"remaining": 50}
        with patch("normalise._llm_text_call", return_value=("((build_dock))", 120)):
            req = normalise.normalise_letter("a dock", token_budget=ledger)
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(ledger["remaining"], -70)  # last call may overrun; next one is blocked

    def test_llm_nothing_means_chat(self) -> None:
        with patch("normalise._llm_text_call", return_value=("nothing", 5)):
            req = normalise.normalise_letter("hello, how are you?")
        self.assertEqual(req, {"op": "chat"})

    def test_fenced_expression_unwrapped(self) -> None:
        with patch("normalise._llm_text_call", return_value=("```((build_dock))```", 10)):
            req = normalise.normalise_letter("a dock please")
        self.assertEqual(req["plan"], "build_dock")

    def test_parse_fail_then_repair_retry_succeeds(self) -> None:
        good = "((build_house times 2) and build_dock)"
        with patch("normalise._llm_text_call", side_effect=[("garbage ((( ", 30), (good, 40)]) as mock_call:
            req = normalise.normalise_letter("2 houses and a dock")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(mock_call.call_count, 2)
        self.assertIn("repair_error", mock_call.call_args.kwargs)
        self.assertIsNotNone(mock_call.call_args.kwargs["repair_error"])

    def test_parse_fail_returns_structured_error(self) -> None:
        with patch("normalise._llm_text_call", side_effect=[("garbage", 30), ("still garbage ((( sprawl", 40)]):
            req = normalise.normalise_letter("nonsense")
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "normalise_failed")

    def test_llm_exception_returns_structured_error(self) -> None:
        with patch("normalise._llm_text_call", side_effect=RuntimeError("http_500: oops")):
            req = normalise.normalise_letter("a house")
        self.assertEqual(req["op"], "error")

    def test_no_llm_returns_error(self) -> None:
        os.environ.pop("NEBIUS_API_KEY", None)
        os.environ.pop("OPENAI_API_KEY", None)
        req = normalise.normalise_letter("build something")
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "llm_not_configured")

    def test_empty_returns_chat(self) -> None:
        self.assertEqual(normalise.normalise_letter("   "), {"op": "chat"})


if __name__ == "__main__":
    unittest.main()
