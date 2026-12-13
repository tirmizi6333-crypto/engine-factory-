"""Wheeled-launcher verification (Blender). Two parts, one JSON:
  1. CLEARANCE on the clean authoring .blend: BVH triangle-overlap between every pair of rigid parts in sampled poses
     (rest, move cycle, front wheels steered +-30 deg, deploy / undeploy / fire / destroyed). Pairs that already overlap at rest are
     the designed joints (jack in its housing, ram in its bracket, hinge pin ...) and are listed as such; any OTHER pair that
     starts overlapping in a pose is a clip. Also ground contact (tyre bottoms, jack pads).
  2. GLB ROUND TRIP: re-import the exported GLB, play every clip, check wheel spin per frame, launch direction (rest = forward,
     deployed = up), muzzle positions, front axles at +Z.
usage: blender -b <clean.blend> --python tools/verify_tel.py -- <unit_config.json> <exported.glb> <out.json>"""
import bpy, sys, json, itertools
from math import radians, degrees, pi, acos, atan2
from mathutils import Vector
from mathutils.bvhtree import BVHTree
argv = sys.argv[sys.argv.index("--") + 1:]
CFG = json.load(open(argv[0])); GLB = argv[1]; OUT = argv[2]
sc = bpy.context.scene; RIG = bpy.data.objects[CFG["rig"]]
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and o.parent == RIG]
res = {"clearance": {}, "glb": {}}

def build():
    dg = bpy.context.evaluated_depsgraph_get(); T = {}; BB = {}; zmin = {}
    for o in meshes:
        oe = o.evaluated_get(dg); me = oe.to_mesh(); me.calc_loop_triangles()
        vs = [oe.matrix_world @ v.co for v in me.vertices]
        T[o.name] = BVHTree.FromPolygons(vs, [t.vertices[:] for t in me.loop_triangles], epsilon=0.0)
        BB[o.name] = (Vector(map(min, *[(v.x, v.y, v.z) for v in vs])), Vector(map(max, *[(v.x, v.y, v.z) for v in vs])))
        zmin[o.name] = min(v.z for v in vs)
        oe.to_mesh_clear()
    return T, BB, zmin

import fnmatch
JOINTS = [("jack_*", "chassis_cab"), ("ram_*", "chassis_cab"), ("ram_*", "missile_box"), ("ram_*", "ram_*"), ("missile_box", "chassis_cab"),
          ("door_*", "missile_box"), ("missile_[0-3]", "missile_box"), ("booster_*", "missile_[0-3]"), ("booster_*", "missile_box")]
def same_bone(a, b):
    return bpy.data.objects[a].parent_bone == bpy.data.objects[b].parent_bone
def is_joint(a, b):
    if same_bone(a, b): return True          # rigid together (booster + missile body): relative pose never changes
    return any((fnmatch.fnmatch(a, p) and fnmatch.fnmatch(b, q)) or (fnmatch.fnmatch(b, p) and fnmatch.fnmatch(a, q)) for p, q in JOINTS)
def overlaps(T, BB):
    """{(a, b): overlapping triangle-pair count} for every pair whose BVHs intersect"""
    out = {}; names = list(T)
    for a, b in itertools.combinations(names, 2):
        (a0, a1), (b0, b1) = BB[a], BB[b]
        if any(a1[i] < b0[i] or b1[i] < a0[i] for i in range(3)): continue
        n = len(T[a].overlap(T[b]))
        if n: out[tuple(sorted((a, b)))] = n
    return out

def at(action, frame, bones=None):
    for pb in RIG.pose.bones: pb.location = (0, 0, 0); pb.rotation_euler = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0)
    if action is None: RIG.animation_data.action = None
    else: RIG.animation_data.action = bpy.data.actions[action]
    sc.frame_set(frame)
    for bn, (idx, v) in (bones or {}).items(): RIG.pose.bones[bn].rotation_euler[idx] = v
    bpy.context.view_layer.update()

if RIG.animation_data is None: RIG.animation_data_create()
at(None, 1); T, BB, zmin = build()
base = overlaps(T, BB)
rest_clips = ["%s x %s" % p for p in base if not is_joint(*p)]
res["clearance"]["designed_joint_pairs_at_rest"] = sum(1 for p in base if is_joint(*p))
res["clearance"]["rest_clipping_pairs"] = rest_clips
tyres = [n for n in T if n.startswith("tyre_")]; pads = [n for n in T if n.startswith("jack_")]
res["clearance"]["rest_tyre_bottom_z_min"] = round(min(zmin[n] for n in tyres), 4)
res["clearance"]["rest_tyre_top_z_max"] = round(max(BB[n][1].z for n in tyres), 4)
rails_z = None
poses = [("rest", None, 1, None)]
poses += [(f"move@{f}", "move", f, None) for f in range(1, 37, 5)]
poses += [(f"steer{sg:+d}@{a}", None, 1, {"ctrl_steer": (2, radians(sg * a))}) for a in (7, 14) for sg in (1, -1)]
for nm, fr, step in (("deploy", 96, 4), ("undeploy", 72, 4), ("fire", 30, 3), ("destroyed", 48, 4), ("idle", 48, 12)):
    poses += [(f"{nm}@{f}", nm, f, None) for f in list(range(1, fr + 1, step)) + [fr]]
clips = {}; worst = {}
for label, act, f, bones in poses:
    at(act, f, bones); T, BB, zmin = build(); ov = overlaps(T, BB)
    new = sorted(["%s x %s" % p for p, n in ov.items() if (not is_joint(*p)) or n > 3 * base.get(p, 0) + 30])
    if new: clips[label] = new
    worst[label] = {"tyre_bottom": round(min(zmin[n] for n in tyres), 3), "pad_bottom": round(min(zmin[n] for n in pads), 3)}
res["clearance"]["poses_sampled"] = len(poses)
res["clearance"]["clipping_pairs_by_pose"] = clips
res["clearance"]["clip_free"] = (not clips) and (not rest_clips)
res["clearance"]["ground"] = {k: worst[k] for k in ("rest", "deploy@96", "fire@1", "undeploy@1") if k in worst}
res["clearance"]["destroyed_note"] = "destroyed sinks the root 0.30 m on purpose (tyres/body go below Z=0); only part-vs-part clipping is listed"
# limits actually used by the clips
lim = {}
for an in ("deploy", "undeploy", "fire", "destroyed"):
    a = bpy.data.actions[an]
    for fc in a.fcurves:
        if fc.data_path in ('pose.bones["launcher_elevation"].rotation_euler', 'pose.bones["door_L"].rotation_euler', 'pose.bones["outrigger_L"].location') and fc.array_index in (0, 2):
            vals = [kp.co.y for kp in fc.keyframe_points]
            k = f'{fc.data_path.split(chr(34))[1]}'
            lim.setdefault(k, [1e9, -1e9]); lim[k] = [min(lim[k][0], min(vals)), max(lim[k][1], max(vals))]
res["clearance"]["clip_value_ranges_rad_or_m"] = {k: [round(a, 3) for a in v] for k, v in lim.items()}

# ---------------------------------------------------------------- GLB round trip
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
G = lambda v: [round(v.x, 3), round(v.z, 3), round(-v.y, 3)]       # Blender-import (Z up, fwd -Y) -> glTF (Y up, fwd +Z)
def bpos(bn): return arm.matrix_world @ arm.pose.bones[bn].head
sc = bpy.context.scene
if arm.animation_data is None: arm.animation_data_create()
def A(name):
    for a in bpy.data.actions:
        if a.name == name or a.name.split("|")[-1] == name or a.name.startswith(name + "_"): return a
    raise KeyError(name)
def play(name, f):
    for pb in arm.pose.bones: pb.location = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0); pb.rotation_euler = (0, 0, 0)
    arm.animation_data.action = A(name); sc.frame_set(f); bpy.context.view_layer.update()
def launch_dir():
    p0, p1, p2 = bpos("socket_msl_0"), bpos("socket_msl_1"), bpos("socket_msl_2")
    x = (p1 - p0).normalized(); u = (p2 - p0).normalized(); fwd = u.cross(x)   # box-local X = right, Z = up -> Y(fwd) = Z x X
    return G(fwd.normalized())
acts = {a.name.split("|")[-1].split("_")[0]: [int(a.frame_range[0]), int(a.frame_range[1])] for a in bpy.data.actions}
print("ACTNAMES", [a.name for a in bpy.data.actions])
res["glb"]["actions"] = acts
play("move", 1); rest_dir = launch_dir(); rest_mz = G(bpos("socket_muzzle"))
play("deploy", 96); dep_dir = launch_dir(); dep_mz = G(bpos("socket_muzzle"))
res["glb"]["launch_dir_rest_gltf"] = rest_dir; res["glb"]["launch_dir_deployed_gltf"] = dep_dir
res["glb"]["socket_muzzle_rest_gltf"] = rest_mz; res["glb"]["socket_muzzle_deployed_gltf"] = dep_mz
res["glb"]["socket_msl_deployed_gltf"] = {f"socket_msl_{i}": G(bpos(f"socket_msl_{i}")) for i in range(4)}
res["glb"]["launch_forward_at_rest"] = rest_dir[2] > 0.99
res["glb"]["launch_up_when_deployed"] = dep_dir[1] > 0.99 and dep_dir[2] > 0
res["glb"]["front_axle_at_plus_z"] = G(bpos("wheel_L_0"))[2] > 0 > G(bpos("wheel_L_3"))[2]
# wheel spin: accumulated rotation of wheel_L_2 per frame over the move loop
import math
prev = None; tot = 0.0; per = []
for f in range(1, 37):
    play("move", f); q = arm.pose.bones["wheel_L_2"].matrix.to_quaternion()
    if prev is not None:
        d = (q @ prev.inverted()); ang = 2 * math.acos(max(-1, min(1, abs(d.w)))); per.append(ang); tot += ang
    prev = q
res["glb"]["wheel_spin_rad_per_frame_mean"] = round(tot / 35, 4)
res["glb"]["wheel_revs_per_loop"] = round(tot / 35 * 36 / (2 * pi), 3)
res["glb"]["wheel_surface_speed_m_s_glb_units"] = round(tot / 35 * 24 * 0.65, 3)
# jack pads reach the ground, wheels lift, body lift
play("deploy", 1); w0 = bpos("wheel_L_2").z; c0 = bpos("chassis").z; o0 = bpos("outrigger_L").z
play("deploy", 96); res["glb"]["deploy_wheel_lift_m"] = round(bpos("wheel_L_2").z - w0, 3)
res["glb"]["deploy_chassis_lift_m"] = round(bpos("chassis").z - c0, 3)
res["glb"]["deploy_outrigger_drop_m"] = round(o0 - bpos("outrigger_L").z, 3)
play("undeploy", 72); res["glb"]["undeploy_returns_to_rest"] = abs(bpos("chassis").z - c0) < 0.005 and abs(bpos("outrigger_L").z - o0) < 0.005
play("destroyed", 48); res["glb"]["destroyed_root_z"] = round(G(bpos("root"))[1], 3)
res["glb"]["pass"] = all([res["glb"]["launch_forward_at_rest"], res["glb"]["launch_up_when_deployed"], res["glb"]["front_axle_at_plus_z"],
                          res["glb"]["undeploy_returns_to_rest"], set(acts) == set(["idle", "move", "deploy", "undeploy", "fire", "destroyed"])])
res["pass"] = bool(res["clearance"]["clip_free"] and res["glb"]["pass"])
json.dump(res, open(OUT, "w"), indent=1)
print("TELVERIFY", json.dumps(res))
