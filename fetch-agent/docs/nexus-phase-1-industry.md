# nexus-phase-1-industry (Fetch Agent session)

*Agent side of the shared plan `/Users/sadhbh/.opencode/plan/SYNDINERD_MASTER.md`
§Phase 1 + `NEXUS_BUILDATHLON_PHASES.md`. Master tracked in `WORK.md`.*

## Status

**Pre-staged against the phase spec (2026-12-18, user-directed).** The
Syndinerd App session has not landed P1-APP-2 / R0-2 / R1 yet (no
`buildings/` scaffold, no phase-1 kinds in `god.ts`). The agent mirrors
below follow the phase spec exactly and must be **re-diffed/verified
against the app source once it lands** (ASSETS values, synonyms,
footprints, placement rules).

## P1-AGENT-1 — LLM vocabulary + synonyms

`fetch-agent/normalise.py`:
- `KINDS` += `farm`, `factory`, `shopping_mall`.
- `SYSTEM_PROMPT`: `KIND` line lists the three new kinds; synonym
  guidance adds `grain farm -> farm`, `plant/works -> factory`,
  `mall/shopping centre -> shopping_mall`; added a phase-1 example
  (`grain farm, a factory and a shopping mall`).
- Python stays a validator (no heuristic synonym mapping; the LLM emits
  the closed kind tokens).

Tests (`test_normalise.py`): `test_phase1_kinds_accepted`,
`test_system_prompt_lists_phase1_kinds_and_synonyms`,
`test_phase1_plan_becomes_plan_town`.

## P1-AGENT-2 — Mirrors

### `simulator.py` (ASSETS mirror + grain/goods income)

ASSETS rows (mirror of the phase-1 table; `people` = staff needed to
START for non-residential kinds):

| kind | cost | build_days | upkeep | requires | people |
|---|---|---|---|---|---|
| farm | 1800 | 6 | 4 | `["town_hall"]` | 4 |
| factory | 2500 | 8 | 8 | `["farm"]` | 10 |
| shopping_mall | 3000 | 10 | 10 | `["town_hall"]` | 16 |

- `COMMAND_LABELS`: `farm -> "farm"`, `factory -> "factory"`,
  `shopping_mall -> "shopping mall"`.
- `PRIORITY`: farm, factory, shopping_mall inserted after market so the
  batch `and`-group builds the chain in order.
- Income rules in `estimated_net_income` (constants `GRAIN_PER_FARM = 20`,
  `FACTORY_CONVERTS = 20`, `MALL_SELLS = 60`, `GOODS_PRICE = 6`):
  - grain = complete farms × 20;
  - goods = min(grain, complete factories × 20) (surplus grain rots);
  - goods demand = population × 1/day (same `population` figure the fish
    demand uses in the simulator);
  - sold = min(demand, complete malls × 60, goods) when a complete factory
    exists (road-connected factory approximated like market's dock+yard);
    unsold goods rot;
  - goods revenue = sold × 6; added to fish revenue before upkeep.
- `can_build` / `can_ever_build` pick up the new `requires` from ASSETS
  automatically (factory waits for a started farm; mall for a started
  town hall).

### `planner.py` (RULES_GRAPH)

- Edges are derived from `ASSETS` (one per kind, staff-gated for
  non-residential):
  - `build farm`: requires `town_hall`, staff 4
  - `build factory`: requires `farm` (started), staff 10
  - `build shopping mall`: requires `town_hall`, staff 16
- Mall SALES additionally need a road-connected factory (god.ts); this is
  a placement/economy rule, not a build edge, so it is documented in a
  comment beside `RULES_GRAPH` and approximated in the simulator.

### `placement.py` (footprints + rules)

- `FOOTPRINTS`: `farm (9, 9)`, `factory (5, 5)`, `shopping_mall (7, 3)`
  (odd rotations swap width/depth as for existing kinds).
- Validity: standard land rules (dry, unoccupied, off concrete/road, in
  bounds with front plaza) apply automatically. Farm needs no water
  adjacency (not in `NEEDS_WATER`). Factory/mall use standard land + road
  frontage; `candidates()` scores them by road proximity like other land
  kinds.
- Farm preference in `candidates()`: fewest non-grass tiles, then
  smallest terrain height spread across the footprint's
  `(rw+1)×(rh+1)` vertices from the 49×49 `serverheightmap`, then road
  proximity. Helper `_height_spread`.
- Note: the task's "heat factors for new kinds (mall ~1.5 like market,
  farm ~0.5)" refers to the old NO_AUTOPLACE accumulation pipeline; the
  current specified ReLU spatial-map pipeline has no per-kind heat factors
  (heat is nearest-building based for every kind; dock/boat use the cheap
  paths), so no heat-factor change was made.

### Tests

- `test_simulator.py`: ASSETS mirror values + labels; grain/goods chain
  income; mall without factory; factory conversion cap; chain build order.
- `test_planner.py`: phase-1 edges (requires/staff); factory waits for
  started farm and 10 free staff; farm/mall staff gating.
- `test_placement.py`: phase-1 footprints; land placement; no-room
  rejection; farm prefers grass; farm prefers flat ground;
  `_height_spread`.

## Verification (pre-staged)

- `py_compile` all modules OK.
- `test_normalise` 34 OK, `test_simulator` OK, `test_planner` OK,
  `test_placement` 46 OK, `test_town_loop` OK, `test_smoke` OK,
  `tools/test_maptopng` OK; `dist/` rebuilt.
- Also restored `HEAT_WIDTH` to the specified 4.0 (the committed ReLU
  change had 6.0, reddening `test_placement`).

## Re-diff checklist when the app lands

1. `ASSETS` rows in app `god.ts` / `buildings/{farm,factory,shopping-mall}.ts`
   match the table above (cost/upkeep/buildDays/requires/people/peoplePer).
2. App `ALIASES` / registry synonyms include the same phrases as the
   agent prompt guidance.
3. App templates footprints match `FOOTPRINTS` (9×9, 5×5, 7×3).
4. App placement rules for farm (dry, flat/grass preference) and
   factory/mall (land + road frontage) match `validate`/`candidates`.
5. App ledger numbers (grain 20/farm, conversion 20/factory, mall 60 @ 6cr,
   goods demand = population) match `simulator.py` constants and
   `estimated_net_income`.
6. Re-run all suites + rebuild `dist/`.
