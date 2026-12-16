# HANDOVER — SyndiNERD (new task needed: this file's sibling session was scope-locked)

Read this top-to-bottom before touching the code. The previous session was
started as "Merry Shipmas fetch-agent" work, so its approval guardrail kept
declining SyndiNERD edits — **start a separate Work task** with folder
`/Users/sadhbh/src/ImperfectProtocol` and a description like
"Build SyndiNERD: WebGPU isometric city game; later deploy it and connect the
Fetch.ai Artificial God agent to it".

## What SyndiNERD is

Fullscreen isometric city sim at `imperfect-labs/syndinerd/app` (Next.js 15 +
TS, prod server on port 3100). The player chats with an "Artificial God"
(deterministic economy in `src/lib/economy/god.ts`; the LLM only re-voices via
`/api/god`, Nebius keys server-side, fails soft). Rendering is WebGPU only —
NO CPU fallback — built on the verbatim SkyNerd pipeline copy living in
`ImperfectProtocol/imperfect-graphics` (consumed via `file:` dep +
`transpilePackages`). Eventually: deploy the app and let the Fetch.ai agent
drive the same `god.ts` economy.

## Current state (one compile error, one black-screen risk)

Latest verified-good commit point: smooth terrain + surrounding big tiles +
chat economy all worked. Then two features landed partially:

1. **Heightmap cuts (terrain "cut to fit buildings")** — `height =
   min(noise, buildingBase)` inside building footprints and their front
   plazas. Roads NEVER cut; they drape on the surface.
   - DONE: `src/lib/world/terrain.ts` — `FlatPatch { x, y, w, d, z }`
     (global tile coords, z = field height 0..1);
     `TerrainField.flats: FlatPatch[]`; `heightAt` returns
     `min(noise, patch.z)` inside patches.
   - DONE: `src/render/terrain-wgsl.ts` — `@group(0) @binding(5)
     var<uniform> flats : array<vec4<f32>, 65>`; element 0 = `(count,0,0,0)`;
     patch i in `flats[1+2i] = (x,y,w,d)`, `flats[2+2i] = (z,0,0,0)`;
     `fieldHeight` wraps the noise sum in `flatClamp(h, p)`.
   - DONE: `src/lib/economy/god.ts` — `EconomyState` gained
     `plazas: number[]` (LOCAL tile indices of front plazas) and
     `flats: FlatPatch[]` (GLOBAL coords); constructor + `snapshot()` copy
     both. `god.ts` also already has: `layPlaza` (concrete under footprint +
     front plaza), `layRoad` (Dijkstra road carving, grass cost 1 /
     sand+coast 3 / gravel 4 / existing road 0.5, water blocked),
     `rotOrder`, `frontOffset`, `facingRot`, click-to-place support
     (`GodResult.effects.select`), random city command.
   - **HALF-DONE (the one compile error):**
     `src/render/world-view.ts` has `private readonly flatsUniform: GpuBuffer;`
     and `private flats: FlatPatch[] = [];` declared as class fields but
     NOTHING assigns `flatsUniform` → TS2564. Fix below.

2. **Roads/plazas rules** — partially in place (see "Remaining work").

## Fix 1 — world-view.ts (URGENT: without it, black screen + compile error)

The WGSL already reads binding 5; the bind group layout doesn't provide it,
so `createRenderPipeline` rejects every pipeline that uses group 0 → all
command buffers invalid → black screen.

Edits (exact):

a) Import: add `FlatPatch` to the import from `@/lib/world/terrain`.

b) Constructor: add a trailing parameter and assignment:
```ts
    group0: WgpuBindGroup,
    group0Layout: WgpuBindGroupLayout,
    frameUniform: GpuBuffer,
    flatsUniform: GpuBuffer          // ← add
  ) {
    this.frameUniform = frameUniform;
    this.flatsUniform = flatsUniform; // ← add
```

c) In `static create(...)`, after the noise texture upload:
```ts
    const flatsUniform = GpuBuffer.create(gpu, 1040, BUF.UNIFORM | BUF.COPY_DST);
```
Extend `group0Layout` entries with:
```ts
        { binding: 5, visibility: STAGE.VERTEX | STAGE.FRAGMENT, buffer: { type: "uniform" } },
```
Extend `group0` entries with:
```ts
        { binding: 5, resource: { buffer: flatsUniform.raw } },
```
And pass it through the constructor call:
```ts
    return new WorldView(gpu, canvas, context, format,
      terrain, founded, group0, group0Layout, frameUniform, flatsUniform);
```

d) New method (anywhere on the class):
```ts
  /** Upload the buildings' heightmap cuts (see FlatPatch in terrain.ts). */
  setFlats(flats: FlatPatch[]): void {
    this.flats = flats;
    this.field.flats = flats;   // building seating follows the cuts
    const data = new Float32Array(65 * 4);
    data[0] = Math.min(flats.length, 32);
    flats.slice(0, 32).forEach((f, i) => {
      data.set([f.x, f.y, f.w, f.d], (1 + 2 * i) * 4);
      data.set([f.z, 0, 0, 0], (2 + 2 * i) * 4);
    });
    this.gpu.queue.writeBuffer(this.flatsUniform.raw, 0, data);
  }
```
`setBuildings`'s `liftAt` already reads `this.field.heightAt`, so once
`field.flats` is set, buildings seat on the cut height automatically.

## Fix 2 — plumbing the cuts through React

- `src/components/city-view.tsx`:
  - New prop `flats: FlatPatch[]`; add `const flatsRef = useRef(flats);
    flatsRef.current = flats;` next to `buildingsRef`.
  - In the `WorldView.create(...).then(...)` resolution call, BEFORE
    `result.setBuildings(buildingsRef.current)`:
    `result.setFlats(flatsRef.current);`
  - New effect, placed BEFORE the buildings effect:
    `useEffect(() => { viewRef.current?.setFlats(flats); }, [flats]);`
- `src/app/page.tsx`: pass `flats={snapshot.flats}` to `<CityView>`.

## Fix 3 — god.ts placement rules (user's spec, verbatim intent)

1. **Front plaza**: exactly 1 tile deep, exactly the front side's width (no
   ±1 overhang). The canonical front is the +Y edge; `frontOffset(rot)`
   turns it. Helper:
```ts
  private frontPlazaTiles(b: Building): Array<[number, number]> {
    const [rw, rh] = rotatedFootprint(b.kind, b.rot);
    const [fx, fy] = frontOffset(b.rot);
    const across = fx !== 0 ? rh : rw;
    const tiles: Array<[number, number]> = [];
    for (let a = 0; a < across; a++) {
      tiles.push([
        fx > 0 ? b.i + rw : fx < 0 ? b.i - 1 : b.i + a,
        fy > 0 ? b.j + rh : fy < 0 ? b.j - 1 : b.j + a,
      ]);
    }
    return tiles;
  }
```
2. **layPlaza(building)** — rewrite to:
   - boats return early (no concrete, no cut, no road);
   - `base = min(terrain.heights[footprint tiles])` (the LOWEST height —
     user: "buildings should be placed at the lowest height of the terrain
     fragment where they are placed");
   - push TWO FlatPatches into `state.flats` in GLOBAL coords
     (`x = terrain.originI + b.i`, `y = terrain.originJ + b.j`): the
     footprint rect and the plaza strip, both `z = base` (plaza level with
     the base); clamp `terrain.heights` down to `base` on those tiles;
   - pave footprint + plaza tiles `TILE.CONCRETE`; push plaza tiles into
     `state.plazas`.
3. **layRoad(building)** — adjust the existing implementation:
   - strip directly ADJACENT to the plaza: depth 2 beyond the front edge
     (plaza is depth 1) with the same full front width, e.g. front (0,1) →
     row `b.j + rh + 1`, cols `b.i .. b.i + rw - 1`;
   - `canRoad`/`enterCost` must ALSO reject `state.plazas` tiles — roads
     never cross any building nor any front plaza;
   - keep the Dijkstra as is (multi-source from all ROAD tiles; costs
     grass/concrete 1, sand/coast 3, gravel 4, road 0.5, water blocked);
     paint the strip first, connect only if it doesn't already touch the
     network (check BEFORE painting the strip, against the pre-strip net).
4. **findSpot(...)** — validity:
   - `blocked = occupiedTiles(buildings) ∪ state.plazas`;
   - footprint AND front-plaza tiles must be in bounds, non-water,
     unblocked, and not `TILE.ROAD` (buildings must not sit on roads);
   - `needsWater`: water adjacency checked around footprint AND plaza
     tiles; boats unchanged (`onWater`, every tile free sea, shore bonus).
5. Keep: no pending/confirmation flow (builds are immediate), random-city
   command, deterministic seed behaviour.

## Verification loop

```bash
cd /Users/sadhbh/src/ImperfectProtocol/imperfect-labs/syndinerd/app
npx tsc --noEmit
npm run build
pkill -f "next-server"; sleep 1
(nohup npm run start -- -p 3100 > /tmp/syndinerd.log 2>&1 &)
# headless check (SECONDARY — flaky compositing; the user's live screen at
# http://localhost:3100 is ground truth):
~/Library/Caches/ms-playwright/chromium-1259/chrome-mac-arm64/"Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing" \
  --headless=new --enable-unsafe-webgpu --screenshot=/tmp/s.png \
  --window-size=1400,2200 --virtual-time-budget=12000 "http://localhost:3100/?demo=1"
```
Watch the stderr log for `WGSL` / `Invalid` lines — a single shader parse
error invalidates every pipeline (that was the last black screen: a
`terrainColour` 3-vs-2 argument mismatch).

## Hard-won gotchas

- The proven draw pattern: vertex data from function-local `var corners =
  array<vecN, N>(...)` indexed by `@builtin(vertex_index)`, instances from a
  VERTEX-step buffer, `pass.draw(N, count)` NON-indexed. The indexed
  drawIndexed path silently draws nothing here — avoid it.
- Texture uploads: `bytesPerRow` MUST be a multiple of 256.
- WGSL for tiles is built as TS template strings so `${TILE.X}u` interpolates.
- `imperfect-graphics` is a verbatim SkyNerd pipeline copy — never edit
  `skynerd_genesis`; never add a CPU renderer.
- Terrain law lives twice on purpose (TS `TerrainField` + WGSL
  `terrain-wgsl.ts`) and must stay bit-identical — same lattice hash, same
  cell sizes, same weights; now also the same flat-patch clamping.
- The claim (bright gridded 48×48) locks to `terrain.originI/J` once the
  city is founded (`cityOrigin` in world-view) — that's intended.
- Buildings must never overlap; plazas must never overlap; roads never
  cross buildings or plazas.

## After the placement rules

- Update `WORK.md` + a `docs/<task>.md` per `AGENTS.md` (task bookkeeping is
  mandatory in this repo).
- Then the next milestone: deploy the app and connect the Fetch.ai agent
  (ASI:One) to the same deterministic `god.ts` economy via a small HTTP
  bridge; keep agent keys private; offline-test the handler; <20s replies.
