# No auto-place — the agent picks coordinates from server maps

*Design note. Fetch-agent side of the shared plan
`/Users/sadhbh/.opencode/plan/NO_AUTOPLACE_TASKS.md`. The Syndinerd app side
(APP-1/APP-2) is done and live-verified: `POST /agent` no longer
auto-places, and `GET /agent/maps?code=…` serves the server-produced maps.*

## Goal

The agent must never rely on the server choosing a building site. Every
agent build states its coordinates (`build <kind> at <x> <y> facing <dir>`),
picked deterministically from the authoritative maps. The God stays the only
authority: the picker only proposes, the God validates, and a refused spot
moves to the next deterministic candidate (bounded) before the loop gives
up with the standing sorry-reply.

## What changed

- **AGENT-1 — `god_client.maps()`**: `GET /agent/maps?code=…` with the
  existing Bearer/x-api-key auth and timeout; parsed JSON returned, no
  key/code logging. Smoke test asserts the GET with the bearer header.
- **AGENT-2 — `placement.py` (rewritten, pure)**: deterministic mirror of
  the God's rules over the maps + state:
  - footprints per kind (TEMPLATES law: house 3×2, town_hall 7×3, church
    5×5, market 9×9, yard 2×2, car_park 2×2, dock 1×1, fishboat 1×1; odd
    rot swaps width/depth);
  - validity = `spotInvalid`: footprint (+1-deep front plaza for land
    kinds) in bounds; not occupied (`buildingsmap`), not water/concrete/
    road (`roadsmap`); water within reach for `needsWater` kinds; docks
    additionally need their road strip (one tile beyond the plaza) dry;
    boats float on free water served by a dock (same water body via flood
    fill, Chebyshev ≤ 5, berths < 4 per dock);
  - founding (`town_hall`, unfounded) mirrors `foundAtCoords`: footprint
    in bounds and dry;
  - candidates enumerate row-major (rot 0..3; boats are rotation-invariant),
    scored deterministically: docks shore-first then road proximity; land
    buildings road proximity (Chebyshev distance transform to the nearest
    road tile); founding shore-first; boats nearest serving dock. Same
    input ⇒ same order;
  - `god_coords(i, j, kind, rot)` converts to the God's 1-based coords
    (`(1,1)` = north-east corner): verified live against the real town —
    `build car park at 5 6` ↔ local (42, 5), rot 0.
- **AGENT-2 v1.1 — heat-weighted random picking** (user-directed change:
  buildings were clumping; the deterministic road-proximity scorer is
  replaced for SPOT CHOICE while the validity rules stay):
   1. **Accumulate** a 48×48 heat score (x): every building adds
      `distance-to-footprint × factor(kind)` (Manhattan, exact via
      per-axis intervals) — house 1, town hall 2, market 1.5, roads 0.5,
      everything else 0.5 — accumulated over the whole plot. With no
      buildings at all the field is the distance from the plot's centre.
   2. **Accumulate the cold map**: distance (factor 1) from every
      FORBIDDEN tile — a tile no facing of this kind may occupy (water,
      occupied, roads/concrete, unreachable corners). No forbidden tiles
      ⇒ no cold at all.
   3. **Normalise the heat map** by the plot's mean heat
      (`total_heat / 2304`) — the average is exactly 1.0 at any density.
   4. **Normalise the cold map** by its own mean.
   5. **Invert the heat map**: `HEAT_WIDTH / ((h - MIN_HEAT)² +
      HEAT_WIDTH)` with MIN_HEAT = 0.2 (a fraction of the mean) and
      HEAT_WIDTH = 1 — the draw peaks where the score sits at 20% of the
      plot's average.
   6. **Invert the cold map**: `COLD_WIDTH / (c² + COLD_WIDTH)` with
      COLD_WIDTH = 4 (user-tuned "everything is too close": a 4× wider
      halo) — the penalty peaks ON the forbidden tiles (c = 0) and decays
      outward: a soft repulsion field around every illegal area, so
      placements keep their distance from water, roads, borders and
      standing buildings.
   7. **Weightmap = heat − cold**, clamped at 0, with forbidden tiles
      hard-zeroed (legality is never left to the soft field).
   8. **THE ROLL** (v1.5): the weightmap, inverted upside down, is a
      terrain — high weight is low ground. ROLL_BALLS (10) balls drop on
      uniformly random squares and roll downhill (greedy steepest ascent
      on weight over the 8-connected neighbourhood, the discrete
      gradient) until each rests in a local maximum; the pick is one of
      the ROLL_K_BEST (3) best resting spots, chosen at random. Spots the
      God already refused become craters (the roll's slope points away
      from them), so each refusal sends the next roll to fresh ground.
      Everywhere the terrain under the balls is
      `-(distance to the nearest drawable tile) + tiny jitter`, so balls
      dropped in forbidden wilderness always roll toward the town.
      Randomness is seeded from observable state (town seed, day, kind,
      attempt) — random-feeling but reproducible.

   Shared validity scan: `scan_tiles()` (tile → the rots that fit) feeds
   both the deterministic reference (`candidates`/`find_spot`, kept for
   the no-spot diagnostics) and the picker, so the legality rules live in
   one place.
- **AGENT-3 — `town_loop.py` coords flow**: every build step fetches the
  maps once, runs the placement pipeline (accumulate heat → cold map →
  normalise both → invert both → weightmap → draw), and issues
  `build <label> at X Y facing F`. A God refusal
  (reply without `effects.placed`, or a non-fatal error) moves to the
  next draw — at most `MAX_COORD_TRIES = 20` per step, each draw excluding
  everything tried. Fatal errors (auth/unknown town/transport, unreadable
  maps) exit the loop immediately; the agent replies `Sorry, unfortunately
  there was some issues. <step + reason>` (shaped by `agent.py`). After a
  placed build the state is refreshed before the next step. The no-op
  guard now understands the coords form.
- **AGENT-4 — tests/docs**: `test_placement.py` (29 tests: coord
  conversion incl. the live-verified car park, house/dock/boat/founding
  placement, plaza/road/occupied tiles, dock road-strip refusal on a
  peninsula, berth exhaustion, disconnected water body, determinism; heat
  field accumulation per factor + road 0.5 + empty-plot centre fill; the
  response curve `1/((x-min)²+1)`; weighted draws cluster near the
  heat's minimum, never draw invalid/excluded squares, deterministic
  seeding, fixed-rng mechanics); `test_town_loop.py` FakeGod gained
  `maps()` with occupancy stamping and coords-command handling — tests
  for next-candidate retry, bounded exhaustion, fatal error, unreadable
  maps, founding by coords; smoke suite gained the maps-client bearer
  test. `build-agent.sh` ships `placement.py`.

## Known limitation (documented on the maps)

An UNFOUNDED town's maps describe the stored default window
(`originI/originJ`, e.g. -24/-24), while `build town hall at x y` always
validates against the window pinned at world origin (0,0). The picker
still proposes founding spots (shore-first, row-major) and lets the God
judge them; on refusals the loop tries the next candidate and reports
honestly when the budget of tries runs out. (Founding via the app UI
remains the reliable path.)

## Verification

- `python3 -m py_compile` clean across the agent modules.
- `test_placement` 29 OK, `test_town_loop` 15 OK, `test_planner`,
  `test_simulator`, `test_normalise` OK, `test_smoke` 16 OK (`.venv`).
- Live end-to-end (real God): `build car park at 5 6` placed a Car Park
  (id 24, local (42,5), 300 credits); `build dock` / `build dock at 10 20`
  refused for affordability with nothing placed — no auto-place anywhere.

## Seeing the maps

The maps are never logged — the agent writes them to FILES with
`--log-maps <directory>` (or `AGENT_LOG_MAPS_DIR` in the environment):
each build step produces one bundle file `<dir>/<kind>-<seq>.txt` with
`heat=0x… cold=0x… weight=0x…` (uint8, min-max scaled to 0..255, bright
= high) — `heat` is the attraction response, `cold` the penalty response,
`weight` the combined map (heat − cold, forbidden tiles zeroed) — and
appends the picked local tile as `local=i,j` after a successful
placement. `tools/maptopng.py` walks a directory (one level, files only,
non-bundles skipped) or converts a single bundle, writing
`<stem>_<map>.png` next to the file — or into `--out`:

```bash
./agent.sh run --log-maps /tmp/maps   # or AGENT_LOG_MAPS_DIR=/tmp/maps
python3 tools/maptopng.py /tmp/maps                # every bundle -> /tmp/maps/*_heat/_cold/_weight.png
python3 tools/maptopng.py /tmp/maps/house-0002.txt # one bundle
python3 tools/maptopng.py /tmp/maps --out /tmp/pngs
```
Default upscale is 8 (384×384); `--scale` overrides. The picked tile is
marked magenta from the bundle's `local=` line; `--i/--j` override.
