# Town Planner — the deterministic build scheduler

*Design note — the plan format changed on 2026-12-17: the LLM now emits a
plan **expression** (`(A then B)`, `(A and B)`, `(A or B)`, `times N`,
`times (MIN to MAX)`, `next_day times N`) instead of the flat item list —
see [LLM_REVOICING.md](./LLM_REVOICING.md). The algorithm below still
applies, with the frontier read from the expression tree: `then` gates the
next part on completion, `and` puts all parts in the frontier at once (the
rules graph picks which leaf goes first), `or` resolves once against live
state and a coin toss. The loop, credit gate and stall detection are
unchanged. Counts/ranges: build the minimum, extend toward the maximum
with leftover credits. Old RDF/N3 ontology approach was removed.*

Note: in the LIVE planner (`planner.py`) there is no static ranking list —
PRIORITY IS BUILDABILITY. An `and` group builds the first branch that can
be built right now (plan order breaks ties); the offline batch walk in
`simulator.py` still uses the income-first heuristic for previews.*

*Second design note, same day — the LIVE LOOP does not simulate at all.
`planner.py` decides each step purely from the state the God reports right
now (placed buildings, what is under construction, real credits, real day)
and reacts; there is no forward thinking and no estimated income. Prereq
gates open when a building STARTS (`enables_after` days after start,
default 0); completion matters only for people (hall, houses) and profit
(dock, yard, market, boats). "next day" is sent to the real God, and the
planner stalls only on what it OBSERVES: no leaf can start with nothing
under construction, or credits staying flat across four real day advances
while a build waits for funding. The batch walk in `simulator.py`
(Simulation ledger, PlanWalker, make_plan) is an offline preview tool
only — the live path imports the rules DATA from it, never the simulation.*

*Design note — no code yet. Owner: OpenCode's Big Pickle. Companion doc:
[LLM_REVOICING.md](./LLM_REVOICING.md) produces this planner's input.*

## Scope of changes

This feature spans all four layers:

- **UI** — the chat composer becomes first-class (multi-line letters), and
  the plan's progress should be visible (see AGENT_PAIRING.md for the
  new-game flow that feeds the agent its players).
- **Convex backend + HTTP** — batch-friendly validation is already there
  (every single command is validated); optional additions: a `plan_id` on
  ledger entries and the sender-binding registry from AGENT_PAIRING.md.
- **Fetch.ai agent** — the LLM normaliser (LLM_REVOICING.md), the planner
  (this doc), and agent-local commands (`join 0x…`, AGENT_PAIRING.md).
- **Pairing method** — moves from fixed env binding to per-sender
  self-service binding; see AGENT_PAIRING.md.

## The problem

Given a normalised `TownRequest` ("10 houses, 1 market, 2 yards, 3 boats, 1
church…"), produce a **command sequence** for the Convex God that realises
exactly that town: what to build, in what order, and when to say `next day`.
Deterministic: same request + same state → same plan, every time.

## The economy it plans against (facts from `god.ts`)

| Kind | Cost | Build days | Requires | Notes |
|---|---|---|---|---|
| town_hall | 1,000 | 7 | — | founds the town, unlocks everything |
| house | 500 | 2 | town_hall | 8 settlers each |
| dock | 800 | 1 | town_hall | must touch water, 4 berths |
| fishboat | 1,200 | 3 | dock | 24 fish/day, max 4 per dock |
| yard | 600 | 5 | town_hall | stores 50 fish, +10% market revenue |
| market | 1,500 | 5 | town_hall | sells ≤ 40 fish/day; **no sales without dock + road-connected yard** |
| church | 1,000 | 12 | town_hall | appeal |
| car_park | 300 | 2 | town_hall | |

Income/day: markets convert fish into credits (demand = population × 1
fish/day at 4 credits, capacity 40/market, boosted by yards). Costs/day:
sum of building upkeeps, road upkeep (~0.1/square), haulage and commutes.
Buildings **pay on placement** and complete after `buildDays`; other
buildings can be placed while something is under construction. Credits
grow **only when the day advances**. Founding costs 1,000 of the 10,000
starting credits; every other player starts unfounded.

## What kind of problem is this?

Sonia suspected linear programming or MILP. Close, but not quite:

- This is **RCPSP** — the *Resource-Constrained Project Scheduling Problem*:
  activities (builds) with precedence constraints (the `requires` graph) and
  a resource that accrues over time (credits arrive only on day advances).
- It is **not LP**: there is nothing continuous to optimise. Builds are
  atomic, counts are fixed by the request.
- It is **not MILP either — yet**. MILP is the right tool when the *mix* is
  a free variable ("maximise population under a 10,000-credit budget" —
  which buildings to buy is then integer decision variables). For a fixed
  wishlist, all decisions left are *order* and *when to wait*, and in this
  economy waiting is only ever forced by credits. That structure makes a
  plain simulation optimal; a solver would be weight without benefit.

## The dependency graph

The hard edges are the game's `requires` field:

```
[]                    -> town_hall            (founding)
[town_hall]           -> house | yard | dock | market | church | car_park
[dock]                -> fishboat             (<= 4 per dock)
```

Two **soft edges** are policy, not physics — the God would accept them
earlier, but they waste money:

```
[house{3+}]           -> market | yard | dock     (Sonia's threshold rule:
                                                   no customers, no infrastructure)
[dock] + fish supply  -> market sales             (market without dock+yard
                                                   by road earns zero)
```

Soft edges live in the planner as **priority gates**, hard edges in the
simulation as **unreachability**. The gate set is data, not code:

```python
GATES = [
    ("market",   RequiresCount("house", 3)),
    ("yard",     RequiresCount("house", 3)),
    ("dock",     RequiresCount("house", 3)),
    # ("fishboat", RequiresComplete("dock")),   # already a hard edge
]
```

## The algorithm: event-driven greedy simulation

A tiny simulator replays the economy's own rules and emits commands:

```
state := snapshot from GET /agent/state      # credits, day, buildings
plan  := []
while wishlist not empty:
    ready := items whose hard requires are met (completed buildings)
             and soft gates are open, minus already-planned counts
    affordable := ready items with cost <= simulated credits
    if affordable:
        pick by tie-break order (see below); emit "build <kind>";
        simulate: credits -= cost; completion_day = day + buildDays
    else if any ready-but-unaffordable item exists:
        emit "next day"; simulate the day ledger (upkeep, market revenue
        from completed buildings, transport); day += 1
    else if an in-progress build will complete:
        emit "next day"
    else:
        STALLED -> stop, report why (see below)
```

**Tie-break order** (fixed, deterministic, income-first):

```
dock, yard, fishboat, market, house, car_park, church, town_hall-founding
```

Rationale: the dock→yard→market chain unlocks revenue earliest; houses grow
demand; church is pure appeal and 12 days long — it can wait without
costing anything. Within one kind, lower cost first, then oldest request.
No RNG, no wall-clock, no model calls anywhere in this loop.

**The credit gate is the `next day` rule.** `(* -> *)` happens only when
some ready item is unaffordable — advancing a day is never done "for fun",
and never done if nothing affordable will appear or complete from it.

**Stall detection:** if two consecutive simulated days have net income ≤ 0
and no build became affordable, the planner stops and reports the reason in
God-voice ("the town earns 0 credits a day — houses would bring settlers
who buy fish; I wait, or you fund me"). This is the only way the loop ends
without finishing, and it is a *report*, never a guess.

## Output: the `Plan`

```json
{
  "steps": [
    { "seq": 1, "command": "build town hall", "cost": 1000, "day": 0, "credits_after": 9000 },
    { "seq": 2, "command": "build dock",      "cost": 800,  "day": 0, "credits_after": 8200 },
    { "seq": 9, "command": "next day",        "cost": 0,    "day": 3, "credits_after": 2140 }
  ],
  "total_days": 13,
  "warnings": ["market builds before 3 houses complete: sales may lag demand"]
}
```

The agent then walks the plan step by step through `POST /agent`, and — per
the standing architecture rule — **the God validates everything again**.
The planner is advisory; if the God rejects a step (water adjacency, a race
with another client, placement failure), the agent re-snapshots state and
re-plans from reality. The plan is never forced.

**Worked sketch for Sonia's letter** (starting credits 10,000, day 0,
unfounded): found (1,000) → dock (800) → 10 houses (5,000) → 2 yards
(1,200) → church (1,000) all on day 0 (treasury 1,000 left); market
(1,500) is unaffordable → `next day` ×3 while the hall rises; market placed
~day 3; 3 boats (3,600) after the dock completes and credits recover;
everything complete by ~day 13 (church is the long pole). The simulator
computes the exact ledger; this paragraph just shows the shape.

## Failure states (named, as always)

- `STALLED_UNPROFITABLE` — economy cannot fund the remaining wish; report.
- `GOD_REJECTED` — a step refused; re-snapshot, re-plan (max 3 rounds).
- `UNKNOWN_KIND` — LLM emitted something outside the vocabulary; the
  planner answers in character and builds the rest.
- `NO_TOWN` — request received for an unfounded town; the plan starts with
  founding if the request includes or implies a town hall, otherwise asks.

## Placement hints (v2)

The `placement` tags (`lake`, `hill`) ride along in the plan but v1 lets
the God auto-place (`autoPlacePending`). Honouring them later means either
passing them as command text ("build house near water" — needs God-side
understanding) or the planner picking spots from `GET /agent/maps` and
emitting `build house at i,j`. Both keep the planner deterministic; the
map-based one is preferred because it needs no new God vocabulary.

## Why this stays in the fetch agent

The God in Convex keeps its single-command surface and stays the only
authority. The planner is a *client-side strategy* — it could live in the
web app's chat later with zero backend changes. That is the whole point of
the proxy/voice split.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
