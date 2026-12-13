"""Cheap Workbench rig-pose sheet for the wheeled launcher (no Cycles).
  blender -b <clean.blend> --python tools/pose_sheet_tel.py -- <unit_config.json> <out.png>
Panels: rest / stowed, move (wheels mid-spin), deploy mid-way, deployed, fire (kick peak), destroyed (last frame).
Clearance numbers are printed by tools/verify_tel.py, not here."""
import bpy, sys, os, json
from math import radians, cos, sin
from mathutils import Vector
argv = sys.argv[sys.argv.index("--") + 1:]
CFG = json.load(open(argv[0])); OUT = os.path.abspath(argv[1])
sc = bpy.context.scene; RIG = bpy.data.objects[CFG["rig"]]
if RIG.animation_data is None: RIG.animation_data_create()
sc.render.engine = 'BLENDER_WORKBENCH'
sh = sc.display.shading; sh.light = 'STUDIO'; sh.show_cavity = True; sh.cavity_type = 'WORLD'
sh.show_shadows = False; sh.background_type = 'WORLD'; sh.color_type = 'MATERIAL'
sc.render.resolution_x, sc.render.resolution_y = 560, 460; sc.render.film_transparent = False
sc.view_settings.view_transform = 'Standard'
if not sc.world: sc.world = bpy.data.worlds.new("w")
sc.world.color = (0.18, 0.19, 0.21)
# ground plane so lifted wheels / sunk body read against Z = 0
gm = bpy.data.meshes.new("ps_ground"); gm.from_pydata([(-14, -14, 0), (14, -14, 0), (14, 14, 0), (-14, 14, 0)], [], [(0, 1, 2, 3)])
g = bpy.data.objects.new("ps_ground", gm); sc.collection.objects.link(g)
gmat = bpy.data.materials.new("ps_ground_mat"); gmat.diffuse_color = (0.30, 0.28, 0.24, 1); gm.materials.append(gmat)
cd = bpy.data.cameras.new("ps_cam"); cd.type = 'ORTHO'; cd.ortho_scale = 21.0; cd.clip_end = 300
cam = bpy.data.objects.new("ps_cam", cd); sc.collection.objects.link(cam); sc.camera = cam
tgt = Vector((0, 0, 4.2)); d = Vector((0.55, 0.83, 0)).normalized()          # front-right 3/4 (nose = +Y, right = +X)
cam.location = tgt + 60 * (d * cos(radians(30)) + Vector((0, 0, sin(radians(30)))))
cam.rotation_euler = (tgt - cam.location).to_track_quat('-Z', 'Y').to_euler()
panels = []
def act(name, frame):
    RIG.animation_data.action = bpy.data.actions[name]; sc.frame_set(frame); bpy.context.view_layer.update()
def shot(tag, label, name=None, frame=1, ortho=16.0, tz=2.6):
    cd.ortho_scale = ortho; cam.location = Vector((0, 0, tz)) + 60 * (d * cos(radians(30)) + Vector((0, 0, sin(radians(30)))))
    cam.rotation_euler = (Vector((0, 0, tz)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    if name: act(name, frame)
    else:
        RIG.animation_data.action = None
        for pb in RIG.pose.bones: pb.location = (0, 0, 0); pb.rotation_euler = (0, 0, 0)
        bpy.context.view_layer.update()
    fp = os.path.join(os.path.dirname(OUT), f"_ps_{tag}.png"); sc.render.filepath = fp
    bpy.ops.render.render(write_still=True); panels.append((fp, label))
shot("rest", "rest = travel pose (stowed)")
shot("move", "move f10 (wheels spinning, body bob)", "move", 10)
shot("mid", "deploy f60 (jacks down, box rising)", "deploy", 60, 20.0, 4.0)
shot("dep", "deployed (deploy f96): 86 deg, doors open", "deploy", 96, 24.0, 5.2)
shot("fire", "fire f4 (launch kick)", "fire", 4, 24.0, 5.2)
shot("dead", "destroyed, last frame", "destroyed", 48)
RIG.animation_data.action = None
json.dump(panels, open(OUT + '.panels.json', 'w'))
