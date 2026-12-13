"""NOTES.md for static defences built from a raw GLB (source.type = glb)."""


def notes_static(cfg, st, ver, spr, pack, today, spr_on):
    ing = st.get("ingest", {}); src = cfg["source"]; acts = st["actions"]
    parts = ing.get("parts", {})
    tex = ing.get("textures", {})
    cands = cfg.get("game_id_candidates", [])
    sock = {k[:-6]: v for k, v in ver.items() if k.startswith("socket_muzzle") and k.endswith("_world")}
    part_rows = "\n".join(f"| `{n}` | `{p['bone']}` | {p['tris_after_split']:,} | {p['tris']:,} | {p['note']} |" for n, p in parts.items())
    act_desc = {
        "idle": "loops: radar head one full turn, turret slow scan +-10 deg",
        "deploy": "pods raise from stowed (-18 deg) to ready (rest, +30 deg above horizontal); radar starts",
        "undeploy": "pods lower to stowed (-18 deg), radar parks",
        "fire": "launch kicks at f3 (left pod) and f9 (right pod): pod jolt + turret shudder; spawn missiles at `socket_muzzle_L/R`",
        "destroyed": "jolt, sink (0.30 m at the 4.2 m authoring size, scaled with the model), list 5 deg; turret knocked 32 deg and tipped 6 deg; pods droop -22 deg; radar head bent; holds last frame",
    }
    act_rows = "\n".join(f"| `{k}` | {v[0]}-{v[1]} | {act_desc.get(k, '')} |" for k, v in acts.items())
    imgs = "\n".join(f"  - `{i[0] or '?'}` {i[1]} {i[2]}x{i[3]} ({i[4] / 1e6:.2f} MB)" for i in ver.get("image_sizes", []))
    cand_block = f"""## Game id candidates{'' if not cands else ' (Sami to choose)'}
| id | game_data.json | fit |
|---|---|---|
| `turret` | "Guard turret", 2x2 tiles, P0, weapon `turretCannon` (short-range frag gun vs infantry) | shape fits a building turret, but the role is a gun, not a SAM |
| `interceptor` | "Interceptor battery", 3x3 tiles, missile shield (intercepts missiles/shells/drones) | best match for a missile launcher + radar |
| (also exists) `aaPit` | "AA pit", 2x2, fixed anti-air gun | listed for completeness only |
""" if cands else ""
    return f"""# {pack}

- **game_id:** {('not chosen yet. Working name' if cfg.get('game_id_is_working_name') else 'chosen by Sami (13 Dec 2026): ')} `{cfg['game_id']}`. {('Candidates in `game_data.json`: ' + ', '.join('`' + c + '`' for c in cands) + ' (see below). Sami decides; then rename the pack to `b_<id>_v01_wip` under `02_buildings/defense/`.') if cands else 'Interceptor battery, 3x3 tiles (30 m), missile shield; `game_data.json` BUILDINGS.interceptor.'}
- **Name:** {cfg['title']} · {cfg['model_name']}
- **Category:** {cfg['category']} (static defence) · repo folder `art-source/artist-drop/{cfg['drop_subfolder']}/{pack}`
- **What it is:** two-pod SAM / SHORAD launcher on a rotating yoke, sensor mast with a spinning head, on a square bunker plinth.
- **Scale (assumption, config `source.real_size`):** {src.get('real_size_note', '')}
  - Source scan was {[round(b - a, 3) for a, b in zip(*ing['raw_bbox_m'])]} m; uniform factor x{ing['scale_factor']}.
  - Result: {st['overall_width_m']} m (X) x {st['overall_length_m']} m (Y/forward) x {st['overall_height_m']} m high. Plinth top {round(1.055 * ing.get('game_scale_k', 1.0), 2)} m, pods top ~{round(3.1 * ing.get('game_scale_k', 1.0), 1)} m (scaled with the model).
- **Origin:** ground centre of the plinth footprint. Turret yaw pivot = plinth centre at plinth top.
- **Facing:** +Z forward, +Y up in the GLB (verified by reading the GLB back: root rotation identity, ground y = {ver['aabb_min'][1]}, muzzle sockets at glTF z = {', '.join(str(v[2]) for v in sock.values())} i.e. ahead of the pitch pivot). {src.get('forward_note', '')}
- **Budget:** {ver['triangles']:,} tris (budget {cfg['tri_budget']:,}; source {ing['tris_source']:,}). {len(st['bones'])} bones. GLB {ver['mb']} MB.
- **Textures (baked from the high-poly scan, embedded in the GLB, loose copies in `textures/`):**
{imgs}
  - Source was 4K colour / 2K metal-rough / 4K normal; baked onto new smart-UVs (colour + metal-rough via emission, tangent normal from the scan's shading normal).
- **Status:** {cfg['status']} · look not approved yet
- **Files:** `{pack}.glb`, `{pack}.blend` (Blender +Y forward; the exporter flips to +Z), `textures/`, `preview.png`, `preview_8dir.png` (8-direction preview of the 3D model, not a game strip), `preview_poses.png` (rig poses), `manifest_row.csv` (the row for _MANIFEST.csv), `NOTES.md`
- **2D sprites:** none. The game is going 3D-only, so the pipeline's sprite strip + team mask step is off for this pack.
- **Updated:** {today}

{cand_block}
## Rigid part split (single fused scan, cut with bisecting planes)
| part | bone | tris after split | tris final | what |
|---|---|---:|---:|---|
{part_rows}

## Rig
Rigid parts parented to bones (no skin weights). Bones: {', '.join('`' + b + '`' for b in st['bones'])}.
Pipeline naming: `turret` = yaw (local Z), `gun_elevation` = pitch (local X, + = up), `radar_spin` = yaw of the sensor head, `socket_muzzle_L/R` = launch points at the centre of each pod's front face (children of `gun_elevation`, pointing along the launch axis), `base` = plinth, `root` = ground (only `destroyed` moves it).
Rest pose = as scanned (pods 30 deg above horizontal, facing forward). Useful limits: gun_elevation -18..+30 deg, turret free 360.

## Actions (24 fps)
| action | frames | what |
|---|---|---|
{act_rows}

No `move`: a static emplacement on a fixed plinth (no wheels or tracks).

## Known issues
- The scan is one fused mesh, so it was cut with planes. The plinth deck under the turret had no surface in the scan; it is capped with flat deck-coloured faces (slightly darker patch visible when the turret turns). The underside of the pod housing, the turret bottom and the mast top stay open but are hidden in normal poses.
- The lower half of the trunnion hub stays on the yoke (the cut runs just under the pod housing), so at extreme elevations the hub looks split.
- `gun_elevation` above about +30 deg may let the pod rear touch the yoke; keep aim within -18..+30 deg.
- Scan surfaces are soft/blobby (Meshy); small details (vents, handles, cell edges) live only in the baked textures.
- Scale: authored at {src.get('authoring_footprint_m', src['real_size']['value_m'])} m plinth, then scaled uniformly (K x{ing.get('game_scale_k', 1.0)}) so the plinth is {src['real_size']['value_m']} m = {round(src['real_size']['value_m']/30*100,1)}% of its 3x3 tile footprint (30 m). Texel density drops by the same factor; a normal-map re-bake at final size is a later option.
"""
