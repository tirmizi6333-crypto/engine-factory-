# Engine factory: progress note

Owner: Kai | 3D Art & Rigging. Started 8 Dec 2026 (Europe/Berlin), asked for by Sami via Lucy.
Usage warning: Sami's weekly usage was 94.1% on 8 Dec; it resets Sun 13 Dec 12:57 (Europe/Berlin). Work in small steps and update this file after each one.

## Plan

1. **Step 1: design + folder structure + data templates** (done, this PR).
2. **Step 2: minimal spawner** that spawns `heavy` from `factory.json` data (done).
3. **Step 3: interceptor battery + BuildingMeshLayer** (done).
4. **Step 4: cruiseTel wheeled launcher** (done). Other models after game ids are chosen.

## Done (step 1)

- Read PR #5 (`cursor/unit-mesh-3d-ed01`): `godot/resources/unit_models.json` (only `heavy`)
  and `godot/scripts/world/UnitMeshLayer.gd`, which loads GLBs at runtime with
  `GLTFDocument`, binds the 6 clips and chooses them from sim state
  (`deployed`, `recoil`, movement, death).
- Read `art-source/3d-models.md` on PR #2's branch `cursor/add-3d-model-drive-links-2ccf` (9 source models, no rigs, no animations).
- Read the pipeline conventions (`art-source/pipeline/nopipe/conventions.py`: bone names, standard actions) and the local `registry.json` (heavy, airdef_turret).
- Wrote:
  - `docs/engine-factory/DESIGN.md`
  - `docs/engine-factory/templates/{tracked_vehicle,wheeled_launcher,aircraft,satellite,building,static_defence,infantry}.json`
  - `godot/resources/engine_factory/factory.json` (templates + `heavy` entry + pending turret)
  - `godot/resources/engine_factory/entries/heavy.json`
  - `godot/resources/engine_factory/entries/airdef_turret.pending.json`
  - `godot/scripts/factory/.gitkeep` (placeholder for step 2 code)
- No code changes, no renders, no Blender runs.

## GitHub status

- Branch `art/engine-factory` was created on 8 Dec 2026 from `cursor/unit-mesh-3d-ed01` (head `6b0fa80`).
- Step 1 is on draft PR #6 (into `main`; merge draft PRs #5 and #4 first). Steps 2, 3, and 4 are on the same branch.

## Done (step 2)

- `godot/scripts/factory/EngineFactory.gd` autoload: loads `factory.json`, merges template + entry one level deep, skips `pending` / `pending_game_id` (airdef turret stays out), caches GLB `PackedScene`s.
- `get_entry(id)`, `action_clips(id)` (action → clip), `spawn_model(id, team) -> Node3D` (instantiate, scale, yaw offset, team tint on `team_material`).
- `UnitMeshLayer` reads the factory first and falls back to `unit_models.json`. Both files stay (Sami). Heavy still uses the same six clips from deployed / recoil / move / death.
- Godot is not installed on the step-2 runner, so there was no headless spawn. Scripts were checked with a GDScript parser only.

## Done (step 3)

- Turret is **interceptor** (Interceptor battery, 3×3 tiles = 30 m). Plinth 26.1 m (87% of the footprint), 23.7 m tall, 7,664 tris, 7 bones, 5 clips (idle, deploy, undeploy, fire, destroyed; no move). `model.scale` is 1.0 and `yaw_offset_deg` is 0.
- Pack: `art-source/artist-drop/02_buildings/defense/b_interceptor_v01_wip/`. Runtime GLB: `godot/assets/models/buildings/b_interceptor_v01_wip.glb`. Manifest row 046 is `wip`.
- `entries/interceptor.json` and `buildings.interceptor` in `factory.json`. Pending `airdef_turret` entry and `entries/airdef_turret.pending.json` are removed.
- `BuildingMeshLayer` draws factory buildings in the same iso 3D view as `UnitMeshLayer`. Footprint centre, ground at Y=0. Clips from `action_clips`: idle loops, deploy holds the last frame while complete, undeploy and fire play once, destroyed holds the last frame. `move: null` is ignored. Empty `team_material` is not an error. Buildings with no factory model stay invisible; selection and health bars are unchanged.
- `art-source/pipeline/tools/export_factory_entries.py` writes entries from `registry.json`.
- Godot headless was not installed on this runner. Checks were `gdparse`, JSON parse, and a Python merge of `heavy` and `interceptor`.

## Done (step 4)

- **cruiseTel** is the first `wheeled_launcher`. Real length 12.33 m; `model.scale` 1.135 brings it to the 14 m game length. `team_material` is `paint_maroon`. Six clips: idle, move, deploy, undeploy, fire, destroyed. Yaw offset 0.
- Pack: `art-source/artist-drop/01_units/vehicles/u_cruiseTel_v01_wip/`. Runtime GLB: `godot/assets/models/units/u_cruiseTel_v01_wip.glb`. Manifest row 069 is `wip`. Row 010 (Leo's `u_cruiseTel_v01_ready`) is unchanged.
- `entries/cruiseTel.json` and `units.cruiseTel` in `factory.json`. `UnitMeshLayer` already spawns factory units, so no script change. Deploy / recoil / move / death still pick the six clips.
- Godot headless was not installed. Checks were JSON parse and a Python merge of `heavy`, `interceptor`, and `cruiseTel`.

## Still to do

- The 9 Drive source models, once their game ids are chosen.
- Team-colour material tint on the interceptor (the GLB has one baked material; `team_material` is empty).

## Open questions for Sami

1. Game ids for the 9 Drive source models. (Turret id and “keep both catalogues” are decided.)
