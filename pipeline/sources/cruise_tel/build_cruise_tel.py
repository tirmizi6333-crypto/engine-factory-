"""
New Order - Cruise launcher (poleshift id cruiseTel): 8x8 TEL "410", 4-missile box launcher.
Kai pipeline version of Leo's build_cruise_launcher.py (the original in /workspace/neworder-3d/cruise_launcher is untouched).
Blender 4.2 headless.  +Y forward, Z up, 1 unit = 1 m, origin = ground centre.  Run by pipeline/run_unit.sh (units/cruise_tel.json).

What changed from Leo's build (geometry code below is Leo's unless marked "Kai"):
  - game-ready budget: tyres rebuilt (no 1000-tri tread), number decals dropped, missiles simplified (wings, fins, intake and
    flame plumes are render-only and gone), render stage / flight physics / video / FX / showcase removed.
  - tyre radius 0.65 m so the wheel tops clear the bed rails by 6 cm (Leo's 0.68 m touched them, lugs clipped).
  - rig renamed to the New Order scheme: root / chassis / launcher_elevation / outrigger_L,R / wheels_L,R / wheel_<side>_<i> /
    socket_muzzle / socket_msl_<i> (wheeled_launcher template).  Wheels ride the chassis so jacking lifts them off the ground.
  - standard actions idle, move, deploy, undeploy, fire, destroyed (24 fps).  move = wheel spin synced to ground speed.
"""
import bpy, bmesh, math, os, sys, subprocess, random, shutil
from math import radians, sin, cos, pi, sqrt, exp
from mathutils import Vector, Matrix, Euler, Quaternion

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def has(f): return f in ARGS or "--all" in ARGS
def argval(name, default, n=1):
    if name in ARGS:
        i = ARGS.index(name)
        v = [int(x) for x in ARGS[i + 1:i + 1 + n]]
        return v[0] if n == 1 else v
    return default
try:
    OUT = os.path.dirname(os.path.abspath(__file__))
except NameError:
    OUT = os.getcwd()
SAMPLES = argval("--samples", 48)
VSAMPLES = argval("--vsamples", 6)
FRAMES = argval("--frames", None, 2)
STEP = argval("--step", 1)
random.seed(410)

# ----------------------------------------------------------------------------- dimensions
TYRE_R = 0.65                            # Kai: was 0.68 (tyre tops touched the bed rails at z 1.36)
AXLE_YS = [3.9, 1.5, -0.9, -3.3]
WHEEL_X = 1.30
CAB_Y0, CAB_Y1 = 3.85, 6.0
DECK_Z = 1.50
HINGE = Vector((0, -5.6, 1.55))          # box rear-bottom hinge
BOX_L, BOX_H, BOX_W = 8.0, 1.75, 2.8
ERECT = radians(86.0)
DOOR_OPEN = radians(105.0)
JACK_YS = [2.7, -4.6]
JACK_X = 1.55
JACK_FOOT_Z = 0.62                       # stowed pad bottom
LIFT = 0.10                              # chassis lift on jacks
RAM_X = 0.85
RAM_A = Vector((0, -0.3, 0.95))          # chassis pivot (x set per side)
RAM_B_LOCAL = Vector((0, 3.0, 0.0))      # on box underside, box-local (rel. hinge)
RAM_L = 2.3
TUBES = [(-0.65, 0.50), (0.65, 0.50), (-0.65, 1.22), (0.65, 1.22)]   # (x, z) box-local; fire order 0,1
MSL_TAIL_Y = 1.9                         # box-local y of missile tail joint
STEER_MAX = radians(30)

# ----------------------------------------------------------------------------- scene
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 24
COL = bpy.data.collections.new("CruiseLauncher"); scene.collection.children.link(COL)
ENV = bpy.data.collections.new("Stage"); scene.collection.children.link(ENV)
FXC = bpy.data.collections.new("FX"); scene.collection.children.link(FXC)

# ----------------------------------------------------------------------------- materials
def new_mat(name):
    m = bpy.data.materials.new(name); m.use_nodes = True; return m
def bsdf_of(m): return m.node_tree.nodes["Principled BSDF"]
def flat_mat(name, color, rough=0.5, metal=0.0, emit=None, estr=0.0, spec=0.5):
    m = new_mat(name); b = bsdf_of(m)
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Specular IOR Level"].default_value = spec
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = estr
    m.diffuse_color = (*color, 1); m["flat"] = list(color)
    return m

def worn_paint(name, color, rough=0.62, wear_col=(0.16, 0.15, 0.14)):
    """Matte paint + procedural edge wear (Cycles bevel-normal mask) + low dust."""
    m = flat_mat(name, color, rough)
    nt = m.node_tree; N = nt.nodes; L = nt.links; b = bsdf_of(m)
    bev = N.new("ShaderNodeBevel"); bev.samples = 8; bev.inputs["Radius"].default_value = 0.03
    geo = N.new("ShaderNodeNewGeometry")
    dot = N.new("ShaderNodeVectorMath"); dot.operation = 'DOT_PRODUCT'
    L.new(bev.outputs["Normal"], dot.inputs[0]); L.new(geo.outputs["Normal"], dot.inputs[1])
    edge = N.new("ShaderNodeMapRange"); edge.inputs["From Min"].default_value = 0.995; edge.inputs["From Max"].default_value = 0.90
    L.new(dot.outputs["Value"], edge.inputs["Value"])
    noise = N.new("ShaderNodeTexNoise"); noise.inputs["Scale"].default_value = 14; noise.inputs["Detail"].default_value = 6
    nmap = N.new("ShaderNodeMapRange"); nmap.inputs["From Min"].default_value = 0.42; nmap.inputs["From Max"].default_value = 0.62
    L.new(noise.outputs["Fac"], nmap.inputs["Value"])
    wear = N.new("ShaderNodeMath"); wear.operation = 'MULTIPLY'; wear.use_clamp = True
    L.new(edge.outputs["Result"], wear.inputs[0]); L.new(nmap.outputs["Result"], wear.inputs[1])
    sep = N.new("ShaderNodeSeparateXYZ"); L.new(geo.outputs["Position"], sep.inputs[0])
    dust = N.new("ShaderNodeMapRange")
    dust.inputs["From Min"].default_value = 0.3; dust.inputs["From Max"].default_value = 1.4
    dust.inputs["To Min"].default_value = 0.35; dust.inputs["To Max"].default_value = 0.0
    L.new(sep.outputs["Z"], dust.inputs["Value"])
    mix1 = N.new("ShaderNodeMix"); mix1.data_type = 'RGBA'; L.new(dust.outputs["Result"], mix1.inputs["Factor"])
    mix1.inputs["A"].default_value = (*color, 1); mix1.inputs["B"].default_value = (0.13, 0.11, 0.085, 1)
    mix2 = N.new("ShaderNodeMix"); mix2.data_type = 'RGBA'; L.new(wear.outputs["Value"], mix2.inputs["Factor"])
    L.new(mix1.outputs["Result"], mix2.inputs["A"]); mix2.inputs["B"].default_value = (*wear_col, 1)
    L.new(mix2.outputs["Result"], b.inputs["Base Color"])
    met = N.new("ShaderNodeMapRange"); met.inputs["To Max"].default_value = 0.8
    L.new(wear.outputs["Value"], met.inputs["Value"]); L.new(met.outputs["Result"], b.inputs["Metallic"])
    rgh = N.new("ShaderNodeMapRange"); rgh.inputs["To Min"].default_value = rough; rgh.inputs["To Max"].default_value = 0.35
    L.new(wear.outputs["Value"], rgh.inputs["Value"]); L.new(rgh.outputs["Result"], b.inputs["Roughness"])
    return m

M_MAROON = worn_paint("paint_maroon", (0.072, 0.0075, 0.011))
M_CHAR = worn_paint("paint_charcoal", (0.021, 0.021, 0.023), 0.7, (0.12, 0.12, 0.12))
M_DARK = flat_mat("dark_steel", (0.03, 0.03, 0.032), 0.55, 0.6)
M_STEEL = flat_mat("bright_steel", (0.35, 0.35, 0.36), 0.35, 0.9)
M_RUBBER = flat_mat("tyre_rubber", (0.016, 0.016, 0.016), 0.9, spec=0.2)
M_AMBER = flat_mat("lens_amber", (1.0, 0.38, 0.03), 0.2, 0.0, (1.0, 0.42, 0.04), 4.0)
M_GLASS = flat_mat("glass_tinted", (0.006, 0.008, 0.01), 0.04, 0.0, spec=0.8)
M_HEAD = flat_mat("lens_head", (0.7, 0.72, 0.7), 0.1, 0.0, (1, 0.95, 0.85), 0.5)
M_WHITE = flat_mat("decal_white", (0.82, 0.82, 0.80), 0.5)
M_MSL = worn_paint("missile_grey", (0.36, 0.37, 0.38), 0.45, (0.5, 0.5, 0.5))
M_MSL_D = flat_mat("missile_dark", (0.08, 0.08, 0.085), 0.5, 0.3)
M_TUBE = flat_mat("tube_interior", (0.01, 0.01, 0.01), 0.8)

def flame_mat(name):
    """Booster plume: bright yellow-white core -> orange falloff, transparent tail. Strength via driven Value node."""
    m = new_mat(name); N = m.node_tree.nodes; L = m.node_tree.links
    N.remove(N["Principled BSDF"])
    tc = N.new("ShaderNodeTexCoord")
    sep = N.new("ShaderNodeSeparateXYZ"); L.new(tc.outputs["Generated"], sep.inputs[0])
    # Generated Y runs 0 (tail end, -Y) .. 1 (nozzle). along = 1 at nozzle
    ramp = N.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.0; ramp.color_ramp.elements[0].color = (0.9, 0.18, 0.02, 1)
    ramp.color_ramp.elements[1].position = 1.0; ramp.color_ramp.elements[1].color = (1.0, 0.95, 0.75, 1)
    e = ramp.color_ramp.elements.new(0.6); e.color = (1.0, 0.6, 0.12, 1)
    L.new(sep.outputs["Y"], ramp.inputs["Fac"])
    strength = N.new("ShaderNodeValue"); strength.name = "Strength"
    em = N.new("ShaderNodeEmission"); L.new(ramp.outputs["Color"], em.inputs["Color"])
    mul = N.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'; mul.inputs[1].default_value = 60
    L.new(strength.outputs[0], mul.inputs[0]); L.new(mul.outputs[0], em.inputs["Strength"])
    tr = N.new("ShaderNodeBsdfTransparent")
    a = N.new("ShaderNodeMath"); a.operation = 'POWER'; a.inputs[1].default_value = 1.6
    L.new(sep.outputs["Y"], a.inputs[0])
    a2 = N.new("ShaderNodeMath"); a2.operation = 'MULTIPLY'; a2.use_clamp = True
    L.new(a.outputs[0], a2.inputs[0]); L.new(strength.outputs[0], a2.inputs[1])
    mx = N.new("ShaderNodeMixShader"); L.new(a2.outputs[0], mx.inputs[0])
    L.new(tr.outputs[0], mx.inputs[1]); L.new(em.outputs[0], mx.inputs[2])
    L.new(mx.outputs[0], N["Material Output"].inputs["Surface"])
    m.blend_method = 'BLEND'
    return m

def smoke_mat(name, color, dens, emis=25.0):
    """Volumetric puff. Object colour: R = fade (0-1), G = heat (flame-lit glow). Object coords give a
    noisy soft sphere, so overlapping puffs merge into one billowing column instead of solid blobs."""
    m = new_mat(name); N = m.node_tree.nodes; L = m.node_tree.links
    N.remove(N["Principled BSDF"])
    tc = N.new("ShaderNodeTexCoord"); oi = N.new("ShaderNodeObjectInfo")
    ln = N.new("ShaderNodeVectorMath"); ln.operation = 'LENGTH'; L.new(tc.outputs["Object"], ln.inputs[0])
    sc = N.new("ShaderNodeVectorMath"); sc.operation = 'SCALE'; sc.inputs["Scale"].default_value = 2.3
    L.new(tc.outputs["Object"], sc.inputs[0])
    off = N.new("ShaderNodeVectorMath"); off.operation = 'ADD'
    rnd = N.new("ShaderNodeMath"); rnd.operation = 'MULTIPLY'; rnd.inputs[1].default_value = 37.0
    L.new(oi.outputs["Random"], rnd.inputs[0]); L.new(sc.outputs[0], off.inputs[0]); L.new(rnd.outputs[0], off.inputs[1])
    nz = N.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 1.0; nz.inputs["Detail"].default_value = 4; nz.inputs["Roughness"].default_value = 0.6
    L.new(off.outputs[0], nz.inputs["Vector"])
    s1 = N.new("ShaderNodeMath"); s1.operation = 'SUBTRACT'; s1.inputs[0].default_value = 1.0
    L.new(ln.outputs["Value"], s1.inputs[1])
    s2 = N.new("ShaderNodeMath"); s2.operation = 'SUBTRACT'; s2.inputs[1].default_value = 0.5
    L.new(nz.outputs["Fac"], s2.inputs[0])
    s3 = N.new("ShaderNodeMath"); s3.operation = 'MULTIPLY_ADD'; s3.inputs[1].default_value = 2.0
    L.new(s2.outputs[0], s3.inputs[0]); L.new(s1.outputs[0], s3.inputs[2])
    shape = N.new("ShaderNodeMath"); shape.operation = 'MULTIPLY'; shape.use_clamp = True; shape.inputs[1].default_value = 2.2
    L.new(s3.outputs[0], shape.inputs[0])
    sepc = N.new("ShaderNodeSeparateColor"); L.new(oi.outputs["Color"], sepc.inputs[0])
    d1 = N.new("ShaderNodeMath"); d1.operation = 'MULTIPLY'; L.new(shape.outputs[0], d1.inputs[0]); L.new(sepc.outputs["Red"], d1.inputs[1])
    d2 = N.new("ShaderNodeMath"); d2.operation = 'MULTIPLY'; d2.inputs[1].default_value = dens; L.new(d1.outputs[0], d2.inputs[0])
    pv = N.new("ShaderNodeVolumePrincipled")
    pv.inputs["Color"].default_value = (*color, 1); pv.inputs["Anisotropy"].default_value = 0.3
    pv.inputs["Emission Color"].default_value = (1.0, 0.42, 0.08, 1)
    L.new(d2.outputs[0], pv.inputs["Density"])
    e1 = N.new("ShaderNodeMath"); e1.operation = 'MULTIPLY'; L.new(sepc.outputs["Green"], e1.inputs[0]); L.new(shape.outputs[0], e1.inputs[1])
    e2 = N.new("ShaderNodeMath"); e2.operation = 'MULTIPLY'; e2.inputs[1].default_value = emis; L.new(e1.outputs[0], e2.inputs[0])
    L.new(e2.outputs[0], pv.inputs["Emission Strength"])
    L.new(pv.outputs[0], N["Material Output"].inputs["Volume"])
    return m

M_SMOKE = smoke_mat("smoke_trail", (0.70, 0.70, 0.69), 2.6, 14.0)
M_DUST = smoke_mat("smoke_launch_dust", (0.42, 0.36, 0.29), 2.2, 8.0)
M_SUS = smoke_mat("smoke_turbofan_haze", (0.85, 0.85, 0.85), 1.2, 0.0)

# ----------------------------------------------------------------------------- bmesh helpers
def faces_of(verts): return list({f for v in verts for f in v.link_faces})
def set_mat(verts, idx):
    for f in faces_of(verts): f.material_index = idx
def box(bm, center, size, mat=0, rot=None):
    if min(size) < 0.045 and mat not in (3, 5):   # Kai: seams, slats, wipers, rails, latches (<4.5 cm) are invisible at game zoom; lights kept
        return []
    r = bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.LocRotScale(Vector(center), rot, Vector(size)))
    set_mat(r["verts"], mat); return r["verts"]
def cyl(bm, center, radius, depth, axis='X', segs=16, mat=0, r2=None):
    rot = {'X': Euler((0, radians(90), 0)).to_quaternion(), 'Y': Euler((radians(90), 0, 0)).to_quaternion(), 'Z': None}[axis]
    r = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=radius,
                              radius2=radius if r2 is None else r2, depth=depth,
                              matrix=Matrix.LocRotScale(Vector(center), rot, Vector((1, 1, 1))))
    set_mat(r["verts"], mat); return r["verts"]
def prism_x(bm, pts_yz, x0, x1, mat=0):
    a = [bm.verts.new((x0, y, z)) for (y, z) in pts_yz]; b = [bm.verts.new((x1, y, z)) for (y, z) in pts_yz]
    n = len(pts_yz); bm.faces.new(a[::-1]); bm.faces.new(b)
    for i in range(n):
        j = (i + 1) % n; bm.faces.new((a[i], a[j], b[j], b[i]))
    set_mat(a + b, mat); return a + b
def prism_y(bm, pts_xz, y0, y1, mat=0, caps=(True, True)):
    a = [bm.verts.new((x, y0, z)) for (x, z) in pts_xz]; b = [bm.verts.new((x, y1, z)) for (x, z) in pts_xz]
    n = len(pts_xz)
    if caps[0]: bm.faces.new(a)
    if caps[1]: bm.faces.new(b[::-1])
    for i in range(n):
        j = (i + 1) % n; bm.faces.new((a[j], a[i], b[i], b[j]))
    set_mat(a + b, mat); return a + b
def quad(bm, pts, mat):
    vs = [bm.verts.new(p) for p in pts]; f = bm.faces.new(vs); f.material_index = mat; return vs
def finish(bm, bevel=0.0, angle=30):
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if bevel > 0:
        edges = [e for e in bm.edges if e.is_manifold and e.calc_face_angle(0) > radians(angle)]
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=1, affect='EDGES', clamp_overlap=True, profile=0.5)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
def cut(bm, co, no):
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-5, plane_co=co, plane_no=no)
def make_obj(name, bm, mats, joint=(0, 0, 0), coll=None):
    joint = Vector(joint); bmesh.ops.translate(bm, verts=bm.verts, vec=-joint)
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    for m in mats: me.materials.append(m)
    for p in me.polygons: p.use_smooth = False
    ob = bpy.data.objects.new(name, me); (coll or COL).objects.link(ob); ob.location = joint
    return ob
def text_mesh(body, size):
    cu = bpy.data.curves.new("tmp_text", 'FONT'); cu.body = body; cu.size = size; cu.extrude = 0.004
    cu.align_x = 'CENTER'; cu.align_y = 'CENTER'
    tob = bpy.data.objects.new("tmp_text", cu); scene.collection.objects.link(tob)
    me = bpy.data.meshes.new_from_object(tob.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tob); bpy.data.curves.remove(cu); return me
def side_matrix(s, pos):
    R3 = Matrix(((0, 0, 1), (1, 0, 0), (0, 1, 0))) if s > 0 else Matrix(((0, 0, -1), (-1, 0, 0), (0, 1, 0)))
    return Matrix.Translation(pos) @ R3.to_4x4()

OBJ = {}   # name -> (object, bone)

# ============================================================================= CHASSIS + CAB (one rigid body)
# mats: 0 maroon, 1 charcoal, 2 dark steel, 3 amber, 4 glass, 5 headlight
CM = [M_MAROON, M_CHAR, M_DARK, M_AMBER, M_GLASS, M_HEAD]
bm = bmesh.new()
# --- ladder frame (charcoal)
for s in (-1, 1):
    box(bm, (s * 0.48, -0.1, 1.08), (0.24, 11.9, 0.42), 1)
box(bm, (0, -5.95, 1.0), (2.6, 0.12, 0.35), 1)                      # rear cross member / bumper
for y in AXLE_YS:
    box(bm, (0, y, TYRE_R), (1.7, 0.22, 0.2), 2)   # Kai: axle beam 2.0 -> 1.7 wide (steered tyres swing past its end)                      # axle beams
    for s in (-1, 1):
        box(bm, (s * 0.55, y, 1.02), (0.3, 0.5, 0.25), 2)             # suspension blocks
# --- bed side rails (leave the centre open for the erector rams)
for s in (-1, 1):
    x0, x1 = (1.0, 1.5) if s > 0 else (-1.5, -1.0)
    prism_x(bm, [(-5.98, 1.36), (CAB_Y0 - 0.05, 1.36), (CAB_Y0 - 0.05, DECK_Z), (-5.98, DECK_Z)], x0, x1, 1)
for y in (-4.4, -1.7, 1.0, 3.2):
    box(bm, (0, y, 1.48), (2.2, 0.25, 0.12), 1)                       # box cradles
# --- side lockers between wheels (maroon) + mudguards over wheels (charcoal) + amber marker row
spans = [(-5.95, -4.05), (-2.55, -1.65), (0.15, 0.75), (2.25, 3.15)]
for s in (-1, 1):
    for (y0, y1) in spans:
        prism_x(bm, [(y0, 0.78), (y1, 0.78), (y1, 1.36), (y0, 1.36)], s * 1.40 if s > 0 else -1.58, 1.58 if s > 0 else -1.40, 0)
        box(bm, (s * 1.585, (y0 + y1) / 2, 1.07), (0.012, (y1 - y0) - 0.12, 0.012), 2)  # locker seam
    for y in AXLE_YS:
        prism_x(bm, [(y - 0.85, 1.36), (y - 0.78, 1.47), (y + 0.78, 1.47), (y + 0.85, 1.36)],
                s * 1.0 if s > 0 else -1.6, 1.6 if s > 0 else -1.0, 1)
    for y in (-5.4, -4.6, -2.1, 0.45, 2.7):
        box(bm, (s * 1.59, y, 0.88), (0.03, 0.10, 0.06), 3)          # amber side markers
    # jack housings
    for y in JACK_YS:
        box(bm, (s * JACK_X, y, 1.08), (0.26, 0.32, 0.70), 1)
    # rear lights + hinge brackets
    box(bm, (s * 1.15, -6.02, 1.12), (0.25, 0.04, 0.12), 3)
    box(bm, (s * 1.2, HINGE.y - 0.05, HINGE.z - 0.05), (0.14, 0.45, 0.32), 1)
    # erector ram pivot brackets
    box(bm, (s * RAM_X, RAM_A.y, RAM_A.z - 0.12), (0.28, 0.3, 0.28), 2)   # Kai: 0.34 -> 0.28 wide, was 1 cm into the 3rd tyre
# --- CAB: forward-control armoured cab with chamfered corners
ch = 0.28
plan = [(-1.6, CAB_Y0), (1.6, CAB_Y0), (1.6, CAB_Y1 - ch), (1.6 - ch, CAB_Y1), (-1.6 + ch, CAB_Y1), (-1.6, CAB_Y1 - ch)]
def inset(pts, d):
    cx = sum(p[0] for p in pts) / len(pts); cy = sum(p[1] for p in pts) / len(pts)
    out = []
    for (x, y) in pts:
        nx = x - math.copysign(d, x - cx) if abs(x - cx) > 0.5 else x
        ny = y - math.copysign(d, y - cy) if abs(y - cy) > 0.5 else y
        out.append((nx, ny))
    return out
zA, zB, zC = 1.34, 2.98, 3.24   # Kai: cab sill 1.20 -> 1.34 so it clears the front tyre tops (1.30)
r0 = [bm.verts.new((x, y, zA)) for (x, y) in plan]
r1 = [bm.verts.new((x, y, zB)) for (x, y) in plan]
r2 = [bm.verts.new((x, y, zC)) for (x, y) in inset(plan, 0.26)]
bm.faces.new(r0[::-1]); bm.faces.new(r2)
for i in range(len(plan)):
    j = (i + 1) % len(plan)
    bm.faces.new((r0[i], r0[j], r1[j], r1[i])); bm.faces.new((r1[i], r1[j], r2[j], r2[i]))
set_mat(r0 + r1 + r2, 0)
# windshield: two big tinted panes split by a centre pillar, wipers
for s in (-1, 1):
    xa, xb = (0.07, 1.2) if s > 0 else (-1.2, -0.07)
    quad(bm, [(xa, CAB_Y1 + 0.006, 2.18), (xb, CAB_Y1 + 0.006, 2.18), (xb, CAB_Y1 + 0.006, 2.88), (xa, CAB_Y1 + 0.006, 2.88)], 4)
    box(bm, (s * 0.62, CAB_Y1 + 0.02, 2.22), (0.75, 0.02, 0.025), 2)      # wiper
    box(bm, (s * 0.25, CAB_Y1 + 0.02, 2.4), (0.025, 0.02, 0.45), 2, Euler((0, radians(-s * 35), 0)).to_quaternion())
    # side windows (doors) + door seams
    xs = s * 1.606
    quad(bm, [(xs, 4.75, 2.25), (xs, 5.55, 2.25), (xs, 5.55, 2.85), (xs, 4.75, 2.85)] if s > 0 else
             [(xs, 5.55, 2.25), (xs, 4.75, 2.25), (xs, 4.75, 2.85), (xs, 5.55, 2.85)], 4)
    for y in (4.62, 5.68):
        box(bm, (s * 1.605, y, 1.95), (0.012, 0.015, 1.5), 2)
    # mirrors on arms
    box(bm, (s * 1.82, 5.72, 2.75), (0.45, 0.05, 0.05), 2)
    box(bm, (s * 2.03, 5.72, 2.5), (0.06, 0.12, 0.42), 1)
    # steps
    box(bm, (s * 1.5, 5.2, 0.95), (0.3, 0.6, 0.05), 2)
    box(bm, (s * 1.5, 5.2, 0.62), (0.3, 0.6, 0.05), 2)
    # front marker lights / headlights on the bumper corners
    box(bm, (s * 1.38, CAB_Y1 + 0.17, 1.12), (0.22, 0.03, 0.09), 3)
    box(bm, (s * 1.05, CAB_Y1 + 0.17, 1.12), (0.22, 0.03, 0.12), 5)
    box(bm, (s * 0.7, CAB_Y1 + 0.2, 0.86), (0.14, 0.16, 0.12), 2)         # tow hooks
    box(bm, (s * 1.45, CAB_Y1 - 0.15, 3.1), (0.12, 0.08, 0.06), 3)        # roof marker
box(bm, (0, CAB_Y1 + 0.006, 2.53), (0.14, 0.02, 0.76), 1)                 # centre pillar
box(bm, (0, CAB_Y1 + 0.08, 1.0), (3.2, 0.16, 0.42), 1)                    # charcoal lower bumper
box(bm, (0, CAB_Y1 + 0.015, 1.62), (2.2, 0.03, 0.34), 2)                  # grille
for k in range(6):
    box(bm, (0, CAB_Y1 + 0.03, 1.5 + k * 0.05), (2.1, 0.02, 0.012), 1)
# grab rail on the right side of the cab
for (y, z) in ((4.3, 1.5), (4.3, 2.6)):
    box(bm, (1.66, y, z), (0.1, 0.03, 0.03), 2)
box(bm, (1.71, 4.3, 2.05), (0.03, 0.03, 1.14), 2)
# roof: hatches + panel lines (roof face becomes charcoal below)
box(bm, (-0.6, 4.75, zC + 0.04), (0.6, 0.6, 0.08), 1)
box(bm, (0.6, 4.75, zC + 0.04), (0.6, 0.6, 0.08), 1)
box(bm, (0, 5.5, zC + 0.07), (0.25, 0.25, 0.14), 2)                      # antenna base / sensor
for y in (4.3, 5.25):
    box(bm, (0, y, zC + 0.005), (2.6, 0.02, 0.01), 2)
# rear of cab: air filter / exhaust stack
box(bm, (1.25, CAB_Y0 - 0.2, 2.6), (0.35, 0.35, 0.9), 1)
cyl(bm, (-1.25, CAB_Y0 - 0.2, 2.9), 0.09, 1.0, 'Z', 10, 2)
finish(bm, 0.025)
# paint layout: roof (upward faces above cab wall) and everything low = charcoal
for f in bm.faces:
    if f.material_index == 0:
        c = f.calc_center_median(); n = f.normal
        if c.z > 2.9 and n.z > 0.5:
            f.material_index = 1
chassis = make_obj("chassis_cab", bm, CM, (0, 0, 0))
OBJ["chassis_cab"] = (chassis, "chassis")

# "410" on both cab doors
for side, s in ():   # Kai: "410" number decals dropped (912 tris); team identity = team material
    me = text_mesh("410", 0.42)
    bm = bmesh.new(); bm.from_mesh(me); bpy.data.meshes.remove(me)
    pos = Vector((s * 1.607, 5.15, 1.7))
    bm.transform(side_matrix(s, pos))
    ob = make_obj(f"decal_410_{side}", bm, [M_WHITE], pos)
    OBJ[ob.name] = (ob, "chassis")

# ============================================================================= WHEELS (8x8)
def tyre(name, c, side):
    """Kai: game tyre ~370 tris. Sidewall + tread band + 10 flush lugs (the lugs make the spin readable) + hub.
    Tread radius == TYRE_R, so the tyre bottoms exactly on Z=0 and its top clears the bed rails."""
    bm = bmesh.new(); x, y, z = c
    R = TYRE_R
    cyl(bm, (x, y, z), R - 0.06, 0.58, 'X', 20, 1)                       # sidewall
    cyl(bm, (x, y, z), R, 0.44, 'X', 20, 1)                              # tread band (vertex at the bottom = contact at Z 0)
    n = 10
    for k in range(n):
        a = 2 * pi * k / n
        q = Euler((a, 0, 0)).to_quaternion()
        ctr = Vector((x, y + cos(a) * (R - 0.02), z + sin(a) * (R - 0.02)))   # lug outer face = R
        box(bm, ctr, (0.40, 0.04, 0.20), 1, q)                           # outer face reaches R
    so = 1 if side == "R" else -1
    cyl(bm, (x + so * 0.24, y, z), 0.34, 0.12, 'X', 16, 0)               # hub centre (mat 0 = charcoal)
    cyl(bm, (x + so * 0.31, y, z), 0.12, 0.06, 'X', 10, 2)               # hub cap
    finish(bm)
    return make_obj(name, bm, [M_CHAR, M_RUBBER, M_DARK], c)

WHEELS = {}
for i, y in enumerate(AXLE_YS):
    for side, s in (("L", -1), ("R", 1)):
        c = (s * WHEEL_X, y, TYRE_R)
        ob = tyre(f"tyre_{i}_{side}", c, side)
        OBJ[ob.name] = (ob, f"wheel_{i}_{side}")
        WHEELS[f"wheel_{i}_{side}"] = (c, i, side)

# ============================================================================= JACKS
for j, y in enumerate(JACK_YS):
    for side, s in (("L", -1), ("R", 1)):
        top = Vector((s * JACK_X, y, 1.38))
        bm = bmesh.new()
        box(bm, (top.x, y, (JACK_FOOT_Z + 0.06 + 1.38) / 2), (0.16, 0.18, 1.38 - JACK_FOOT_Z - 0.06), 2)
        box(bm, (top.x, y, JACK_FOOT_Z + 0.03), (0.46, 0.46, 0.06), 1)
        box(bm, (top.x, y, JACK_FOOT_Z + 0.09), (0.26, 0.26, 0.06), 1)
        finish(bm, 0.01)
        ob = make_obj(f"jack_{j}_{side}", bm, [M_MAROON, M_CHAR, M_STEEL], top)
        OBJ[ob.name] = (ob, f"jack_{j}_{side}")

# ============================================================================= MISSILE BOX (rear hinge)
BM_ = [M_MAROON, M_CHAR, M_DARK, M_AMBER, M_TUBE]
H = HINGE
bm = bmesh.new()
sec = [(-1.3, 0.0), (1.3, 0.0), (1.4, 0.1), (1.4, 1.3), (0.95, BOX_H), (-0.95, BOX_H), (-1.4, 1.3), (-1.4, 0.1)]
sec_w = [(x, z + H.z) for (x, z) in sec]
prism_y(bm, sec_w, H.y, H.y + BOX_L, 0, caps=(True, False))         # open front end (doors close it)
# bulkhead with 4 launch-tube openings at y = 7.75
yb = H.y + 7.75
xs_ = [-1.4, -0.95, -0.35, 0.35, 0.95, 1.4]; zs_ = [0.0, 0.2, 0.8, 0.92, 1.52, 1.3]
zs_ = [0.0, 0.2, 0.8, 0.92, 1.52, BOX_H]
for i in range(5):
    for k in range(5):
        x0, x1 = xs_[i], xs_[i + 1]; z0, z1 = zs_[k], zs_[k + 1]
        hole = (i in (1, 3)) and (k in (1, 3))
        corner = (i in (0, 4)) and k == 4
        if hole or corner: continue
        quad(bm, [(x0, yb, z0 + H.z), (x1, yb, z0 + H.z), (x1, yb, z1 + H.z), (x0, yb, z1 + H.z)], 2)
for (tx, tz) in TUBES:   # tube liners (dark, open ended)
    c = Vector((tx, yb - 0.6, tz + H.z)); hs = 0.3
    for (a, b) in (((-hs, -hs), (hs, -hs)), ((hs, -hs), (hs, hs)), ((hs, hs), (-hs, hs)), ((-hs, hs), (-hs, -hs))):
        quad(bm, [(c.x + a[0], yb - 1.2, c.z + a[1]), (c.x + b[0], yb - 1.2, c.z + b[1]),
                  (c.x + b[0], yb, c.z + b[1]), (c.x + a[0], yb, c.z + a[1])], 4)
# top panel seams + latches, side marker lights, ram brackets, hinge lugs
for k in range(1, 6):
    y = H.y + k * 1.33
    box(bm, (0, y, H.z + BOX_H + 0.006), (1.9, 0.03, 0.012), 2)
    for s in (-1, 1):
        box(bm, (s * 0.7, y + 0.12, H.z + BOX_H + 0.02), (0.1, 0.12, 0.04), 2)
for s in (-1, 1):
    box(bm, (s * 0.0, H.y + 4.0, H.z + BOX_H + 0.006), (0.03, 7.6, 0.012), 2) if s > 0 else None
    for y in (1.0, 2.6, 4.2, 5.8, 7.2):
        box(bm, (s * 1.405, H.y + y, H.z + 0.85), (0.03, 0.1, 0.06), 3)
    box(bm, (s * RAM_X, H.y + RAM_B_LOCAL.y, H.z - 0.08), (0.3, 0.3, 0.16), 2)
    box(bm, (s * 1.2, H.y + 0.1, H.z - 0.02), (0.12, 0.3, 0.2), 2)
    for y in (2.0, 4.5, 6.8):
        box(bm, (s * 1.405, H.y + y, H.z + 0.45), (0.025, 0.6, 0.3), 1)   # side stowage panels
cyl(bm, H, 0.09, 2.6, 'X', 12, 2)                                         # hinge pin
finish(bm, 0.02)
# paint: rear third and the flat top panels charcoal, rest maroon
cut(bm, Vector((0, H.y + 2.7, 0)), Vector((0, 1, 0)))
for f in bm.faces:
    if f.material_index == 0:
        c = f.calc_center_median()
        if c.y < H.y + 2.7 or f.normal.z > 0.95:
            f.material_index = 1
boxobj = make_obj("missile_box", bm, BM_, H)
OBJ["missile_box"] = (boxobj, "box_erect")

# clamshell front doors, hinged on the outer vertical edges
for side, s in (("L", -1), ("R", 1)):
    hp = Vector((s * 1.4, H.y + BOX_L + 0.04, H.z + BOX_H / 2))
    bm = bmesh.new()
    poly = [(-1.4, 0.1), (-1.3, 0.0), (-0.012, 0.0), (-0.012, BOX_H), (-0.95, BOX_H), (-1.4, 1.3)]   # Kai: 2.4 cm centre gap so the doors never touch
    if s > 0: poly = [(-x, z) for (x, z) in reversed(poly)]
    prism_y(bm, [(x, z + H.z) for (x, z) in poly], H.y + BOX_L, H.y + BOX_L + 0.08, 0)
    box(bm, (s * 0.7, H.y + BOX_L + 0.09, H.z + BOX_H / 2), (0.5, 0.02, 0.05), 2)
    box(bm, (s * 1.38, H.y + BOX_L + 0.05, H.z + 0.4), (0.06, 0.12, 0.25), 2)
    box(bm, (s * 1.38, H.y + BOX_L + 0.05, H.z + 1.2), (0.06, 0.12, 0.25), 2)
    finish(bm, 0.015)
    ob = make_obj(f"door_{side}", bm, [M_MAROON, M_CHAR, M_DARK], hp)
    OBJ[ob.name] = (ob, f"door_{side}")

# ============================================================================= ERECTOR RAMS (3-stage telescopic)
RAMS = {}
for side, s in (("L", -1), ("R", 1)):
    A = Vector((s * RAM_X, RAM_A.y, RAM_A.z)); B = H + Vector((s * RAM_X, RAM_B_LOCAL.y, 0))
    RAMS[side] = (A, B)
    for stage, (rad, L_, mat, anchor) in enumerate(((0.12, RAM_L, 1, A), (0.095, RAM_L, 2, A), (0.07, RAM_L, 2, B))):
        bm = bmesh.new()
        if stage == 1:
            cyl(bm, anchor + Vector((0, 0, 0)), rad, L_, 'Y', 12, 0)
        else:
            cyl(bm, anchor + Vector((0, L_ / 2, 0)), rad, L_, 'Y', 12, 0)
            cyl(bm, anchor, rad + 0.04, 0.22, 'X', 10, 0)
        finish(bm)
        nm = ["ram_outer", "ram_mid", "ram_inner"][stage]
        ob = make_obj(f"{nm}_{side}", bm, [[M_CHAR, M_STEEL, M_STEEL][stage]], anchor)
        OBJ[ob.name] = (ob, f"{nm}_{side}")

# ============================================================================= MISSILES (4) with boosters, wings, fins, intake
def missile_parts(i):
    tx, tz = TUBES[i]
    tail = H + Vector((tx, MSL_TAIL_Y, tz))
    parts = {}
    bm = bmesh.new()
    cyl(bm, tail + Vector((0, 2.45, 0)), 0.26, 4.9, 'Y', 10, 0)
    cyl(bm, tail + Vector((0, 5.075, 0)), 0.26, 0.35, 'Y', 10, 0, r2=0.21)
    cyl(bm, tail + Vector((0, 5.375, 0)), 0.21, 0.25, 'Y', 10, 1, r2=0.10)
    cyl(bm, tail + Vector((0, 5.53, 0)), 0.10, 0.06, 'Y', 8, 1, r2=0.02)
    box(bm, tail + Vector((0, 2.6, 0.255)), (0.12, 1.3, 0.02), 1)          # wing slot
    cyl(bm, tail + Vector((0, 0.05, 0)), 0.2, 0.1, 'Y', 8, 1, r2=0.26)
    finish(bm)
    parts["body"] = make_obj(f"missile_{i}", bm, [M_MSL, M_MSL_D], tail)
    bm = bmesh.new()
    cyl(bm, tail + Vector((0, -0.37, 0)), 0.27, 0.74, 'Y', 10, 0)
    cyl(bm, tail + Vector((0, -0.8, 0)), 0.16, 0.14, 'Y', 8, 1, r2=0.24)
    for k in range(2):
        box(bm, tail + Vector((0, -0.2 - k * 0.35, 0)), (0.555, 0.04, 0.555), 1) if False else None
    finish(bm)
    parts["booster"] = make_obj(f"booster_{i}", bm, [M_MSL_D, M_DARK], tail)
    # Kai: wings / tail fins / air intake removed (render-only; the engine spawns the projectile at socket_msl_<i>)
    return tail, parts

MISSILES = {}
for i in range(4):
    tail, parts = missile_parts(i)
    MISSILES[i] = tail
    OBJ[parts["body"].name] = (parts["body"], f"msl_{i}")
    OBJ[parts["booster"].name] = (parts["booster"], f"bst_{i}")


# ============================================================================= KAI: ARMATURE (New Order wheeled_launcher scheme)
import re

def remap_bone(bn):
    """Leo's bone names -> New Order scheme (conventions.py)."""
    if bn == "box_erect": return "launcher_elevation"
    m = re.fullmatch(r"jack_(\d)_([LR])", bn)
    if m: return f"outrigger_{m.group(2)}"             # both jacks of a side share one pure-Z-translation bone
    m = re.fullmatch(r"bst_(\d)", bn)
    if m: return f"msl_{m.group(1)}"                    # booster rides with its missile
    m = re.fullmatch(r"wheel_(\d)_([LR])", bn)
    if m: return f"wheel_{m.group(2)}_{m.group(1)}"
    return bn
for _n, (_ob, _bn) in list(OBJ.items()):
    OBJ[_n] = (_ob, remap_bone(_bn))

arm_data = bpy.data.armatures.new("CruiseLauncherRig"); arm_data.display_type = 'STICK'
rig = bpy.data.objects.new("CruiseLauncher_Rig", arm_data); COL.objects.link(rig)
bpy.context.view_layer.objects.active = rig; rig.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
EB = arm_data.edit_bones
def bone(name, head, parent=None, length=0.35):
    b = EB.new(name); b.head = Vector(head); b.tail = Vector(head) + Vector((0, length, 0)); b.roll = 0
    if parent: b.parent = EB[parent]
    b.use_deform = False; return b
bone("root", (0, 0, 0), None, 1.0)
bone("chassis", (0, 0, 1.0), "root")
bone("launcher_elevation", HINGE, "chassis")            # box hinge: pitch about X, 0 deg = stowed, 86 deg = erect
for side, s in (("L", -1), ("R", 1)):
    bone(f"door_{side}", (s * 1.4, HINGE.y + BOX_L + 0.04, HINGE.z + BOX_H / 2), "launcher_elevation", 0.25)
    A, B = RAMS[side]
    bone(f"ctrl_ram_anchor_A_{side}", A, "chassis", 0.15)
    bone(f"ctrl_ram_anchor_B_{side}", B, "launcher_elevation", 0.15)
    bone(f"ram_outer_{side}", A, "chassis", 0.3)
    bone(f"ram_mid_{side}", A, "chassis", 0.3)
    bone(f"ram_inner_{side}", B, "launcher_elevation", 0.3)
    bone(f"outrigger_{side}", (s * JACK_X, sum(JACK_YS) / 2, 1.38), "chassis", 0.25)   # stabiliser jacks, Z slide only
bone("wheels_L", (-WHEEL_X, 0, 2.2), "root", 0.8)        # spin controllers (drive every wheel of a side, baked on export)
bone("wheels_R", (WHEEL_X, 0, 2.2), "root", 0.8)
bone("ctrl_steer", (0, 5.0, 2.2), "root", 0.8)
for bn, (c, i, side) in WHEELS.items():
    nb = f"wheel_{side}_{i}"
    if i < 2:
        bone(f"knuckle_{side}_{i}", c, "chassis", 0.3)
        bone(nb, c, f"knuckle_{side}_{i}", 0.25)
    else:
        bone(nb, c, "chassis", 0.25)
for i in range(4):
    tx, tz = TUBES[i]
    bone(f"msl_{i}", MISSILES[i], "launcher_elevation", 0.5)
    bone(f"socket_msl_{i}", H + Vector((tx, BOX_L - 0.02, tz)), "launcher_elevation", 0.25)   # tube mouth, bone +Y = launch direction
bone("socket_muzzle", H + Vector((0, BOX_L - 0.02, 0.86)), "launcher_elevation", 0.25)       # centre of the 4 tube mouths
bpy.ops.object.mode_set(mode='OBJECT')

for name, (ob, bn) in OBJ.items():
    mw = ob.matrix_world.copy()
    ob.parent = rig; ob.parent_type = 'BONE'; ob.parent_bone = bn
    b = arm_data.bones[bn]
    ob.matrix_parent_inverse = (rig.matrix_world @ b.matrix_local @ Matrix.Translation((0, b.length, 0))).inverted()
    ob.matrix_basis = mw

PB = rig.pose.bones
for pb in PB:
    pb.rotation_mode = 'XYZ'
    pb.lock_location = pb.lock_rotation = pb.lock_scale = (True, True, True)
def limit_rot(bn, x=(0, 0), y=(0, 0), z=(0, 0)):
    c = PB[bn].constraints.new('LIMIT_ROTATION'); c.owner_space = 'LOCAL'
    for ax, (lo, hi) in (("x", x), ("y", y), ("z", z)):
        if lo is None: continue
        setattr(c, f"use_limit_{ax}", True); setattr(c, f"min_{ax}", radians(lo)); setattr(c, f"max_{ax}", radians(hi))
def limit_loc(bn, x=(0, 0), y=(0, 0), z=(0, 0)):
    c = PB[bn].constraints.new('LIMIT_LOCATION'); c.owner_space = 'LOCAL'
    for ax, (lo, hi) in (("x", x), ("y", y), ("z", z)):
        setattr(c, f"use_min_{ax}", True); setattr(c, f"use_max_{ax}", True)
        setattr(c, f"min_{ax}", lo); setattr(c, f"max_{ax}", hi)

# documented motion limits (also enforced as constraints; verified against geometry in the clearance check)
PB["root"].lock_location = (False, False, False); PB["root"].lock_rotation = (False, False, False)
PB["chassis"].lock_rotation = (False, False, True); PB["chassis"].lock_location = (True, True, False)
limit_rot("chassis", x=(-3, 3), y=(-3, 3)); limit_loc("chassis", z=(-0.1, 0.2))
PB["launcher_elevation"].lock_rotation = (False, True, True); limit_rot("launcher_elevation", x=(0, 88))
for side, sg in (("L", 1), ("R", -1)):
    PB[f"door_{side}"].lock_rotation = (True, True, False)
    limit_rot(f"door_{side}", z=(0, 112) if sg > 0 else (-112, 0))
    PB[f"outrigger_{side}"].lock_location = (True, True, False); limit_loc(f"outrigger_{side}", z=(-0.85, 0))
    c = PB[f"ram_outer_{side}"].constraints.new('DAMPED_TRACK'); c.target = rig; c.subtarget = f"ctrl_ram_anchor_B_{side}"
    c = PB[f"ram_inner_{side}"].constraints.new('DAMPED_TRACK'); c.target = rig; c.subtarget = f"ctrl_ram_anchor_A_{side}"
    c = PB[f"ram_mid_{side}"].constraints.new('COPY_LOCATION'); c.target = rig; c.subtarget = f"ctrl_ram_anchor_B_{side}"; c.influence = 0.5
    c = PB[f"ram_mid_{side}"].constraints.new('DAMPED_TRACK'); c.target = rig; c.subtarget = f"ctrl_ram_anchor_B_{side}"
for sd in ("L", "R"):
    PB[f"wheels_{sd}"].lock_rotation = (False, True, True)
STEER_MAX_DEG = 14.0     # verified clip-free in tools/verify_tel.py (tyre inner face vs axle beam end)
PB["ctrl_steer"].lock_rotation = (True, True, False); limit_rot("ctrl_steer", z=(-STEER_MAX_DEG, STEER_MAX_DEG))
for bn, (c, i, side) in WHEELS.items():
    nb = f"wheel_{side}_{i}"
    PB[nb].lock_rotation = (False, True, True)
    if i < 2:
        PB[f"knuckle_{side}_{i}"].lock_rotation = (True, True, False); limit_rot(f"knuckle_{side}_{i}", z=(-STEER_MAX_DEG, STEER_MAX_DEG))
def add_driver(owner, path, index, var_path, expr):
    fc = owner.driver_add(path, index)
    d = fc.driver; d.type = 'SCRIPTED'
    v = d.variables.new(); v.name = "v"; v.type = 'SINGLE_PROP'
    v.targets[0].id_type = 'OBJECT'; v.targets[0].id = rig; v.targets[0].data_path = var_path
    d.expression = expr
for bn, (c, i, side) in WHEELS.items():
    add_driver(PB[f"wheel_{side}_{i}"], "rotation_euler", 0, f'pose.bones["wheels_{side}"].rotation_euler[0]', "v*1.0")
    if i < 2:
        add_driver(PB[f"knuckle_{side}_{i}"], "rotation_euler", 2, 'pose.bones["ctrl_steer"].rotation_euler[2]', "v*1.0" if i == 0 else "v*0.55")

# ============================================================================= KAI: ACTIONS (24 fps, every clip starts/ends on a full pose)
rig.animation_data_create()
CUR = {"act": None}
def new_action(name):
    a = bpy.data.actions.new(name); a.use_fake_user = True
    rig.animation_data.action = a; CUR["act"] = a; return a
def set_interp(fpath, idx, frame, interp):
    fc = CUR["act"].fcurves.find(fpath, index=idx)
    if fc:
        for kp in fc.keyframe_points:
            if abs(kp.co.x - frame) < 1e-3: kp.interpolation = interp
def K(bn, path, idx, frame, val, interp=None):
    pb = PB[bn]; getattr(pb, path)[idx] = val; pb.keyframe_insert(path, index=idx, frame=frame, group=bn)
    if interp: set_interp(f'pose.bones["{bn}"].{path}', idx, frame, interp)
def reset_pose():
    for pb in PB:
        pb.location = (0, 0, 0); pb.rotation_euler = (0, 0, 0); pb.scale = (1, 1, 1)

# channels every clip keys (so no clip inherits a stale pose): (bone, path, index)
CHAN = [("root", "location", 2), ("root", "rotation_euler", 0), ("root", "rotation_euler", 1),
        ("chassis", "location", 2), ("chassis", "rotation_euler", 0), ("chassis", "rotation_euler", 1),
        ("launcher_elevation", "rotation_euler", 0), ("door_L", "rotation_euler", 2), ("door_R", "rotation_euler", 2),
        ("outrigger_L", "location", 2), ("outrigger_R", "location", 2),
        ("wheels_L", "rotation_euler", 0), ("wheels_R", "rotation_euler", 0), ("ctrl_steer", "rotation_euler", 2)]
def pose_at(f, **over):
    """key every CHAN at frame f: zero (travel) except the overrides  {"bone.path.idx": value}"""
    for (bn, path, idx) in CHAN:
        key = f"{bn}.{path}.{idx}"
        K(bn, path, idx, f, over.get(key, 0.0), over.get("_interp"))
DEP = {"chassis.location.2": LIFT, "launcher_elevation.rotation_euler.0": ERECT,
       "door_L.rotation_euler.2": DOOR_OPEN, "door_R.rotation_euler.2": -DOOR_OPEN,
       "outrigger_L.location.2": -(JACK_FOOT_Z + LIFT), "outrigger_R.location.2": -(JACK_FOOT_Z + LIFT)}
def dep(**kw):
    d = dict(DEP); d.update({k.replace("__", "."): v for k, v in kw.items()}); return d
def jack_z(chassis_z):                 # pad stays on Z=0 whatever the chassis does
    return -(JACK_FOOT_Z + chassis_z)

ACTIONS = {}
def finish_action(name, end, cyclic=False):
    a = bpy.data.actions[name]; a.frame_range = (1, end); a.use_frame_range = True; a.use_cyclic = cyclic
    ACTIONS[name] = (1, end)

# --- idle: 48 f loop, engine hum
reset_pose(); a = new_action("idle")
for f, dz, rx in ((1, 0.0, 0.0), (13, -0.010, 0.0006), (25, 0.0, 0.0), (37, -0.010, -0.0006), (49, 0.0, 0.0)):
    pose_at(f, **{"chassis.location.2": dz, "chassis.rotation_euler.0": rx})
finish_action("idle", 48, True)

# --- move: 36 f loop = 1.5 s, wheels turn exactly 2 revolutions = 1.333 rev/s -> 1.333 * 2*pi*TYRE_R = 5.44 m/s of model travel
#     (x entry scale 1.16 = 6.3 m/s, game_data cruiseTel speed 6.3).  Suspension bobs twice per revolution pair.
reset_pose(); a = new_action("move")
for f, dz, rx in ((1, 0.0, 0.0), (10, -0.02, 0.0030), (19, 0.0, 0.0), (28, -0.02, -0.0030), (37, 0.0, 0.0)):
    pose_at(f, **{"chassis.location.2": dz, "chassis.rotation_euler.0": rx,
                  "wheels_L.rotation_euler.0": -4 * pi * (f - 1) / 36, "wheels_R.rotation_euler.0": -4 * pi * (f - 1) / 36, "_interp": "LINEAR" if False else None})
for sd in ("L", "R"):
    for f in (1, 10, 19, 28, 37):
        set_interp(f'pose.bones["wheels_{sd}"].rotation_euler', 0, f, 'LINEAR')
finish_action("move", 36, True)

# --- deploy: 96 f (4 s). jacks down, body lifts, box erects 86 deg, doors open. Starts at travel pose, ends at DEP.
reset_pose(); a = new_action("deploy")
pose_at(1)
for sd in ("L", "R"):
    K(f"outrigger_{sd}", "location", 2, 4, 0.0)
    K(f"outrigger_{sd}", "location", 2, 22, -JACK_FOOT_Z)           # pads touch the ground
    K(f"outrigger_{sd}", "location", 2, 34, -(JACK_FOOT_Z + LIFT))  # then push the body up
K("chassis", "location", 2, 22, 0.0); K("chassis", "location", 2, 30, LIFT * 1.12); K("chassis", "location", 2, 34, LIFT)
K("launcher_elevation", "rotation_euler", 0, 34, 0.0)
K("launcher_elevation", "rotation_euler", 0, 82, ERECT + radians(1.2)); K("launcher_elevation", "rotation_euler", 0, 87, ERECT)
K("chassis", "rotation_euler", 0, 34, 0.0); K("chassis", "rotation_euler", 0, 82, 0.0)
K("chassis", "rotation_euler", 0, 85, radians(-0.25)); K("chassis", "rotation_euler", 0, 90, 0.0)
K("door_L", "rotation_euler", 2, 86, 0.0); K("door_R", "rotation_euler", 2, 86, 0.0)
K("door_L", "rotation_euler", 2, 93, DOOR_OPEN + radians(4)); K("door_R", "rotation_euler", 2, 93, -DOOR_OPEN - radians(4))
pose_at(96, **dep())
finish_action("deploy", 96)

# --- undeploy: 72 f. doors close, box lowers, jacks retract. Starts at DEP, ends at the travel pose.
reset_pose(); a = new_action("undeploy")
pose_at(1, **dep())
K("door_L", "rotation_euler", 2, 2, DOOR_OPEN); K("door_R", "rotation_euler", 2, 2, -DOOR_OPEN)
K("door_L", "rotation_euler", 2, 12, 0.0); K("door_R", "rotation_euler", 2, 12, 0.0)
K("launcher_elevation", "rotation_euler", 0, 12, ERECT); K("launcher_elevation", "rotation_euler", 0, 50, 0.0)
K("chassis", "rotation_euler", 0, 50, 0.0); K("chassis", "rotation_euler", 0, 52, radians(0.3)); K("chassis", "rotation_euler", 0, 57, 0.0)
K("chassis", "location", 2, 54, LIFT); K("chassis", "location", 2, 63, -0.02); K("chassis", "location", 2, 68, 0.0)
for sd in ("L", "R"):
    K(f"outrigger_{sd}", "location", 2, 54, -(JACK_FOOT_Z + LIFT)); K(f"outrigger_{sd}", "location", 2, 71, 0.0)
pose_at(72)
finish_action("undeploy", 72)

# --- fire: 30 f, from the deployed pose (mustDeploy). Hot-launch kick: body dips, box rocks back, pads stay planted.
#     No missile geometry leaves the tube: the engine spawns the projectile at socket_muzzle / socket_msl_<i>.
reset_pose(); a = new_action("fire")
for f, dz, ang in ((1, LIFT, ERECT), (4, LIFT - 0.05, ERECT - radians(0.9)), (8, LIFT + 0.015, ERECT + radians(0.4)),
                   (13, LIFT - 0.010, ERECT - radians(0.2)), (20, LIFT, ERECT), (30, LIFT, ERECT)):
    pose_at(f, **dep(**{"chassis__location__2": dz, "launcher_elevation__rotation_euler__0": ang,
                        "outrigger_L__location__2": jack_z(dz), "outrigger_R__location__2": jack_z(dz)}))
finish_action("fire", 30)

# --- destroyed: 48 f, holds last frame. Jolt, sink 0.30 m, list 7 deg, launcher knocked half-up, one door hanging, wheel kicked out.
reset_pose(); a = new_action("destroyed")
pose_at(1)
pose_at(3, **{"root.location.2": 0.10, "launcher_elevation.rotation_euler.0": radians(3)})
pose_at(12, **{"root.location.2": -0.12, "root.rotation_euler.1": radians(-3.0), "launcher_elevation.rotation_euler.0": radians(10)})
DEAD = {"root.location.2": -0.30, "root.rotation_euler.0": radians(-3.0), "root.rotation_euler.1": radians(-7.0),
        "chassis.rotation_euler.1": radians(-1.5), "launcher_elevation.rotation_euler.0": radians(24),
        "door_L.rotation_euler.2": radians(70), "door_R.rotation_euler.2": radians(-28),
        "outrigger_L.location.2": -0.35, "ctrl_steer.rotation_euler.2": 0.0}
pose_at(36, **DEAD); pose_at(48, **DEAD)
K("knuckle_L_0", "rotation_euler", 2, 1, 0.0); K("knuckle_L_0", "rotation_euler", 2, 36, radians(18)); K("knuckle_L_0", "rotation_euler", 2, 48, radians(18))
finish_action("destroyed", 48)

rig.animation_data.action = None; reset_pose(); scene.frame_set(1)
for ob in bpy.data.objects:
    if ob.type == 'LIGHT': bpy.data.objects.remove(ob, do_unlink=True)
bpy.ops.object.mode_set(mode='OBJECT') if bpy.context.mode != 'OBJECT' else None

dg = bpy.context.evaluated_depsgraph_get(); TRIS = 0
for name, (ob, bn) in OBJ.items():
    me = ob.evaluated_get(dg).data; me.calc_loop_triangles(); TRIS += len(me.loop_triangles)
print(f"[tel] triangles (source): {TRIS}")
print(f"[tel] bones ({len(arm_data.bones)}): {[b.name for b in arm_data.bones]}")
print(f"[tel] actions: {ACTIONS}")
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "cruise_tel.blend"))
