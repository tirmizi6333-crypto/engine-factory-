"""Cheap Workbench rig-pose sheet (no Cycles).
  blender -b <clean_or_source.blend> --python tools/pose_sheet.py -- <unit_config.json> <out.png>
Panels: part split (flat colour per rigid part), rest, aimed up (+30 deg), turned 90 deg, stowed, destroyed end."""
import bpy, sys, os, json
from math import radians
from mathutils import Vector, Euler
argv = sys.argv[sys.argv.index("--") + 1:]
CFG = json.load(open(argv[0])); OUT = os.path.abspath(argv[1])
sc = bpy.context.scene; RIG = bpy.data.objects[CFG["rig"]]
parts = [o for o in bpy.data.objects if o.type == 'MESH' and o.parent == RIG]
PB = RIG.pose.bones
if RIG.animation_data: RIG.animation_data.action = None
sc.render.engine = 'BLENDER_WORKBENCH'
sh = sc.display.shading; sh.light = 'STUDIO'; sh.show_cavity = True; sh.cavity_type = 'WORLD'
sh.show_shadows = False; sh.background_type = 'WORLD'
sc.render.resolution_x, sc.render.resolution_y = 480, 400; sc.render.film_transparent = False
sc.view_settings.view_transform = 'Standard'
if not sc.world: sc.world = bpy.data.worlds.new("w")
sc.world.color = (0.18, 0.19, 0.21)
cd = bpy.data.cameras.new("ps_cam"); cd.type = 'ORTHO'
H = max(4.0, max(max(o.dimensions) for o in parts)) * 1.75; cd.ortho_scale = H
cam = bpy.data.objects.new("ps_cam", cd); sc.collection.objects.link(cam); sc.camera = cam
e = Euler((radians(60), 0, radians(45 + 180 - 20)))          # 30 deg above horizon, front-right 3/4 view
fwd = e.to_matrix() @ Vector((0, 0, -1)); cam.rotation_euler = e; cam.location = Vector((0, 0, 1.7)) - fwd * 40
COL = {"base": (0.55, 0.55, 0.6, 1), "turret": (0.95, 0.55, 0.15, 1), "gun": (0.2, 0.75, 0.35, 1), "radar": (0.25, 0.5, 1.0, 1)}
def pose(**kw):
    for pb in PB: pb.location = (0, 0, 0); pb.rotation_euler = (0, 0, 0)
    for bn, (path, idx, v) in kw.items():
        if bn in PB: getattr(PB[bn], path)[idx] = v
    bpy.context.view_layer.update()
def act(name, frame):
    RIG.animation_data.action = bpy.data.actions[name]; sc.frame_set(frame); bpy.context.view_layer.update()
panels = []
def shot(tag, label):
    fp = os.path.join(os.path.dirname(OUT), f"_ps_{tag}.png"); sc.render.filepath = fp
    bpy.ops.render.render(write_still=True); panels.append((fp, label))
for o in parts: o.color = COL.get(o.name, (0.8, 0.3, 0.8, 1))
sh.color_type = 'OBJECT'; pose(); shot("split", "parts: base / turret / gun / radar")
sh.color_type = 'TEXTURE'
pose(); shot("rest", "rest (as scanned, pods +30 deg)")
pose(gun_elevation=("rotation_euler", 0, radians(30))); shot("aim", "aimed up: gun_elevation +30")
pose(turret=("rotation_euler", 2, radians(90))); shot("turn", "turned: turret +90 (left)")
pose(gun_elevation=("rotation_euler", 0, radians(-18))); shot("stow", "stowed: gun_elevation -18 (deploy f1)")
pose(); act("destroyed", 40); shot("dead", "destroyed, last frame")
RIG.animation_data.action = None
json.dump(panels, open(OUT + '.panels.json', 'w'))
