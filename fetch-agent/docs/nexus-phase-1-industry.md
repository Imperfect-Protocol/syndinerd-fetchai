# nexus-phase-1-industry (Fetch Agent session)

*Agent side of the shared plan `/Users/sadhbh/.opencode/plan/SYNDINERD_MASTER.md`
§Phase 1 + `NEXUS_BUILDATHLON_PHASES.md`. Master tracked in `WORK.md`.*

## Status

**Done — re-diffed against the app source (2026-12-18).** The Syndinerd
App session landed P1-APP-1/2/3 + R0/R1 (`app/src/buildings/{farm,factory,
shopping-mall}.ts` + `registry.ts`, `lib/economy/ledger.ts`,
`placement/spot-finder.ts`, `people.ts`; see the app's WORK.md and
`docs/nexus-phase-1-industry.md`). The agent mirrors below were pre-staged
against the phase spec and then verified line-by-line against that source;
one gap found and fixed in the re-diff: the app's `peoplePer` caps
(`blockedReason`), now mirrored in `simulator.py` (`people_per`) and
enforced in `planner.py`/`simulator.py` (see "Re-diff results").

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
- Capacity caps: the app's `peoplePer` rule (1 + floor(max(0,
  population - staff) / peoplePer)) is enforced in `_edge_satisfied` for
  every capped kind (dock/yard/car_park 12, market 30, church 36, farm
  24, factory 20, mall 48).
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

## Re-diff results (against app source, 2026-12-18)

1. **ASSETS rows** — app `buildings/{farm,factory,shopping-mall}.ts` specs
   match the table above exactly: farm (1800/6d/4 upkeep/4 people/24
   peoplePer/grain 20), factory (2500/8d/8/10/20/converts 20),
   shopping_mall (3000/10d/10/16/48/sells 60); existing kinds unchanged.
   **Fixed in re-diff:** `people_per` added to `simulator.py` ASSETS for
   all capped kinds (dock/yard/car_park 12, market 30, church 36, farm 24,
   factory 20, mall 48) and enforced in `planner.py::_edge_satisfied`
   (`1 + floor(max(0, population - staff) / people_per)`, matching the
   app's `blockedReason`) and `simulator.py::can_build` (using housed
   population from complete hall/houses).
2. **Synonyms** — app aliases: farm `grain farm`/`farm`, factory
   `factory`/`plant`, shopping_mall `shopping mall`/`mall`. Agent prompt
   guidance covers these and adds `works`/`shopping centre` as user
   phrasing; the LLM emits canonical `build_<kind>` tokens, so the app
   accepts every agent command (`build farm`, `build factory`, `build
   shopping mall`).
3. **Footprints** — app templates 9×9 / 5×5 / 7×3 match `FOOTPRINTS`
   (odd rot swaps axes).
4. **Placement rules** — app `SpotValidator` generic land checks (dry,
   unoccupied, off plaza/road/water, front plaza) match `validate`;
   farm/factory/mall have no extra kind `validate` hooks. App
   `SpotFinder` farm preference (anchor grass bonus + flat tile-height
   spread penalty) is mirrored as preference in `candidates()`
   (fewest non-grass footprint tiles → smallest vertex-height spread via
   `_height_spread` → road proximity). Factory/mall use standard land +
   road-proximity scoring. The live loop picks via the ReLU maps pipeline
   (`HeatPicker`), unchanged.
5. **Ledger** — app `ledger.ts`: `GOODS_PRICE = 6`, grain = farms × 20,
   grainUsed = min(grain, factories × 20) = goodsProduced, goodsDemand =
   floor(population / 1), goodsCapacity = suppliedMalls × 60, goodsSold =
   min(demand, capacity, produced), unsold/surplus rot. `simulator.py`
   constants and `estimated_net_income` match. App `mallSupply()` gives
   each mall its own complete factory; the simulator's "complete factory
   required" approximation produces the same `goodsSold` (goods per
   factory 20 < mall capacity 60, so the one-factory-per-mall cap never
   binds before production does).
6. **Agent contract** — `/agent/maps` + `/agent/state` shapes unchanged
   (`indexmap` still 0=empty, 1+=building id; new kinds appear via
   `buildingsById`/labels automatically).

**Verification (re-diff):** py_compile all modules; normalise 34 OK,
simulator 22 OK, planner 14 OK, placement 46 OK, town_loop 24 OK, smoke
16 OK, maptopng OK; `dist/` rebuilt.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
