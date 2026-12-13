# New Order engine factory: design (step 1)

Status: design + data templates only. No spawner code yet (step 2).
Base branch: `cursor/unit-mesh-3d-ed01` (draft PR #5, which sits on `art/heavy-v01` / PR #4).
Written by Kai | 3D Art & Rigging, 8 Dec 2026 (Europe/Berlin).

## 1. Goal

A data-driven unit and building factory. Given a unit or building ID (a `def_id`
from `godot/resources/game_data.json`), it knows:

- which `.glb` model to show, and how to scale and orient it,
- which rig bones matter to the engine (turret yaw, gun pitch, muzzle sockets),
- which GLB animation clip plays for each game action (idle, move, deploy,
  undeploy, fire, destroyed),
- where the stats live (a reference into `game_data.json`, never a copy),
- which sounds to play,
- the building footprint in tiles.

Adding a new model = adding one data entry (copied from a class template), not
writing GDScript.

## 2. What already exists on PR #5 (the starting point)

PR #5 already built a small data-driven loader for units:

| Piece | Path | What it does |
|---|---|---|
| Model table | `godot/resources/unit_models.json` | One object per `def_id` under `"units"`: `glb`, `team_material`, `scale`, `yaw_offset_deg`, `height_m`, `muzzle_forward_m`, `muzzle_height_m`, `anims{idle,move,fire,deploy,undeploy,destroyed}`. Today only `heavy`. |
| 3D unit renderer | `godot/scripts/world/UnitMeshLayer.gd` | Loads the table, loads each GLB at runtime with `GLTFDocument.append_from_file`, binds clips, duplicates the prototype per sim unit, picks clips from sim state. |
| Verifier | `godot/scripts/tools/VerifyUnitMeshes.gd` | Headless check of the unit meshes. |

How `UnitMeshLayer` picks clips (per live unit, every sync):

- `u.deployed` toggles -> play `deploy` / `undeploy` once.
- `u.recoil` jumps -> play `fire` once.
- moving (position changed within 0.22 s) -> `move` loop.
- deployed and still -> hold the last frame of `deploy`.
- otherwise -> `idle` loop.
- unit dies -> keep a local wreck, play `destroyed` once, linger 1.6 s.

Placement: sim `(x, y)` -> 3D `(x, terrain height, z)`; yaw = π/2 − facing
(sim facing 0 is +X; model nose is +Z) plus `yaw_offset_deg`.
Team colour: duplicates the material named `team_material` (heavy: `paint_crimson`)
and tints it with the player's colour.

Limits today: units only (no buildings), one flat table, no rig/bone data, no
sounds, no link to the art pipeline's registry. The factory generalises this
table instead of replacing the renderer.

## 3. Data schema

One JSON file, `godot/resources/engine_factory/factory.json`:

```jsonc
{
  "schema_version": 1,
  "_comment": "...",
  "templates": {                 // defaults per class; an entry copies one and overrides
    "tracked_vehicle": { ... },
    "wheeled_launcher": { ... },
    "aircraft": { ... },
    "satellite": { ... },
    "building": { ... },
    "static_defence": { ... },
    "infantry": { ... }
  },
  "units":     { "<def_id>": { ...entry... } },
  "buildings": { "<def_id>": { ...entry... } }
}
```

Why JSON, not `.tres`: PR #5's `unit_models.json`, `game_data.json` and the
pipeline's `registry.json` are all JSON, so the pipeline can write entries with
plain Python and a designer can edit them in any text editor.

### Entry fields

| Field | Type | Meaning |
|---|---|---|
| `template` | string | Class template this entry starts from. |
| `kind` | `"unit"` \| `"building"` | Which `game_data.json` table `stats` points into. |
| `class` | string | Base-rig class from the Blender pipeline: `tracked_vehicle`, `wheeled_launcher`, `aircraft`, `satellite`, `building`, `static_defence`, `infantry`. |
| `status` | string | `wip` \| `ready` \| `pending_game_id` \| `placeholder`. |
| `model.glb` | res:// path | Game-ready GLB. Metre scale, origin at ground centre, nose +Z, up +Y. |
| `model.source_pack` | path | Artist-drop pack the GLB came from. |
| `model.pipeline_key` | string | Key in `art-source/pipeline/registry.json`. |
| `model.scale` | number | Uniform multiplier applied at spawn (1.0 = authored metres). |
| `model.yaw_offset_deg` | number | Fix for a model whose nose is not +Z. |
| `model.height_m`, `model.length_m`, `model.width_m` | number | Size for hit bars, camera framing, checks. |
| `model.team_material` | string | Material name to tint with the team colour (`""` = none). |
| `rig.type` | string | `rigid_bones` (parts parented to bones), `skeletal`, or `static`. |
| `rig.bones` | object | Role -> bone name: `root`, `body`, `turret`, `gun_elevation`, `barrel_recoil`, `wheels_l`, `wheels_r`, ... Roles follow `art-source/pipeline/nopipe/conventions.py`. |
| `rig.sockets` | object | Role -> `socket_*` bone, e.g. `muzzle`: `socket_muzzle`. |
| `rig.muzzle_forward_m`, `rig.muzzle_height_m` | number | Fallback muzzle position if the socket bone is missing. |
| `actions` | object | Game action -> `{ "clip": <GLB clip name>, "loop": bool, "hold_end": bool }`. Standard actions: `idle`, `move`, `deploy`, `undeploy`, `fire`, `destroyed`. A missing clip is `null`. |
| `stats` | object | `{ "table": "UNITS" \| "BUILDINGS", "id": "<def_id>" }` into `godot/resources/game_data.json`. Stats are read from there; never duplicated. |
| `sounds` | object | Event -> `AudioBus` name, e.g. `{ "fire": "cannon_heavy", "destroyed": "explosion" }`. `AudioBus.play(name)` makes placeholder tones today; real audio files can be added later without changing entries. |
| `footprint` | object | Buildings: `{ "w_tiles": n, "h_tiles": n }` (1 tile = 10 m), should match `w`/`h` in `game_data.json`. Units: `null`. |
| `notes` | string | Free text, open questions. |

Template defaults are shallow-merged under the entry: the entry's keys win; nested
objects (`model`, `rig`, `actions`, `sounds`) are merged one level deep.

## 4. Folder layout

```
poleshift/
  docs/engine-factory/
    DESIGN.md                      this file
    PROGRESS.md                    done / next steps, for resuming after a usage reset
    templates/
      tracked_vehicle.json         copy-paste class templates
      wheeled_launcher.json
      aircraft.json
      satellite.json
      building.json
      static_defence.json
      infantry.json
  godot/
    resources/
      game_data.json               stats (unchanged, source of truth)
      unit_models.json             PR #5 table, still read by UnitMeshLayer
      engine_factory/
        factory.json               the factory catalogue (templates + entries)
        entries/
          heavy.json               one file per ID while WIP (merged into factory.json later, optional)
          airdef_turret.pending.json
    scripts/factory/               step 2+: EntityFactory.gd, FactoryCatalog.gd (.gitkeep now)
    assets/models/
      units/u_heavy_v01_wip.glb    PR #5
      buildings/                   future building GLBs
  art-source/pipeline/registry.json   art pipeline's own registry (feeds the factory)
```

## 5. How the pipeline's registry feeds the factory

`art-source/pipeline/registry.json` is written by `run_unit.sh`. For each model it
records `game_id`, `unit_class`, `paths.glb`, `bones`, `bone_names`, `actions`
(frame ranges at 24 fps), `dimensions_m`, `tris`, `glb_sha256_16`.

Mapping registry -> factory entry:

| registry.json | factory entry |
|---|---|
| `game_id` | entry key under `units` / `buildings` (if it is a working name, `status: pending_game_id`) |
| `unit_class` | `class` and `template` |
| `paths.glb` | `model.glb` after the integrator copies the pack GLB into `godot/assets/models/<units\|buildings>/` |
| `bone_names` | `rig.bones` / `rig.sockets` by role (root, hull/chassis -> body, turret, gun_elevation, barrel_recoil, socket_*) |
| `actions` keys | `actions.<name>.clip` (same names: idle, move, deploy, undeploy, fire, destroyed) |
| `dimensions_m` | `model.height_m` / `length_m` / `width_m` |

Step 2 or 3 adds a small Python tool in `art-source/pipeline/tools/` (e.g.
`export_factory_entries.py`) that reads `registry.json` and writes/updates the
matching entry, so a pipeline re-run updates the game data without hand edits.
It must keep hand-set fields (`sounds`, `stats`, `footprint`, `status`).

## 6. Spawn flow (planned for step 2)

```
sim unit / building with def_id
        |
        v
FactoryCatalog.entry(def_id)          load factory.json once; merge template + entry
        |  (fallback: unit_models.json, so PR #5 keeps working)
        v
EntityFactory.get_model(entry)        load GLB once via GLTFDocument (cached prototype)
        |
        v
EntityFactory.spawn(def_id, owner)    duplicate prototype, tint team_material,
        |                             apply scale + yaw, resolve bones/sockets/clips
        v
layer that draws it                   units: UnitMeshLayer (already does this)
                                      buildings: new BuildingMeshLayer in step 3
        |
        v
per tick: sim state -> action         same rules as UnitMeshLayer (section 2)
                                      + AudioBus.play(entry.sounds[event])
```

Stats: gameplay never reads stats from the factory. The factory only stores the
reference; the sim keeps using `game_data.json` via `GameData.gd`.

Step 2 scope: `FactoryCatalog.gd` (load + merge + validate) and a minimal
`EntityFactory.spawn("heavy")`, proven with the existing `VerifyUnitMeshes` tool
or a tiny preview scene. `UnitMeshLayer` then reads the factory catalogue first
and falls back to `unit_models.json`.

## 7. Classes and templates

| Class | Body bone | Typical moving parts | Actions expected |
|---|---|---|---|
| `tracked_vehicle` | `hull` | turret, gun_elevation, barrel_recoil, wheels/tracks | all 6 |
| `wheeled_launcher` | `chassis` | launcher elevation, outriggers, wheels | all 6 (`mustDeploy` units) |
| `aircraft` | `body` | rotors / control surfaces, gear | idle, move, fire, destroyed |
| `satellite` | `body` | solar panels, dish | idle, deploy, fire |
| `building` | `base` | doors, cranes, lights | idle, destroyed |
| `static_defence` | `base` | turret, gun_elevation, radar_spin | idle, deploy, undeploy, fire, destroyed |
| `infantry` | `root` (skeleton) | skeletal | idle, move, fire, destroyed |

## 8. Source models waiting for entries

From `art-source/3d-models.md` (PR #2 branch `cursor/add-3d-model-drive-links-2ccf`;
Drive folder "3D models – 2026-12-07"). All nine are high-poly Meshy sources with
no rig and no animations, so each needs a pipeline run before it gets an entry:

| Source GLB | Likely class | Likely game id |
|---|---|---|
| twin_tower_hq | building | TBD |
| radar_dome_hq | building | TBD |
| command_citadel | building | TBD (maybe `cy`) |
| crane_truck | wheeled (truck) | TBD |
| bunker_cannon_turret | static_defence | `turret`? |
| twin_cannon_artillery | tracked_vehicle | `artillery`? |
| radar_watchtower (+ recentered copy) | building | `radar`? |
| octagon_bunker | building | TBD |

## 9. Open questions for Sami

1. Air-defence turret: which game building is it, `turret` (Guard turret, 2×2 tiles)
   or `interceptor` (Interceptor battery, 3×3 tiles)? And size: fill the tile
   footprint, or keep the 4.2 m plinth?
2. Should the factory catalogue replace `unit_models.json` once it works (one table),
   or should both stay?
3. Game ids for the 9 Drive source models (section 8).
