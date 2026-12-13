# New Order Engine Factory

A data-driven unit and building factory for **Godot 4.x**, plus the headless **Blender 4.2** rigging and export pipeline that feeds it.

Give the factory a unit or building ID and it knows which `.glb` model to load, how to scale and orient it, which rig bones and sockets matter, which animation clip plays for each game action (idle, move, deploy, undeploy, fire, destroyed), where the stats live, which sounds to play, and the building footprint. **Adding a new model means adding data, not writing code.**

This repository is the standalone home of the engine factory for future game development. It was extracted from the New Order game repo (branch `art/engine-factory`); the game files there are unchanged.

## Repository layout

```
godot/                                   Godot project side (res:// = godot/)
  scripts/factory/EngineFactory.gd       autoload: loads factory.json, merges template + entry,
                                         caches GLBs, spawn_model(id, team), get_entry(id), action_clips(id)
  scripts/world/UnitMeshLayer.gd         draws factory units in the 3D iso view (falls back to unit_models.json)
  scripts/world/BuildingMeshLayer.gd     draws factory buildings in the 3D iso view
  resources/engine_factory/
    factory.json                         the catalogue: 7 class templates + entries (heavy, cruiseTel, interceptor)
    entries/                             one file per ID (heavy.json, cruiseTel.json, interceptor.json)
  assets/models/units/                   u_heavy_v01_wip.glb, u_cruiseTel_v01_wip.glb
  assets/models/buildings/               b_interceptor_v01_wip.glb
pipeline/                                headless Blender 4.2 rigging / export pipeline
  run_unit.sh <units/x.json>             one command per model: source -> clean -> reduce -> rig actions ->
                                         GLB -> verify -> previews -> pack + registry
  nopipe/                                Blender-side stages (conventions, blender_stage, glb_ingest for raw GLBs)
  tools/                                 verify, animation checks, pose sheets, pack writer,
                                         export_factory_entries.py (registry -> factory entries)
  units/                                 one config per model (heavy_siege_tank, interceptor, cruise_tel)
  sources/                               procedural build scripts (siege tank, cruise launcher)
  registry.json                          asset registry: paths, tris, bones, actions, sizes
docs/engine-factory/
  DESIGN.md                              schema, spawn flow, class roles
  PROGRESS.md                            history of steps 1-4
  templates/*.json                       7 copy-paste class templates
samples/previews/                        preview renders of the 3 reference models
```

## Quick start: add a new unit or building (data only)

Requirements: Blender 4.2 (`BLENDER=/path/to/blender ./run_unit.sh ...` if it is not at `/workspace/neworder-3d/blender-4.2/blender`), Python 3 with Pillow for the preview sheets.

1. **Write the model config.** Copy the closest file in `pipeline/units/` to `pipeline/units/<key>.json`. Set `unit_key`, `game_id`, `unit_class` (one of the 7 classes), `prefix` (`u` or `b`), and the source:
   - `"source": {"type": "build_script", "script": "sources/<key>/build_<key>.py", ...}` for a procedural build,
   - `"source": {"type": "blend", "path": "..."}` for an existing `.blend`,
   - `"source": {"type": "glb", "path": "...", "real_size": ..., "parts": ...}` for a raw GLB / Meshy scan (import, scale, split into rigid parts, reduce, bake, rig).
2. **Run the pipeline.**
   ```bash
   cd pipeline
   ./run_unit.sh units/<key>.json
   ```
   It writes the pack to `pipeline/artist-drop/<pack>/` (GLB, previews, NOTES.md) and updates `pipeline/registry.json`. Sprites are off by default (3D only); set `"sprites": true` in the config to bring them back.
3. **Copy the runtime GLB** into the Godot side:
   ```bash
   cp pipeline/artist-drop/<pack>/<pack>.glb godot/assets/models/units/        # or buildings/
   ```
4. **Export the factory entry.**
   ```bash
   python3 pipeline/tools/export_factory_entries.py --only <game_id> --update-factory
   python3 pipeline/tools/export_factory_entries.py --check      # optional: confirm nothing is stale
   ```
   This writes `godot/resources/engine_factory/entries/<game_id>.json` and merges it into `factory.json`. Pipeline-owned fields (GLB path, sizes, bones, sockets, clip names) are rewritten; hand-set fields (`status`, `model.scale`, `model.yaw_offset_deg`, `model.team_material`, `sounds`, `stats`, `footprint`, `notes`) are kept.
5. **Tune the hand-set fields** if needed (for example `model.scale` to reach the game length, or `model.team_material`), then run the game. No GDScript change is needed.

You can also add an entry by hand: copy `docs/engine-factory/templates/<class>.json`, fill in the fields, and paste it under `units` or `buildings` in `factory.json`.

## Class templates

| Template | Used by | Typical moving parts |
|---|---|---|
| `tracked_vehicle` | `heavy` | turret, gun elevation, barrel recoil, wheels/tracks |
| `wheeled_launcher` | `cruiseTel` | launcher elevation, outriggers, wheels |
| `aircraft` | – | rotors / control surfaces, landing gear |
| `satellite` | – | solar panels, dish |
| `building` | – | doors, cranes, lights |
| `static_defence` | `interceptor` | turret, gun elevation, radar spin |
| `infantry` | – | skeletal rig |

All templates: `docs/engine-factory/templates/`, and inside `factory.json` under `"templates"`.

## Reference assets

| Game ID | Kind / class | GLB | Notes |
|---|---|---|---|
| `heavy` | unit / tracked_vehicle | `godot/assets/models/units/u_heavy_v01_wip.glb` (0.72 MB) | 10.4 m overall, 7,568 tris, 31 bones, 6 clips |
| `cruiseTel` | unit / wheeled_launcher | `godot/assets/models/units/u_cruiseTel_v01_wip.glb` (0.54 MB) | 12.33 m real, `model.scale` 1.135 -> 14 m in game, 7,598 tris, 41 bones, 6 clips, team material `paint_maroon` |
| `interceptor` | building / static_defence | `godot/assets/models/buildings/b_interceptor_v01_wip.glb` (5.67 MB) | 3x3 tile footprint, 26.1 m plinth, 7,664 tris, 7 bones, 5 clips (no move) |

Preview renders: `samples/previews/`.

## Using it in a Godot project

- Copy `godot/scripts`, `godot/resources/engine_factory` and `godot/assets/models` into the project (so `res://scripts/...`, `res://resources/engine_factory/factory.json`, `res://assets/models/...`).
- Register `godot/scripts/factory/EngineFactory.gd` as an autoload named `EngineFactory`.
- `EngineFactory.gd` only uses Godot built-ins. `UnitMeshLayer.gd` also reads `res://resources/unit_models.json` as a fallback (optional; missing file is fine). `BuildingMeshLayer.gd` uses the game's `Scale` helper (`Scale.tile_of`, `Scale.tile_index`, `Scale.MAP_TILES`), and both layers are driven by the game's world view, so a new game needs those hooks or its own layer that calls `EngineFactory.spawn_model(id, team)`.
- Stats are only referenced (`stats.table` + `stats.id` into the game's `game_data.json`), never copied. `game_data.json` is not included here; `export_factory_entries.py` skips the stats/footprint cross-check when it is absent.

## Conventions

- Blender: 1 unit = 1 m, +Y forward, +Z up. GLB export: +Z forward, +Y up.
- Rigid bone-parented rigs for vehicles and buildings; sockets are bones named `socket_*`.
- Standard actions at 24 fps: idle, move, deploy, undeploy, fire, destroyed.
- Budgets: under 8k tris for vehicles, 1-2K textures.

## Notes

- Source `.blend` files, pipeline scratch (`pipeline/work/`) and the generated `pipeline/artist-drop/` packs are not stored here, to keep the repo light.
- Rebuilding the `interceptor` from its raw scan needs the original Meshy GLB (about 146 MB), which is stored outside this repo; `pipeline/units/interceptor.json` points to its original location.
- The Godot scripts were syntax-checked and the factory data checked with a Python merge; they have not yet been run in a Godot editor.
