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
- **Status:** Done (pre-staged against the phase spec; app source not yet landed — re-diff pending)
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
  - Pending: re-diff/verify against app P1-APP-2 + R0-2/R1 when the
    Syndinerd App session lands them.

