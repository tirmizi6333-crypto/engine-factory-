#!/usr/bin/env python3
"""Assemble the artist-drop pack mirror, the manifest row and the asset registry.
usage: write_pack.py <unit_config.json> <workdir>"""
import json, os, sys, shutil, csv, io, datetime, hashlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nopipe import conventions as C

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cfg = json.load(open(sys.argv[1])); work = os.path.abspath(sys.argv[2])
st = json.load(open(os.path.join(work, "stage_stats.json")))
spr = json.load(open(os.path.join(work, "sprites.json")))
pack = st["pack"]
glb_src = st["glb"]
ver = json.load(open(glb_src + ".verify.json"))
today = datetime.date.today().isoformat()

drop = os.path.join(ROOT, "artist-drop"); dst = os.path.join(drop, pack)
if os.path.isdir(dst): shutil.rmtree(dst)        # only our own generated mirror
SPR_ON = st.get("sprites_on", C.sprites_on(cfg))
os.makedirs(dst)
if SPR_ON: os.makedirs(os.path.join(dst, "sprites"))
shutil.copy2(glb_src, os.path.join(dst, f"{pack}.glb"))
ING = st.get("ingest")
if ING:     # baked textures (already embedded in the GLB; loose copies for artists / re-import)
    os.makedirs(os.path.join(dst, "textures"))
    for k, (fp_, _) in ING.get("textures", {}).items(): shutil.copy2(fp_, os.path.join(dst, "textures", os.path.basename(fp_)))
    if ING.get("team_mask"):
        shutil.copy2(ING["team_mask"]["path"], os.path.join(dst, "textures", os.path.basename(ING["team_mask"]["path"])))
pose_sheet = os.path.join(work, "pose_sheet.png")
if os.path.exists(pose_sheet): shutil.copy2(pose_sheet, os.path.join(dst, "preview_poses.png"))
shutil.copy2(st["clean_blend"], os.path.join(dst, f"{pack}.blend"))
_vt = os.path.join(work, "verify_tel.json")
if os.path.exists(_vt): shutil.copy2(_vt, os.path.join(dst, "verify_tel.json"))
shutil.copy2(spr["preview"]["path"], os.path.join(dst, "preview.png"))
shutil.copy2(spr["contact_sheet"]["path"], os.path.join(dst, "preview_8dir.png"))
sp = st["sprite"]; sname = cfg["sprite_name"]
for k in ("color", "team", "color_deployed", "team_deployed"):
    if SPR_ON and k in spr: shutil.copy2(spr[k]["path"], os.path.join(dst, "sprites", os.path.basename(spr[k]["path"])))
off = sp.get("pivot_forward_m", 0.0)
sprite_spec = {"base": f"spr-{sname}.png", "team": f"spr-{sname}_team.png", "fw": sp["fw"], "fh": sp["fh"],
               "count": sp["dirs"] * sp["frames"], "dirs": sp["dirs"], "frames": sp["frames"],
               "ax": sp["ax"], "ay": sp["ay"], "refW": sp["ref_w"],
               "pivot_forward_m": off,
               "pivot_is": sp.get("pivot_is", "centre of overall travel-pose length (gun included)"),
               "hull_origin_along_facing_m": sp.get("hull_origin_along_facing_m", -off),
               "hull_origin_px": sp.get("hull_origin_px", {}),
               "_class": cfg["sprite_class"], "_dir_order": "0=E then clockwise " + ",".join(C.DIR_NAMES),
               "_px_per_m": sp["k_used_px_per_m"], "_game_px_per_m": sp["k_game_px_per_m"],
               "_scale_vs_game": sp["scale_vs_game"],
               "_camera": "ortho, 30 deg elevation, 45 deg yaw (WorldView 2:1 iso)",
               "_positioning": (
                   f"ax/ay ({sp['ax']}/{sp['ay']}) mark the sprite pivot, which is the centre of the "
                   f"overall {st['overall_length_m']} m length (gun included), not the hull. "
                   f"The hull/GLB origin (footprint centre, {st['footprint_length_m']} m long) sits "
                   f"{off} m toward the rear of that pivot along the unit's facing. "
                   "WorldView plants (ax,ay) on the unit origin. To keep the hull on the sim position, "
                   "draw the sprite with (ax,ay) at world_to_px(u.x + cos(facing)*pivot_forward_m, "
                   "u.y + sin(facing)*pivot_forward_m). A single ax/ay cannot encode that facing-dependent "
                   "offset by itself, so do not change ax/ay from the tank-class values."
               )}
if SPR_ON: json.dump(sprite_spec, open(os.path.join(dst, "sprites", "sprite_spec.json"), "w"), indent=2)

# repo-layout symlink so the mirror can be copied 1:1 into art-source/artist-drop/
repo_folder = f"{cfg['drop_subfolder']}/{pack}"
link = os.path.join(drop, repo_folder)
os.makedirs(os.path.dirname(link), exist_ok=True)
if os.path.islink(link) or os.path.exists(link): os.remove(link)
os.symlink(os.path.relpath(dst, os.path.dirname(link)), link)

tpo = st["tris_per_object"]
acts = st["actions"]
fp = st["footprint_blender"]
if cfg.get("unit_class") == "static_defence":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from notes_static import notes_static
    notes = notes_static(cfg, st, ver, spr, pack, today, SPR_ON)
elif cfg.get("unit_class") == "wheeled_launcher":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from notes_wheeled import notes_wheeled
    notes = notes_wheeled(cfg, st, ver, pack, today)
else:
    notes = None
notes = notes if notes is not None else f"""# {pack}

- **game_id:** `{cfg['game_id']}`
- **ชื่อ:** {cfg['title']} · {cfg['model_name']}
- **หมวด:** {cfg['category']}/{cfg['drop_subfolder'].split('/')[-1]}
- **คืออะไร / ใช้ในเกม:** Heavy tracked tank for `heavy` (poleshift `game_data.json`: 10.4 x 3.8 m). Built from Leo's procedural Siege Tank "436" with a shorter gun.
- **สเกล:** metres (1 map tile ~ 10 m). Origin = ground centre of the HULL footprint.
  - Overall length in travel pose: **{st['overall_length_m']} m** (target {cfg['game_length_m']} m), width {st['overall_width_m']} m, height {st['overall_height_m']} m (antenna tips).
  - Hull kept at real scale; only the gun barrel was shortened (trunnion to muzzle-brake joint {cfg['barrel_len_m']} m, Leo's original 7.0 m). Muzzle brake kept full size. `socket_muzzle` sits at the brake tip ({st.get('socket_muzzle_travel')} Blender, travel pose).
  - **Footprint / collision box: use the hull, not the gun.** Hull+tracks = {st['footprint_length_m']} m long x {st['footprint_width_m']} m wide, centred on the origin. The gun overhangs ~{round(fp[0][1] + st['overall_length_m'] - fp[1][1] + fp[0][1] - fp[0][1], 2) if False else round(st['bbox_travel_blender'][1][1] - fp[1][1], 2)} m past the hull front.
- **ทิศหน้า:** +Z · ด้านบน +Y (verified by reading the GLB back: root node identity, AABB z {ver['aabb_min'][2]} .. {ver['aabb_max'][2]}, y {ver['aabb_min'][1]} .. {ver['aabb_max'][1]}, muzzle socket at z = {ver.get('socket_muzzle_world', ['?'] * 3)[2]})
- **งบประมาณ:** {ver['triangles']} tris (budget {cfg['tri_budget']}; source {st['tris_before']}). {len(st['bones'])} bones. No textures (flat PBR colours, 13 materials). GLB {ver['mb']} MB.
- **สถานะ:** {cfg['status']} · pipeline test pack, look not yet approved by Sami
- **ให้ integrator เช็ก:** scale vs tile, origin at hull centre, +Z nose after import; sprite strip pivot (see below).
- **ไฟล์ในแพ็ก:**
  - `{pack}.glb` — game model, actions: {', '.join(f'`{k}` {v[0]}-{v[1]}' for k, v in acts.items())} (24 fps)
  - `{pack}.blend` — clean source (Blender +Y forward; the exporter flips to +Z)
  - `preview.png` — quick low-sample preview · `preview_8dir.png` — 8-direction contact sheet
  - `sprites/spr-{sname}.png` + `sprites/spr-{sname}_team.png` — {sp['fw']}x{sp['fh']} x 8 strip (class `{cfg['sprite_class']}`), `sprites/sprite_spec.json`
  - `NOTES.md`
- **อัปเดต:** {today}

## Rig
Rigid parts parented to bones (no skin weights). Bones: {', '.join('`'+b+'`' for b in st['bones'])}.
Naming scheme: see `nopipe/conventions.py` (root / hull / turret / gun_elevation / barrel_recoil / socket_* / *_L,*_R / *_<i>).
Constraints and drivers are baked into the clips on export (wheel spin included). `idle` loops 1-48. `destroyed` holds its last frame (sink 0.35 m, list 7 deg, turret knocked 28 deg); darkening/smoke should be the engine's tint + FX.

## Sprites (current 2D renderer)
- Order: index 0 = E (screen), then clockwise E, SE, S, SW, W, NW, N, NE — `WorldView.iso_dir`.
- Camera: orthographic, 30 deg elevation, 45 deg yaw (2:1 iso), cheap Cycles {sp['samples']} spp at {sp['supersample']}x, downsampled.
- Frame {sp['fw']}x{sp['fh']}, ax {sp['ax']} / ay {sp['ay']}, refW {sp['ref_w']} (same frame fractions as `UNIT_SPR.tank`).
- **Pivot = centre of the overall travel-pose length (gun included),** {sp.get('pivot_forward_m', 0)} m forward of the hull/GLB origin along the nose. The hull footprint is {st['footprint_length_m']} m long and stays centred on the GLB origin; the gun overhangs the front, so the length mid-point is ahead of the hull. `hull_origin_along_facing_m` = {sp.get('hull_origin_along_facing_m', 0)} (from the sprite pivot back to the hull).
- **Positioning:** WorldView plants (ax, ay) on the unit origin. If that origin is the hull centre, offset the draw position so (ax, ay) sits `pivot_forward_m` metres along facing: `world_to_px(u.x + cos(facing)*pivot_forward_m, u.y + sin(facing)*pivot_forward_m)`. A single ax/ay cannot encode a facing-dependent hull offset, so ax/ay stay at the tank-class values. Per-direction hull-origin pixels are in `sprites/sprite_spec.json` (`hull_origin_px`).
- Scale: the game expects {sp['k_game_px_per_m']} frame px per metre (refW x fw = game length). This strip uses **{sp['k_used_px_per_m']} px/m ({round(sp['scale_vs_game']*100)}% of game scale)** — tightest fit when facing {sp['limiting_dir']}. A hull-centred pivot would only have allowed {sp.get('compared_to_hull_pivot', {}).get('k_fit', '?')} px/m ({round(sp.get('compared_to_hull_pivot', {}).get('scale_vs_game', 0)*100)}%). Antenna tips may clip at the top edge by design; the gun and hull must stay inside the frame.
- Team mask: greyscale shading of the team-colour regions (the crimson paint) on transparent; the renderer draws it over the colour strip tinted with the owner colour.
- File names are `spr-{sname}*` so they do not overwrite the shared `spr-tank*` placeholder. To use them: add `"{cfg['game_id']}": "{sname}"` to `UNIT_FILE` and copy the `tank` entry of `UNIT_SPR` as `"{sname}"`, including the `pivot_forward_m` offset above (or rename the files to `spr-tank*` to replace the placeholder for every tank-class unit).

## Changes from Leo's build
- Gun barrel {cfg['barrel_len_m']} m instead of 7.0 m (config `barrel_len_m`), muzzle flash mesh dropped (render-only), showcase action dropped, rig reset to origin.
- {cfg.get('drop_note', '')}
- Poly reduction: planar dissolve then per-part collapse decimate (base ratio {st['decimate_ratio_base']}). No normal-map bake yet (flat-colour hard surface; a bake from the high version is a later option).
- `travel_drive` renamed `move`; `idle` and `destroyed` added.
"""
open(os.path.join(dst, "NOTES.md"), "w").write(notes)

note = (cfg.get("manifest_note") or
        f"Pipeline test pack from siege tank 436 ({st['overall_length_m']} m; {ver['triangles']} tris; strips spr-{sname})").format(
        tris=ver["triangles"], **{k: v for k, v in st.items() if isinstance(v, (int, float, str))})
row = [cfg.get("manifest_id") or "TBD", cfg["category"], cfg["game_id"], cfg["title"], cfg["priority"], cfg["status"],
       f"v{int(cfg['version']):02d}", repo_folder, note, today]
for path, rows in ((os.path.join(dst, "manifest_row.csv"), [C.MANIFEST_HEADER, row]),):
    with open(path, "w", newline="") as f: csv.writer(f, lineterminator="\n").writerows(rows)
# local mirror manifest: header + every row we have produced, keyed by id
mpath = os.path.join(drop, "_MANIFEST.csv")
if not cfg.get("manifest_id"):      # no confirmed game id -> draft row in the pack only, mirror manifest untouched
    mpath = None
rows = {}
if mpath and os.path.exists(mpath):
    for r in list(csv.reader(open(mpath)))[1:]:
        if r: rows[r[0]] = r
rows[row[0]] = row
if mpath:
    with open(mpath, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(C.MANIFEST_HEADER)
        for k in sorted(rows): w.writerow(rows[k])

# registry
rpath = os.path.join(ROOT, "registry.json")
reg = json.load(open(rpath)) if os.path.exists(rpath) else {"version": 1, "models": {}}
def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]
reg["models"][cfg["unit_key"]] = {
    "game_id": cfg["game_id"], "kind": cfg["category"], **({"footprint_tiles": cfg["footprint_tiles"]} if cfg.get("footprint_tiles") else {}), "pack": pack, "status": cfg["status"], "unit_class": cfg["unit_class"],
    "config": os.path.relpath(os.path.abspath(sys.argv[1]), ROOT),
    "paths": {"pack_dir": os.path.relpath(dst, ROOT), "glb": os.path.relpath(os.path.join(dst, f"{pack}.glb"), ROOT),
              "blend": os.path.relpath(os.path.join(dst, f"{pack}.blend"), ROOT),
              **({"sprite_strip": os.path.relpath(os.path.join(dst, "sprites", f"spr-{sname}.png"), ROOT),
                  "team_strip": os.path.relpath(os.path.join(dst, "sprites", f"spr-{sname}_team.png"), ROOT)} if SPR_ON else {}),
              **({"pose_sheet": os.path.relpath(os.path.join(dst, "preview_poses.png"), ROOT)} if os.path.exists(pose_sheet) else {}),
              **({"textures_dir": os.path.relpath(os.path.join(dst, "textures"), ROOT)} if ING else {}),
              "preview": os.path.relpath(os.path.join(dst, "preview.png"), ROOT),
              "contact_sheet": os.path.relpath(os.path.join(dst, "preview_8dir.png"), ROOT),
              "repo_folder": f"art-source/artist-drop/{repo_folder}"},
    "tris": ver["triangles"], "tris_source": st["tris_before"], "tri_budget": cfg["tri_budget"],
    "bones": len(st["bones"]), "bone_names": st["bones"],
    "actions": st["actions"],
    "dimensions_m": {"length": st["overall_length_m"], "width": st["overall_width_m"], "height": st["overall_height_m"],
                     "footprint_length": st["footprint_length_m"], "footprint_width": st["footprint_width_m"],
                     "game_length": cfg.get("game_length_m"), "barrel_len": cfg.get("barrel_len_m")},
    "sprites": SPR_ON,
    **({"sprite": {"class": cfg["sprite_class"], "fw": sp["fw"], "fh": sp["fh"], "ax": sp["ax"], "ay": sp["ay"],
               "px_per_m": sp["k_used_px_per_m"], "scale_vs_game": sp["scale_vs_game"],
               "pivot_forward_m": sp.get("pivot_forward_m", 0.0),
               "hull_origin_along_facing_m": sp.get("hull_origin_along_facing_m", 0.0)}} if SPR_ON else {}),
    **({"game_id_candidates": cfg["game_id_candidates"], "game_id_is_working_name": True} if cfg.get("game_id_is_working_name") else {}),
    **({"textures": {k: v[1] for k, v in ING["textures"].items()}, "scale_factor_from_source": ING["scale_factor"],
        "parts": {k: {"bone": v["bone"], "tris": v["tris"]} for k, v in ING["parts"].items()}} if ING else {}),
    "glb_bytes": ver["bytes"], "glb_sha256_16": sha(glb_src), "glb_checks_pass": ver["pass"],
    "updated": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
json.dump(reg, open(rpath, "w"), indent=2)
print("pack:", dst); print("manifest row:", ",".join(row)); print("registry:", rpath)
