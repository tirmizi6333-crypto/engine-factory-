"""
Blender-side chain for one unit (run headless):
  blender -b <source.blend> --python nopipe/blender_stage.py -- <unit_config.json> <workdir>
Steps: clean -> reduce -> standard actions -> sprite frames (+team mask) + preview -> GLB export.
Writes <workdir>/stage_stats.json for the system-Python tools.
Never saves over the source .blend; writes <workdir>/<pack>_clean.blend instead.
"""
import bpy, bmesh, sys, os, json, math, fnmatch
from math import radians, sin, cos, atan2, pi
from mathutils import Vector, Matrix, Euler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nopipe import conventions as C

argv = sys.argv[sys.argv.index("--") + 1:]
CFG = json.load(open(argv[0]))
WORK = os.path.abspath(argv[1])
os.makedirs(WORK, exist_ok=True)
PACK = C.pack_name(CFG["prefix"], CFG["game_id"], CFG["version"], CFG["status"])
STATS = {"pack": PACK, "unit_key": CFG["unit_key"]}
_ING = os.path.join(WORK, "source", "ingest_stats.json")
INGEST = json.load(open(_ING)) if os.path.exists(_ING) else None     # set by nopipe/glb_ingest.py (source.type = glb)
if INGEST: STATS["ingest"] = INGEST
scene = bpy.context.scene
RIG = bpy.data.objects[CFG["rig"]]


def log(*a):
    print("[nopipe]", *a, flush=True)


def unit_meshes():
    return [o for o in bpy.data.objects if o.type == 'MESH' and o.parent == RIG]


def tris_of(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    me = ob.evaluated_get(dg).to_mesh()
    me.calc_loop_triangles(); n = len(me.loop_triangles)
    ob.evaluated_get(dg).to_mesh_clear()
    return n


def total_tris():
    return sum(tris_of(o) for o in unit_meshes())


def world_bbox(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    lo = Vector((1e9,) * 3); hi = Vector((-1e9,) * 3)
    for o in objs:
        oe = o.evaluated_get(dg); me = oe.to_mesh()
        mw = oe.matrix_world
        for v in me.vertices:
            p = mw @ v.co
            lo = Vector(map(min, lo, p)); hi = Vector(map(max, hi, p))
        oe.to_mesh_clear()
    return [list(lo), list(hi)]


def reset_pose():
    for pb in RIG.pose.bones:
        pb.location = (0, 0, 0); pb.rotation_euler = (0, 0, 0); pb.scale = (1, 1, 1)
        pb.rotation_quaternion = (1, 0, 0, 0)


# ============================================================ 1. CLEAN
def step_clean():
    STATS["source_rig_offset"] = list(RIG.location)
    for an in CFG.get("showcase_actions", []):
        if an in bpy.data.actions:
            bpy.data.actions.remove(bpy.data.actions[an])
    if RIG.animation_data:
        RIG.animation_data.action = None
    for n in CFG.get("drop_objects", []):
        if n in bpy.data.objects:
            bpy.data.objects.remove(bpy.data.objects[n], do_unlink=True)
    for cn in CFG.get("drop_collections", []):
        col = bpy.data.collections.get(cn)
        if col:
            for o in list(col.objects):
                bpy.data.objects.remove(o, do_unlink=True)
            bpy.data.collections.remove(col)
    RIG.location = (0, 0, 0); RIG.rotation_euler = (0, 0, 0); RIG.scale = (1, 1, 1)
    reset_pose()
    scene.frame_start, scene.frame_end = 1, 48
    scene.frame_set(1)
    scene.render.fps = C.FPS
    scene.unit_settings.system = 'METRIC'; scene.unit_settings.scale_length = C.METRES_PER_BU
    # rename legacy actions to the standard set
    amap = dict(C.ACTION_ALIASES); amap.update(CFG.get("action_map", {}))
    for a in list(bpy.data.actions):
        if a.name in amap:
            a.name = amap[a.name]
    for a in bpy.data.actions:
        a.use_fake_user = True
    bpy.ops.outliner.orphans_purge(do_recursive=True)
    log("clean done; actions:", [a.name for a in bpy.data.actions])


# ============================================================ helpers: pose sampling
def travel_pose():
    """Travel pose = frame 1 of `rest_action` (default `move`: rest pose with gun at travel elevation).
    rest_action null / missing -> the armature rest pose (static buildings)."""
    ra = CFG.get("rest_action", "move")
    if ra and ra in bpy.data.actions:
        RIG.animation_data.action = bpy.data.actions[ra]
        scene.frame_set(1)
    else:
        if RIG.animation_data: RIG.animation_data.action = None
        reset_pose()
    bpy.context.view_layer.update()


def action_pose(name, frame):
    RIG.animation_data.action = bpy.data.actions[name]
    scene.frame_set(frame); bpy.context.view_layer.update()


# ============================================================ 2. REDUCE
def weight_for(name):
    for pat, w in CFG.get("decimate_weights", {}).items():
        if fnmatch.fnmatch(name, pat):
            return w
    return 1.0


def bake_mesh(ob):
    """Apply all modifiers into a fresh mesh datablock (keeps materials)."""
    dg = bpy.context.evaluated_depsgraph_get()
    new = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    old = ob.data
    ob.modifiers.clear()
    ob.data = new
    if old.users == 0:
        bpy.data.meshes.remove(old)


def step_reduce():
    RIG.animation_data.action = None; reset_pose(); bpy.context.view_layer.update()
    objs = unit_meshes()
    before = {o.name: tris_of(o) for o in objs}
    STATS["tris_before"] = sum(before.values())
    if CFG.get("skip_reduce"):          # already reduced (and baked) by the source stage
        if INGEST: STATS["tris_before"] = INGEST["tris_source"]
        STATS["tris_after_planar"] = STATS["tris_after"] = sum(before.values())
        STATS["decimate_ratio_base"] = None
        STATS["tris_per_object"] = {n: [INGEST["parts"][n]["tris_after_split"] if INGEST and n in INGEST["parts"] else v, v]
                                    for n, v in before.items()}
        log(f"reduce skipped (source stage did it): {STATS['tris_after']} tris")
        return
    keep = set(CFG.get("keep_full_res", []))
    # pass A: lossless-ish planar dissolve, material borders kept
    for o in objs:
        bake_mesh(o)
        bm = bmesh.new(); bm.from_mesh(o.data)
        bmesh.ops.dissolve_limit(bm, angle_limit=radians(1.0), verts=bm.verts, edges=bm.edges,
                                 delimit={'MATERIAL', 'NORMAL'})
        bm.to_mesh(o.data); bm.free()
    after_planar = sum(tris_of(o) for o in objs)
    target = CFG.get("tri_target", 7600)
    cand = [o for o in objs if o.name not in keep and tris_of(o) >= CFG.get("decimate_min_tris", 120)]
    fixed = sum(tris_of(o) for o in objs if o not in cand)
    mods = {}
    for o in cand:
        m = o.modifiers.new("nopipe_decimate", 'DECIMATE'); m.decimate_type = 'COLLAPSE'
        m.use_collapse_triangulate = True; mods[o.name] = m

    def at(r):
        for o in cand:
            mods[o.name].ratio = max(0.05, min(1.0, r * weight_for(o.name)))
        return fixed + sum(tris_of(o) for o in cand)

    r = 1.0
    if after_planar > target:
        lo, hi = 0.02, 1.0
        for _ in range(14):
            mid = (lo + hi) / 2
            if at(mid) > target: hi = mid
            else: lo = mid
        r = lo; at(r)
    for o in cand:
        bake_mesh(o)
    after = {o.name: tris_of(o) for o in objs}
    STATS["tris_after_planar"] = after_planar
    STATS["tris_after"] = sum(after.values())
    STATS["decimate_ratio_base"] = round(r, 4)
    STATS["tris_per_object"] = {n: [before[n], after[n]] for n in before}
    log(f"reduce: {STATS['tris_before']} -> planar {after_planar} -> {STATS['tris_after']} (r={r:.3f})")



# ============================================================ 2b. NORMALS (opt-in: "smooth_angle_deg")
def step_normals():
    """Hard-surface shading: smooth faces, edges sharper than smooth_angle_deg stay sharp (1-segment bevels at 45 deg shade
    smooth, 90 deg corners stay crisp), then a face-area weighted normal pass so big panels stay flat. Off unless configured."""
    ang = CFG.get("smooth_angle_deg")
    if not ang:
        return
    n_sharp = 0
    for o in unit_meshes():
        bm = bmesh.new(); bm.from_mesh(o.data)
        for e in bm.edges:
            e.smooth = not (len(e.link_faces) != 2 or e.calc_face_angle(0.0) > radians(ang))
            n_sharp += 0 if e.smooth else 1
        for f in bm.faces: f.smooth = True
        bm.to_mesh(o.data); bm.free()
        if CFG.get("weighted_normals", True):
            m = o.modifiers.new("nopipe_wn", 'WEIGHTED_NORMAL'); m.mode = 'FACE_AREA'; m.weight = 50; m.keep_sharp = True
            bake_mesh(o)
    STATS["normals"] = {"smooth_angle_deg": ang, "sharp_edges": n_sharp, "weighted": bool(CFG.get("weighted_normals", True))}
    log(f"normals: smooth by angle {ang} deg, {n_sharp} sharp edges, weighted={STATS['normals']['weighted']}")

# ============================================================ 3. ACTIONS
def key(pb, path, idx, frame, val):
    getattr(pb, path)[idx] = val
    pb.keyframe_insert(path, index=idx, frame=frame, group=pb.name)


def new_action(name):
    if name in bpy.data.actions:
        bpy.data.actions.remove(bpy.data.actions[name])
    a = bpy.data.actions.new(name); a.use_fake_user = True
    RIG.animation_data.action = a
    return a


def travel_values():
    """Read the travel pose from `move` frame 1 so new clips start from it."""
    travel_pose()
    vals = {pb.name: (tuple(pb.location), tuple(pb.rotation_euler)) for pb in RIG.pose.bones}
    return vals


def key_base(vals, f, bones):
    PB = RIG.pose.bones
    for bn in bones:
        if bn not in PB: continue
        loc, rot = vals[bn]
        for i in range(3):
            key(PB[bn], "location", i, f, loc[i]); key(PB[bn], "rotation_euler", i, f, rot[i])


def step_actions():
    PB = RIG.pose.bones
    vals = travel_values()
    body = CFG.get("body_bone", "hull")
    moving = [b for b in ("root", body, "turret", "gun_elevation", "barrel_recoil") if b in PB]
    made = []
    if "idle" not in bpy.data.actions or CFG.get("rebuild_idle"):
        a = new_action("idle")
        key_base(vals, 1, moving)
        # subtle: engine idle hum (2 cm bob) + slow turret scan +-2 deg, loops on 1..48
        z0 = vals[body][0][2]
        for f, dz in ((13, -0.012), (25, 0.0), (37, -0.012), (49, 0.0)):
            key(PB[body], "location", 2, f, z0 + dz)
        if "turret" in PB:
            for f, d in ((13, 2.0), (25, 0.0), (37, -2.0), (49, 0.0)):
                key(PB["turret"], "rotation_euler", 2, f, radians(d))
        key_base(vals, 49, [b for b in moving if b not in (body, "turret")])
        a.frame_range = (1, 48); a.use_frame_range = True; a.use_cyclic = True
        made.append("idle")
    if "destroyed" not in bpy.data.actions or CFG.get("rebuild_destroyed"):
        a = new_action("destroyed")
        key_base(vals, 1, moving)
        # 1.5 s: jolt, sink 0.35 m, list to one side, turret knocked askew, gun droops. Holds last frame.
        key(PB["root"], "location", 2, 4, 0.06)
        key(PB["root"], "location", 2, 30, -0.35)
        key(PB["root"], "rotation_euler", 0, 30, radians(3.0))
        key(PB["root"], "rotation_euler", 1, 30, radians(-7.0))
        if "turret" in PB: key(PB["turret"], "rotation_euler", 2, 24, radians(28.0))
        if "gun_elevation" in PB: key(PB["gun_elevation"], "rotation_euler", 0, 30, radians(-6.0))
        if "barrel_recoil" in PB: key(PB["barrel_recoil"], "location", 1, 8, -0.45)
        key_base({**vals}, 36, [])
        for bn, path, idx, v in (("root", "location", 2, -0.35), ("root", "rotation_euler", 0, radians(3)),
                                 ("root", "rotation_euler", 1, radians(-7))):
            key(PB[bn], path, idx, 36, v)
        a.frame_range = (1, 36); a.use_frame_range = True
        made.append("destroyed")
    RIG.animation_data.action = None; reset_pose()
    acts = {}
    for a in bpy.data.actions:
        acts[a.name] = [int(a.frame_range[0]), int(a.frame_range[1])]
    missing = [n for n in C.STANDARD_ACTIONS if n not in acts and n not in CFG.get("skip_actions", [])]
    extra = [n for n in acts if n not in C.STANDARD_ACTIONS]
    STATS["actions"] = {n: acts[n] for n in C.STANDARD_ACTIONS if n in acts}
    STATS["actions_added"] = made
    STATS["actions_missing"] = missing
    STATS["actions_nonstandard"] = extra
    log("actions:", STATS["actions"], "added", made, "missing", missing, "extra", extra)


# ============================================================ measurements
def step_measure():
    travel_pose()
    allb = world_bbox(unit_meshes())
    fp = world_bbox([bpy.data.objects[n] for n in CFG.get("footprint_objects", []) if n in bpy.data.objects])
    STATS["bbox_travel_blender"] = allb
    STATS["overall_length_m"] = round(allb[1][1] - allb[0][1], 3)
    STATS["overall_width_m"] = round(allb[1][0] - allb[0][0], 3)
    STATS["overall_height_m"] = round(allb[1][2] - allb[0][2], 3)
    STATS["footprint_blender"] = fp
    STATS["footprint_length_m"] = round(fp[1][1] - fp[0][1], 3)
    STATS["footprint_width_m"] = round(fp[1][0] - fp[0][0], 3)
    if "socket_muzzle" in RIG.pose.bones:
        STATS["socket_muzzle_travel"] = [round(v, 3) for v in (RIG.matrix_world @ RIG.pose.bones["socket_muzzle"].head)]
    STATS["sockets_travel"] = {b.name: [round(v, 3) for v in (RIG.matrix_world @ b.head)]
                               for b in RIG.pose.bones if b.name.startswith("socket_")}
    STATS["bones"] = [b.name for b in RIG.data.bones]
    log(f"travel length {STATS['overall_length_m']} m, footprint {STATS['footprint_length_m']} x {STATS['footprint_width_m']} m")


# ============================================================ 4. SPRITES
def cam_basis():
    e = Euler((radians(90 - C.ISO_ELEV_DEG), 0, radians(C.ISO_YAW_DEG)))
    M = e.to_matrix()
    right = M @ Vector((1, 0, 0)); up = M @ Vector((0, 1, 0)); fwd = M @ Vector((0, 0, -1))
    R = Vector((right.x, right.y, 0)).normalized()
    T = -Vector((fwd.x, fwd.y, 0)).normalized()     # toward viewer on the ground = screen down
    return e, right, up, fwd, R, T


def dir_yaw(i):
    """Rig Z rotation so the unit's nose (+Y) faces game direction i (0=E, clockwise)."""
    _, _, _, _, R, T = cam_basis()
    a = radians(45 * i)
    f = R * cos(a) + T * sin(a)
    return atan2(-f.x, f.y)


def resolved_pivot_forward(override=None):
    """Metres along the nose from the hull/GLB origin to the sprite pivot.
    `length_centre` = midpoint of the travel-pose overall AABB (gun included)."""
    raw = CFG.get("sprite_pivot_forward_m", 0.0) if override is None else override
    if raw == "length_centre":
        bb = STATS["bbox_travel_blender"]
        return (bb[0][1] + bb[1][1]) / 2.0
    return float(raw)


def place(i, offset=None):
    """Rotate the rig to direction i; slide it so a point `offset` m ahead of the
    hull origin (along the unit's nose) sits on the sprite pivot (world origin / ax,ay)."""
    off = resolved_pivot_forward() if offset is None else resolved_pivot_forward(offset)
    th = dir_yaw(i)
    rot = CFG.get("sprite_rotate", "rig")
    if rot.startswith("bone:"):         # static building: plinth stays put, only the yaw bone turns
        RIG.rotation_euler = (0, 0, 0); RIG.location = (0, 0, 0)
        RIG.pose.bones[rot[5:]].rotation_euler[2] = th
        bpy.context.view_layer.update()
        return
    RIG.rotation_euler = (0, 0, th)
    f = Vector((-sin(th), cos(th), 0))
    RIG.location = -f * off
    bpy.context.view_layer.update()


def unplace():
    rot = CFG.get("sprite_rotate", "rig")
    if rot.startswith("bone:"): RIG.pose.bones[rot[5:]].rotation_euler[2] = 0.0
    RIG.rotation_euler = (0, 0, 0); RIG.location = (0, 0, 0); bpy.context.view_layer.update()


def sprite_verts(skip):
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in unit_meshes():
        if o.name in skip: continue
        oe = o.evaluated_get(dg); me = oe.to_mesh(); mw = oe.matrix_world
        pts += [mw @ v.co for v in me.vertices]
        oe.to_mesh_clear()
    return pts


def fit_k(spec, pose_fn, margin_px=1.0, offset=None):
    _, right, up, _, _, _ = cam_basis()
    fw, fh, ax, ay = spec["fw"], spec["fh"], spec["ax"], spec["ay"]
    k = 1e9; worst = None
    for i in range(8):
        pose_fn(); place(i, offset)
        for p in sprite_verts(set(CFG.get("sprite_clip_ok", []))):
            sx = p.dot(right); sy = -p.dot(up)
            for ext, avail in ((sx, (1 - ax) * fw), (-sx, ax * fw), (sy, (1 - ay) * fh), (-sy, ay * fh)):
                if ext > 1e-4:
                    kk = (avail - margin_px) / ext
                    if kk < k: k = kk; worst = C.DIR_NAMES[i]
    unplace()
    return k, worst


def setup_sprite_scene(spec, k, ss):
    r = scene.render
    r.engine = 'CYCLES'; scene.cycles.device = 'CPU'
    scene.cycles.samples = CFG.get("sprite_samples", 8)
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 3; scene.cycles.diffuse_bounces = 1; scene.cycles.glossy_bounces = 1
    r.resolution_x = spec["fw"] * ss; r.resolution_y = spec["fh"] * ss; r.resolution_percentage = 100
    r.film_transparent = True
    scene.view_settings.view_transform = 'Standard'; scene.view_settings.look = 'None'
    scene.view_settings.exposure = 0.15
    r.image_settings.file_format = 'PNG'; r.image_settings.color_mode = 'RGBA'
    # camera
    e, right, up, fwd, _, _ = cam_basis()
    cd = bpy.data.cameras.new("nopipe_cam"); cd.type = 'ORTHO'; cd.sensor_fit = 'HORIZONTAL'
    cd.ortho_scale = spec["fw"] / k; cd.clip_start = 0.1; cd.clip_end = 200
    cam = bpy.data.objects.new("nopipe_cam", cd); scene.collection.objects.link(cam); scene.camera = cam
    dx = (spec["ax"] - 0.5) * spec["fw"] / k; dy = (spec["ay"] - 0.5) * spec["fh"] / k
    target = -right * dx + up * dy        # so world origin lands on the (ax, ay) pivot
    cam.rotation_euler = e; cam.location = target - fwd * 60
    # lights fixed to the camera (unit rotates under them): key from upper-left, cool fill
    w = bpy.data.worlds.new("nopipe_world"); scene.world = w; w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.52, 0.58, 0.68, 1)
    w.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.6
    for nm, en, rot, col in (("nopipe_key", 4.2, (radians(40), 0, radians(C.ISO_YAW_DEG - 60)), (1, 0.97, 0.92)),
                             ("nopipe_fill", 0.8, (radians(60), 0, radians(C.ISO_YAW_DEG + 150)), (0.75, 0.82, 1.0))):
        ld = bpy.data.lights.new(nm, 'SUN'); ld.energy = en; ld.color = col; ld.angle = radians(4)
        lo = bpy.data.objects.new(nm, ld); scene.collection.objects.link(lo); lo.rotation_euler = rot
    return cam


def swap_team_materials():
    team = set(CFG.get("team_materials", []))
    white = bpy.data.materials.new("nopipe_team_white"); white.use_nodes = True
    b = white.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (1, 1, 1, 1); b.inputs["Roughness"].default_value = 0.6
    b.inputs["Metallic"].default_value = 0.0
    hold = bpy.data.materials.new("nopipe_holdout"); hold.use_nodes = True
    nt = hold.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); h = nt.nodes.new("ShaderNodeHoldout")
    nt.links.new(h.outputs[0], out.inputs["Surface"])
    tm = (INGEST or {}).get("team_mask")
    if tm:      # baked scan: one material; team regions come from a texture mask (white = team colour)
        mimg = bpy.data.images.get(os.path.splitext(os.path.basename(tm["path"]))[0])
        mix = bpy.data.materials.new("nopipe_team_masked"); mix.use_nodes = True; nt = mix.node_tree; nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial"); h = nt.nodes.new("ShaderNodeHoldout")
        d = nt.nodes.new("ShaderNodeBsdfPrincipled"); d.inputs["Base Color"].default_value = (1, 1, 1, 1)
        d.inputs["Roughness"].default_value = 0.6; d.inputs["Metallic"].default_value = 0.0
        tx = nt.nodes.new("ShaderNodeTexImage"); tx.image = mimg
        uv = nt.nodes.new("ShaderNodeUVMap"); uv.uv_map = "UVMap"; nt.links.new(uv.outputs[0], tx.inputs["Vector"])
        ms = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(tx.outputs["Color"], ms.inputs[0]); nt.links.new(h.outputs[0], ms.inputs[1]); nt.links.new(d.outputs[0], ms.inputs[2])
        nt.links.new(ms.outputs[0], out.inputs["Surface"])
        # normal map keeps the mask shading consistent with the colour strip
        src = unit_meshes()[0].material_slots[0].material
        for n in src.node_tree.nodes:
            if n.type == 'NORMAL_MAP':
                nm = nt.nodes.new("ShaderNodeNormalMap"); nm.uv_map = "UVMap"
                ti = [l.from_node for l in n.inputs["Color"].links][0]
                tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = ti.image
                nt.links.new(uv.outputs[0], tn.inputs["Vector"]); nt.links.new(tn.outputs["Color"], nm.inputs["Color"])
                nt.links.new(nm.outputs[0], d.inputs["Normal"])
    saved = []
    for o in unit_meshes():
        for i, slot in enumerate(o.material_slots):
            saved.append((o, i, slot.material))
            if tm: slot.material = mix
            else: slot.material = white if (slot.material and slot.material.name in team) else hold
    return saved


def restore_materials(saved):
    for o, i, m in saved:
        o.material_slots[i].material = m


def render_dirs(outdir, pose_fn, tag):
    os.makedirs(outdir, exist_ok=True)
    files = []
    for i in range(8):
        pose_fn(); place(i)
        fp = os.path.join(outdir, f"{tag}_{i}_{C.DIR_NAMES[i]}.png")
        scene.render.filepath = fp
        bpy.ops.render.render(write_still=True)
        files.append(fp)
    unplace()
    return files


def deployed_pose():
    a = bpy.data.actions["deploy"]
    action_pose("deploy", int(a.frame_range[1]))


def step_sprites():
    spec = C.sprite_spec(CFG)
    ss = CFG.get("sprite_supersample", 2)
    if CFG["sprite_class"].startswith("bldg_"):
        k_game = C.building_px_per_metre(CFG["sprite_class"][5:], CFG["game_footprint_tiles"], CFG.get("sprite_fill", 1.0))
    else:
        k_game = C.frame_px_per_metre(CFG["sprite_class"], CFG["game_length_m"], CFG.get("domain", "vehicle"))
    off = resolved_pivot_forward()
    k_fit, worst = fit_k(spec, travel_pose, offset=off)
    k = k_fit if CFG.get("sprite_scale") == "fit" else min(k_game, k_fit)
    k_hull, worst_hull = fit_k(spec, travel_pose, offset=0.0)
    # Per-dir pixel of the hull/GLB origin (for the contact sheet and the integrator note).
    # After place(i), world origin is the sprite pivot; the hull sits off metres to the rear.
    _, right, up, _, _, _ = cam_basis()
    hull_px = {}
    for i in range(8):
        th = dir_yaw(i)
        f = Vector((-sin(th), cos(th), 0))
        p = -f * off
        sx, sy = p.dot(right), -p.dot(up)
        hull_px[C.DIR_NAMES[i]] = [round(spec["ax"] * spec["fw"] + sx * k, 2),
                                   round(spec["ay"] * spec["fh"] + sy * k, 2)]
    STATS["sprite"] = {"class": CFG["sprite_class"], **{a: b for a, b in spec.items() if not a.startswith("_")},
                       "scale_mode": CFG.get("sprite_scale", "game_or_fit"), "k_game_px_per_m": round(k_game, 4),
                       "k_fit_px_per_m": round(k_fit, 4), "k_used_px_per_m": round(k, 4),
                       "limiting_dir": worst, "pivot_forward_m": round(off, 4),
                       "pivot_is": "centre of overall travel-pose length (gun included)",
                       "hull_origin_along_facing_m": round(-off, 4),
                       "compared_to_hull_pivot": {"k_fit": round(k_hull, 4),
                                                  "scale_vs_game": round(min(k_hull, k_game) / k_game, 4),
                                                  "limiting_dir": worst_hull},
                       "hull_origin_px": hull_px,
                       "scale_vs_game": round(k / k_game, 4),
                       "supersample": ss, "samples": CFG.get("sprite_samples", 8),
                       "ortho_scale_m": round(spec["fw"] / k, 4),
                       "camera": {"elev_deg": C.ISO_ELEV_DEG, "yaw_deg": C.ISO_YAW_DEG, "type": "ORTHO"},
                       "dir_order": C.DIR_NAMES}
    log(f"sprite scale: game {k_game:.3f} px/m, fit {k_fit:.3f} ({worst}), using {k:.3f}; pivot_forward_m={off:.3f}")
    cam = setup_sprite_scene({**spec, "fw": spec["fw"], "fh": spec["fh"]}, k, ss)
    # resolution is fw*ss x fh*ss but ortho scale stays fw/k metres -> k*ss px/m at render res
    fr = os.path.join(WORK, "frames")
    STATS["sprites_on"] = C.sprites_on(CFG)
    # colour frames: game strip when sprites are on, otherwise only the 8-direction preview sheet
    STATS["frames"] = {"color": render_dirs(os.path.join(fr, "color"), travel_pose, "travel")}
    if not STATS["sprites_on"]:
        log("sprites OFF (3D-only): rendered 8 colour preview frames only, no strips / team mask")
    if STATS["sprites_on"] and CFG.get("deployed_strip"):
        STATS["frames"]["color_deployed"] = render_dirs(os.path.join(fr, "color_deployed"), deployed_pose, "deployed")
    if STATS["sprites_on"]:
        saved = swap_team_materials()
        STATS["frames"]["team"] = render_dirs(os.path.join(fr, "team"), travel_pose, "team")
        if CFG.get("deployed_strip"):
            STATS["frames"]["team_deployed"] = render_dirs(os.path.join(fr, "team_deployed"), deployed_pose, "teamdep")
        restore_materials(saved)
    # preview.png: larger single iso view, still cheap (Cycles 8 samples)
    r = scene.render
    r.resolution_x, r.resolution_y = 640, 400
    cam.data.ortho_scale = CFG.get("preview_ortho_m") or max(STATS["overall_length_m"], 8) * 1.25
    e, right, up, fwd, _, _ = cam_basis()
    cam.location = Vector((0, 0, CFG.get("preview_target_z", 1.6))) - fwd * 60
    travel_pose(); RIG.rotation_euler = (0, 0, dir_yaw(1) + radians(-20)); bpy.context.view_layer.update()
    r.film_transparent = False
    pv = os.path.join(WORK, "preview_raw.png"); r.filepath = pv; r.image_settings.color_mode = 'RGB'
    bpy.ops.render.render(write_still=True)
    r.film_transparent = True; r.image_settings.color_mode = 'RGBA'
    RIG.rotation_euler = (0, 0, 0)
    STATS["preview_raw"] = pv
    for o in list(scene.collection.objects):
        if o.name.startswith("nopipe_"):
            bpy.data.objects.remove(o, do_unlink=True)


# ============================================================ 5. GLB EXPORT
def flatten_materials():
    if CFG.get("keep_textures"):        # baked textures: keep the PBR links, only enforce the 2K cap
        for img in bpy.data.images:
            if img.size[0] > C.MAX_TEXTURE or img.size[1] > C.MAX_TEXTURE:
                s = C.MAX_TEXTURE / max(img.size); img.scale(int(img.size[0] * s), int(img.size[1] * s))
        return
    for m in bpy.data.materials:
        if not m.use_nodes or "Principled BSDF" not in m.node_tree.nodes: continue
        b = m.node_tree.nodes["Principled BSDF"]
        for inp in ("Base Color", "Roughness", "Metallic", "Normal"):
            for lk in list(b.inputs[inp].links):
                m.node_tree.links.remove(lk)
        if "flat" in m:
            b.inputs["Base Color"].default_value = (*m["flat"], 1)
        if m.name.startswith("paint_"):
            b.inputs["Metallic"].default_value = 0.0; b.inputs["Roughness"].default_value = 0.45
    for mn, pbr in CFG.get("material_pbr", {}).items():       # per-material roughness / metallic overrides (after the paint_* defaults)
        m = bpy.data.materials.get(mn)
        if m and m.use_nodes and "Principled BSDF" in m.node_tree.nodes:
            b = m.node_tree.nodes["Principled BSDF"]
            if "rough" in pbr: b.inputs["Roughness"].default_value = pbr["rough"]
            if "metal" in pbr: b.inputs["Metallic"].default_value = pbr["metal"]
    for img in bpy.data.images:
        if img.size[0] > C.MAX_TEXTURE or img.size[1] > C.MAX_TEXTURE:
            s = C.MAX_TEXTURE / max(img.size)
            img.scale(int(img.size[0] * s), int(img.size[1] * s))


def flip_to_plus_z_forward():
    """Blender +Y fwd -> -Y fwd (rotate rig 180 deg about Z, applied), so export_yup gives glTF +Z forward."""
    RIG.animation_data.action = None; reset_pose(); bpy.context.view_layer.update()
    before = world_bbox([bpy.data.objects[CFG["footprint_objects"][0]]])
    bpy.ops.object.select_all(action='DESELECT')
    RIG.select_set(True); bpy.context.view_layer.objects.active = RIG
    RIG.rotation_euler = (0, 0, pi); bpy.context.view_layer.update()
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    bpy.context.view_layer.update()
    after = world_bbox([bpy.data.objects[CFG["footprint_objects"][0]]])
    STATS["flip_check"] = {"before": before, "after": after}
    log("flip hull bbox before", before, "after", after)


def step_export():
    # save clean authoring file first (Blender +Y forward, decimated, standard actions)
    RIG.animation_data.action = None; reset_pose()
    clean = os.path.join(WORK, f"{PACK}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=clean, compress=True, copy=True)
    STATS["clean_blend"] = clean
    flatten_materials()
    flip_to_plus_z_forward()
    bpy.ops.object.select_all(action='DESELECT')
    for o in unit_meshes(): o.select_set(True)
    RIG.select_set(True); bpy.context.view_layer.objects.active = RIG
    RIG.animation_data.action = None
    glb = os.path.join(WORK, f"{PACK}.glb")
    # THE one glTF preset for every New Order model:
    bpy.ops.export_scene.gltf(
        filepath=glb, export_format='GLB', use_selection=True,
        export_yup=True, export_apply=True,
        export_animations=True, export_animation_mode='ACTIONS',
        export_force_sampling=True, export_frame_step=1, export_def_bones=False,
        export_anim_single_armature=True, export_reset_pose_bones=True,
        export_optimize_animation_size=True,
        export_image_format='AUTO', export_texcoords=True, export_normals=True,
        export_materials='EXPORT', export_cameras=False, export_lights=False,
        export_extras=False)
    STATS["glb"] = glb
    STATS["glb_bytes"] = os.path.getsize(glb)
    log("exported", glb, STATS["glb_bytes"])


step_clean()
step_reduce()
step_normals()
step_actions()
step_measure()
step_sprites()
step_export()
STATS["verify_cfg"] = {"tri_budget": CFG.get("tri_budget", C.TRI_BUDGET["vehicle"]),
                       "expected_actions": [a for a in C.STANDARD_ACTIONS if a not in CFG.get("skip_actions", [])],
                       "checks_off": [k for k, v in CFG.get("glb_checks", {}).items() if v is False]}
json.dump(STATS, open(os.path.join(WORK, "stage_stats.json"), "w"), indent=2)
log("stage done")
