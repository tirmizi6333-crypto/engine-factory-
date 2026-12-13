"""Blender: import a GLB and sample key poses to prove clips survived the +Z flip.
blender -b --python tools/check_glb_anims.py -- file.glb"""
import bpy, sys, json
from mathutils import Vector
glb = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
def wpos(obn):
    ob = bpy.data.objects[obn]; return [round(v, 2) for v in (ob.matrix_world @ Vector(ob.bound_box[0]).lerp(Vector(ob.bound_box[6]), 0.5))]
def bb(names):
    lo = Vector((1e9,)*3); hi = Vector((-1e9,)*3)
    for n in names:
        ob = bpy.data.objects[n]
        for c in ob.bound_box:
            p = ob.matrix_world @ Vector(c); lo = Vector(map(min, lo, p)); hi = Vector(map(max, hi, p))
    return [round(x, 2) for x in lo], [round(x, 2) for x in hi]
out = {}
for act in bpy.data.actions:
    arm.animation_data.action = act
    f0, f1 = int(act.frame_range[0]), int(act.frame_range[1])
    for f in (f0, (f0 + f1) // 2, f1):
        bpy.context.scene.frame_set(f)
        out[f"{act.name}@{f}"] = {"foot_R": wpos("foot_R"), "muzzle_brake": wpos("muzzle_brake"),
                                  "sensor_mast": wpos("sensor_mast"), "hull": wpos("hull")}
print("ANIMCHECK", json.dumps(out))
