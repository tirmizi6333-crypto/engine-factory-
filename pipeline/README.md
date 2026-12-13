# New Order 3D pipeline (Kai)

One command per unit:

    cd /workspace/neworder-3d/pipeline
    ./run_unit.sh units/heavy_siege_tank.json

Chain: source (build script copy or .blend copy) -> clean -> poly reduce -> standard actions ->
sprite frames + team mask (cheap Cycles 8 spp) + preview -> GLB (+Z fwd, +Y up) -> GLB read-back
check -> strips/contact sheet -> artist-drop pack mirror, _MANIFEST.csv row, registry.json.
Runs in ~7 s for the tank.

| Path | What |
|---|---|
| `nopipe/conventions.py` | scale, axes, bone naming, standard actions + aliases, sprite classes (from WorldView.gd) |
| `nopipe/blender_stage.py` | Blender-side steps (clean, reduce, actions, sprites, export) |
| `tools/verify_glb.py` | reads the GLB JSON back, checks axes / tris / actions / size |
| `tools/check_glb_anims.py` | optional: re-imports the GLB in Blender and samples every clip |
| `tools/compose_strips.py` | game strips `spr-<name>.png` + `_team.png`, contact sheet |
| `tools/write_pack.py` | pack folder, NOTES.md, manifest row, registry |
| `units/*.json` | one config per unit |
| `sources/` | patched copies of Leo's build scripts (originals untouched) |
| `work/<unit_key>/` | scratch per run (rebuilt every run) |
| `artist-drop/` | local mirror of `art-source/artist-drop/` (folder also linked under `01_units/vehicles/`) |
| `registry.json` | every model: paths, tris, bones, actions, sizes |

Config keys worth knowing: `barrel_len_m`, `game_length_m` (drives sprite scale), `tri_target`,
`decimate_weights`, `team_materials`, `sprite_class`, `sprite_pivot_forward_m`, `drop_objects`,
`action_map`, `source.type` = `build_script` | `blend` | `glb`.

**3D-only (7 Dec 2026):** the game is dropping 2D sprites, so the sprite strip + team mask step is OFF by
default (`conventions.SPRITES_DEFAULT = False`; set `"sprites": true` in a unit config to bring it back; the
code is kept). Every run still renders cheap previews: `preview.png`, `preview_8dir.png` (8-direction contact
sheet of the 3D model) and, with `"pose_sheet": true`, `preview_poses.png` (Workbench rig poses).

**From raw GLB (`source.type = glb`, Meshy etc.)** — `nopipe/glb_ingest.py`, example `units/airdef_turret.json`:
import (vertices merged) -> `source.real_size` (`footprint_m` | `height_m` | `length_m` | `factor`) ->
`source.forward_axis` rotated onto +Y -> origin at the ground centre of the base band -> pre-decimate
(cached in `work/_ingest_cache/`) -> `bisect_planes` + `parts` (first matching box / half-space wins; last part
catches the rest) -> per-part tri targets -> shared smart UVs -> bake from the untouched scan (colour and
metal-rough via emission, tangent normal; 2K/1K/2K) -> `cap_parts` fills cut holes -> rigid armature
(`pivots`, auto muzzle `sockets`) -> static-defence actions. Then the normal stage runs with
`skip_reduce`, `keep_textures`, `rest_action: null`, `skip_actions: ["move"]`. ~2 min for a 3.6M-tri scan.
Use `"sprite_rotate": "bone:turret"` for buildings so only the turret turns in the 8-dir previews.
Helper: `tools/pose_sheet.py` + `tools/compose_pose_sheet.py`, `tools/notes_static.py`.
Nothing here pushes to GitHub or uploads anywhere.
