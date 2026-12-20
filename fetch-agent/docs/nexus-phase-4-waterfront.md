# nexus-phase-4-waterfront (Fetch Agent session)

*Agent side of the shared plan `/Users/sadhbh/.opencode/plan/SYNDINERD_MASTER.md`
§Phase 4 + `NEXUS_BUILDATHLON_PHASES.md`. Master tracked in `WORK.md`.*

## Status

**Done — mirrored and verified against the landed app source (2026-12-18).**
App source: `buildings/{tourist-ship,car-mechanic,berths}.ts` + `registry.ts`,
`lib/economy/ledger.ts` (tourism/mechanic flows), templates,
`docs/nexus-phase-4-waterfront.md`.

## P4-AGENT-1 — LLM vocabulary + synonyms

`fetch-agent/normalise.py`:
- `KINDS` += `tourist_ship`, `car_mechanic`.
- `SYSTEM_PROMPT`: KIND line lists the two new kinds; synonym guidance
  adds `tourist ship/small tourist ship/pleasure boat -> tourist_ship`,
  `car mechanic/garage/mechanic -> car_mechanic`.
- Tests: `test_phase4_kinds_accepted`,
  `test_system_prompt_lists_phase4_kinds_and_synonyms`,
  `test_phase4_plan_becomes_plan_town`; normalise 43 OK.

## P4-AGENT-2 — Mirrors

### `simulator.py` (ASSETS mirror + tourism/mechanic income + berths)

ASSETS rows (mirror of `buildings/*.ts`):

| kind | cost | build_days | upkeep | requires | people | people_per | tourism | repairs |
|---|---|---|---|---|---|---|---|---|
| tourist_ship | 1800 | 4 | 6 | `["dock"]` | 2 | — | 20 | — |
| car_mechanic | 700 | 3 | 3 | `["car_park"]` | 2 | 12 | — | 15 |

- `COMMAND_LABELS`: `tourist_ship -> "tourist ship"`,
  `car_mechanic -> "car mechanic"`.
- `PRIORITY`: tourist_ship after fishboat; car_mechanic after car_park.
- `TOURIST_SHIPS_PER_DOCK = 2`: `can_build` / `can_ever_build` enforce the
  2-per-dock cap independently of fishboats' 4 (same pattern as the
  fishboat cap).
- Income (`estimated_net_income`):
  - `tourism_revenue = complete tourist_ships × 20`;
  - `mechanic_revenue = complete car_mechanics × 15` while at least one
    COMPLETE car_park stands (rising car park pays nothing);
  - both added to revenue before upkeep.
- Note: app's `/agent*` error envelope is now `{ok:false, error, message}`
  with the same `error` strings — `god_client` still reads `error` and
  the agent's error handling is unchanged.

### `planner.py` (RULES_GRAPH)

- Edges derive from ASSETS:
  - `build tourist ship`: requires `dock` (started), staff 2,
    `max_per {"dock": 2}` (independent of fishboat berths);
  - `build car mechanic`: requires `car_park` (started), staff 2,
    peoplePer 12.
- Tourism/repair revenue is a ledger rule, not a build edge (commented
  beside `RULES_GRAPH`).

### `placement.py` (footprints + water/berth rules)

- `FOOTPRINTS`: `tourist_ship (1, 2)` (rotation matters; 4 rots),
  `car_mechanic (2, 2)`.
- `ON_WATER = {"fishboat", "tourist_ship"}`: both float on free open water
  (footprint only, no plaza, every tile free WATER) and are dock-served
  on the same water body within 5 tiles.
- `_serving_dock(..., kind=...)`: counts berths per kind (fishboat 4 per
  dock, tourist_ship 2 per dock — independent counters), uses the
  `dockId` ledger field like the app's `berthAtDock`.
- `candidates`/`validate` use `ON_WATER`; `HeatPicker` treats tourist_ship
  as a boat (cheap path: no heat/cold/weight generation; `_pick_boat`
  picks a random valid water point).
- `car_mechanic`: generic land + road frontage.

### Tests

- `test_simulator.py`: phase-4 ASSETS mirror + labels; tourism income;
  mechanic income requires a complete car park; tourist-ship berth cap
  independent of fishboats.
- `test_planner.py`: phase-4 edges; tourist ship requires dock + 2-per-dock
  cap; car mechanic requires car park.
- `test_placement.py`: phase-4 footprints; car mechanic land placement;
  tourist ship floats near dock / refused without; berths independent of
  fishboats; HeatPicker cheap boat path.

## Verification

- py_compile all modules OK.
- normalise 43 OK, simulator 35 OK, planner 24 OK, placement 57 OK,
  town_loop 24 OK, smoke 28 OK; `dist/` rebuilt.

---

Copyright (c) 2026 NERDCONF and Sadhbh Code and Imperfect Protocol
