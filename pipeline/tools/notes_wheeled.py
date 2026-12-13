"""NOTES.md for wheeled launchers (unit_class = wheeled_launcher), e.g. cruiseTel."""
import json, os


def notes_wheeled(cfg, st, ver, pack, today):
    vt_path = os.path.join(os.path.dirname(st["glb"]), "verify_tel.json")
    vt = json.load(open(vt_path)) if os.path.exists(vt_path) else {}
    cl, gl = vt.get("clearance", {}), vt.get("glb", {})
    acts = st["actions"]; L = st["overall_length_m"]
    scale = round(cfg["game_length_m"] / L, 3)
    body_w = round(st["overall_width_m"] - 0.9, 2)
    pbr_rows = "\n".join(f"| §{k}§ | {v.get('rough')} | {v.get('metal')} |" for k, v in cfg.get("material_pbr", {}).items())
    spd = gl.get("wheel_surface_speed_m_s_glb_units", 0)
    act_desc = {
        "idle": "loop, engine hum: body bobs 1 cm",
        "move": "loop, wheels turn exactly 2 revolutions per loop (1.333 rev/s = %.2f m/s of GLB travel, %.2f m/s at the entry scale; game_data speed is 6.3); body bobs 2 cm" % (spd, spd * scale),
        "deploy": "jacks lower (pads touch Z=0 at f22), body lifts 10 cm and the wheels leave the ground, box erects to 86 deg (f34-87), doors open (f86-96). Ends fully deployed; the entry holds the last frame",
        "undeploy": "reverse: doors close, box lowers, body drops, jacks retract; ends at the travel pose",
        "fire": "starts and ends deployed: hot-launch kick, body dips 5 cm, box rocks back 0.9 deg, pads stay planted. No missile geometry leaves the tube: spawn the projectile at §socket_muzzle§ or §socket_msl_<i>§",
        "destroyed": "starts at the travel pose: jolt, sink 0.30 m, list 7 deg, launcher knocked half-up (24 deg), left door hanging, left front wheel kicked 18 deg, left jack half out; holds the last frame",
    }
    rows = "\n".join(f"| §{n}§ | {a[0]}-{a[1]} | {round((a[1] - a[0] + 1) / 24, 2)} s | {act_desc.get(n, '')} |" for n, a in acts.items())
    bones = ", ".join("§" + b + "§" for b in st["bones"])
    md = f"""# {pack}

- **game_id:** §{cfg['game_id']}§
- **Unit:** {cfg['title']} - {cfg['model_name']}
- **Class:** wheeled_launcher (8x8 transporter-erector-launcher with a 4-missile box). Must deploy to fire (game_data.json: mustDeploy).
- **Real size (GLB, 1 u = 1 m):** {L} m long x {st['overall_width_m']} m wide (incl. mirrors; body {body_w} m) x {st['overall_height_m']} m tall in the travel pose. Deployed muzzle height {gl.get('socket_muzzle_deployed_gltf', ['?', '?'])[1]} m.
- **Game size:** game_data.json UNITS.cruiseTel is {cfg['game_length_m']} x {cfg['game_width_m']} m. The GLB stays at real size; the factory entry carries **model.scale = {scale}** ({cfg['game_length_m']} m / {L} m), so the in-game length is {round(L * scale, 2)} m and the body width {round(body_w * scale, 2)} m (game says {cfg['game_width_m']} m; the length drives the footprint).
- **Origin / axes:** origin = ground centre of the footprint, +Z nose (cab), +Y up (GLB). The authoring .blend is +Y forward, Z up. Root node has identity rotation.
- **Budget:** {ver['triangles']} tris (budget {cfg['tri_budget']}, {st['tris_before']} before reduction), {len(st['bones'])} bones, GLB {ver['mb']} MB, no textures.
- **Status:** {cfg['status']}. Look not yet approved by Sami. Updated {today}.

## Files
- §{pack}.glb§ game model (6 clips, 24 fps); §{pack}.blend§ clean source (Blender +Y forward)
- §preview.png§ Cycles 8 spp, travel pose; §preview_poses.png§ Workbench pose sheet (rest, move, deploy mid, deployed, fire, destroyed); §preview_8dir.png§ 8 directions
- §verify_tel.json§ clearance + GLB round-trip results; §manifest_row.csv§

## Rig
Rigid bones, no skin weights; constraints and drivers are baked into the clips on export.
Bones: {bones}.

| Role | Bone | Notes |
|---|---|---|
| root | §root§ | ground centre, keyed only by §destroyed§ |
| body | §chassis§ | cab + frame; lifts 10 cm on the jacks; the wheels ride it |
| launcher elevation | §launcher_elevation§ | box hinge at the rear, pitch about X: 0 deg stowed, 86 deg erect (limit 88) |
| outriggers | §outrigger_L§, §outrigger_R§ | pure Z slide, 0 to -0.72 m; both jacks of a side share the bone |
| wheel spin | §wheels_L§, §wheels_R§ | controllers that drive §wheel_<side>_<i>§ (i = 0 front axle .. 3 rear) |
| steering | §ctrl_steer§ -> §knuckle_<side>_0/1§ | no clip uses it; limited to +-14 deg (axle 2 gets 55%) so tyres never touch the axle beams |
| doors | §door_L§, §door_R§ | hinged on the box, +-112 deg limit |
| rams | §ram_outer/mid/inner_<side>§, §ctrl_ram_anchor_*§ | 3-stage erector rams, DAMPED_TRACK constraints (baked) |
| missiles | §msl_0..3§ | ride the box; tubes 0,1 lower, 2,3 upper |
| sockets | §socket_muzzle§, §socket_msl_0..3§ | bone +Y = launch direction. Rest: forward (+Z). Deployed: up, 4 deg forward. §socket_muzzle§ = centre of the 4 tube mouths |

Socket positions (GLB axes): muzzle at rest §{gl.get('socket_muzzle_rest_gltf')}§, deployed §{gl.get('socket_muzzle_deployed_gltf')}§. The deployed muzzle is 5.9 m BEHIND the origin: the hinge is at the rear and the box stands up.

## Actions
| clip | frames | length | what |
|---|---|---|---|
{rows}

The exporter writes one closing frame after the last key. Loops (§idle§, §move§) end on a copy of their first pose, the same as the heavy tank.

## Materials (flat PBR, no textures)
Team material: **§paint_maroon§** (cab sides and front, box body, doors; roof, box top, rear third, hubs, jack housings and frame are neutral charcoal). Same idea as heavy's §paint_crimson§: EngineFactory replaces its albedo with the player colour.

| material | roughness | metallic |
|---|---|---|
{pbr_rows}
| §missile_grey§ / §missile_dark§ / §tube_interior§ | 0.45 / 0.5 / 0.8 | 0 / 0.3 / 0 |
| emissive | §lens_amber§ (marker lights), §lens_head§ (headlights) | |

Edge wear and dust from Leo's procedural shaders do not survive export (they are node-driven). No AO or normal bake yet. Shading is smooth-by-angle ({cfg.get('smooth_angle_deg')} deg) plus face-area weighted normals.

## Verification (tools/verify_tel.py -> verify_tel.json)
- Clearance: {cl.get('poses_sampled')} sampled poses (rest, move cycle, steering +-7/+-14 deg, deploy, undeploy, fire, destroyed, idle), BVH triangle overlap between all rigid parts. **Clip-free: {cl.get('clip_free')}**. {cl.get('designed_joint_pairs_at_rest')} pairs overlap by design (jacks in housings, rams in brackets, hinge pin, doors on the box, booster on missile); they are checked against an overlap budget instead.
- Ground: tyres bottom at Z = {cl.get('rest_tyre_bottom_z_min')} m, tops at {cl.get('rest_tyre_top_z_max')} m (bed rails start at 1.36, cab sill 1.34). Deployed: wheels 0.10 m off the ground, jack pads on Z = 0.
- Round trip (GLB re-imported): launch direction at rest {gl.get('launch_dir_rest_gltf')}, deployed {gl.get('launch_dir_deployed_gltf')} ({'ok' if gl.get('launch_up_when_deployed') else 'FAIL'}); front axles at +Z: {gl.get('front_axle_at_plus_z')}; undeploy returns to rest: {gl.get('undeploy_returns_to_rest')}; wheel surface speed {spd} m/s.
- GLB read-back (verify_glb.py): y-up with ground at 0, root identity, tris under budget, the six standard clips, under 100 MB. Muzzle-at-+Z and longest-end-forward are switched off for this class (see §glb_checks_note§ in units/cruise_tel.json).

## Changes from Leo's build (sources/cruise_tel/build_cruise_tel.py; Leo's folder is untouched)
- Tyres rebuilt: radius 0.65 m (was 0.68, touched the bed rails), about 370 tris each instead of 1,064. Cab sill raised 14 cm, axle beams and ram brackets trimmed, so no tyre touches the body, also when steered. 2.4 cm gap between the doors.
- Dropped: "410" number decals, missile wings/fins/intake, booster flames, FX, showcase, video, flight physics, ground plane, render code. Detail under 4.5 cm (seams, slats, wipers, latches) is not built.
- Rig renamed to the New Order scheme; steering helper is §ctrl_steer§. §travel_drive§ became §move§, §pack_up§ became §undeploy§, §fire_salvo§ was rewritten as §fire§, §idle§ and §destroyed§ added, the §steer§ clip removed.

## Known limits
- §destroyed§ starts from the travel pose; a unit killed while deployed will pop to it. Blend in the engine if that shows.
- The 4 missiles never leave the tubes in §fire§; the tubes look full after a shot.
- Missiles are simplified (no fins/wings); flat colours only until a bake is approved.
"""
    return md.replace("§", chr(96))
