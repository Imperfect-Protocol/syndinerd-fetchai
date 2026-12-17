# LLM Re-Voicing & Normalisation

*Design note — no code yet. Owner: OpenCode's Big Pickle. Companion doc:
[TOWN_PLANNER.md](./TOWN_PLANNER.md) describes the deterministic consumer of
this layer's output.*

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
**parser**: it converts free-form input into a small, closed, normalised
structure. It must never decide what to build first, never compute costs,
never invent building kinds. The TOWN_PLANNER owns all of that.

## The normalised contract: `TownRequest`

The LLM emits exactly this shape (JSON):

```json
{
  "op": "plan_town",
  "items": [
    { "kind": "house",    "count": 10,
      "placement": [ { "area": "lake", "count": 5 },
                     { "area": "hill", "count": 3 } ] },
    { "kind": "market",   "count": 1 },
    { "kind": "yard",     "count": 2 },
    { "kind": "fishboat", "count": 3 },
    { "kind": "church",   "count": 1 }
  ],
  "meta": { "tone": "letter", "raw_length": 214 }
}
```

Field rules:

- `op` — currently only `"plan_town"`. Room for later ops (`"demolish"`, …).
- `items[].kind` — **closed vocabulary**, copied verbatim from the game's
  `ASSETS` table: `town_hall`, `house`, `dock`, `fishboat`, `market`,
  `church`, `yard`, `car_park`. The LLM maps synonyms
  ("market place", "fishing boat", "harbour") onto these names.
- `items[].count` — integer ≥ 1. "a church" → 1.
- `items[].placement` — optional, **advisory only**. Free-text area tags the
  player gave (`lake`, `hill`, `near road`, `waterfront`) with how many of
  the item's count they apply to. The planner does not have to honour them
  (the God currently auto-places); they travel with the plan so a later
  version can.
- Unknown wishes ("a dragon", "happiness") become
  `{ "kind": "unknown", "count": 1, "verbatim": "happiness" }` — never
  silently dropped. The planner answers them with an in-character refusal
  and builds the rest.

## System prompt rules for the LLM

1. Output **only** the JSON object. No prose.
2. Map building names onto the closed vocabulary above; "boats" means
   `fishboat`, "market place" means `market`.
3. Split combined phrases ("5 at the lake, 3 on the hill") into
   `placement` entries attached to the parent item.
4. If a wish is not a building, emit `unknown` with the verbatim text.
5. Never count anything, never sum costs, never propose an order. That is
   the planner's job, not yours.
6. If the message contains no buildable wish at all, emit
   `{ "op": "chat" }` and the agent falls back to the existing
   single-command pipeline (`status`, `build church`, …).

## Where it runs

- Inside the fetch agent, in `llm_client.complete_sync` territory: one call
  to Nebius Token Factory (`NEBIUS_MODEL_ID` from the live catalog), JSON
  mode, short timeout well under the 15s SLA.
- **Stub fallback** (no LLM key): a regex counter handles the simple forms
  the game already supports (`build 3 houses and a church` → counts).
  A letter falls through to a polite "please make it simpler" reply.
- Failure ladder: JSON parse fail → one repair retry with the error fed
  back → stub → structured error to the player. The agent never hangs.

## Re-voicing the answer

The God's replies are exact ledgers — numbers, days, names. The same LLM
pass may **re-voice** the planner's final report into Sonia's letter's tone,
under two hard rules: every number, building name and day count is copied
verbatim from the planner output, and the reply stays under the SLA. If the
re-voice call fails, the raw plan text goes out unchanged. Dry is always
better than late.
