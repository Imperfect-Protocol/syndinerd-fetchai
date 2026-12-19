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

    def test_phase1_kinds_accepted(self) -> None:
        # nexus-phase-1-industry: farm, factory, shopping_mall
        for kind in ("farm", "factory", "shopping_mall"):
            tree = normalise.parse_plan_expression(f"build_{kind}")
            self.assertEqual(tree, {"t": "build", "kind": kind, "count": 1})
            self.assertEqual(normalise.expr_to_string(tree), f"build_{kind}")
        tree = normalise.parse_plan_expression(
            "((build_farm times 2) and build_factory and build_shopping_mall)")
        self.assertEqual([kid["kind"] for kid in tree["kids"]],
                         ["farm", "factory", "shopping_mall"])

    def test_phase2_kinds_accepted(self) -> None:
        # nexus-phase-2-services: dentist, hospital, fire_services, police
        for kind in ("dentist", "hospital", "fire_services", "police"):
            tree = normalise.parse_plan_expression(f"build_{kind}")
            self.assertEqual(tree, {"t": "build", "kind": kind, "count": 1})
            self.assertEqual(normalise.expr_to_string(tree), f"build_{kind}")
        tree = normalise.parse_plan_expression(
            "(build_dentist and build_hospital and build_fire_services and build_police)")
        self.assertEqual([kid["kind"] for kid in tree["kids"]],
                         ["dentist", "hospital", "fire_services", "police"])

    def test_phase3_kinds_accepted(self) -> None:
        # nexus-phase-3-leisure: park, cinema, stadium
        for kind in ("park", "cinema", "stadium"):
            tree = normalise.parse_plan_expression(f"build_{kind}")
            self.assertEqual(tree, {"t": "build", "kind": kind, "count": 1})
            self.assertEqual(normalise.expr_to_string(tree), f"build_{kind}")
        tree = normalise.parse_plan_expression("(build_park and build_cinema and build_stadium)")
        self.assertEqual([kid["kind"] for kid in tree["kids"]], ["park", "cinema", "stadium"])

    def test_phase4_kinds_accepted(self) -> None:
        # nexus-phase-4-waterfront: tourist_ship, car_mechanic
        for kind in ("tourist_ship", "car_mechanic"):
            tree = normalise.parse_plan_expression(f"build_{kind}")
            self.assertEqual(tree, {"t": "build", "kind": kind, "count": 1})
            self.assertEqual(normalise.expr_to_string(tree), f"build_{kind}")
        tree = normalise.parse_plan_expression("(build_tourist_ship and build_car_mechanic)")
        self.assertEqual([kid["kind"] for kid in tree["kids"]], ["tourist_ship", "car_mechanic"])

    def test_system_prompt_lists_phase4_kinds_and_synonyms(self) -> None:
        prompt = normalise.SYSTEM_PROMPT
        self.assertIn("tourist_ship | car_mechanic", prompt)
        for phrase in ("pleasure boat -> tourist_ship", "garage/mechanic ->\n   car_mechanic"):
            self.assertIn(phrase, prompt)

    def test_system_prompt_lists_phase3_kinds_and_synonyms(self) -> None:
        prompt = normalise.SYSTEM_PROMPT
        self.assertIn("park | cinema | stadium", prompt)
        for phrase in ("movie theatre/movie\n   theater -> cinema", "arena -> stadium"):
            self.assertIn(phrase, prompt)

    def test_system_prompt_lists_phase2_kinds_and_synonyms(self) -> None:
        prompt = normalise.SYSTEM_PROMPT
        self.assertIn("dentist | hospital | fire_services | police", prompt)
        for phrase in ("dental -> dentist", "clinic -> hospital",
                       "fire station/fire\n   brigade -> fire_services",
                       "police station -> police"):
            self.assertIn(phrase, prompt)

    def test_system_prompt_lists_phase1_kinds_and_synonyms(self) -> None:
        prompt = normalise.SYSTEM_PROMPT
        # closed kinds line + synonym guidance for the phase-1 chain
        self.assertIn("farm | factory | shopping_mall", prompt)
        for phrase in ("grain farm", "plant/works", "mall/shopping centre", "shopping_mall"):
            self.assertIn(phrase, prompt)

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

    def test_llm_special_forms_route_as_ops(self) -> None:
        cases = [
            ("(join 0x41ebbced42084714)",
             {"op": "local", "kind": "join", "arg": "0x41ebbced42084714"}),
            ("self_check", {"op": "local", "kind": "self_check", "arg": None}),
            ("whoami", {"op": "local", "kind": "whoami", "arg": None}),
            ("leave", {"op": "local", "kind": "leave", "arg": None}),
            ("status", {"op": "god_command", "command": "status"}),
            ("rules", {"op": "rules"}),
        ]
        for expression, expected in cases:
            with patch("normalise._llm_text_call", return_value=(expression, 10, None)):
                req = normalise.normalise_letter("whatever free-form message")
            self.assertEqual(req["op"], expected["op"], expression)
            self.assertEqual(req.get("kind") or req.get("command"),
                             expected.get("kind") or expected.get("command"))
            if "arg" in expected:
                self.assertEqual(req.get("arg"), expected["arg"])

    def test_deterministic_quick_plan_needs_no_llm(self) -> None:
        """Simple wishes parse with ZERO LLM tokens; only free-form falls back."""
        os.environ.pop("NEBIUS_API_KEY", None)
        os.environ.pop("NEBIUS_MODEL_ID", None)
        os.environ.pop("OPENAI_API_KEY", None)
        cases = [
            ("build a house", "build_house"),
            ("build 3 houses and a dock", "((build_house times 3) and build_dock)"),
            ("ten houses, then a market", "((build_house times 10) then build_market)"),
            ("please build me 2 boats", "(build_fishboat times 2)"),
            ("build town hall", "build_town_hall"),
            ("Please, build a grain farm, a factory and a shopping mall.",
             "(build_farm and build_factory and build_shopping_mall)"),
            ("in total 10 houses and a church",
             "((build_house times 10) and build_church)"),
            ("next day", "next_day"),
            ("advance 3 days", "(next_day times 3)"),
            ("advance 5 days", "(next_day times 5)"),
            ("next 5 days", "(next_day times 5)"),
            ("next five days", "(next_day times 5)"),
            ("move 5 days forward", "(next_day times 5)"),
            ("move forward 5 days", "(next_day times 5)"),
            ("move three days forward", "(next_day times 3)"),
            ("progress 5 days", "(next_day times 5)"),
            ("skip a day", "next_day"),
            ("wait 2 days", "(next_day times 2)"),
            ("advance day", "next_day"),
        ]
        with patch("normalise._llm_text_call", side_effect=AssertionError("LLM must not be called")):
            for message, expected in cases:
                req = normalise.normalise_letter(message)
                self.assertEqual(req["op"], "plan_town", message)
                self.assertEqual(req["plan"], expected, message)
                self.assertEqual(req["meta"]["parser"], "deterministic", message)
                self.assertEqual(req["meta"]["intent"],
                                 "total" if "in total" in message.lower() else "add")

    def test_day_advance_quick_parser_negatives_fall_back(self) -> None:
        """Ambiguous day/mixed phrasings stay conservative and fall through."""
        os.environ.pop("NEBIUS_API_KEY", None)
        os.environ.pop("NEBIUS_MODEL_ID", None)
        os.environ.pop("OPENAI_API_KEY", None)
        self.assertIsNone(normalise._quick_fragment("next 5 days and a dock"))
        for message in ("move the market", "advance quickly",
                        "next 5 days and a dock"):
            self.assertIsNone(normalise.deterministic_expression(message), message)
            with patch("normalise._llm_text_call", side_effect=AssertionError("LLM must not be called")):
                req = normalise.normalise_letter(message)
            self.assertEqual(req["op"], "error", message)
            self.assertEqual(req["error"], "llm_not_configured", message)

    def test_deterministic_quick_plan_falls_back_to_llm(self) -> None:
        """Anything the quick parser can't map with certainty goes to the LLM."""
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        with patch("normalise._llm_text_call", return_value=('((build_house times 3) and (unknown "dragon"))', 40, None)):
            req = normalise.normalise_letter("3 houses and a dragon")
        self.assertEqual(req["op"], "plan_town")
        self.assertNotIn("parser", req.get("meta", {}))  # LLM parsed it

    def test_collaboration_thread_counts_only_latest_message(self) -> None:
        """A multi-agent wrapper repeats the whole thread each turn; only the
        latest speaker message counts toward the 200-word guard."""
        long_context = " ".join(["context"] * 260)
        wrapper = (
            "You are participating in a collaboration.\n\n"
            "Task: other\n"
            f"Objective: {long_context}\n"
            "Context: build the town\n\n"
            "Conversation so far:\n"
            "Kitana's Dream: old message with many words " + " ".join(["old"] * 80) + "\n"
            "SyndiNERD: paired with your town\n"
            "Kitana's Dream: Counter bug: your totals rise each turn. "
            "Count only the latest message. Wish: build town hall.\n\n"
            "You are SyndiNERD. Please respond to continue the conversation.\n"
        )
        self.assertEqual(
            normalise.latest_message_text(wrapper),
            "Counter bug: your totals rise each turn. Count only the latest message. Wish: build town hall.",
        )
        os.environ["NEBIUS_API_KEY"] = "test-key"
        os.environ["NEBIUS_MODEL_ID"] = "test-model"
        with patch("normalise._llm_text_call", return_value=("build_town_hall", 10, None)) as llm:
            req = normalise.normalise_letter(wrapper)
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["plan"], "build_town_hall")
        self.assertEqual(
            llm.call_args.args[0],
            "Counter bug: your totals rise each turn. Count only the latest message. Wish: build town hall.",
        )

    def test_plain_message_is_not_rewritten_by_latest_message_text(self) -> None:
        text = "please build a house"
        self.assertEqual(normalise.latest_message_text(text), text)

    def test_prompt_over_200_words_is_rejected_without_llm_call(self) -> None:
        long_message = "please build " + " ".join(f"house{i}" for i in range(210))
        with patch("normalise._llm_text_call", side_effect=AssertionError("LLM must not be called")):
            req = normalise.normalise_letter(long_message)
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "prompt_too_long")
        self.assertIn("200", req["message"])

    def test_prompt_at_200_words_still_reaches_llm(self) -> None:
        message = " ".join(["word"] * 199) + " house"
        with patch("normalise._llm_text_call", return_value=("build_house", 10, None)) as llm:
            req = normalise.normalise_letter(message)
        self.assertEqual(req["op"], "plan_town")
        llm.assert_called_once()

    def test_llm_expression_becomes_plan(self) -> None:
        with patch("normalise._llm_text_call", return_value=("((build_house times 3) and build_market)", 40, None)):
            req = normalise.normalise_letter("Dear Artificial God, 3 houses and a market please.")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["plan"], "((build_house times 3) and build_market)")
        self.assertEqual(req["tree"]["t"], "par")

    def test_phase1_plan_becomes_plan_town(self) -> None:
        with patch("normalise._llm_text_call",
                   return_value=("add ((build_farm and build_factory) and build_shopping_mall)", 50, None)):
            req = normalise.normalise_letter("Dear Artificial God, build a grain farm, a factory and a mall")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["plan"], "((build_farm and build_factory) and build_shopping_mall)")
        self.assertEqual(req["meta"]["intent"], "add")

    def test_phase2_plan_becomes_plan_town(self) -> None:
        with patch("normalise._llm_text_call",
                   return_value=("add ((build_dentist and build_hospital) and "
                                 "(build_fire_services and build_police))", 60, None)):
            req = normalise.normalise_letter("Dear Artificial God, build a dental clinic, a hospital, a fire station and police")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["plan"],
                         "((build_dentist and build_hospital) and (build_fire_services and build_police))")
        self.assertEqual(req["meta"]["intent"], "add")

    def test_phase3_plan_becomes_plan_town(self) -> None:
        with patch("normalise._llm_text_call",
                   return_value=("add ((build_park and build_cinema) and build_stadium)", 55, None)):
            req = normalise.normalise_letter("Dear Artificial God, build a park, a movie theatre and an arena")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["plan"], "((build_park and build_cinema) and build_stadium)")
        self.assertEqual(req["meta"]["intent"], "add")

    def test_phase4_plan_becomes_plan_town(self) -> None:
        with patch("normalise._llm_text_call",
                   return_value=("add (build_tourist_ship and build_car_mechanic)", 45, None)):
            req = normalise.normalise_letter("Dear Artificial God, build a pleasure boat and a garage")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["plan"], "(build_tourist_ship and build_car_mechanic)")
        self.assertEqual(req["meta"]["intent"], "add")

    def test_additive_marker_sets_intent(self) -> None:
        # explicit "more/additional" in the player's words forces "add",
        # even when the LLM emitted a plain expression
        with patch("normalise._llm_text_call", return_value=("(build_house times 3)", 30, None)):
            req = normalise.normalise_letter("Dear Artificial God, build additional 3 houses")
        self.assertEqual(req["meta"]["intent"], "add")
        self.assertEqual(req["plan"], "(build_house times 3)")  # unshifted here

    def test_add_prefix_expression_sets_intent(self) -> None:
        # the LLM's own "add" prefix marks a command that extends the town
        with patch("normalise._llm_text_call", return_value=("add (build_house times 3)", 30, None)):
            req = normalise.normalise_letter("Dear Artificial God, build 3 houses")
        self.assertEqual(req["meta"]["intent"], "add")
        self.assertEqual(req["plan"], "(build_house times 3)")  # prefix stripped

    def test_total_prefix_marks_explicit_spec(self) -> None:
        # ONLY explicit town-spec phrasing gets totals semantics
        with patch("normalise._llm_text_call",
                   return_value=("total ((build_house times 10) and build_church)", 40, None)):
            req = normalise.normalise_letter("Dear Artificial God, my town should have 10 houses and a church.")
        self.assertEqual(req["meta"]["intent"], "total")
        self.assertEqual(req["plan"], "((build_house times 10) and build_church)")

    def test_plain_expression_defaults_to_additive(self) -> None:
        # the new default: a wish without an explicit spec framing is
        # additive — "we also need a market" builds one more
        with patch("normalise._llm_text_call", return_value=("build_market", 20, None)):
            req = normalise.normalise_letter("we also need a market")
        self.assertEqual(req["meta"]["intent"], "add")

    def test_command_without_markers_defaults_to_additive_in_normalise(self) -> None:
        # normalise_letter alone cannot know the town: no markers and no
        # LLM prefix -> the new additive default; the agent shifts when it
        # has the state (see test_town_loop.AgentPlanFlowTests).
        with patch("normalise._llm_text_call", return_value=("(build_house times 3)", 30, None)):
            req = normalise.normalise_letter("Dear Artificial God, build 3 houses")
        self.assertEqual(req["meta"]["intent"], "add")

    def test_shift_tree_for_additions(self) -> None:
        placed = {"house": 3, "dock": 1, "fishboat": 3}
        tree = normalise.parse_plan_expression(
            "((build_house times 3) and (build_boat times (2 to 3)) and build_dock "
            "and (unknown \"a dragon\")) then (next_day times 2)"
        )
        shifted = normalise.shift_tree_for_additions(tree, placed)
        # build leaves grow by what the town already has; unknown/next_day unchanged
        par = shifted["kids"][0]
        self.assertEqual(par["kids"][0], {"t": "build", "kind": "house", "count": 6})
        self.assertEqual(par["kids"][1],
                         {"t": "build", "kind": "fishboat", "count": 1, "min": 5, "max": 6})
        self.assertEqual(par["kids"][2], {"t": "build", "kind": "dock", "count": 2})
        self.assertEqual(par["kids"][3], {"t": "unknown", "text": "a dragon"})
        self.assertEqual(shifted["kids"][1], {"t": "next_day", "count": 2})
        # the original tree is untouched
        self.assertEqual(tree["kids"][0]["kids"][0]["count"], 3)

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
            with patch("normalise._llm_text_call", return_value=(raw, 100, None)):
                req = normalise.normalise_letter(statement)
            self.assertEqual(req["op"], "plan_town")
            self.assertEqual(req["plan"], expected)

    def test_telemetry_threaded_into_plan_result(self) -> None:
        telemetry = {"model": "nebius/test-model", "latency_ms": 321,
                     "prompt_tokens": 100, "completion_tokens": 50,
                     "tokens_per_sec": 155.8}
        with patch("normalise._llm_text_call", return_value=("build_house", 40, telemetry)):
            req = normalise.normalise_letter("Dear Artificial God, build a house")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["telemetry"], telemetry)

    def test_repair_retry_keeps_successful_call_telemetry(self) -> None:
        t1 = {"model": "nebius/m1", "latency_ms": 100, "prompt_tokens": 1,
              "completion_tokens": 1, "tokens_per_sec": 10.0}
        t2 = {"model": "nebius/m2", "latency_ms": 200, "prompt_tokens": 2,
              "completion_tokens": 4, "tokens_per_sec": 20.0}
        good = "build_house"
        with patch("normalise._llm_text_call",
                   side_effect=[("garbage ((( ", 30, t1), (good, 40, t2)]):
            req = normalise.normalise_letter("Dear Artificial God, a house")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["telemetry"], t2)

    def test_chat_result_has_no_telemetry(self) -> None:
        telemetry = {"model": "nebius/test-model", "latency_ms": 50}
        with patch("normalise._llm_text_call", return_value=("nothing", 5, telemetry)):
            req = normalise.normalise_letter("hello there")
        self.assertEqual(req, {"op": "chat"})

    def test_token_budget_deducted_from_usage(self) -> None:
        ledger = {"remaining": 1000}
        with patch("normalise._llm_text_call", return_value=("((build_dock))", 120, None)):
            req = normalise.normalise_letter("Dear Artificial God, a dock", token_budget=ledger)
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(ledger["remaining"], 880)

    def test_token_budget_exhausted_blocks_llm(self) -> None:
        ledger = {"remaining": 0}
        with patch("normalise._llm_text_call") as mock_call:
            req = normalise.normalise_letter("build something fancy", token_budget=ledger)
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "token_budget_exhausted")
        mock_call.assert_not_called()

    def test_token_budget_zero_still_allows_deterministic_parse(self) -> None:
        # the quick parser costs nothing: even a spent pairing can build
        # simple wishes
        ledger = {"remaining": 0}
        with patch("normalise._llm_text_call", side_effect=AssertionError("LLM must not be called")):
            req = normalise.normalise_letter("build a dock", token_budget=ledger)
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(req["meta"]["parser"], "deterministic")

    def test_token_budget_can_go_negative_after_final_call(self) -> None:
        ledger = {"remaining": 50}
        with patch("normalise._llm_text_call", return_value=("((build_dock))", 120, None)):
            req = normalise.normalise_letter("Dear Artificial God, a dock", token_budget=ledger)
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(ledger["remaining"], -70)  # last call may overrun; next one is blocked

    def test_llm_nothing_means_chat(self) -> None:
        with patch("normalise._llm_text_call", return_value=("nothing", 5, None)):
            req = normalise.normalise_letter("hello, how are you?")
        self.assertEqual(req, {"op": "chat"})

    def test_fenced_expression_unwrapped(self) -> None:
        with patch("normalise._llm_text_call", return_value=("```((build_dock))```", 10, None)):
            req = normalise.normalise_letter("Dear Artificial God, a dock please")
        self.assertEqual(req["plan"], "build_dock")

    def test_parse_fail_then_repair_retry_succeeds(self) -> None:
        good = "((build_house times 2) and build_dock)"
        with patch("normalise._llm_text_call", side_effect=[("garbage ((( ", 30, None), (good, 40, None)]) as mock_call:
            req = normalise.normalise_letter("Dear Artificial God, 2 houses and a dock")
        self.assertEqual(req["op"], "plan_town")
        self.assertEqual(mock_call.call_count, 2)
        self.assertIn("repair_error", mock_call.call_args.kwargs)
        self.assertIsNotNone(mock_call.call_args.kwargs["repair_error"])

    def test_parse_fail_returns_structured_error(self) -> None:
        with patch("normalise._llm_text_call", side_effect=[("garbage", 30, None), ("still garbage ((( sprawl", 40, None)]):
            req = normalise.normalise_letter("nonsense")
        self.assertEqual(req["op"], "error")
        self.assertEqual(req["error"], "normalise_failed")

    def test_llm_exception_returns_structured_error(self) -> None:
        with patch("normalise._llm_text_call", side_effect=RuntimeError("http_500: oops")):
            req = normalise.normalise_letter("Dear Artificial God, a house")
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
