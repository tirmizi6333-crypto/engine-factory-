"""Blender: static-defence GLB animation check (bone/clip survival after the +Z flip).
blender -b --python tools/check_glb_anims_static.py -- file.glb [socket_bone ...]"""
import bpy, sys, json
from mathutils import Vector
glb = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
arm.animation_data_create()
res = {"bones": sorted(b.name for b in arm.data.bones), "actions": {}}
def tipz(bn):
    return [round(v, 2) for v in (arm.matrix_world @ arm.pose.bones[bn].head)]
rest = {b: tipz(b) for b in ("turret", "gun_elevation", "socket_muzzle_L", "socket_muzzle_R") if b in arm.pose.bones}
res["rest_heads"] = rest
for act in sorted(bpy.data.actions, key=lambda a: a.name):
    arm.animation_data.action = act
    f0, f1 = (int(round(act.frame_range[0])), int(round(act.frame_range[1])))
    moved = {}
    for f in (f0, (f0 + f1) // 2, f1):
        bpy.context.scene.frame_set(f); bpy.context.view_layer.update()
        moved[f] = {b: tipz(b) for b in rest if b.startswith("socket")}
    animated = sorted({fc.data_path.split('"')[1] for fc in act.fcurves if '"' in fc.data_path})
    res["actions"][act.name] = {"frames": [f0, f1], "bones_animated": animated, "muzzle_L_samples": {k: v["socket_muzzle_L"] for k, v in moved.items()}}
print("RESULT", json.dumps(res))
