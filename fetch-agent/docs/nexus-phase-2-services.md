# nexus-phase-2-services (Fetch Agent session)

*Agent side of the shared plan `/Users/sadhbh/.opencode/plan/SYNDINERD_MASTER.md`
§Phase 2 + `NEXUS_BUILDATHLON_PHASES.md`. Master tracked in `WORK.md`.*

## Status

**Done — mirrored and verified against the landed app source (2026-12-18).**
App source: `buildings/{dentist,hospital,fire-services,police}.ts` +
`registry.ts`, `lib/economy/people.ts` (welfare/capacityMultiplier/
homeCapacities/population/recomputePeople), `lib/economy/ledger.ts`,
templates, `docs/nexus-phase-2-services.md`.

## P2-AGENT-1 — LLM vocabulary + synonyms

`fetch-agent/normalise.py`:
- `KINDS` += `dentist`, `hospital`, `fire_services`, `police`.
- `SYSTEM_PROMPT`: KIND line lists the four new kinds; synonym guidance
  adds `dental -> dentist`, `clinic -> hospital`, `fire station/fire
  brigade -> fire_services`, `police station -> police`.
- Tests: `test_phase2_kinds_accepted`,
  `test_system_prompt_lists_phase2_kinds_and_synonyms`,
  `test_phase2_plan_becomes_plan_town`; normalise 37 OK.

## P2-AGENT-2 — Mirrors

### `simulator.py` (ASSETS mirror + welfare population cap)

ASSETS rows (mirror of `buildings/*.ts`):

| kind | cost | build_days | upkeep | requires | people | people_per | welfare |
|---|---|---|---|---|---|---|---|
| dentist | 400 | 2 | 2 | `["town_hall"]` | 2 | 12 | 1 |
| hospital | 2000 | 8 | 8 | `["town_hall"]` | 8 | 20 | 2 |
| fire_services | 600 | 3 | 3 | `["town_hall"]` | 3 | 15 | 1 |
| police | 500 | 3 | 3 | `["town_hall"]` | 3 | 15 | 1 |

- `COMMAND_LABELS`: `dentist -> "dentist"`, `hospital -> "hospital"`,
  `fire_services -> "fire services"`, `police -> "police"`.
- `PRIORITY`: the four civic services inserted after `house`, before
  `car_park`/`church`.
- Welfare rule mirrored from `people.ts`:
  - `welfare()` = sum of `welfare` over COMPLETE buildings only;
  - `capacity_multiplier()` = `min(2, 1 + welfare / 20)`;
  - `housed_population()` = `floor(base provides (hall 4 + house 8) ×
    multiplier)` — matches the app's `population()` (home capacities sum
    to the same floor);
  - `estimated_net_income` now uses `housed_population()` for population
    (and thus fish/goods demand), so welfare-grown population raises demand;
  - `can_build`'s `people_per` cap uses the welfare-scaled population too.

### `planner.py` (RULES_GRAPH + welfare-scaled population)

- RULES_GRAPH derives from ASSETS: dentist (town_hall, staff 2), hospital
  (town_hall, staff 8), fire_services (town_hall, staff 3), police
  (town_hall, staff 3) — staff-gated civic builds.
- `_read_state` mirrors the welfare rule: `welfare` from complete
  services, `population = floor(base provides × min(2, 1 + welfare/20))`,
  `employed` = staff of all placed non-residential buildings (committed),
  `free_people = population - employed`. Staff gating and `people_per`
  caps therefore react to the real state's welfare-scaled population.

### `placement.py` (footprints + rules)

- `FOOTPRINTS`: `dentist (2, 2)`, `hospital (7, 3)`, `fire_services
  (4, 2)`, `police (2, 2)` (odd rot swaps width/depth).
- All land + road frontage, no water rules — generic land validation and
  road-proximity scoring in `validate`/`candidates` apply automatically
  (app has no kind-specific placement hooks for these).

### Tests

- `test_simulator.py`: phase-2 ASSETS mirror values + labels; welfare
  scales population (welfare 5 → 1.25×, pop 20 → 25); welfare only from
  complete services; multiplier capped at 2×; welfare grows demand in
  income; existing income tests updated to housed-population semantics.
- `test_planner.py`: phase-2 edges (requires/staff); hospital staff-gated
  (pop 4 blocks, pop 12 builds); welfare-scaled population unlocks a
  second market (pop 45 vs 36).
- `test_placement.py`: phase-2 footprints; land placement; no-room
  rejection.

## Verification

- py_compile all modules OK.
- normalise 37 OK, simulator 27 OK, planner 17 OK, placement 49 OK,
  town_loop 24 OK, smoke 28 OK, maptopng OK; `dist/` rebuilt.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
