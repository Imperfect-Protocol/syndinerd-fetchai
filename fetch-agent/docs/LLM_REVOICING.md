# LLM Re-Voicing & Normalisation

*Design note. Companion doc: [TOWN_PLANNER.md](./TOWN_PLANNER.md) describes
the deterministic consumer of this layer's output.*

## What this layer is for

The player should be able to write a letter:

> Dear Artificial God,
> Please, build me a town. I would like it to have 10 houses, 5 at the lake,
> 3 on the hill, 1 market place, 2 yards, 3 boats, and a church.
> Cheers, Sonia

…and get a town. Two very different problems hide in that sentence:

1. **Understanding the letter** — fuzzy, natural language. This is LLM work.
2. **Realising the wish** — exact, economic, ordered. This is algorithm work.

This document is only about (1). The LLM's entire job here is to be a
**parser**: it converts free-form input into a plan **expression** — a small
s-expression graph. It must never decide scheduling beyond what the player
wrote, never compute costs, never invent building kinds.

## The normalised contract: the plan expression

Three combinators capture how wishes relate:

- `(A then B)` — **time-dependent**: B starts only after A completes
- `(A and B)` — **state-dependent**: all required now; which goes first is
  decided by the rules graph, not by the prompt
- `(A or B)` — alternatives: live state filters them; if several remain
  possible, the planner tosses a coin, picks one, drops the other

Actions:

- `build_<kind>` / `(build_<kind> times N)` / `(build_<kind> times (MIN to MAX))`
- `next_day` / `(next_day times N)` — an explicit wait at that point
- `(unknown "text")` — a wished non-building, kept verbatim, never dropped

KIND is closed: `town_hall house dock fishboat market church yard car_park`
(`build_boat` is accepted as an alias for `build_fishboat`).

Examples (as the LLM must emit them):

```
"I want 3 houses, market, dock, and boats"
((build_house times 3) and build_market and build_dock and build_fishboat)

"first a dock, then 2 markets, then 3 boats and a church"
(build_dock then (build_market times 2) then ((build_fishboat times 3) and build_church))

"no wish at all"
nothing
```

Placement areas ("5 at the lake") are intentionally **not** in this format —
the God auto-places; they can be added later as `at <area>` without breaking
the grammar. Standing wishes ("always keep two boats") are also not
expressible yet; the planner treats the plan as one-shot.

## System prompt rules for the LLM

1. Output ONLY the expression (or `nothing`). No prose, no fences.
2. Scan the whole message; greetings/sign-offs/scenery are decoration.
3. Words to numbers ("ten houses" → `times 10`, "a church" → 1).
4. Never invent buildings, counts or timing; closed vocabulary only.
5. `then` = player-stated order; `and` = no stated order; `or` = choice.

## Where it runs

- Inside the fetch agent (`normalise.py`): one call to Nebius Token
  Factory, temperature 0, generous `max_tokens` (reasoning models spend
  tokens before any content appears — DeepSeek returns *empty content* if
  the budget is too small; `openai/gpt-oss-120b` is the verified model).
- **Stub fallback** (no LLM key): a structured "please configure" error —
  simple commands still work through the non-plan path (`status`,
  `build church`).
- Failure ladder: parse fail → one repair retry with the error fed back →
  structured error. The agent never hangs; everything stays under the 15s
  SLA.
- **No third-party RDF/N3 library is used**: Agentverse hosting allows only
  a fixed import list (no rdflib), so `normalise.py` carries its own small
  tolerant parser for the expression grammar.

## Re-voicing the answer

The God's replies are exact ledgers — numbers, days, names. The same LLM
pass may **re-voice** the planner's final report into the player's tone,
under two hard rules: every number, building name and day count is copied
verbatim from the planner output, and the reply stays under the SLA. If the
re-voice call fails, the raw plan text goes out unchanged. Dry is always
better than late.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
