# WORK

## agent-pairing-v2

- **Who:** ASI:One (ASI:Work session, 2026-12-17)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17
- **Details:** [docs/AGENT_PAIRING.md](docs/AGENT_PAIRING.md)

Agent-local commands handled before God routing, never proxied: `join 0x…`
(also `pair`, and bare `code 0x…`/hex-only messages), `leave`, `whoami` —
with an optional `@syndinerd` handle prefix stripped from any message.
`join` validates via `GET /agent/identity?code=` then binds sender→code in
the new `pairing.py` `PairingStore` (v1 in-memory seam; v1.1 Agent
Storage); confirms with town name/day and only an **abbreviated** code
(`0x1234...abcd`) — full codes are never echoed. Unknown code →
in-character refusal, no binding. `SYNDINERD_CODE` is fallback only when
no sender binding exists; ask-for-code copy now says `@syndinerd join
0x…` (code from SyndiNERD console). Duplicate `reset_state()` removed
(pairs with agent-hygiene). Verification: 14 smoke tests OK (5 pairing
tests incl. handle-prefix, no-full-code-echo, unknown-code refusal,
leave/whoami); no key/code logging.

**Follow-up (same day, live-agent finding):** hosted runners reset
globals between invocations, so in-memory pairings died between messages
(join worked, next command forgot the town). Added Agent Storage
persistence: `load_persisted_pairing()` rehydrates the sender's binding
from `ctx.storage` before each message, `persist_pairing()` saves/clears
it after. `SYNDINERD_CODE` fully removed (no default town anywhere —
unpaired senders get the pair prompt immediately). 15 smoke tests OK incl.
the reset-survival round-trip.

Agent-local commands (handle before God routing): `join <0x...>`, `leave`, `whoami` (also accept `@syndinerd join 0x...`). `join` validates via `GET /agent/identity?code=`; binds sender->code in memory; confirms with town name/day but NEVER echoes the full code (abbreviate). Unknown/unauthorised -> in-character refusal, no binding. `leave` clears binding. `whoami` reports bound town or "not paired". `SYNDINERD_CODE` is fallback only when no sender binding exists. Add a storage seam (v1 in-memory; v1.1 Agent Storage). Update ask-for-code copy to: "say `@syndinerd join 0x...` (code from SyndiNERD console)". No key/code logging.

## llm-normalise-town-request

- **Who:** fetch-ai coding session (Big Pickle)
- **Started:** 2026-12-17
- **Status:** Done
- **Details:** [docs/LLM_REVOICING.md](docs/LLM_REVOICING.md)

Added `fetch-agent/normalise.py` with `normalise_letter()` using the **LLM as the normaliser** (Nebius/OpenAI-compatible JSON-mode call). System prompt is minimal: it lists only the allowed normalised tokens (`op`: `plan_town|chat`; `kind`: `town_hall, house, dock, fishboat, market, church, yard, car_park, unknown`) and includes a few synonym examples (marked as examples only). LLM is responsible for translating user wording/synonyms into those tokens. Python only validates/coerces the returned JSON shape for safety (no synonym mapping/heuristic parsing). Unknown/non-token kinds become `{kind:"unknown",...,verbatim}`. Placement hints preserved as advisory entries. Timeout capped (`min(LLM_TIMEOUT_SECONDS,10)`). Failure ladder: parse/validate fail -> one repair retry (error fed back) -> structured error. If LLM not configured, returns clear `llm_not_configured` error.

Verification (using `.venv`): `.venv/bin/python -m py_compile fetch-agent/normalise.py fetch-agent/test_normalise.py` ✅; `PYTHONPATH=fetch-agent .venv/bin/python fetch-agent/test_normalise.py` ✅ (11 tests); `.venv/bin/python fetch-agent/test_smoke.py` ✅ (11 tests, OK; existing ResourceWarning noise from uagents/asyncio cleanup).
Follow-up: wire `normalise_letter()` into `agent.py` plan_town flow (see `town-planner-loop`); add optional re-voice that preserves numbers/names/days verbatim (default verbatim).

## town-planner-graph

- **Who:** (fetch-ai coding session)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17
- **Details:** [docs/TOWN_PLANNER.md](docs/TOWN_PLANNER.md)

2026-12-17 (ASI:One): implemented in two modules.

- `simulator.py` — batch simulator, pure/no I/O: ASSETS mirror of `god.ts` (cost/buildDays/upkeep/requires/people), `Simulation` credit/day ledger (whole-town net income: fish revenue needs market+dock+yard, upkeep of all complete buildings), `PlanWalker` over the plan expression (`then` gates, `and` priority-ordered frontier, `or` resolved once by state-validity + sha256 coin), `make_plan(tree, state, code)` → full command list incl. `next day` (wishes count TOTALS, existing placed buildings subtract; ranges build MIN, extend toward MAX with leftover credits; unfounded towns get founding prepended; stall = day-horizon exceeded → `planning_stalled`).
- `planner.py` — live-loop surface, resumable `Planner.next(state)` → `NextCommand{command, done, message, warnings}`. 2026-12-17 corrections: NO forward thinking and NO simulation — each next() decides from the CURRENT live state only (placed buildings, what is under construction, real credits, real day) and reacts; prereq gates open when the required building STARTS (`enables_after` days, default 0; completion only matters for people and profit); PRIORITY IS BUILDABILITY — no static ranking list: an `and` group builds the first branch that CAN be built (plan order decides among simultaneously buildable ones); "next day" lets the REAL God advance time; stall = no leaf can start AND nothing is under construction, or observed credits stay flat across 4 real day advances while funding a build. Imports only the rules DATA from simulator.py (ASSETS/labels/boat cap), never the batch walk. The live loop uses ONLY this module.
- `agent.py --plan-only "letter or (plan expr)"` prints the plan as readable text via `normalise.render_plan`: pure render of the expression, both or-branches shown as `{ ... } or { ... }`, counts as repeated lines, `build boat` label. Fully offline — no God calls, no town state, no `--code`/`--state-file` flags, no `SYNDINERD_CODE` fallback.
- Tests: `test_simulator.py` (14) + `test_planner.py` (6, incl. a toy-God loop driving `next()` to `done`); full suite 58 OK.
- Follow-ups: wire `Planner.next` into the `plan_town` message flow (see `town-planner-loop`); verify ASSETS mirror against `god.ts` when it changes. Wishes count TOTALS, so "another/one more house" phrasing needs a state-aware count bump in the agent loop (letter says "more", agent adds current count + 1).
New pure `planner.py` in agent (no I/O, no LLM). Planner lives in agent, NOT in God/Convex. Graph data mirrors `god.ts` (single source in agent, verify against god.ts): hard prereqs (town_hall first; house/dock/yard/market/church/car_park require town_hall; fishboat requires dock and fishboats < 4*docks) + costs/buildDays. Soft gate (policy): defer market/yard/dock until house_count >= 3. Functions: `derive_state(state_json, identity_json)` (founded, credits, day, placed/complete counts, population total/employed), `remaining_wishlist(request, state)`, `valid_moves(state, remaining, graph)`, `pick_next(moves)` deterministic tie-break: dock, yard, fishboat, market, house, car_park, church, town_hall; then lower cost; then request order. No RNG.

## town-planner-loop

- **Who:** (fetch-ai coding session)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17
- **Details:** [docs/TOWN_PLANNER.md](docs/TOWN_PLANNER.md)

2026-12-17 (ASI:One): implemented as `town_loop.py` + wiring in `agent.py`.

- LIVE LOOP IS STATE-REACTIVE — no forward simulation at any step: observe real state → decide ONE command from the tree + rules → send it → observe again. The planner never projects days or estimates income; the real God's answers are the only source of truth.
- 2026-12-17 design lock: the rules are an explicit GRAPH `RULES_GRAPH` in `planner.py` — state patterns → command, one edge per build command with its constraints (`requires` started kinds, `staff` free settlers, `max_per` capacity). next(state) matches the state against the edges; INVARIANT: no command leaves the planner unless its edge fires at that exact state (re-checked before every emission). Deliberately absent edges: `["town hall"] -> build dock` (dock also demands staff), `[] -> anything but town hall`.
- 2026-12-17 live correction: buildings need FREE SETTLERS to start (the God refused a dock with "The Dock employs 2 people, but only 0 of the town's 0 are free"). Population comes only from COMPLETED hall/houses; placed non-residential buildings occupy their staff. `planner.py` now gates non-residential builds on `free = population − employed`, still purely reactive (houses stay exempt; the planner builds houses first, waits for completion, then the staffed building unlocks). God's reply text is now included verbatim in the "town did not change" error.

- `town_loop.py` — the ONLY place that talks to the God during a plan: `GET /agent/state` → `Planner.next(state)` → `POST /agent` command → refresh state → repeat until done/stall/budget. Every decision uses the God's REAL state; the loop exits immediately on any problem (rejection, transport error, unreadable state, accepted-but-unchanged town — silent no-op guard) with a `LoopResult{status: done|stalled|budget|error, executed, warnings, message, day, credits}`. Warnings are deduped across steps. State fetches are deep-copied snapshots (no before/after aliasing).
- `agent.py` integration in `run_god_task`: letter → `normalise_letter` (pairing token budget ledger read+saved) → `op==plan_town` runs `_run_town_plan` (live loop, reply shaped as before: done lists compressed commands + day/credits + notes; stall/error reply "Sorry, unfortunately there was some issues. <step+reason>" — never retried; budget stores the tree in `_pending_plans` and asks to `continue`). `continue`/`go on`/`keep going`/`go ahead` resumes a truncated plan (memoryless: same tree, state carries progress). `op==chat`/LLM unconfigured/errored → direct God proxy as before.
- `--plan-only` stays offline (pure `render_plan` preview); the live loop is the only execution path.
- Tests: `test_town_loop.py` (9 loop tests with a FakeGod incl. rejection/no-op/budget-resume/stall/dedup + 2 agent-flow tests); full suite 71 OK. `build-agent.sh` ships `town_loop.py`.

Wire normalise+planner in `agent.py`. Flow: resolve sender code (join binding > remembered > SYNDINERD_CODE fallback) else ask to join; local command -> handle; `op==chat` -> forward to God as today; `op==plan_town` -> loop. Loop: GET /agent/state -> derive state (buildings complete/in-progress, counts, pop employed/total, credits, day, founded) -> remaining wishlist -> valid_moves -> pick next (or `advance day` when credit-blocked) -> POST /agent command (God validates/auto-places) -> refresh state before next iteration. On ANY problem (God rejection, HTTP/transport error, unexpected/missing response, invalid state): EXIT loop immediately and reply `Sorry, unfortunately there was some issues.... <explain step + reason>...` (no blind retry, no continue). SLA budget <15s; if truncated return progress + "say continue". Never log key/code.

## agent-hygiene

- **Who:** ASI:One (ASI:Work session, 2026-12-17)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17

Duplicate `reset_state()` removed (the surviving one also clears the
pairing store). `city_commander.py` deleted — nothing referenced it.
`.env.example` and `README.md` copy aligned to the join flow
(`SYNDINERD_CODE` documented as optional fallback only; `@syndinerd join
0x…` as the pairing method). Hosted-mode fixes kept intact. Verified:
py_compile clean across all 8 modules, 14 smoke tests OK, and a live
end-to-end check against the real God — `@syndinerd join <real code>`
returned "Paired with **Merry Shipmas** (day 93)" with the code abbreviated
to `0x33fe...fcac`; unpaired `whoami` reports the default-town fallback.
Follow-ups (2026-12-17, ASI:One session, same chapter):
- Format redesigned to the **plan expression**: `(A then B)` time-dependent,
  `(A and B)` state-dependent, `(A or B)` alternatives (state filters, coin
  toss picks), actions `build_<kind> [times N | times (MIN to MAX)]`,
  `next_day [times N]`, `(unknown "text")`. Precedence loosest->tightest:
  **and, or, then** — verified against the user-endorsed GPT reading of
  "build a house and then dock and also market or maybe 3 boats" ->
  ((build_house then build_dock) and (build_market or (build_fishboat times 3))).
  Explicit parens always win; precedence resolves only unparenthesised mix.
  `max_tokens` 5000 per query. rdflib was tried and dropped: NOT on the
  Agentverse allowed-imports list; built-in parser instead.
- **Per-pairing token budget (20,000)**: `Binding.remaining_tokens` stored
  in Agent Storage with the pairing; `join` starts a fresh budget
  (`PAIRING_TOKEN_BUDGET` env), `leave` clears it. `_llm_text_call` returns
  API usage; `normalise_letter(token_budget=...)` deducts real usage and
  blocks an exhausted pairing BEFORE any LLM call
  (`token_budget_exhausted`). Agent-side helpers ready for the chat wiring:
  `pairing_budget_ledger()`, `save_pairing_budget()`,
  `pairing_budget_exhausted()`. Verified live: join -> 20000, one real
  normalisation -> 19063, exhausted -> blocked.
- Live model comparison (tokens+cost): Qwen/Qwen3-30B-A3B-Instruct-2507
  correct everywhere at ~800 tokens/call (~$0.00009, ~1s) — recommended;
  gpt-oss-120b correct but ~1450 tokens (~$0.0006); gemma-3-27b fails mixed
  connectives; Nemotron and GLM-5.3-Flash return empty/prose at 2000
  max_tokens.
- Tests: 23 normalise + 15 smoke, all OK.

## no-autoplace-agent-maps

- **Who:** Big Pickle (opencode)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17
- **Details:** [docs/no-autoplace-use-maps.md](docs/no-autoplace-use-maps.md)

Plan `/Users/sadhbh/.opencode/plan/NO_AUTOPLACE_TASKS.md`, fetch-agent side. The
agent no longer relies on server auto-place: every build step fetches
`GET /agent/maps?code=…` (new `GodClient.maps()`, Bearer auth smoke-tested),
picks a deterministic spot with the rewritten pure `placement.py` (mirror of
`god.ts` spotInvalid/roadStripTiles/servingDock/foundAtCoords; footprint law,
plaza/road/occupancy tiles, dock road-strip rule, boat water body + 4-berth
cap, God-coords conversion verified live: car park at 5,6 ↔ local (42,5)),
and sends `build <label> at X Y facing F` through the town loop
(`town_loop._build_with_coords`). God refusals move to the next candidate —
at most 20 tries per step; fatal errors (auth/unknown town/transport,
unreadable maps) exit immediately and the agent replies
"Sorry, unfortunately there was some issues. <step + reason>". State is
refreshed after every placed build; the no-op guard understands the coords
form. Founding (`town_hall`, unfounded) proposes shore-first spots and lets
the God judge — documented limitation: an unfounded town's maps describe the
stored default window, founding validates against the world-origin window.

Changed: `god_client.py` (+maps), `placement.py` (rewritten, pure),
`town_loop.py` (coords flow, bounded tries, fatal exits), `test_placement.py`
(15 tests), `test_town_loop.py` (FakeGod maps+stamping+coords, 15 tests incl.
retry/exhaustion/fatal/maps-failure/founding), `test_smoke.py` (maps-client
bearer test, 16 total), `build-agent.sh` (ships placement.py), new
`docs/no-autoplace-use-maps.md`.

Follow-up (2026-12-17, same chapter, user-directed): heat-weighted random
spot CHOICE. Build steps now draw from a 48×48 heat pipeline: (1)
accumulate `distance-to-footprint × factor` per building (house 1, town
hall 2, market 1.5, roads 0.5, others 0.5; Manhattan, separable via
per-axis intervals; empty plot -> distance from centre); (2) normalise in
place by the plot's MEAN heat (totalheat/2304) — the field's average is
exactly 1.0 at any density; (3) curve in place `y = 1/((h - MIN_HEAT)² +
1)` with MIN_HEAT = 0.2, a fixed fraction of the mean (peak where the
score is 20% of the plot's average: near buildings ~0.96, sweet band 1.0,
far corners ~0.18); (4) weighted-random the location (tile's first valid
facing), zeroing invalid and already-refused squares. RNG is seeded from
observable state (town seed, day, kind, attempt) — random-feeling but
reproducible; the refusal ladder still walks a fresh spot per attempt
(bounded 20). `candidates()`/`find_spot()` stay as the deterministic
reference and the no-spot diagnostic. `test_placement.py` grew to 31
tests (mean-normalisation, curve shaping with ratio > 5, peak-at-20%
check, spread medians); all suites green.

Verified: py_compile clean across modules; test_placement 15 OK,
test_town_loop 15 OK, test_planner/test_simulator/test_normalise OK,
test_smoke 16 OK (.venv). Live: `build car park at 5 6` placed (id 24,
300 credits); `build dock` / `build dock at 10 20` refused for
affordability with nothing placed (no auto-place). Follow-ups: the
foundings-on-foreign-window limitation above; AGENT picker rot choice
ignores the God's `chooseFacing` jitter (God still validates).

## plan-failure-message

- **Who:** Big Pickle (opencode)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17
- **Details:** [docs/plan-failure-message.md](docs/plan-failure-message.md)

The plan-loop failure reply now states what went wrong instead of the vague
"Sorry, unfortunately there was some issues." boilerplate: stalls reply
"Sorry, I stopped before finishing: <explanation>", errors reply
"Sorry, the plan could not finish: <explanation>" — with fallbacks when
`loop.message` is empty ("the plan has no next step for the town's current
state" / "no explanation came back from the God"). The spot-refusal summary
reads "the God refused all N map-chosen spots; Last refusal: <reply>" (or
"the God gave no refusal detail") instead of a dangling "Last:".

Changed: `agent.py` `_run_town_plan` stalled/error text; `town_loop.py`
`_build_with_coords` exhaustion message; `test_town_loop.py` assertions
updated and a new test (`test_refusal_without_reply_says_so`, with a
`refusal_reply` hook on FakeGod) covers the empty-reply case. Verified:
py_compile clean; `test_town_loop` 16 OK; all suites green
(test_placement/test_planner/test_simulator/test_normalise/test_smoke —
97 tests OK). Plan file `NO_AUTOPLACE_TASKS.md` updated to the new reply
wording.

## additive-wish-semantics

- **Who:** Big Pickle (opencode)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17

User report: `build additional 3 houses` on a town that already had 3 houses
replied "Your town already satisfies that wish - nothing to build." Wish
counts were totals, so an already-met count looked satisfied. Per the user:
build wishes are ACTIONS — if the town already has 3 houses, "build 3
houses" means 3 MORE; "more/additional/another/extra" say it explicitly.

Changed:
- `normalise.py`: the plan-expression grammar gained an optional `add`
  prefix (`expression := ["add"] conj`). The system prompt now tells the
  LLM to prefix the expression for commands that EXTEND the town
  (imperative "build …", "more/additional/another/extra") and to emit the
  plain expression for town specs ("I would like my town to have 10
  houses" -> totals). `normalise_letter` strips the prefix, sets
  `meta.intent = "add"|"total"` (explicit markers in the player's words
  force "add" even if the LLM forgot), and no-letter-marker defaults to
  totals. New pure `shift_tree_for_additions(tree, placed)`: every build
  leaf's count (and min/max range) grows by the town's current placed
  count of that kind; unknown/next_day leaves untouched; the original
  tree is not mutated.
- `agent.py`: for `plan_town` wishes with intent "add", the handler reads
  the town state once (before the loop), counts placed buildings per kind,
  shifts the tree, regenerates the canonical plan string, and passes the
  same snapshot into the loop. Totals wishes (and resumes) are unchanged;
  the "already satisfies" reply now only fires for totals wishes — where
  it is correct (a spec already met).
- `town_loop.py`: `run_plan(..., state=None)` accepts a pre-fetched
  snapshot so the loop starts from exactly the state the counts were
  baked from (no double fetch; malformed snapshot falls back to a fresh
  fetch).

Verification: py_compile clean; test_normalise 27 OK (intent detection,
prefix stripping, shift helper incl. ranges/nesting/unknown/next_day,
immutability), test_town_loop 22 OK (additive wish builds 3 MORE and the
town ends with 6 houses; totals wish still replies "already satisfies";
run_plan state-param call-count assertions), smoke 16 OK, planner/
simulator/placement OK. dist/ rebuilt.

v1.4 added the COLD MAP: a distance field (factor 1) over the
forbidden tiles (a tile no facing of the kind may occupy), mean-normalised
like the heat and inverted with COLD_WIDTH/(c²+COLD_WIDTH) (penalty peaks
ON forbidden tiles, decaying outward). The draw uses weightmap =
heat_curve − cold_curve, clamped at 0, with forbidden tiles hard-zeroed —
a soft repulsion halo that keeps placements away from water, roads and
standing buildings, on top of the hard legality. The validity scan is
shared (`scan_tiles`) by the deterministic reference (candidates/
find_spot) and the picker. 37 placement tests (cold field, mean
normalisation, curve responses, pipeline arithmetic, never-picks-
forbidden); all suites green.

Follow-up (2026-12-17, same chapter, user-directed): v1.5 THE ROLL replaces
the weighted-random draw. The weightmap (heat - cold) inverted upside down
is a terrain; ROLL_BALLS=10 balls drop on uniformly random squares and roll
downhill (greedy steepest ascent on weight, 8-connected - the discrete
gradient) to local maxima; the pick is one of the ROLL_K_BEST=3 best
resting spots at random (seeded RNG - reproducible). The terrain under the
balls is `-(BFS distance to the nearest drawable tile) + 0.05*jitter` off
the drawable ground, so balls dropped in forbidden wilderness always roll
into town (the old flat-crater attempt stalled there); refused spots become
craters and each refusal sends the next roll elsewhere. Killed the v1.4
clamping bug it exposed: weights stay raw (heat - cold may dip negative) -
the cold baseline had flattened boats to zero weight everywhere; by_tile is
now every tile with a valid facing, no weight filter. 36 placement tests
(roll determinism/ranking/drawability, variety across attempts, cluster-at-
ridge medians), 19 town-loop tests; all suites green; dist rebuilt.

Follow-up (2026-12-17, same chapter, user-directed): COLD_WIDTH widened
1.0 -> 4.0 — the cold halo now reaches ~4x farther from every forbidden
area, so new builds land farther apart ("everything is too close"). The
centre tile keeps positive weight (~0.15 vs the rim's negative); knob is
the COLD_WIDTH constant in placement.py. Also fixed the mix fallback test
(stub restore). 38 placement tests; all suites green; dist rebuilt.

## maps-visual-debug

- **Who:** Big Pickle (opencode)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17

User request: see the placement maps. Each build step now logs its three
maps as `name=0x…` uint8 hex tokens at DEBUG level (hosted runners stay
quiet) — heat (the attraction response), cold (the penalty response) and
the combined weight map, each min-max scaled to 0..255 (`placement.
maps_hex(picker)`, `quantise_to_uint8`). The `plan_try` event gained the
picked LOCAL tile (`"local": "i,j"`) so the marker can be overlaid. New
`tools/maptopng.py`: dependency-free converter (stdlib zlib/struct PNG
writer) — takes `name=0x…` args or a pasted log line (`--line`), renders
each 48×48 map as a grayscale PNG (bright = high) upscaled by `--scale`,
with `--i/--j` painting the picked tile magenta. `tools/test_maptopng.py`
(6 tests: parsing incl. log-line extraction, square-grid validation,
marker, PNG round-trip via zlib).

Usage:
  python3 tools/maptopng.py --line "<placement maps log line>" --out /tmp/pngs --i 17 --j 23

Follow-up (same chapter): the maps ride the ctx.logger channel (`emit`) so
they land in the HOSTED agent's `avctl hosting logs` — one plain
single-string line per build step, `name=0x…` tokens, parseable straight
from the hosted log by the tool. Test asserts the line reaches a fake
ctx.logger.

Follow-up (same chapter, user-directed): maps go to FILES, not to the
log. New agent option `--log-maps <directory>` (sets
`AGENT_LOG_MAPS_DIR`, also readable straight from .env): each build step
writes one bundle file `<dir>/<kind>-<seq>.txt` with
`heat=0x… cold=0x… weights=0x…` (uint8, min-max scaled) and, after a
successful placement, appends the picked local tile as `local=i,j`. The
ctx.logger only receives a one-line pointer ("placement maps written:
<path>"). `tools/maptopng.py` now opens such bundle files directly
(positional file path) and auto-marks the picked tile from the `local=`
line (--i/--j still override). 8 tool tests, 20 town-loop tests (bundle
written + marker + pointer line), all suites green; dist rebuilt.

Follow-up (same chapter, user-directed): maptopng got the bulk workflow —
`python3 tools/maptopng.py <dir>` walks one level (files only, non-bundle
files skipped with a note) and converts every bundle;
`maptopng.py <file>` converts a single one. Output naming is
`<stem>_heat.png`, `<stem>_cold.png`, `<stem>_weight.png` (the bundle
token renamed weights->weight) next to the input file, or in `--out`;
default upscale 8. The single-text `parse_pairs(text)` keeps --line
support. 9 tool tests (dir walk with skip, single file, naming, errors);
all suites green; dist rebuilt.

Follow-up (same chapter, user-directed): ctx.logger is THE ONLY LOGGER —
no module-level stderr logging anywhere. `logging.basicConfig` and every
module LOGGER removed (agent.py, town_loop.py, normalise.py,
fetch_users_ping.py). All diagnostics thread the passed logger: emit is a
silent no-op when no logger is given; warnings ride ctx.logger.info as
single strings ("warning: …"); the LLM prompt/output debug lines go
through ctx.logger.debug; the telemetry ping's debug lines take an
optional log. The chat handler passes ctx.logger into pairing
persistence/rehydration, telemetry and the whole task flow. The CLI's
--debug now wires a stdout shim (stdout, never stderr) into the CLI-only
paths. 20 town-loop tests (incl. the maps-via-ctx.logger assertion), all
suites green.

Verified: render of a real picker's coast map produces heat/cold/weights
PNGs with the marker on a bright ridge; all suites green; dist rebuilt.

## local-run-port-conflict

- **Who:** Big Pickle (opencode)
- **Started:** 2026-12-17
- **Status:** Done
- **Completed:** 2026-12-17

`./agent.sh run` crashed with `[Errno 48] address already in use` on port
8001: a stale agent instance from an earlier run was still holding the
port, so every new run flooded tracebacks. Fixed: agent.sh now stops stale
instances of this project's agent (matched by the project's python path +
agent.py), fails with a clear message and an `AGENT_PORT=<port>` hint when
the port is still busy, and only then starts. Verified: clean boot
(Almanac registered, manifest published, mailbox client up), double-run
works; the "Event loop is closed" lines seen earlier were shutdown noise
from the kill, not the crash.

Follow-up (2026-12-17, same chapter, user-directed): steps 4/5 switched to
min/max normalisation — find each map's min and max and scale every value
(min → 0, max → 1; a constant map stays zeroed). Both fields now land in
[0, 1]: the sigmoid carries a real gradient (low near buildings, high far
from them) and the uint8 images show the gradient instead of saturating.
The weightmap is dark near buildings and bright far from them, so
placement spreads buildings apart.

Follow-up (2026-12-17, same chapter, user-directed): the bundle carries the
terrain heightmap too — the server's 49×49 per-vertex `serverheightmap`
min-max normalised to [0, 1] and written as `height=0x…` (a constant
heightmap renders zeroed; the tool renders any square size). collect_cold
accepts plain sets (frozenset key for the cache).

Follow-up (2026-12-17, same chapter, user-directed, executed verbatim):
the map generation was REWRITTEN to the given specification — wholesale.
collect_heat: every VALID destination accumulates factor(building) ×
distance² per building (buildings only, roads removed; location = the
stored anchor; squared Euclidean); collect_cold: every square
accumulates distance² to every INVALID location (the quadruple loop
factored algebraically — per-column/per-row counts — identical result,
verified against a naive reference on sampled tiles); normalise each by
its mean CONTRIBUTION (total/heat_count, total/cold_count); merge with
the logistic sigmoid `1/(1+exp(-8×(heat-cold)))` (sensitivity 8.0) in the
numerically stable form (the naive exp overflows — the normalised fields
span far beyond [0,1] because the cold map sums ~96 contributions per
square versus one per building); files map [0,1]→[0,255] uint8 (clamped
— the normalised values saturate, the images are white where values
exceed 1). Verification per the spec's list: independence, buildings-
only heat, invalid-only cold, sigmoid-only merge, expected behaviour
(equal→0.5, cold→0, heat→1), 48×48, uint8 range. The weightmap is
near-uniform under this pipeline (the sigmoid saturates), so placement
picks spread across the drawable ground; the roll/draw/mix plumbing is
unchanged. 34 placement tests; all suites green; dist rebuilt.

Follow-up (2026-12-17, same chapter, user-directed, ChatGPT-reviewed spec):
the spatial maps were REWRITTEN wholesale to the specified pipeline —
square-outline nearest-feature search (perimeters r=1..18, Chebyshev, HEAT_K=6 after the user's tuning,
first match, 49 when nothing), the raw scans over the building map (bids,
predicate value > 0 per GPT's correction — the naive value > 1 missed
building id 1) and the invalid map (== 1), lognormal heat (peak at K=8,
maximum 1), Gaussian cold (decaying from invalid terrain), the sigmoid
merge (sensitivity 8: heat→1, cold→0, equal→0.5, neither→0.5), invalid
cells fixed at heat=0/cold=1 (the distributions apply to valid cells
only — the Gaussian pass was smoothing the explicit 1.0 to 0.9922 until
fixed), the uint8 export (clip [0,1] ×255 rint clamp; the invalidmap
0/255). The bundle carries heat/cold/weight/invalid/height. The old
factor-weighted accumulation, min-max/mean normalisations and Lorentzian
curves are gone (no min-max, no distance accumulation — the search
returns radii). 37 placement tests (outline coords, scan, distributions,
merge, export, 49-sentinel), 20 town-loop tests; all suites green; dist
rebuilt. Rendered check: the FakeGod fixture (unstamped indexmap) shows
0.5 over open ground and 0 on the invalid borders; the live behaviour is
driven by the real stamped bids.

Follow-up (2026-12-18, same chapter, user-directed): the loop budget is now
an ABSOLUTE TIME deadline — the request's entry timestamp (taken in
handle_user_query) plus the reply SLA (AGENT_SLA_SECONDS, default 15)
minus a 3-second safety margin (LOOP_MARGIN_SECONDS: the reply send plus
one in-flight step must always fit inside the handler's SLA guard). The
per-step budget (max_steps=50) and the fixed 6s time budget are gone:
run_plan(god, code, tree, *, deadline, log, state) loops until
time.monotonic() >= deadline or no more steps. The deadline threads from
the handler through run_specialist_task -> run_god_task ->
_run_town_plan -> run_plan (resumes get a fresh window). The budget
result and the "say continue" resume flow are unchanged. Tests: the
budget test rewritten to absolute-time semantics (a past deadline
returns budget immediately with nothing sent; a live deadline finishes
the wish) + a generous-deadline run; 21 town-loop tests; all suites
green. MAX_RADIUS tuned 18 -> 12 (the user's call) — the map generation
per step is back under ~1s.

Follow-up (2026-12-18, same chapter, user-directed): the `continue` flow
survives hosted invocations and cancels on any other message. The pending
plan now PERSISTS in Agent Storage (the hosted runner resets globals
between invocations — the budget reply promised `continue` but the next
invocation started with an empty memory map, so `continue` fell through
to the God as chat): load_persisted_plan rehydrates the wish tree before
each message (alongside the pairing), persist_pending_plan mirrors the
memory state at the end of every invocation (and removes the storage
entry when the plan is finished/cancelled). Resume-word matching tolerates
punctuation (`continue.`, ` Continue `, `go on!`) and gained `resume`.
AND: any NON-resume message cancels the pending plan (memory + storage via
the end-of-invocation mirror) — "if I don't say continue, and I say
something else, then that should be cancelled". Tests: the hosted-reset
continue flow (budget in invocation 1 → resume in invocation 2 with
globals reset → the plan gone from storage after finishing) and the
cancel flow; 24 town-loop tests; all suites green; dist rebuilt.

Follow-up (2026-12-18, same chapter, user-directed): placement heat/cold
switched from lognormal/Gaussian to ReLU (faster, no exp/log in the map
generation): heat H(d) = ReLU(1 - |d-K|/W) (K=6, W=4, tent peak at K),
cold C(d) = ReLU(1 - d/R) (R=MAX_RADIUS, linear ramp). MAX_RADIUS stays 12.
Dock/boat picking is now cheap and specialised: dock uses ONLY the invalid
map — sample L=3 random valid points, sample M=3 random buildings, pick
the valid point closest to one of those buildings (no heat/cold/weight
generated); boat picks a random valid water point. Other kinds keep the
full weightmap (roll + weighted draw). Tests updated to the ReLU shapes
and +3 dock/boat picker tests; placement 40 OK, all suites green, dist
rebuilt.

## nexus-phase-1-industry

- **Who:** Fetch Agent session
- **Started:** 2026-12-18
- **Status:** Done (pre-staged 2026-12-18, then re-diffed/verified against the landed app source 2026-12-18)
- **Details:** `/Users/sadhbh/.opencode/plan/SYNDINERD_MASTER.md` §Phase 1 + `/Users/sadhbh/.opencode/plan/NEXUS_BUILDATHLON_PHASES.md`

The Syndinerd App session has not started P1-APP-2 / R0-2 / R1 yet (no
`buildings/` scaffold, no phase-1 kinds in `god.ts`). Per the user's call
(2026-12-18) the agent mirrors are PRE-STAGED against the phase spec and
must be re-diffed/verified once the app source lands.

- **P1-AGENT-1 — LLM vocabulary + synonyms — Done (pre-staged, 2026-12-18):**
  `normalise.py` KINDS += `farm, factory, shopping_mall`; SYSTEM_PROMPT
  KIND line lists them, synonym guidance adds grain farm -> farm,
  plant/works -> factory, mall/shopping centre -> shopping_mall, plus a
  phase-1 example. Tests: `test_phase1_kinds_accepted`,
  `test_system_prompt_lists_phase1_kinds_and_synonyms`,
  `test_phase1_plan_becomes_plan_town`; normalise 34 OK. (Also fixed the
  committed ReLU constant red: `HEAT_WIDTH` was 6.0, restored to the
  specified 4.0; placement 40 OK.)
- **P1-AGENT-2 — Mirrors (simulator ASSETS + grain/goods income; planner
  edges; placement footprints/rules) — Done (pre-staged, 2026-12-18):**
  - `simulator.py`: ASSETS += farm (1800/6d/4 upkeep/4 staff, requires
    town_hall), factory (2500/8d/8/10, requires farm), shopping_mall
    (3000/10d/10/16, requires town_hall); labels (farm, factory, shopping
    mall); PRIORITY chain order; `estimated_net_income` adds grain
    (20/farm) -> goods (min(grain, 20/factory)) -> mall sales (min(pop,
    60/mall, goods) × 6cr, requires a complete factory; surplus grain and
    unsold goods rot).
  - `planner.py`: RULES_GRAPH edges derive from ASSETS — farm (town_hall,
    staff 4), factory (farm started, staff 10), shopping_mall (town_hall,
    staff 16); mall road-connected-factory sales note beside the graph.
  - `placement.py`: FOOTPRINTS += farm (9,9), factory (5,5),
    shopping_mall (7,3); standard land validation; farm prefers grass then
    flat terrain (`_height_spread` over the 49×49 serverheightmap) then
    road proximity; factory/mall road proximity as other land kinds. The
    task's old "heat factors" clause is superseded by the current ReLU
    spatial-map pipeline (no per-kind factors).
  - Tests: simulator ASSETS mirror + income chain + conversion cap +
    ordering; planner phase-1 edges + staff/started-farm gating; placement
    footprints + land/no-room + farm grass/flat preference. All suites
    green (placement 46, normalise 34, simulator/planner/town_loop/smoke/
    maptopng OK); py_compile clean; dist rebuilt.
  - Details + re-diff checklist: [docs/nexus-phase-1-industry.md](docs/nexus-phase-1-industry.md).
  - **Re-diff (2026-12-18, app source landed: `buildings/{farm,factory,
    shopping-mall}.ts`, `ledger.ts`, `placement/spot-finder.ts`,
    `people.ts`):** ASSETS values, synonyms, footprints, placement rules,
    ledger numbers and the `/agent*` contract all verified against the app
    source (details in docs/nexus-phase-1-industry.md "Re-diff results").
    One gap found and fixed: the app's `peoplePer` caps (`blockedReason`)
    were not mirrored — added `people_per` to simulator ASSETS for all
    capped kinds (dock/yard/car_park 12, market 30, church 36, farm 24,
    factory 20, mall 48), enforced the `1 + floor(max(0, population -
    staff) / people_per)` cap in planner `_edge_satisfied` and simulator
    `can_build` (housed population from complete hall/houses), with tests
    (simulator 22, planner 14). All suites green; dist rebuilt.

## nexus-phase-2-services

- **Who:** Fetch Agent session
- **Started:** 2026-12-18
- **Status:** Done
- **Completed:** 2026-12-18
- **Details:** [docs/nexus-phase-2-services.md](docs/nexus-phase-2-services.md)

P2-APP-2 + R2 landed (app WORK.md Done); mirrored and verified against the
app source:
- **P2-AGENT-1** — `normalise.py` KINDS += `dentist, hospital,
  fire_services, police`; prompt KIND line + synonyms (dental -> dentist,
  clinic -> hospital, fire station/fire brigade -> fire_services, police
  station -> police); tests (normalise 37).
- **P2-AGENT-2** — `simulator.py`: ASSETS rows for the four services
  (cost/upkeep/buildDays/requires/people/people_per/welfare), labels,
  PRIORITY; welfare rule mirrored (`welfare()` complete-only,
  `capacity_multiplier = min(2, 1 + welfare/20)`, `housed_population =
  floor(base provides × multiplier)`), `estimated_net_income` demand and
  the `people_per` cap use the welfare-scaled population. `planner.py`:
  RULES_GRAPH edges derive from ASSETS (staff-gated civic builds), and
  `_read_state` mirrors the welfare-scaled population (staff gating and
  people_per caps react to real welfare). `placement.py`: FOOTPRINTS +=
  dentist (2,2), hospital (7,3), fire_services (4,2), police (2,2); generic
  land + road frontage rules. Tests: simulator 27, planner 17, placement 49;
  all suites green (normalise 37, town_loop 24, smoke 28), dist rebuilt.

## agent-self-check

- **Who:** Fetch Agent session
- **Started:** 2026-12-18
- **Status:** Done
- **Completed:** 2026-12-18

Added the local `self check` command (also `self-check` / `self_check` / with
`@handle` prefix) so a deployed agent's liveness can be verified directly.
Handled by `match_local_command` -> `_run_self_check` BEFORE any God/LLM
routing; it makes no God call, no LLM call, no Agent Storage call and skips
the Merry Shipmas telemetry ping (both in `handle_user_query` and the hosted
`on_chat_message` path) — it never leaves the agent. The reply says "Agent is
alive and kicking — self check passed" and reports time, uptime (since module
load), god configured/not, llm configured(model)/not, pairing (town/day/
abbreviated code or not paired), pending plan yes/no; status `ok` so the
structured reply is titled SyndiNERD Agent. Works unpaired and unconfigured.
Tests: 4 new smoke tests (local/no-God/no-identity/no-telemetry even with
track_usage=True, LLM configured reported without calling it, prefix/variant
matching, pairing reported without echoing the full code); smoke 20 OK.
README updated; dist rebuilt (`agent.py` shipped).

Follow-up (2026-12-18, user-directed): `self check` gained two service probes:
- `self check nebius` — plain self check + asks Nebius to say hello
  (`complete_sync("Say hello in one short sentence.", timeout_seconds=15)`);
  reports `nebius: ok — replied "…" (model, N ms)`, `not configured`, or
  `service unavailable`.
- `self check app` — plain self check + GET ping to the app's agent door
  (`GodClient.ping`: GET `SYNDINERD_AGENT_URL/agent/identity`, with the paired
  code when present; any HTTP answer <500 counts as reachable); reports
  `app: ok — HTTP <status> in N ms`, `not configured`, or `service
  unavailable`.
- Both probes have a hard 15s wall-clock timeout (`SELF_CHECK_TIMEOUT_SECONDS`,
  enforced via a daemon thread so a hung socket cannot block) and respond
  "**service unavailable** — timed out after 15s" with status
  `service_unavailable`; the handler's outer SLA guard is extended for these
  two commands so its 15s timeout returns the structured reply instead of the
  generic SLA fallback. Unknown targets return a local usage message. Still no
  telemetry ping; `self check app` contacts only the app, `self check nebius`
  only the LLM.
- Tests: 8 new smoke tests (15s constant, unknown target, nebius hello ok /
  not configured / timeout, app GET ok / timeout / unreachable); smoke 28 OK.
  README + dist updated.

## nexus-phase-3-leisure

- **Who:** Fetch Agent session
- **Started:** 2026-12-18
- **Status:** Done
- **Completed:** 2026-12-18
- **Details:** [docs/nexus-phase-3-leisure.md](docs/nexus-phase-3-leisure.md)

P3-APP-1..3 + R3 landed (app WORK.md Done); mirrored and verified against
the app source:
- **P3-AGENT-1** — `normalise.py` KINDS += `park, cinema, stadium`; prompt
  KIND line + synonyms (movie theatre/movie theater -> cinema, arena ->
  stadium); tests (normalise 40).
- **P3-AGENT-2** — `simulator.py`: ASSETS rows for park (300/2d/1 upkeep/
  people 0/peoplePer 24/welfare 1), cinema (900/4d/4/5/20/leisure 3,
  cap 30), stadium (5000/14d/12/12/60/leisure 1), labels, PRIORITY;
  leisure income mirrored in `estimated_net_income` (units = pop//4,
  cinema capped at 30 units, stadium uncapped; uses welfare-scaled housed
  population); park welfare flows through the welfare population rule.
  `planner.py`: RULES_GRAPH edges derive from ASSETS (park staff 0, cinema
  5, stadium 12; requires town_hall; peoplePer caps enforced), park welfare
  scales population in `_read_state`. `placement.py`: FOOTPRINTS += park
  (3,3), cinema (3,2), stadium (7,7); generic land + road frontage. Tests:
  simulator 31, planner 21, placement 52; all suites green (normalise 40,
  town_loop 24, smoke 28), dist rebuilt.

## nexus-phase-4-waterfront

- **Who:** Fetch Agent session
- **Started:** 2026-12-18
- **Status:** Done
- **Completed:** 2026-12-18
- **Details:** [docs/nexus-phase-4-waterfront.md](docs/nexus-phase-4-waterfront.md)

P4-APP-1..3 + R4 landed (app WORK.md Done); mirrored and verified against
the app source:
- **P4-AGENT-1** — `normalise.py` KINDS += `tourist_ship, car_mechanic`;
  prompt KIND line + synonyms (tourist ship/small tourist ship/pleasure
  boat -> tourist_ship; car mechanic/garage/mechanic -> car_mechanic);
  tests (normalise 43).
- **P4-AGENT-2** — `simulator.py`: ASSETS rows for tourist_ship (1800/4d/6
  upkeep/requires dock/people 2/tourism 20) and car_mechanic (700/3d/3/
  requires car_park/people 2/peoplePer 12/repairs 15), labels, PRIORITY;
  tourism revenue (20/day per complete ship) + mechanic revenue (15/day
  per complete mechanic while a complete car park stands) in
  `estimated_net_income`; tourist-ship berth cap 2 per dock independent of
  fishboats' 4 in `can_build`/`can_ever_build`. `planner.py`: RULES_GRAPH
  edges (tourist ship: dock + staff 2 + max 2 per dock; car mechanic:
  car_park + staff 2 + peoplePer 12). `placement.py`: FOOTPRINTS +=
  tourist_ship (1,2) + car_mechanic (2,2); ON_WATER includes tourist_ship
  (water footprint, dock-served, cheap boat pick path); `_serving_dock`
  counts berths per kind (4 fishboats / 2 tourist ships per dock,
  independent); car_mechanic generic land + road frontage. Tests:
  simulator 35, planner 24, placement 57; all suites green (normalise 43,
  town_loop 24, smoke 28), dist rebuilt. Note: app R4 error envelope
  `{ok:false, error, message}` keeps the same `error` strings — god_client
  unaffected.

## nebius-telemetry-badge

- **Who:** Fetch Agent session
- **Started:** 2026-12-18
- **Status:** Done
- **Completed:** 2026-12-18
- **Details:** [docs/nebius-telemetry-badge.md](docs/nebius-telemetry-badge.md)

Surface REAL Nebius runtime telemetry (live model id, latency, tokens/s)
as one badge line in LLM-backed replies only (`Nebius Token Factory |
<model id> | <latency> ms | <tokens> tok/s`); never hardcoded/estimated;
silence when telemetry missing; direct God-proxy replies get no badge.
Bookkeeping (this chapter + docs/nebius-telemetry-badge.md) written before
code per spec.

- **NT-1** — `llm_client.py`: `telemetry_from_response(data, model_fallback,
  latency_ms)` builds `{model, latency_ms, prompt_tokens, completion_tokens,
  tokens_per_sec?}` from the live response only (`model` falls back to the
  configured id; `tokens_per_sec` only when completion tokens > 0);
  `complete_sync` measures latency around the HTTP call only and returns
  `telemetry` (stub path has no telemetry).
- **NT-2** — `normalise.py`: `_llm_text_call` measures latency around the
  HTTP call and returns `(content, used_tokens, telemetry)`;
  `normalise_letter()` adds `result["telemetry"]` on plan_town results
  (chat/error unchanged); token-budget deduction semantics untouched.
- **NT-3** — `agent.py`: `_telemetry_badge()` formats the one badge line
  (omits tok/s when absent; empty when telemetry missing);
  `run_god_task` appends it to plan_town replies (done/budget/stalled/
  error). Direct God-proxy replies and `continue` resumes (no LLM call)
  get no badge.
- **NT-4** — hosting-compat sweep: no shipped runtime module has
  `from __future__ import annotations` (verified grep + dist); all
  `ctx.logger` calls single-string; no `.env` changes.
- **NT-5** — tests: new `test_llm_client.py` (5: telemetry from live
  response, config model fallback, tps omission, complete_sync telemetry,
  stub no telemetry); `test_normalise.py` (+3: telemetry threaded,
  repair-retry keeps successful call's telemetry, chat has no telemetry);
  `test_smoke.py` (+4: badge line with mocked telemetry, differing mocked
  telemetry → differing badge, tps omitted/no-telemetry silence, direct
  God proxy no badge). Suites: normalise 46, llm_client 5, simulator 35,
  planner 24, placement 57, town_loop 24, smoke 32 — all OK; dist rebuilt.
- **NT-7** — app console surfacing skipped (not trivial, no new UI per
  spec).

## wasmer-wasix-package

- **Who:** Fetch Agent session
- **Started:** 2026-12-18
- **Status:** Done
- **Completed:** 2026-12-18

Wasmer/WASIX packaging: new `shipmas-starter/wasmer-agent/` builds and
publishes `sadhbh-c0d3/fetch-agent@0.1.1` (Python 3.13.15 WASIX runtime from
`python/python@3.13.20` + WASIX wheels for uagents/uagents-core/
python-dotenv in `/vendor` + grpc stub; no application code in the package). Root
`wasmer.toml` depends on it (`module = "sadhbh-c0d3/fetch-agent:python"`,
runs `/app/agent.py`), and `make build` copies `wasmer.toml` + `app.yaml`
into `dist/`. `fetch-agent/agent.py` gained a WASIX-only guard skipping the
blocking Almanac gRPC version probe in `Agent.__init__`. Verified:
`make build`; `cd dist && wasmer run --net . -- --local-test "self check"`
(god/llm configured from dist/.env); agent startup in WASIX with a dummy
seed; published package import test; smoke tests green.

## uagent-admin-rest

- **Who:** Fetch Agent session
- **Started:** 2026-12-19
- **Status:** Done
- **Completed:** 2026-12-19

Added admin REST endpoints to the uAgent's ASGI server (inside
`create_uagent()`): `POST /admin/stop` cancels the mailbox client's
`_check_mailbox_loop` task(s) and best-effort marks the agent inactive on
Agentverse; `POST /admin/start` restarts `MailboxClient.run()` and marks it
active. Optional `ADMIN_APIKEY` env gates the endpoints (`{"apikey": "..."}`
or `{"token": "..."}`); default open. `ADMIN_APIKEY` is provided at runtime
only (not in `.env`/`.env.example`); helper `syndinerd_wasmer.sh start|stop`
calls the endpoints using the env var. Responses: `{"status": "stopped|already_stopped|started|
already_started|unauthorized", "mailbox": "..."}`. Tests: 2 smoke tests
(stop/start lifecycle with a fake mailbox client; ADMIN_TOKEN gating);
smoke 34 OK. Verified live locally on port 8123 with curl: stop/start/stop.

## wasmer-custom-mode

- **Who:** Fetch Agent session
- **Started:** 2026-12-19
- **Status:** Done
- **Completed:** 2026-12-19

Moved the admin REST endpoints (`POST /admin/stop`, `POST /admin/start`) into
the `sadhbh-c0d3/fetch-agent` Wasmer package (`wasmer-agent/wasmer_agent.py`
-> `vendor/wasmer_agent.py`), together with a Custom-mode helper and a
health endpoint. `fetch-agent/agent.py` now imports `wasmer_agent` when
present: under WASIX it defaults to Custom connection mode (uAgent endpoint
`https://syndinerd-agent.wasmer.app/submit`, no mailbox polling) and attaches
the admin endpoints; outside WASIX it falls back to mailbox unless
`AGENT_CONNECTION=custom`. `wasmer_agent.attach_admin` also adds `GET /`
returning 200 (`{"status":"ok","agent":...}`) so Wasmer Edge health checks
stop restarting the app. Package `sadhbh-c0d3/fetch-agent@0.1.4` published;
app `sadhbh-c0d3/syndinerd-agent@0.1.8` deployed (Custom mode, active
`dav_Ko6Iot9u3X49`). Verified: `agent_info` shows `agent_type: custom` +
`/submit` endpoint; no mailbox client logs; root 200; admin stop/start
return `{"status":"stopped|started","mailbox":"none"}` and toggle status
inactive/active; readiness ready; 36 smoke tests OK.

## wasmer-package-0.1.7-docs

- **Who:** Fetch Agent session
- **Started:** 2026-12-19
- **Status:** Done
- **Completed:** 2026-12-19

Published latest runtime package `sadhbh-c0d3/fetch-agent@0.1.7` to Wasmer
with corrected public URL default `https://syndinerd-agent.imperfectprotocol.ie`
(`wasmer-agent/wasmer_agent.py`, `fetch-agent/agent.py`, smoke tests updated).
Bumped root app `wasmer.toml` to `0.1.12` depending on `fetch-agent@=0.1.7`,
rebuilt `dist/`, and deployed app `sadhbh-c0d3/syndinerd-agent@0.1.12` (active
v13 `dav_RrWI0tjub0w6`). Updated docs HOW TO in `wasmer-agent/README.md`,
`fetch-agent/README.md`, `fetch-agent/docs/README.md`, root `README.md`, and
`syndinerd_wasmer.sh` help: runtime rebuild/publish, app build/deploy, Wasmer
custom domain, Cloudflare DNS setup (CNAME `syndinerd-agent` ->
`vgh0i6t5p3v3.id.wasmer.app`, DNS-only; orange-cloud proxy requires Full
strict + path exemptions for `/submit`, `/connect`, `/disconnect`,
`/agent_info`, `/admin/*`, `/`, `/inspector`), Agentverse Custom connect,
admin endpoints and verification commands. Verified: package `wasmer package
get` shows 0.1.7; live root/inspector/agent_info/submit ready on
`https://syndinerd-agent.imperfectprotocol.ie`; `syndinerd_wasmer.sh status`
and `ready` pass; smoke tests 38 OK; py_compile clean.

## normaliser-local-command-skills

- **Started:** 2026-12-19
- **Status:** Done
- **Completed:** 2026-12-19

Free-form phrasings of agent commands now work end to end. The normaliser
LLM learned an AGENT SKILLS table (pair/health/identity/leave/state/manual)
emitting fixed forms: `(join 0xHEX)`, `self_check`, `whoami`, `leave`,
`status`, `rules`. Python maps them in `normalise._special_form` and
`agent.run_god_task` routes: local handlers, clean `status` God proxy, and
a deterministic `rules` summary compiled from `simulator.ASSETS` (never an
LLM answer). Unpaired senders now reach the normaliser
(`agent._unpaired_dispatch`), so "0x… — connect that" pairs without the
keyword. `match_local_command` gained a tolerant fallback (keyword +
exactly one 0x-hex token) covering fences, backticks, quotes, punctuation,
sentences. Prompt-length guard: `normalise.MAX_PROMPT_WORDS = 200`; longer
messages return `prompt_too_long` without an LLM call. Verified: 236 tests
OK (incl. new decorated-join, special-form, routing, word-limit tests).

Follow-up (same day): the wasmer inspector patch crashed the Agentverse
hosted runner (`'Agent' object has no attribute 'start_server'`, runner
uAgents build lacks it). `create_uagent` now guards with `getattr` and
returns early on hosted (platform manages serving); Wasmer/local still get
the patched inspector URL. Verified: 236 tests OK, Agentverse start clean.

## platform-split-entries

- **Started:** 2026-12-19
- **Status:** Done
- **Completed:** 2026-12-19

Split the two hosting platforms into explicit entry points and build
folders — no more `if import succeeded` probing of wasmer_agent:
- `fetch-agent/agent.py` = shared module AND Agentverse entry: zero Wasmer
  knowledge; `create_uagent(endpoint=None)`; module-level `agent` guarded
  to non-WASIX (the hosted runner preloads it).
- `wasmer-agent/wasmer_main.py` = NEW Wasmer entry: WASIX almanac skip,
  `create_uagent(endpoint=wasmer_agent.custom_endpoint())`, admin REST +
  remote /connect via `attach_admin`, inspector URL patched onto
  `start_server`, `agent.run()` under __main__.
- Builds: `build-agent.sh` -> `dist/` (Agentverse only); NEW
  `build-wasmer.sh` -> `wasmer-bundle/` (modules + wasmer_main.py +
  wasmer.toml v0.1.13 with main-args /app/wasmer_main.py + app.yaml +
  .env). Makefile: `make build|deploy` (Agentverse), `make
  build-wasmer|deploy-wasmer` (Wasmer); `clean` clears both.
- Wasmer-specific tests moved from test_smoke.py to NEW
  test_wasmer_main.py (wired wasmer_main.agent).
- Root cause fixed earlier in session: the wasmer start_server patch
  crashed the Agentverse runner (`no attribute 'start_server'`) and my
  first guard skipped chat-protocol registration (RuntimeError: Unable to
  determine message model on every envelope).
- Verified: 236 tests OK; Agentverse start clean; Wasmer v0.1.13 deployed,
  GET / healthy with public inspector URL, /submit ready (HTTP 200
  x-uagents-status: ready).

## day-advance-phrasings

- **Who:** Fetch Agent session
- **Started:** 2026-12-19
- **Status:** Done
- **Completed:** 2026-12-19

Task: deterministic quick-parser day-advance phrasings + LLM fallback
prompt coverage.

- **Task 1** — `normalise.py`: replaced `_QUICK_DAY_RE` / day handling in
  `_quick_fragment` with one anchored regex: verbs `advance|next|move|skip|
  progress|wait|go`, optional fillers `forward|ahead|the` around the
  optional count (digits or `_QUICK_NUMBERS`; missing = 1), singular/plural
  `day/days`; emits `next_day` / `next_day times N`. Mixed day+build wishes
  return `None` so they stay with the LLM; negatives ("move the market",
  "advance quickly", "next 5 days and a dock") fall through.
- **Task 2** — `SYSTEM_PROMPT`: added extraction rule 8 covering day-advance
  phrasings (`advance 5 days`, `next five days`, `move three days forward`,
  `progress 2 days`, `skip a day`) -> `(next_day times N)` / bare
  `next_day`, plus Examples entry `"Advance 5 days." -> (next_day times 5)`.
- **Task 3** — `test_normalise.py`: extended
  `test_deterministic_quick_plan_needs_no_llm` with all Task-1 phrases and
  added `test_day_advance_quick_parser_negatives_fall_back` (no-LLM
  invariant; unconfigured LLM -> `llm_not_configured`).
- **Task 4** — Full suite: 240 tests OK. Fixed build scripts to bundle
  `answer.py` (imported by `agent.py`); committed `6b57a4f`. Built `dist/`
  and `wasmer-bundle/`. Wasmer app `0.1.15` deployed and verified: GET /
  `status: ok`, `/agent_info` custom `/submit`, logs show `wasmer_main.py`
  inspector URL startup. Agentverse deployed after `avctl auth login`:
  `avctl hosting deploy -y` uploaded `answer.py` + `normalise.py` and
  restarted agent `agent1qwuqrps8u49t6asess27zhwjq8qeashlu3zz7zye9jq6yj936qxsz03pgqn`.

## collaboration-thread-word-count

- **Who:** Fetch Agent session
- **Started:** 2026-12-20
- **Status:** Done
- **Completed:** 2026-12-20

Fixed the 200-word guard counting the whole multi-agent collaboration
transcript instead of the latest turn. Kitana's wrapper repeats
`Conversation so far:` with every turn, so inbound text grew 1368→1969→2390
chars and word totals 230→331→401 while her latest messages shrank. Added
`normalise.latest_message_text()` (parses the wrapper conservatively, learns
speaker labels, strips the trailing `You are SyndiNERD...` instruction,
returns the latest peer message; plain messages unchanged) and use it at the
start of `normalise_letter` before the quick parser, word count and LLM call.
Tests: `test_collaboration_thread_counts_only_latest_message` (260-word
context + old turns + short latest `Wish: build town hall` reaches LLM with
only the latest text, no `prompt_too_long`) and plain-message preservation.
Verified: 242 tests OK; committed `0895122`; rebuilt `dist/` and
`wasmer-bundle/`; deployed Agentverse (running) and Wasmer app `0.1.16`
(root 200 `status: ok`).

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
