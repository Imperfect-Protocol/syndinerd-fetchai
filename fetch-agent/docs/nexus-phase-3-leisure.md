# nexus-phase-3-leisure (Fetch Agent session)

*Agent side of the shared plan `/Users/sadhbh/.opencode/plan/SYNDINERD_MASTER.md`
§Phase 3 + `NEXUS_BUILDATHLON_PHASES.md`. Master tracked in `WORK.md`.*

## Status

**Done — mirrored and verified against the landed app source (2026-12-18).**
App source: `buildings/{park,cinema,stadium}.ts` + `registry.ts`,
`lib/economy/ledger.ts` (leisure flows), templates,
`docs/nexus-phase-3-leisure.md`.

## P3-AGENT-1 — LLM vocabulary + synonyms

`fetch-agent/normalise.py`:
- `KINDS` += `park`, `cinema`, `stadium`.
- `SYSTEM_PROMPT`: KIND line lists the three new kinds; synonym guidance
  adds `movie theatre/movie theater -> cinema`, `arena -> stadium`.
- Tests: `test_phase3_kinds_accepted`,
  `test_system_prompt_lists_phase3_kinds_and_synonyms`,
  `test_phase3_plan_becomes_plan_town`; normalise 40 OK.

## P3-AGENT-2 — Mirrors

### `simulator.py` (ASSETS mirror + leisure income)

ASSETS rows (mirror of `buildings/*.ts`):

| kind | cost | build_days | upkeep | requires | people | people_per | welfare | leisure | leisure_cap |
|---|---|---|---|---|---|---|---|---|---|
| park | 300 | 2 | 1 | `["town_hall"]` | 0 | 24 | 1 | — | — |
| cinema | 900 | 4 | 4 | `["town_hall"]` | 5 | 20 | — | 3 | 30 |
| stadium | 5000 | 14 | 12 | `["town_hall"]` | 12 | 60 | — | 1 | — |

- `COMMAND_LABELS`: `park -> "park"`, `cinema -> "cinema"`,
  `stadium -> "stadium"`.
- `PRIORITY`: park, cinema, stadium inserted after the civic services,
  before car_park/church.
- Leisure rule mirrored from `ledger.ts` (in `estimated_net_income`):
  - `leisure_units = population // 4` (welfare-scaled housed population);
  - cinema earns `rate × min(units, cap)` (cap 30);
  - stadium earns `rate × units` (uncapped);
  - leisure revenue adds to fish/goods revenue; no new resource.
- Park's `welfare: 1` flows through the existing welfare population rule
  (`Simulation.welfare()` sums `welfare` over complete buildings;
  `housed_population()` = floor(base × min(2, 1 + welfare/20))).

### `planner.py` (RULES_GRAPH)

- Edges derive from ASSETS: park (town_hall, staff 0, peoplePer 24),
  cinema (town_hall, staff 5, peoplePer 20), stadium (town_hall, staff 12,
  peoplePer 60). Park's welfare is read in `_read_state` like the other
  services (welfare-scaled population); leisure revenue is a ledger rule,
  not a build edge (commented beside `RULES_GRAPH`).

### `placement.py` (footprints)

- `FOOTPRINTS`: `park (3, 3)`, `cinema (3, 2)`, `stadium (7, 7)` (odd
  rot swaps width/depth).
- Generic land + road frontage (app has no kind-specific placement hooks
  for these); generic land validation and road-proximity scoring apply.

### Tests

- `test_simulator.py`: phase-3 ASSETS mirror + labels; leisure income
  scales with population; cinema unit cap 30; park adds welfare.
- `test_planner.py`: phase-3 edges; stadium staff-gated; park welfare
  scales population; park peoplePer cap.
- `test_placement.py`: phase-3 footprints; land placement; no-room
  rejection.

## Verification

- py_compile all modules OK.
- normalise 40 OK, simulator 31 OK, planner 21 OK, placement 52 OK,
  town_loop 24 OK, smoke 28 OK; `dist/` rebuilt.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
