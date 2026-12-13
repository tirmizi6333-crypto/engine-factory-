"""
New Order - Siege Tank ("436") procedural build script.
Blender 4.2 LTS.  +Y forward, Z up, 1 unit = 1 m, origin = ground centre.

Usage (from the folder containing this script):
  blender --background --python build_siege_tank.py                 # model, rig, actions -> .blend + .glb
  blender --background --python build_siege_tank.py -- --renders    # + iso stills + side sheet
  blender --background --python build_siege_tank.py -- --sprites    # + 8-dir sprite frames
  blender --background --python build_siege_tank.py -- --video      # + 1280x720 MP4 showcase
  blender --background --python build_siege_tank.py -- --all        # everything
Options: --samples N (Cycles samples for stills, default 48), --vsamples N (video, default 16)

Rig convention: every bone points +Y with zero roll, so bone-local axes == world axes at rest.
Vehicle LEFT = -X (driver's left when facing +Y).  Rest pose == TRAVEL pose.
"""
import bpy, bmesh, math, os, sys, subprocess
from math import radians, sin, cos, pi
from mathutils import Vector, Matrix, Euler

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def has(f): return f in ARGS or "--all" in ARGS
def argval(name, default):
    if name in ARGS:
        return int(ARGS[ARGS.index(name) + 1])
    return default
try:
    OUT = os.path.dirname(os.path.abspath(__file__))
except NameError:
    OUT = os.getcwd()
SAMPLES = argval("--samples", 48)
# --- Kai pipeline patch: barrel length (trunnion -> muzzle-brake joint) is a config value.
# Leo's original = 7.0 m (overall 13.7 m). poleshift `heavy` = 10.4 m overall -> ~4.65 m.
BARREL_LEN = float(os.environ.get("NO_BARREL_LEN", "7.0"))
BS = BARREL_LEN / 7.0   # scale for barrel section positions/lengths along +Y
VSAMPLES = argval("--vsamples", 16)

# ----------------------------------------------------------------------------- dimensions
WHEEL_R = 0.38
TRACK_T = 0.07
AXLE_Z = WHEEL_R + TRACK_T            # 0.45
WHEEL_YS = [-2.46 + i * 0.82 for i in range(7)]
SPROCKET = (-3.15, 0.62)               # rear drive sprocket (y,z)
IDLER = (3.12, 0.62)
SMALL_R = 0.285                        # sprocket / idler pitch radius = 0.75 * WHEEL_R (seamless loop)
TRACK_X = 1.45
TRACK_W = 0.58
LINKS_PER_REV = 8                      # track links passing per road-wheel revolution
LINK_PITCH = 2 * pi * WHEEL_R / LINKS_PER_REV
TURRET_RING = Vector((0, -0.5, 1.75))
TRUNNION = Vector((0, 1.12, 2.11))
HINGE_Z = 0.62
SPADE_X = 0.85
SPADE_Y = -3.62
STRUT_LEN = 1.20
MAST_BASE = Vector((-0.75, -2.7, 2.45))
MAST_TRAVEL = 1.8
HULL_PIVOT = Vector((0, 2.4, 0.5))
GUN_TRAVEL = radians(-1.5)
GUN_DEPLOY = radians(22.0)
HULL_DEPLOY_PITCH = radians(-0.6)      # negative X rotation = rear of hull lifts as spades bear load
HULL_DEPLOY_Z = -0.02

# ----------------------------------------------------------------------------- scene reset
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 24
scene.unit_settings.system = 'METRIC'
COL = bpy.data.collections.new("SiegeTank")
scene.collection.children.link(COL)
ENV = bpy.data.collections.new("Stage")
scene.collection.children.link(ENV)

# ----------------------------------------------------------------------------- materials
def new_mat(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    return m

def bsdf_of(m):
    return m.node_tree.nodes["Principled BSDF"]

def flat_mat(name, color, rough=0.5, metal=0.0, emit=None, estr=0.0):
    m = new_mat(name)
    b = bsdf_of(m)
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = estr
    m.diffuse_color = (*color, 1)
    m["flat"] = list(color)
    return m

def worn_paint(name, color, rough=0.42):
    """Satin paint with procedural edge wear (Cycles bevel-normal mask) and low dust."""
    m = flat_mat(name, color, rough)
    nt = m.node_tree; N = nt.nodes; L = nt.links
    b = bsdf_of(m)
    bev = N.new("ShaderNodeBevel"); bev.samples = 8; bev.inputs["Radius"].default_value = 0.03
    geo = N.new("ShaderNodeNewGeometry")
    dot = N.new("ShaderNodeVectorMath"); dot.operation = 'DOT_PRODUCT'
    L.new(bev.outputs["Normal"], dot.inputs[0]); L.new(geo.outputs["Normal"], dot.inputs[1])
    edge = N.new("ShaderNodeMapRange")
    edge.inputs["From Min"].default_value = 0.995; edge.inputs["From Max"].default_value = 0.90
    L.new(dot.outputs["Value"], edge.inputs["Value"])
    noise = N.new("ShaderNodeTexNoise"); noise.inputs["Scale"].default_value = 14; noise.inputs["Detail"].default_value = 6
    nmap = N.new("ShaderNodeMapRange"); nmap.inputs["From Min"].default_value = 0.42; nmap.inputs["From Max"].default_value = 0.62
    L.new(noise.outputs["Fac"], nmap.inputs["Value"])
    wear = N.new("ShaderNodeMath"); wear.operation = 'MULTIPLY'; wear.use_clamp = True
    L.new(edge.outputs["Result"], wear.inputs[0]); L.new(nmap.outputs["Result"], wear.inputs[1])
    # dust towards the ground
    sep = N.new("ShaderNodeSeparateXYZ"); L.new(geo.outputs["Position"], sep.inputs[0])
    dust = N.new("ShaderNodeMapRange")
    dust.inputs["From Min"].default_value = 0.4; dust.inputs["From Max"].default_value = 1.3
    dust.inputs["To Min"].default_value = 0.45; dust.inputs["To Max"].default_value = 0.0
    L.new(sep.outputs["Z"], dust.inputs["Value"])
    mix1 = N.new("ShaderNodeMix"); mix1.data_type = 'RGBA'
    L.new(dust.outputs["Result"], mix1.inputs["Factor"])
    mix1.inputs["A"].default_value = (*color, 1); mix1.inputs["B"].default_value = (0.20, 0.17, 0.13, 1)
    mix2 = N.new("ShaderNodeMix"); mix2.data_type = 'RGBA'
    L.new(wear.outputs["Value"], mix2.inputs["Factor"])
    L.new(mix1.outputs["Result"], mix2.inputs["A"]); mix2.inputs["B"].default_value = (0.32, 0.31, 0.29, 1)
    L.new(mix2.outputs["Result"], b.inputs["Base Color"])
    met = N.new("ShaderNodeMapRange"); met.inputs["To Min"].default_value = 0.0; met.inputs["To Max"].default_value = 0.85
    L.new(wear.outputs["Value"], met.inputs["Value"]); L.new(met.outputs["Result"], b.inputs["Metallic"])
    rgh = N.new("ShaderNodeMapRange"); rgh.inputs["To Min"].default_value = rough; rgh.inputs["To Max"].default_value = 0.3
    L.new(wear.outputs["Value"], rgh.inputs["Value"]); L.new(rgh.outputs["Result"], b.inputs["Roughness"])
    return m

M_GUN = worn_paint("paint_gunmetal", (0.052, 0.057, 0.064))
M_RED = worn_paint("paint_crimson", (0.21, 0.010, 0.016))
M_DARK = flat_mat("dark_steel", (0.035, 0.036, 0.038), 0.55, 0.6)
M_STEEL = flat_mat("wheel_steel", (0.26, 0.27, 0.28), 0.45, 0.7)
M_RUBBER = flat_mat("rubber", (0.022, 0.022, 0.022), 0.85)
M_AMBER = flat_mat("lens_amber", (1.0, 0.42, 0.04), 0.2, 0.0, (1.0, 0.45, 0.05), 3.0)
M_GLASS = flat_mat("lens_glass", (0.01, 0.015, 0.02), 0.05, 0.0)
M_WHITE = flat_mat("decal_white", (0.82, 0.82, 0.80), 0.5)
M_FLAG_W = flat_mat("flag_white", (0.85, 0.85, 0.85), 0.6)
M_FLAG_B = flat_mat("flag_blue", (0.0, 0.12, 0.55), 0.6)
M_FLAG_R = flat_mat("flag_red", (0.75, 0.02, 0.02), 0.6)
M_STAR = flat_mat("emblem_red", (0.8, 0.02, 0.02), 0.4)
M_WREATH = flat_mat("emblem_gold", (0.75, 0.55, 0.15), 0.35, 0.6)
M_BLUE = flat_mat("optic_blue", (0.05, 0.25, 1.0), 0.1, 0.0, (0.1, 0.45, 1.0), 0.0)

def track_mat(name):
    m = flat_mat(name, (0.05, 0.05, 0.052), 0.7, 0.5)
    nt = m.node_tree; N = nt.nodes; L = nt.links; b = bsdf_of(m)
    uv = N.new("ShaderNodeUVMap")
    sep = N.new("ShaderNodeSeparateXYZ"); L.new(uv.outputs["UV"], sep.inputs[0])
    scroll = N.new("ShaderNodeValue"); scroll.name = "Scroll"; scroll.label = "Scroll (driven)"
    add = N.new("ShaderNodeMath"); add.operation = 'ADD'
    L.new(sep.outputs["X"], add.inputs[0]); L.new(scroll.outputs[0], add.inputs[1])
    fr = N.new("ShaderNodeMath"); fr.operation = 'FRACT'; L.new(add.outputs[0], fr.inputs[0])
    gt = N.new("ShaderNodeMath"); gt.operation = 'GREATER_THAN'; gt.inputs[1].default_value = 0.62
    L.new(fr.outputs[0], gt.inputs[0])
    mix = N.new("ShaderNodeMix"); mix.data_type = 'RGBA'; L.new(gt.outputs[0], mix.inputs["Factor"])
    mix.inputs["A"].default_value = (0.045, 0.045, 0.047, 1); mix.inputs["B"].default_value = (0.16, 0.155, 0.15, 1)
    L.new(mix.outputs["Result"], b.inputs["Base Color"])
    bump = N.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.6; bump.inputs["Distance"].default_value = 0.02
    L.new(gt.outputs[0], bump.inputs["Height"]); L.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m

M_TRACK_L = track_mat("track_L")
M_TRACK_R = track_mat("track_R")

M_FLASH = new_mat("muzzle_flash")
_n = M_FLASH.node_tree.nodes; _l = M_FLASH.node_tree.links
_n.remove(_n["Principled BSDF"])
_em = _n.new("ShaderNodeEmission"); _em.inputs["Color"].default_value = (1.0, 0.55, 0.15, 1); _em.inputs["Strength"].default_value = 40
_tr = _n.new("ShaderNodeBsdfTransparent")
_mx = _n.new("ShaderNodeMixShader"); _mx.name = "FlashMix"
_l.new(_tr.outputs[0], _mx.inputs[1]); _l.new(_em.outputs[0], _mx.inputs[2])
_l.new(_mx.outputs[0], _n["Material Output"].inputs["Surface"])
M_FLASH.blend_method = 'BLEND'

# ----------------------------------------------------------------------------- bmesh helpers
def faces_of(verts):
    return list({f for v in verts for f in v.link_faces})

def set_mat(verts, idx):
    for f in faces_of(verts):
        f.material_index = idx

def box(bm, center, size, mat=0, rot=None):
    M = Matrix.LocRotScale(Vector(center), rot, Vector(size))
    r = bmesh.ops.create_cube(bm, size=1.0, matrix=M)
    set_mat(r["verts"], mat)
    return r["verts"]

def cyl(bm, center, radius, depth, axis='X', segs=16, mat=0, r2=None):
    rot = {'X': Euler((0, radians(90), 0)).to_quaternion(),
           'Y': Euler((radians(90), 0, 0)).to_quaternion(),
           'Z': None}[axis]
    M = Matrix.LocRotScale(Vector(center), rot, Vector((1, 1, 1)))
    r = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs,
                              radius1=radius, radius2=radius if r2 is None else r2, depth=depth, matrix=M)
    set_mat(r["verts"], mat)
    return r["verts"]

def prism_x(bm, pts_yz, x0, x1, mat=0):
    """Extrude a closed (y,z) profile between x0 and x1."""
    a = [bm.verts.new((x0, y, z)) for (y, z) in pts_yz]
    b = [bm.verts.new((x1, y, z)) for (y, z) in pts_yz]
    n = len(pts_yz)
    bm.faces.new(a[::-1]); bm.faces.new(b)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((a[i], a[j], b[j], b[i]))
    set_mat(a + b, mat)
    return a + b

def offset_poly(pts, d):
    """Inward miter offset of a CCW polygon in XY."""
    n = len(pts); out = []
    for i in range(n):
        p0 = Vector(pts[i - 1]); p1 = Vector(pts[i]); p2 = Vector(pts[(i + 1) % n])
        e1 = (p1 - p0).normalized(); e2 = (p2 - p1).normalized()
        n1 = Vector((-e1.y, e1.x)); n2 = Vector((-e2.y, e2.x))   # inward for CCW
        bis = (n1 + n2).normalized()
        k = d / max(0.3, bis.dot(n1))
        out.append(tuple(p1 + bis * k))
    return out

def finish(bm, bevel=0.0, angle=30):
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if bevel > 0:
        edges = [e for e in bm.edges if e.is_manifold and e.calc_face_angle(0) > radians(angle)]
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=1, affect='EDGES',
                        clamp_overlap=True, profile=0.5)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

CAMO_A = (Vector((0.18, 1.0, 0.75)).normalized(), [-6.2, -4.7, -3.6, -2.3, -1.05, 0.25, 1.2, 2.55, 3.4, 4.7, 5.9])
CAMO_B = (Vector((0.05, 1.0, -1.25)).normalized(), [-3.1, 0.85, 3.7])

def camo(bm, paint_idx=0, red_idx=1):
    """Cut crisp angled bands into the mesh and alternate gunmetal / crimson per band.
    Uses real geometry cuts so the pattern survives GLB export (no textures needed)."""
    for (n, offs) in (CAMO_A, CAMO_B):
        for d in offs:
            geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
            bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-5, plane_co=n * d, plane_no=n)
    for f in bm.faces:
        if f.material_index != paint_idx:
            continue
        c = f.calc_center_median()
        k = sum(1 for d in CAMO_A[1] if CAMO_A[0].dot(c) > d) + sum(1 for d in CAMO_B[1] if CAMO_B[0].dot(c) > d)
        f.material_index = paint_idx if k % 2 == 0 else red_idx

def make_obj(name, bm, mats, joint=(0, 0, 0)):
    """bm is authored in world rest coordinates; the object origin is placed at `joint`."""
    joint = Vector(joint)
    bmesh.ops.translate(bm, verts=bm.verts, vec=-joint)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    for m in mats:
        me.materials.append(m)
    for p in me.polygons:
        p.use_smooth = False
    ob = bpy.data.objects.new(name, me)
    COL.objects.link(ob)
    ob.location = joint
    return ob

OBJ = {}   # name -> (object, bone)

# ----------------------------------------------------------------------------- HULL
bm = bmesh.new()
HM = [M_GUN, M_RED, M_DARK, M_STEEL, M_AMBER, M_GLASS]
upper = [(-3.5, 1.0), (3.2, 1.0), (3.62, 1.2), (3.56, 1.33), (2.35, 1.76), (-3.42, 1.76), (-3.5, 1.68)]
prism_x(bm, upper, -1.5, 1.5, 0)
belly = [(-3.45, 0.45), (2.85, 0.45), (3.5, 1.02), (-3.5, 1.02)]
prism_x(bm, belly, -1.1, 1.1, 0)
for s in (-1, 1):
    # sponson storage boxes above the fenders
    prism_x(bm, [(-3.35, 1.32), (3.2, 1.32), (3.42, 1.42), (3.1, 1.70), (-3.35, 1.70)],
            s * 1.5 if s < 0 else 1.49, s * 1.765 if s < 0 else 1.765, 0) if False else None
    x0, x1 = (1.49, 1.765) if s > 0 else (-1.765, -1.49)
    prism_x(bm, [(-3.35, 1.32), (3.2, 1.32), (3.42, 1.42), (3.1, 1.70), (-3.35, 1.70)], x0, x1, 0)
    # fender / track guard
    fx0, fx1 = (1.49, 1.82) if s > 0 else (-1.82, -1.49)
    prism_x(bm, [(-3.45, 1.28), (3.45, 1.28), (3.62, 1.36), (3.6, 1.33), (-3.45, 1.33)], fx0, fx1, 0)
    # segmented side skirts (6 panels + angled front panel), cover the upper track
    sx0, sx1 = (1.765, 1.815) if s > 0 else (-1.815, -1.765)
    edges_y = [-3.35, -2.25, -1.15, -0.05, 1.05, 2.15, 3.2]
    for i in range(6):
        prism_x(bm, [(edges_y[i] + 0.02, 0.74), (edges_y[i + 1] - 0.02, 0.74),
                     (edges_y[i + 1] - 0.02, 1.30), (edges_y[i] + 0.02, 1.30)], sx0, sx1, 0)
    prism_x(bm, [(3.22, 0.86), (3.42, 0.95), (3.60, 1.30), (3.22, 1.30)], sx0, sx1, 0)
    # front corner sensor / light boxes with amber lenses
    box(bm, (s * 1.60, 3.30, 1.43), (0.24, 0.20, 0.15), 0)
    box(bm, (s * 1.60, 3.405, 1.43), (0.17, 0.02, 0.09), 4)
    # rear lights
    box(bm, (s * 1.25, -3.52, 1.55), (0.18, 0.05, 0.10), 4)
    # spade hinge brackets
    for dx in (-0.19, 0.19):
        box(bm, (s * SPADE_X + dx, -3.56, HINGE_Z), (0.05, 0.16, 0.30), 2)
    # tow hooks front
    box(bm, (s * 0.8, 3.52, 0.95), (0.12, 0.14, 0.1), 2)
# rear exhaust grille + engine deck grilles
box(bm, (0, -3.515, 1.3), (1.4, 0.04, 0.3), 2)
for dx in (-0.9, 0.9):
    box(bm, (dx, -3.0, 1.775), (0.6, 0.7, 0.03), 2)
# driver hatch / periscopes on glacis
box(bm, (-0.55, 1.95, 1.78), (0.5, 0.45, 0.05), 0)
box(bm, (-0.55, 2.2, 1.82), (0.36, 0.05, 0.05), 5)
# turret ring collar
cyl(bm, (TURRET_RING.x, TURRET_RING.y, 1.77), 1.25, 0.05, 'Z', 32, 2)
finish(bm, 0.025)
camo(bm, 0, 1)
hull = make_obj("hull", bm, HM, HULL_PIVOT)
OBJ["hull"] = (hull, "hull")

# ----------------------------------------------------------------------------- TURRET
bm = bmesh.new()
TM = [M_GUN, M_RED, M_DARK, M_STEEL, M_AMBER, M_GLASS, M_BLUE]
half = [(0, 1.85), (0.85, 1.72), (1.42, 1.15), (1.5, 0.95), (1.5, -1.3), (1.32, -1.55), (1.25, -2.72), (0, -2.76)]
outline = half + [(-x, y) for (x, y) in reversed(half[1:-1])]
outline = outline[::-1] if sum((outline[i][0] * outline[(i + 1) % len(outline)][1] -
                                outline[(i + 1) % len(outline)][0] * outline[i][1]) for i in range(len(outline))) < 0 else outline
top = offset_poly(outline, 0.16)
z0, z1, z2 = TURRET_RING.z, TURRET_RING.z + 0.56, TURRET_RING.z + 0.70
oy = TURRET_RING.y
ring0 = [bm.verts.new((x, y + oy, z0)) for (x, y) in outline]
ring1 = [bm.verts.new((x, y + oy, z1)) for (x, y) in outline]
ring2 = [bm.verts.new((x, y + oy, z2)) for (x, y) in top]
n = len(outline)
bm.faces.new(ring0[::-1]); bm.faces.new(ring2)
for i in range(n):
    j = (i + 1) % n
    bm.faces.new((ring0[i], ring0[j], ring1[j], ring1[i]))
    bm.faces.new((ring1[i], ring1[j], ring2[j], ring2[i]))
set_mat(ring0 + ring1 + ring2, 0)
R = lambda x, y, z: (x, y + oy, z + z0)     # turret-local helper (relative to ring centre / deck)
# front corner sensor boxes with amber lenses
for s in (-1, 1):
    box(bm, R(s * 1.18, 1.38, 0.42), (0.26, 0.22, 0.18), 0)
    box(bm, R(s * 1.18, 1.495, 0.42), (0.18, 0.02, 0.10), 4)
    # side smoke-grenade launchers
    for k in range(3):
        cyl(bm, R(s * 1.45, 0.6 - k * 0.16, 0.62), 0.05, 0.22, 'Y', 8, 2)
# gunner's sight (blue optic) on the turret front
box(bm, R(0.78, 1.70, 0.47), (0.32, 0.20, 0.26), 0)
box(bm, R(0.78, 1.805, 0.47), (0.22, 0.02, 0.16), 6)
# commander's panoramic sight on the roof
box(bm, R(-0.72, 0.55, 0.80), (0.34, 0.34, 0.20), 0)
box(bm, R(-0.72, 0.58, 0.97), (0.28, 0.26, 0.16), 0)
box(bm, R(-0.72, 0.715, 0.97), (0.20, 0.02, 0.09), 5)
# remote MG station
box(bm, R(0.35, 0.1, 0.78), (0.35, 0.45, 0.16), 2)
cyl(bm, R(0.35, 0.55, 0.80), 0.03, 0.6, 'Y', 8, 2)
# hatches
cyl(bm, R(-0.55, -0.4, 0.71), 0.32, 0.04, 'Z', 16, 0)
# bustle stowage grille + mast housing + antenna bases
box(bm, R(0, -2.79, 0.33), (2.2, 0.05, 0.35), 2)
cyl(bm, (MAST_BASE.x, MAST_BASE.y, MAST_BASE.z + 0.04), 0.14, 0.12, 'Z', 12, 2)
for s in (-1, 1):
    cyl(bm, R(s * 1.0, -2.5, 0.73), 0.05, 0.06, 'Z', 8, 2)
# turret ring base
cyl(bm, R(0, 0, -0.02), 1.2, 0.06, 'Z', 32, 2)
# gun mantlet cheeks (fixed armour around the gun opening)
for s in (-1, 1):
    box(bm, R(s * 0.55, 1.78, 0.36), (0.22, 0.26, 0.44), 0)
finish(bm, 0.025)
camo(bm, 0, 1)
turret = make_obj("turret", bm, TM, TURRET_RING)
OBJ["turret"] = (turret, "turret")

# ----------------------------------------------------------------------------- GUN
T = TRUNNION
bm = bmesh.new()
box(bm, (0, T.y + 0.12, T.z), (0.80, 0.62, 0.50), 0)
box(bm, (0, T.y + 0.47, T.z), (0.56, 0.10, 0.40), 0)
box(bm, (0, T.y + 0.30, T.z + 0.30), (0.28, 0.20, 0.10), 2)   # coax / sight bracket
finish(bm, 0.03)
mantlet = make_obj("gun_mantlet", bm, [M_GUN, M_RED, M_DARK], T)
OBJ["gun_mantlet"] = (mantlet, "gun_elevation")

bm = bmesh.new()
# breech (hidden inside turret) + barrel sections, along +Y from trunnion
cyl(bm, (0, T.y - 0.45, T.z), 0.22, 1.2, 'Y', 12, 2)
cyl(bm, (0, T.y + 1.85 * BS, T.z), 0.165, 3.0 * BS, 'Y', 16, 0)          # thermal sleeve
cyl(bm, (0, T.y + 3.55 * BS, T.z), 0.20, 0.7 * BS, 'Y', 16, 0)           # fume extractor
cyl(bm, (0, T.y + 3.25 * BS, T.z), 0.20, 0.10, 'Y', 16, 0, r2=0.165)
cyl(bm, (0, T.y + 5.45 * BS, T.z), 0.135, 3.1 * BS, 'Y', 16, 0)          # front barrel
cyl(bm, (0, T.y + 4.85 * BS, T.z), 0.15, 0.28, 'Y', 16, 1)          # red band 1
cyl(bm, (0, T.y + 5.95 * BS, T.z), 0.15, 0.28, 'Y', 16, 1)          # red band 2
for k in range(3):                                             # sleeve clamps
    cyl(bm, (0, T.y + (0.9 + k * 0.9) * BS, T.z), 0.18, 0.06, 'Y', 16, 2)
finish(bm, 0.0)
barrel = make_obj("gun_barrel", bm, [M_GUN, M_RED, M_DARK], T)
OBJ["gun_barrel"] = (barrel, "barrel_recoil")

MB = Vector((0, T.y + BARREL_LEN, T.z))   # muzzle-brake joint (barrel tip)
bm = bmesh.new()
cyl(bm, (0, MB.y + 0.40, MB.z), 0.12, 0.8, 'Y', 12, 1)          # core tube (dark)
for yb in (0.06, 0.32, 0.58):
    box(bm, (0, MB.y + yb, MB.z), (0.64, 0.13, 0.46), 0)       # baffles -> visible side slots
box(bm, (0, MB.y + 0.74, MB.z), (0.58, 0.13, 0.44), 0)
for sz in (-1, 1):
    box(bm, (0, MB.y + 0.40, MB.z + sz * 0.22), (0.40, 0.80, 0.05), 0)
finish(bm, 0.015)
brake = make_obj("muzzle_brake", bm, [M_GUN, M_DARK], MB)
OBJ["muzzle_brake"] = (brake, "barrel_recoil")

bm = bmesh.new()
cyl(bm, (0, MB.y + 1.25, MB.z), 0.32, 1.0, 'Y', 12, 0, r2=0.02)
bm.verts.ensure_lookup_table()
flash = make_obj("muzzle_flash", bm, [M_FLASH], MB)
flash.visible_shadow = False
OBJ["muzzle_flash"] = (flash, "barrel_recoil")

# ----------------------------------------------------------------------------- WHEELS
def road_wheel(name, c):
    bm = bmesh.new()
    x, y, z = c
    for dx in (-0.11, 0.11):
        cyl(bm, (x + dx, y, z), WHEEL_R, 0.15, 'X', 18, 1)            # rubber tyre
        cyl(bm, (x + dx + (0.012 if dx > 0 else -0.012), y, z), 0.30, 0.15, 'X', 18, 0)  # steel disc
    cyl(bm, (x, y, z), 0.11, 0.42, 'X', 8, 0)                          # hub
    finish(bm)
    return make_obj(name, bm, [M_STEEL, M_RUBBER], c)

def sprocket(name, c):
    bm = bmesh.new()
    x, y, z = c
    pts = []
    for i in range(24):
        a = i * pi / 12
        r = SMALL_R + 0.05 if i % 2 == 0 else SMALL_R - 0.01
        pts.append((y + r * cos(a), z + r * sin(a)))
    for dx in (-0.1, 0.1):
        prism_x(bm, pts, x + dx - 0.05, x + dx + 0.05, 0)
    cyl(bm, (x, y, z), 0.16, 0.36, 'X', 12, 0)
    finish(bm)
    return make_obj(name, bm, [M_STEEL], c)

def idler(name, c):
    bm = bmesh.new()
    x, y, z = c
    for dx in (-0.1, 0.1):
        cyl(bm, (x + dx, y, z), SMALL_R, 0.12, 'X', 16, 0)
    cyl(bm, (x, y, z), 0.1, 0.36, 'X', 8, 0)
    finish(bm)
    return make_obj(name, bm, [M_STEEL], c)

WHEEL_BONES = {}   # bone -> (center, ratio)
for side, s in (("L", -1), ("R", 1)):
    x = s * TRACK_X
    for i, y in enumerate(WHEEL_YS):
        c = (x, y, AXLE_Z)
        ob = road_wheel(f"wheel_{side}_{i}", c)
        OBJ[ob.name] = (ob, f"wheel_{side}_{i}")
        WHEEL_BONES[f"wheel_{side}_{i}"] = (c, 1.0, side)
    c = (x, SPROCKET[0], SPROCKET[1]); ob = sprocket(f"sprocket_{side}", c)
    OBJ[ob.name] = (ob, f"sprocket_{side}"); WHEEL_BONES[f"sprocket_{side}"] = (c, WHEEL_R / SMALL_R, side)
    c = (x, IDLER[0], IDLER[1]); ob = idler(f"idler_{side}", c)
    OBJ[ob.name] = (ob, f"idler_{side}"); WHEEL_BONES[f"idler_{side}"] = (c, WHEEL_R / SMALL_R, side)

# ----------------------------------------------------------------------------- TRACKS
def convex_hull(points):
    pts = sorted(set(points))
    def cross(o, a, b): return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper_ = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0: lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper_) >= 2 and cross(upper_[-2], upper_[-1], p) <= 0: upper_.pop()
        upper_.append(p)
    return lower[:-1] + upper_[:-1]   # CCW in (y,z)

def build_track(name, side, mat):
    x = TRACK_X if side == "R" else -TRACK_X
    circles = [((y, AXLE_Z), WHEEL_R) for y in WHEEL_YS] + [(SPROCKET, SMALL_R), (IDLER, SMALL_R)]
    samples = []
    for (cy, cz), r in circles:
        rr = r + TRACK_T / 2
        for i in range(64):
            a = 2 * pi * i / 64
            samples.append((round(cy + rr * cos(a), 5), round(cz + rr * sin(a), 5)))
    hull_pts = [Vector(p) for p in convex_hull(samples)]
    seg = [(hull_pts[(i + 1) % len(hull_pts)] - hull_pts[i]).length for i in range(len(hull_pts))]
    total = sum(seg)
    N = 160
    pts = []
    for k in range(N):
        t = total * k / N
        acc = 0
        for i, L_ in enumerate(seg):
            if acc + L_ >= t:
                f = (t - acc) / L_
                pts.append(hull_pts[i].lerp(hull_pts[(i + 1) % len(hull_pts)], f)); break
            acc += L_
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    rows = []
    for k in range(N):
        tng = (pts[(k + 1) % N] - pts[k - 1]).normalized()
        nrm = Vector((tng.y, -tng.x))
        o = pts[k] + nrm * TRACK_T / 2; i_ = pts[k] - nrm * TRACK_T / 2
        w = TRACK_W / 2
        rows.append([bm.verts.new((x - w, o.x, o.y)), bm.verts.new((x + w, o.x, o.y)),
                     bm.verts.new((x + w, i_.x, i_.y)), bm.verts.new((x - w, i_.x, i_.y))])
    step = total / N / LINK_PITCH
    for k in range(N):
        a, b = rows[k], rows[(k + 1) % N]
        u0, u1 = k * step, (k + 1) * step
        for (q, uvs) in (((a[0], b[0], b[1], a[1]), ((u0, 0), (u1, 0), (u1, 1), (u0, 1))),
                         ((a[1], b[1], b[2], a[2]), ((u0, 0), (u1, 0), (u1, 1), (u0, 1))),
                         ((a[2], b[2], b[3], a[3]), ((u0, 0), (u1, 0), (u1, 1), (u0, 1))),
                         ((a[3], b[3], b[0], a[0]), ((u0, 0), (u1, 0), (u1, 1), (u0, 1)))):
            f = bm.faces.new(q)
            for loop, uv in zip(f.loops, uvs):
                loop[uvl].uv = uv
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return make_obj(name, bm, [mat], (x, 0, 0))

for side, m in (("L", M_TRACK_L), ("R", M_TRACK_R)):
    ob = build_track(f"track_{side}", side, m)
    OBJ[ob.name] = (ob, "root")

# ----------------------------------------------------------------------------- SPADES (strut + foot pad)
PAD_Y0, PAD_Y1, PAD_Z0, PAD_Z1 = -0.05, 0.85, -0.21, -0.13
for side, s in (("L", -1), ("R", 1)):
    hx = s * SPADE_X
    hinge = Vector((hx, SPADE_Y, HINGE_Z))
    bm = bmesh.new()
    cyl(bm, hinge, 0.09, 0.40, 'X', 12, 1)                                   # hinge pin
    box(bm, (hx, SPADE_Y, HINGE_Z + STRUT_LEN / 2), (0.30, 0.20, STRUT_LEN), 0)  # strut (stowed: points up)
    box(bm, (hx, SPADE_Y - 0.10, HINGE_Z + STRUT_LEN * 0.55), (0.14, 0.08, STRUT_LEN * 0.7), 1)  # hydraulic rib
    cyl(bm, (hx, SPADE_Y, HINGE_Z + STRUT_LEN), 0.08, 0.30, 'X', 10, 1)     # ankle pin
    finish(bm, 0.02)
    camo(bm, 0, 2)
    ob = make_obj(f"spade_{side}", bm, [M_GUN, M_DARK, M_RED], hinge)
    OBJ[ob.name] = (ob, f"spade_{side}")
    ankle = hinge + Vector((0, 0, STRUT_LEN))
    # pad authored FLAT (as when planted), then rotated -90 deg about X into its stowed fold
    bm = bmesh.new()
    box(bm, (0, (PAD_Y0 + PAD_Y1) / 2, (PAD_Z0 + PAD_Z1) / 2), (1.04, PAD_Y1 - PAD_Y0, PAD_Z1 - PAD_Z0), 0)
    box(bm, (0, PAD_Y0 + 0.03, PAD_Z1 + 0.06), (1.04, 0.06, 0.14), 1)       # digging lip (rear edge)
    box(bm, (0, 0.0, (PAD_Z1) / 2), (0.16, 0.16, -PAD_Z1 + 0.02), 1)       # ankle bracket
    for dx in (-0.3, 0.0, 0.3):
        box(bm, (dx, (PAD_Y0 + PAD_Y1) / 2, PAD_Z1 + 0.03), (0.04, PAD_Y1 - PAD_Y0 - 0.1, 0.06), 1)  # ribs
    finish(bm, 0.015)
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(radians(-90), 3, 'X'))
    bmesh.ops.translate(bm, verts=bm.verts, vec=ankle)
    ob = make_obj(f"foot_{side}", bm, [M_GUN, M_DARK], ankle)
    OBJ[ob.name] = (ob, f"foot_{side}")

# ----------------------------------------------------------------------------- MAST + ANTENNAS
bm = bmesh.new()
mb = MAST_BASE
cyl(bm, (mb.x, mb.y, mb.z - 0.95), 0.075, 2.1, 'Z', 10, 0)          # telescoping tube (hidden when stowed)
cyl(bm, (mb.x, mb.y, mb.z + 0.05), 0.10, 0.1, 'Z', 10, 0)
box(bm, (mb.x, mb.y, mb.z + 0.26), (0.56, 0.44, 0.32), 1)              # sensor head
box(bm, (mb.x, mb.y + 0.225, mb.z + 0.29), (0.40, 0.02, 0.14), 2)      # sensor window
box(bm, (mb.x, mb.y, mb.z + 0.44), (0.14, 0.14, 0.06), 0)
finish(bm, 0.01)
mast = make_obj("sensor_mast", bm, [M_DARK, M_GUN, M_GLASS], mb)
OBJ["sensor_mast"] = (mast, "mast")
for side, s in (("L", -1), ("R", 1)):
    base = Vector((s * 1.0, TURRET_RING.y - 2.5, TURRET_RING.z + 0.76))
    bm = bmesh.new()
    cyl(bm, base + Vector((0, 0, 0.8)), 0.012, 1.6, 'Z', 6, 0, r2=0.006)
    cyl(bm, base + Vector((0, 0, 0.03)), 0.03, 0.06, 'Z', 6, 0)
    finish(bm)
    ob = make_obj(f"antenna_{side}", bm, [M_DARK], base)
    OBJ[ob.name] = (ob, "turret")

# ----------------------------------------------------------------------------- DECALS ("436 //", emblem, flag)
def side_matrix(s, pos):
    """Text/decal frame on the turret side: +X side reads left->right as seen from +X, mirrored for -X."""
    if s > 0:
        R3 = Matrix(((0, 0, 1), (1, 0, 0), (0, 1, 0)))       # columns: x->+Y, y->+Z, z->+X
    else:
        R3 = Matrix(((0, 0, -1), (-1, 0, 0), (0, 1, 0)))     # x->-Y, y->+Z, z->-X
    return Matrix.Translation(pos) @ R3.to_4x4()

def text_mesh(body, size):
    cu = bpy.data.curves.new("tmp_text", 'FONT')
    cu.body = body; cu.size = size; cu.extrude = 0.004
    cu.align_x = 'CENTER'; cu.align_y = 'CENTER'
    tob = bpy.data.objects.new("tmp_text", cu)
    scene.collection.objects.link(tob)
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(tob.evaluated_get(dg))
    bpy.data.objects.remove(tob); bpy.data.curves.remove(cu)
    return me

def star_pts(ro, ri, n=5, rot=pi / 2):
    return [((ro if i % 2 == 0 else ri) * cos(rot + i * pi / n), (ro if i % 2 == 0 else ri) * sin(rot + i * pi / n)) for i in range(2 * n)]

def flat_poly(bm, pts, z, mat, thick=0.004):
    v0 = [bm.verts.new((x, y, z)) for (x, y) in pts]
    v1 = [bm.verts.new((x, y, z + thick)) for (x, y) in pts]
    bm.faces.new(v0[::-1]); bm.faces.new(v1)
    for i in range(len(pts)):
        j = (i + 1) % len(pts)
        bm.faces.new((v0[i], v0[j], v1[j], v1[i]))
    set_mat(v0 + v1, mat)

SIDE_X = 1.5 + 0.004
for side, s in (("L", -1), ("R", 1)):
    zc = TURRET_RING.z + 0.30
    # emblem: red star (white border) inside an original laurel wreath
    bm = bmesh.new()
    flat_poly(bm, star_pts(0.15, 0.062), 0.000, 1)
    flat_poly(bm, star_pts(0.125, 0.05), 0.004, 0)
    for sgn in (-1, 1):
        for k in range(8):
            a = radians(-80 + k * 21)
            r = 0.215
            cx, cy = sgn * r * cos(a), r * sin(a)
            ang = a + pi / 2
            L_, W_ = 0.07, 0.028
            d = Vector((cos(ang) * sgn, sin(ang))); p = Vector((-d.y, d.x))
            off = 0.018 if k % 2 == 0 else -0.018
            c = Vector((cx, cy)) + Vector((cos(a) * sgn, sin(a))) * off
            leaf = [c - d * L_ / 2, c + p * W_ / 2, c + d * L_ / 2, c - p * W_ / 2]
            flat_poly(bm, [tuple(v) for v in leaf], 0.0, 2)
    bm.transform(side_matrix(s, Vector((s * SIDE_X, TURRET_RING.y + 0.75, zc))))
    finish(bm)
    pos = Vector((s * SIDE_X, TURRET_RING.y + 0.75, zc))
    ob = make_obj(f"decal_emblem_{side}", bm, [M_STAR, M_WHITE, M_WREATH], pos)
    OBJ[ob.name] = (ob, "turret")
    # hull number
    me = text_mesh("436 //", 0.26)
    bm = bmesh.new(); bm.from_mesh(me); bpy.data.meshes.remove(me)
    pos = Vector((s * SIDE_X, TURRET_RING.y - 0.55, TURRET_RING.z + 0.38))
    bm.transform(side_matrix(s, pos))
    ob = make_obj(f"decal_number_{side}", bm, [M_WHITE], pos)
    OBJ[ob.name] = (ob, "turret")
    # Russian flag (white / blue / red), under the number
    bm = bmesh.new()
    w, h = 0.30, 0.066
    for i, mi in enumerate((0, 1, 2)):
        y0 = h * (1 - i) - h / 2
        flat_poly(bm, [(-w / 2, y0 - h / 2), (w / 2, y0 - h / 2), (w / 2, y0 + h / 2), (-w / 2, y0 + h / 2)], 0, mi)
    pos = Vector((s * SIDE_X, TURRET_RING.y - 0.55, TURRET_RING.z + 0.15))
    bm.transform(side_matrix(s, pos))
    ob = make_obj(f"decal_flag_{side}", bm, [M_FLAG_W, M_FLAG_B, M_FLAG_R], pos)
    OBJ[ob.name] = (ob, "turret")

# ----------------------------------------------------------------------------- ARMATURE
arm_data = bpy.data.armatures.new("SiegeTankRig")
arm_data.display_type = 'STICK'
rig = bpy.data.objects.new("SiegeTank_Rig", arm_data)
COL.objects.link(rig)
bpy.context.view_layer.objects.active = rig
rig.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
EB = arm_data.edit_bones
def bone(name, head, parent=None, length=0.35):
    b = EB.new(name)
    b.head = Vector(head); b.tail = Vector(head) + Vector((0, length, 0)); b.roll = 0
    if parent: b.parent = EB[parent]
    b.use_deform = False
    return b
bone("root", (0, 0, 0), None, 1.0)
bone("hull", HULL_PIVOT, "root")
bone("turret", TURRET_RING, "hull")
bone("gun_elevation", TRUNNION, "turret")
bone("barrel_recoil", TRUNNION + Vector((0, 0.4, 0)), "gun_elevation")
for side, s in (("L", -1), ("R", 1)):
    bone(f"spade_{side}", (s * SPADE_X, SPADE_Y, HINGE_Z), "hull")
    bone(f"foot_{side}", (s * SPADE_X, SPADE_Y, HINGE_Z + STRUT_LEN), f"spade_{side}", 0.25)
    bone(f"wheels_{side}", (s * TRACK_X, 0, 1.4), "root", 0.6)
bone("mast", MAST_BASE, "turret")
# Kai patch: muzzle socket at the brake tip (follows recoil). Moves with BARREL_LEN.
bone("socket_muzzle", MB + Vector((0, 0.80, 0)), "barrel_recoil", 0.25)
for bn, (c, ratio, side) in WHEEL_BONES.items():
    bone(bn, c, "root", 0.25)
bpy.ops.object.mode_set(mode='OBJECT')

# parent each rigid object to its bone (no skin weights)
for name, (ob, bn) in OBJ.items():
    mw = ob.matrix_world.copy()
    ob.parent = rig; ob.parent_type = 'BONE'; ob.parent_bone = bn
    b = arm_data.bones[bn]
    ob.matrix_parent_inverse = (rig.matrix_world @ b.matrix_local @ Matrix.Translation((0, b.length, 0))).inverted()
    ob.matrix_basis = mw

PB = rig.pose.bones
for pb in PB:
    pb.rotation_mode = 'XYZ'
    pb.lock_location = (True, True, True)
    pb.lock_rotation = (True, True, True)
    pb.lock_scale = (True, True, True)

def limit_rot(bn, x=None, y=None, z=None):
    c = PB[bn].constraints.new('LIMIT_ROTATION'); c.owner_space = 'LOCAL'
    for ax, rng in (("x", x), ("y", y), ("z", z)):
        setattr(c, f"use_limit_{ax}", True)
        lo, hi = rng if rng else (0, 0)
        setattr(c, f"min_{ax}", radians(lo)); setattr(c, f"max_{ax}", radians(hi))
    if z == "free":
        pass
def limit_loc(bn, x=(0, 0), y=(0, 0), z=(0, 0)):
    c = PB[bn].constraints.new('LIMIT_LOCATION'); c.owner_space = 'LOCAL'
    for ax, (lo, hi) in (("x", x), ("y", y), ("z", z)):
        setattr(c, f"use_min_{ax}", True); setattr(c, f"use_max_{ax}", True)
        setattr(c, f"min_{ax}", lo); setattr(c, f"max_{ax}", hi)

PB["root"].lock_location = (False, False, False); PB["root"].lock_rotation = (True, True, False)
PB["hull"].lock_rotation = (False, False, True); PB["hull"].lock_location = (True, True, False)
limit_rot("hull", x=(-3, 3), y=(-2, 2), z=(0, 0)); limit_loc("hull", z=(-0.12, 0.12))
PB["turret"].lock_rotation = (True, True, False)
c = PB["turret"].constraints.new('LIMIT_ROTATION'); c.owner_space = 'LOCAL'
c.use_limit_x = c.use_limit_y = True
PB["gun_elevation"].lock_rotation = (False, True, True)
limit_rot("gun_elevation", x=(-6, 30))
PB["barrel_recoil"].lock_location = (True, False, True)
limit_loc("barrel_recoil", y=(-0.7, 0.0)); limit_rot("barrel_recoil")
for side in ("L", "R"):
    PB[f"spade_{side}"].lock_rotation = (False, True, True); limit_rot(f"spade_{side}", x=(0, 125))
    PB[f"foot_{side}"].lock_rotation = (False, True, True); limit_rot(f"foot_{side}", x=(-40, 5))
    PB[f"wheels_{side}"].lock_rotation = (False, True, True)
PB["mast"].lock_location = (True, True, False); limit_loc("mast", z=(0, MAST_TRAVEL)); limit_rot("mast")

# custom properties driving lights / flash
for prop, desc in (("optic", "Blue gunner optic glow 0-1"), ("flash", "Muzzle flash 0-1")):
    PB["turret"][prop] = 0.0
    ui = PB["turret"].id_properties_ui(prop); ui.update(min=0.0, max=1.0, description=desc)

def add_driver(fc_owner, path, index, var_path, expr, id_=None):
    fc = fc_owner.driver_add(path, index) if index is not None else fc_owner.driver_add(path)
    d = fc.driver; d.type = 'SCRIPTED'
    v = d.variables.new(); v.name = "v"; v.type = 'SINGLE_PROP'
    v.targets[0].id_type = 'OBJECT'; v.targets[0].id = id_ or rig; v.targets[0].data_path = var_path
    d.expression = expr
    return fc

# one wheel controller per side drives every wheel on that side (simple expressions: no Python needed)
for bn, (c, ratio, side) in WHEEL_BONES.items():
    PB[bn].lock_rotation = (False, True, True)
    add_driver(PB[bn], "rotation_euler", 0, f'pose.bones["wheels_{side}"].rotation_euler[0]', f"v*{ratio:.6f}")
for side, m in (("L", M_TRACK_L), ("R", M_TRACK_R)):
    add_driver(m.node_tree.nodes["Scroll"].outputs[0], "default_value", None,
               f'pose.bones["wheels_{side}"].rotation_euler[0]', f"v*{WHEEL_R / LINK_PITCH:.6f}")
add_driver(bsdf_of(M_BLUE).inputs["Emission Strength"], "default_value", None, 'pose.bones["turret"]["optic"]', "v*14")
add_driver(M_FLASH.node_tree.nodes["FlashMix"].inputs[0], "default_value", None, 'pose.bones["turret"]["flash"]', "v")

# ----------------------------------------------------------------------------- helpers: pose / keys
rig.animation_data_create()

def reset_pose():
    for pb in PB:
        pb.location = (0, 0, 0); pb.rotation_euler = (0, 0, 0)
    PB["turret"]["optic"] = 0.0; PB["turret"]["flash"] = 0.0
    PB["gun_elevation"].rotation_euler.x = GUN_TRAVEL

def pad_min_z(side):
    bpy.context.view_layer.update()
    ob = bpy.data.objects[f"foot_{side}"]
    return min((ob.matrix_world @ Vector(c)).z for c in ob.bound_box)

def foot_flat(spade_a, hull_p):
    return radians(90) - spade_a - hull_p

def solve_spade(target=-0.02):
    """Find the spade angle that plants the pad on the ground in the final deployed hull pose."""
    rig.animation_data.action = None
    reset_pose()
    PB["hull"].rotation_euler.x = HULL_DEPLOY_PITCH; PB["hull"].location.z = HULL_DEPLOY_Z
    lo, hi = radians(90), radians(124)
    for _ in range(40):
        mid = (lo + hi) / 2
        for sd in ("L", "R"):
            PB[f"spade_{sd}"].rotation_euler.x = mid
            PB[f"foot_{sd}"].rotation_euler.x = foot_flat(mid, HULL_DEPLOY_PITCH)
        z = pad_min_z("R")
        if z > target: lo = mid
        else: hi = mid
    reset_pose()
    return (lo + hi) / 2

SPADE_DEPLOY = solve_spade()
FOOT_DEPLOY = foot_flat(SPADE_DEPLOY, HULL_DEPLOY_PITCH)
print(f"[siege] spade deploy angle {math.degrees(SPADE_DEPLOY):.2f} deg, foot {math.degrees(FOOT_DEPLOY):.2f} deg")

CUR = {"act": None}
def new_action(name):
    a = bpy.data.actions.new(name); a.use_fake_user = True
    rig.animation_data.action = a; CUR["act"] = a
    return a

def K(bn, path, idx, frame, val, interp=None):
    pb = PB[bn]
    if path.startswith('['):
        pb[path[2:-2]] = val
        pb.keyframe_insert(path, frame=frame, group=bn)
        fpath = f'pose.bones["{bn}"]{path}'; fidx = 0
    else:
        getattr(pb, path)[idx] = val
        pb.keyframe_insert(path, index=idx, frame=frame, group=bn)
        fpath = f'pose.bones["{bn}"].{path}'; fidx = idx
    if interp:
        fc = CUR["act"].fcurves.find(fpath, index=fidx)
        for kp in fc.keyframe_points:
            if abs(kp.co.x - frame) < 1e-3:
                kp.interpolation = interp

def KO(path, idx, frame, val, interp=None):
    getattr(rig, path)[idx] = val
    rig.keyframe_insert(path, index=idx, frame=frame, group="Object")
    if interp:
        fc = CUR["act"].fcurves.find(path, index=idx)
        for kp in fc.keyframe_points:
            if abs(kp.co.x - frame) < 1e-3: kp.interpolation = interp

def key_state(f, deployed, wheels=None):
    """Key every channel of the TRAVEL or DEPLOYED pose at frame f."""
    K("hull", "rotation_euler", 0, f, HULL_DEPLOY_PITCH if deployed else 0.0)
    K("hull", "location", 2, f, HULL_DEPLOY_Z if deployed else 0.0)
    K("turret", "rotation_euler", 2, f, 0.0)
    K("gun_elevation", "rotation_euler", 0, f, GUN_DEPLOY if deployed else GUN_TRAVEL)
    K("barrel_recoil", "location", 1, f, 0.0)
    for sd in ("L", "R"):
        K(f"spade_{sd}", "rotation_euler", 0, f, SPADE_DEPLOY if deployed else 0.0)
        K(f"foot_{sd}", "rotation_euler", 0, f, FOOT_DEPLOY if deployed else 0.0)
    K("mast", "location", 2, f, MAST_TRAVEL if deployed else 0.0)
    K("turret", '["optic"]', None, f, 1.0 if deployed else 0.0)
    K("turret", '["flash"]', None, f, 0.0)
    if wheels is not None:
        for sd in ("L", "R"):
            K(f"wheels_{sd}", "rotation_euler", 0, f, wheels)

def seq_deploy(o, wheels=0.0):
    """~3 s: settle, spades swing + plant (hull rear lifts, small overshoot), mast up, gun elevates, optic on."""
    key_state(o + 1, False, wheels)
    K("hull", "location", 2, o + 8, -0.045); K("hull", "location", 2, o + 13, -0.03)
    for sd in ("L", "R"):
        K(f"spade_{sd}", "rotation_euler", 0, o + 6, 0.0)
        K(f"spade_{sd}", "rotation_euler", 0, o + 26, SPADE_DEPLOY + radians(1.5))     # strikes the ground
        K(f"spade_{sd}", "rotation_euler", 0, o + 30, SPADE_DEPLOY)
        K(f"foot_{sd}", "rotation_euler", 0, o + 10, 0.0)
        K(f"foot_{sd}", "rotation_euler", 0, o + 25, FOOT_DEPLOY)
    K("hull", "rotation_euler", 0, o + 28, 0.0)
    K("hull", "rotation_euler", 0, o + 33, HULL_DEPLOY_PITCH * 1.45)                   # overshoot as load comes on
    K("hull", "rotation_euler", 0, o + 39, HULL_DEPLOY_PITCH * 0.9)
    K("hull", "rotation_euler", 0, o + 44, HULL_DEPLOY_PITCH)
    K("hull", "location", 2, o + 33, HULL_DEPLOY_Z)
    K("mast", "location", 2, o + 30, 0.0)
    K("mast", "location", 2, o + 48, MAST_TRAVEL)
    K("gun_elevation", "rotation_euler", 0, o + 44, GUN_TRAVEL)
    K("gun_elevation", "rotation_euler", 0, o + 68, GUN_DEPLOY)
    K("turret", '["optic"]', None, o + 66, 0.0, 'CONSTANT')
    K("turret", '["optic"]', None, o + 67, 1.0, 'CONSTANT')
    K("turret", '["optic"]', None, o + 68, 0.25, 'CONSTANT')
    K("turret", '["optic"]', None, o + 70, 1.0, 'CONSTANT')
    key_state(o + 72, True, wheels)
    return o + 72

def seq_fire(o, wheels=0.0):
    """Sharp 0.6 m recoil in 3 frames, slow return, small hull rock. 30 frames."""
    key_state(o + 1, True, wheels)
    K("barrel_recoil", "location", 1, o + 1, 0.0, 'LINEAR')
    K("barrel_recoil", "location", 1, o + 4, -0.6)
    K("barrel_recoil", "location", 1, o + 9, -0.55)
    K("barrel_recoil", "location", 1, o + 26, 0.0)
    K("turret", '["flash"]', None, o + 1, 0.0, 'CONSTANT')
    K("turret", '["flash"]', None, o + 2, 1.0, 'CONSTANT')
    K("turret", '["flash"]', None, o + 4, 0.35, 'CONSTANT')
    K("turret", '["flash"]', None, o + 5, 0.0, 'CONSTANT')
    p = HULL_DEPLOY_PITCH
    K("hull", "rotation_euler", 0, o + 1, p, 'LINEAR')
    K("hull", "rotation_euler", 0, o + 5, p + radians(0.9))
    K("hull", "rotation_euler", 0, o + 12, p - radians(0.35))
    K("hull", "rotation_euler", 0, o + 19, p + radians(0.12))
    K("hull", "rotation_euler", 0, o + 26, p)
    key_state(o + 30, True, wheels)
    return o + 30

def seq_undeploy(o, wheels=0.0):
    """~2 s reverse of deploy."""
    key_state(o + 1, True, wheels)
    K("turret", '["optic"]', None, o + 1, 1.0, 'CONSTANT')
    K("turret", '["optic"]', None, o + 3, 0.0, 'CONSTANT')
    K("gun_elevation", "rotation_euler", 0, o + 2, GUN_DEPLOY)
    K("gun_elevation", "rotation_euler", 0, o + 18, GUN_TRAVEL)
    K("mast", "location", 2, o + 10, MAST_TRAVEL)
    K("mast", "location", 2, o + 26, 0.0)
    K("hull", "rotation_euler", 0, o + 20, HULL_DEPLOY_PITCH)
    K("hull", "rotation_euler", 0, o + 26, 0.0)
    K("hull", "location", 2, o + 26, -0.04)
    for sd in ("L", "R"):
        K(f"spade_{sd}", "rotation_euler", 0, o + 22, SPADE_DEPLOY)
        K(f"spade_{sd}", "rotation_euler", 0, o + 42, 0.0)
        K(f"foot_{sd}", "rotation_euler", 0, o + 24, FOOT_DEPLOY)
        K(f"foot_{sd}", "rotation_euler", 0, o + 40, 0.0)
    key_state(o + 48, False, wheels)
    return o + 48

ACTIONS = {}
a = new_action("travel_drive")
key_state(1, False)
for sd in ("L", "R"):
    K(f"wheels_{sd}", "rotation_euler", 0, 1, 0.0, 'LINEAR')
    K(f"wheels_{sd}", "rotation_euler", 0, 49, -4 * pi, 'LINEAR')    # 2 revs / 2 s, negative = forward
    fc = a.fcurves.find(f'pose.bones["wheels_{sd}"].rotation_euler', index=0)
    mod = fc.modifiers.new('CYCLES'); mod.mode_before = mod.mode_after = 'REPEAT_OFFSET'
a.frame_range = (1, 48); ACTIONS["travel_drive"] = (1, 48)
a = new_action("deploy"); end = seq_deploy(0); a.frame_range = (1, end); ACTIONS["deploy"] = (1, end)
a = new_action("fire"); end = seq_fire(0); a.frame_range = (1, end); ACTIONS["fire"] = (1, end)
a = new_action("undeploy"); end = seq_undeploy(0); a.frame_range = (1, end); ACTIONS["undeploy"] = (1, end)
for nm in ACTIONS:
    bpy.data.actions[nm].use_frame_range = True
rig.animation_data.action = None
reset_pose()

# ----------------------------------------------------------------------------- stats
dg = bpy.context.evaluated_depsgraph_get()
TRIS = 0
for name, (ob, bn) in OBJ.items():
    if name == "muzzle_flash": continue
    me = ob.evaluated_get(dg).data
    me.calc_loop_triangles(); TRIS += len(me.loop_triangles)
print(f"[siege] triangles (excluding muzzle flash): {TRIS}")
print(f"[siege] bones: {[b.name for b in arm_data.bones]}")
print(f"[siege] actions: {ACTIONS}")

# ----------------------------------------------------------------------------- GLB export (flattened materials)
def export_glb(path):
    saved = []
    for m in bpy.data.materials:
        if not m.use_nodes or "Principled BSDF" not in m.node_tree.nodes: continue
        b = bsdf_of(m)
        for inp in ("Base Color", "Roughness", "Metallic", "Normal"):
            for lk in list(b.inputs[inp].links):
                saved.append((m, lk.from_socket, b.inputs[inp]))
                m.node_tree.links.remove(lk)
        if "flat" in m:
            b.inputs["Base Color"].default_value = (*m["flat"], 1)
        if m.name in ("paint_gunmetal", "paint_crimson"):
            b.inputs["Metallic"].default_value = 0.0; b.inputs["Roughness"].default_value = 0.45
    bpy.ops.object.select_all(action='DESELECT')
    for name, (ob, bn) in OBJ.items():
        if name != "muzzle_flash": ob.select_set(True)
    rig.select_set(True); bpy.context.view_layer.objects.active = rig
    rig.animation_data.action = None
    bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', use_selection=True,
                              export_animations=True, export_animation_mode='ACTIONS',
                              export_force_sampling=True, export_def_bones=False,
                              export_yup=True, export_apply=False)
    for (m, fs, ts) in saved:
        m.node_tree.links.new(fs, ts)
    reset_pose()

export_glb(os.path.join(OUT, "siege_tank.glb"))

# ----------------------------------------------------------------------------- stage: lights, ground, cameras
world = bpy.data.worlds.new("World"); scene.world = world; world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.52, 0.58, 0.68, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.55
sun_d = bpy.data.lights.new("Sun", 'SUN'); sun_d.energy = 4.2; sun_d.angle = radians(4)
sun = bpy.data.objects.new("Sun", sun_d); ENV.objects.link(sun)
sun.rotation_euler = Euler((radians(42), 0, radians(-35)))
fill_d = bpy.data.lights.new("Fill", 'SUN'); fill_d.energy = 0.7; fill_d.color = (0.75, 0.82, 1.0)
fill = bpy.data.objects.new("Fill", fill_d); ENV.objects.link(fill)
fill.rotation_euler = Euler((radians(60), 0, radians(150)))

M_GROUND = flat_mat("ground", (0.24, 0.22, 0.19), 0.95)
gn = M_GROUND.node_tree; gnz = gn.nodes.new("ShaderNodeTexNoise"); gnz.inputs["Scale"].default_value = 0.6
gr = gn.nodes.new("ShaderNodeValToRGB"); gr.color_ramp.elements[0].color = (0.19, 0.18, 0.155, 1); gr.color_ramp.elements[1].color = (0.28, 0.255, 0.22, 1)
gn.links.new(gnz.outputs["Fac"], gr.inputs["Fac"]); gn.links.new(gr.outputs["Color"], bsdf_of(M_GROUND).inputs["Base Color"])
gme = bpy.data.meshes.new("ground"); gbm = bmesh.new()
bmesh.ops.create_grid(gbm, x_segments=1, y_segments=1, size=150); gbm.to_mesh(gme); gbm.free()
ground = bpy.data.objects.new("ground", gme); ENV.objects.link(ground); gme.materials.append(M_GROUND)

cam_d = bpy.data.cameras.new("Cam"); cam_d.type = 'ORTHO'; cam_d.clip_end = 300
cam = bpy.data.objects.new("Camera", cam_d); ENV.objects.link(cam); scene.camera = cam

def iso_camera(target, ortho, pitch=35, yaw=45):
    cam_d.type = 'ORTHO'; cam_d.ortho_scale = ortho
    e = Euler((radians(90 - pitch), 0, radians(yaw)))
    cam.rotation_euler = e
    d = e.to_matrix() @ Vector((0, 0, -1))
    cam.location = Vector(target) - d * 60

def side_camera(target, ortho):
    cam_d.type = 'ORTHO'; cam_d.ortho_scale = ortho
    cam.rotation_euler = Euler((radians(90), 0, radians(90)))   # looks -X from +X: gun points to screen right
    cam.location = Vector(target) + Vector((60, 0, 0))

def setup_render(res, samples, transparent=False):
    r = scene.render
    r.engine = 'CYCLES'; scene.cycles.device = 'CPU'
    scene.cycles.samples = samples; scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4; scene.cycles.diffuse_bounces = 2; scene.cycles.glossy_bounces = 2
    scene.cycles.transparent_max_bounces = 4
    r.resolution_x, r.resolution_y = res; r.resolution_percentage = 100
    r.film_transparent = transparent
    scene.view_settings.view_transform = 'Standard'; scene.view_settings.look = 'None'
    scene.view_settings.exposure = 0.15
    r.image_settings.file_format = 'PNG'; r.image_settings.color_mode = 'RGBA' if transparent else 'RGB'

def apply_action_frame(name, frame):
    reset_pose()
    rig.animation_data.action = bpy.data.actions[name] if name else None
    scene.frame_set(frame)

def pose_travel():
    apply_action_frame(None, 1); reset_pose(); bpy.context.view_layer.update()
def pose_deployed():
    apply_action_frame("deploy", ACTIONS["deploy"][1])

def render_to(path):
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("[siege] wrote", path)

HERO_YAW = 160.0
os.makedirs(os.path.join(OUT, "renders"), exist_ok=True)

if has("--renders"):
    setup_render((1600, 1000), SAMPLES)
    ground.hide_render = False
    rig.location = (0, 0, 0); rig.rotation_euler = (0, 0, radians(HERO_YAW))
    fwd = Matrix.Rotation(radians(HERO_YAW), 3, 'Z') @ Vector((0, 1, 0))
    iso_camera(fwd * 2.0 + Vector((0, 0, 1.7)), 16.5)
    pose_travel(); render_to(os.path.join(OUT, "renders", "siege_tank_travel_iso.png"))
    pose_deployed(); render_to(os.path.join(OUT, "renders", "siege_tank_deployed_iso.png"))
    # side comparison sheet panels (gun to the right, like the concept sheet)
    rig.rotation_euler = (0, 0, 0)
    setup_render((1280, 480), SAMPLES)
    side_camera((0, 2.7, 2.35), 16.0)
    pose_travel(); render_to(os.path.join(OUT, "renders", "_side_travel.png"))
    pose_deployed(); render_to(os.path.join(OUT, "renders", "_side_deployed.png"))
    sheet = os.path.join(OUT, "renders", "siege_tank_side_sheet.png")
    code = r'''
import sys
from PIL import Image, ImageDraw, ImageFont
a, b, out = sys.argv[1:4]
A = Image.open(a).convert("RGB"); B = Image.open(b).convert("RGB")
W = A.width; H = A.height
S = Image.new("RGB", (W, H * 2 + 8), (20, 22, 26))
S.paste(A, (0, 0)); S.paste(B, (0, H + 8))
d = ImageDraw.Draw(S)
def font(sz):
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
              "/System/Library/Fonts/Supplemental/Arial Bold.ttf"):
        try: return ImageFont.truetype(f, sz)
        except Exception: pass
    return ImageFont.load_default()
f1 = font(30); f2 = font(40)
for (txt, y) in (("TRAVEL", 0), ("DEPLOYED", H + 8)):
    tw = d.textlength(txt, font=f2)
    yy = y + 14; xx = (W - tw) / 2 - 13
    d.rectangle((xx, yy, xx + tw + 26, yy + 52), fill=(20, 22, 26))
    d.text((xx + 13, yy + 4), txt, font=f2, fill=(235, 235, 235))
d.rectangle((14, 14, 250, 62), fill=(150, 10, 18))
d.text((28, 18), "NEW ORDER", font=f1, fill=(255, 255, 255))
S.save(out)
'''
    try:
        subprocess.run(["python3", "-c", code, os.path.join(OUT, "renders", "_side_travel.png"),
                        os.path.join(OUT, "renders", "_side_deployed.png"), sheet], check=True)
        print("[siege] wrote", sheet)
    except Exception as ex:
        print("[siege] side sheet compositing skipped (needs python3 + Pillow):", ex)

if has("--sprites"):
    sdir = os.path.join(OUT, "sprites"); os.makedirs(sdir, exist_ok=True)
    setup_render((256, 256), max(16, SAMPLES // 2), transparent=True)
    ground.is_shadow_catcher = True
    rig.location = (0, 0, 0)
    iso_camera((0, 0, 0.9), 18.5)
    # direction index 0 = facing screen-down (towards the viewer), then clockwise in 45 deg steps
    base = -135.0
    names = ["S", "SW", "W", "NW", "N", "NE", "E", "SE"]
    for state in ("travel", "deployed"):
        for i in range(8):
            rig.rotation_euler = (0, 0, radians(base - i * 45))
            (pose_travel if state == "travel" else pose_deployed)()
            render_to(os.path.join(sdir, f"siege_tank_{state}_{i}_{names[i]}.png"))
    ground.is_shadow_catcher = False

# ----------------------------------------------------------------------------- showcase action (video / .blend demo)
def build_showcase():
    a = new_action("showcase")
    reset_pose()
    fwd = Matrix.Rotation(radians(HERO_YAW), 3, 'Z') @ Vector((0, 1, 0))
    start_d = -7.0
    # drive: constant speed then ease to a stop at origin (frames 1-48)
    speed = 4 * pi * WHEEL_R / 48.0      # m / frame of travel_drive
    pts = []
    d_total = -start_d
    for f in (1, 30, 48):
        pass
    key_state(1, False, 0.0)
    # distance profile: constant until f30, quadratic decel to f48
    def dist(f):
        f30 = 29 * speed
        if f <= 30: return (f - 1) * speed
        t = (f - 30) / 18.0
        return f30 + speed * 18 * (t - t * t / 2)
    D = dist(48)
    for f in range(1, 49, 1):
        dd = dist(f) - D            # ends at 0
        p = fwd * dd
        KO("location", 0, f, p.x, 'LINEAR'); KO("location", 1, f, p.y, 'LINEAR')
        for sd in ("L", "R"):
            K(f"wheels_{sd}", "rotation_euler", 0, f, -(dist(f)) / WHEEL_R, 'LINEAR')
    K("hull", "rotation_euler", 0, 44, radians(0.5)); K("hull", "rotation_euler", 0, 50, 0.0)   # braking dip
    wheels_end = -dist(48) / WHEEL_R
    o = 48
    o = seq_deploy(o, wheels_end)
    o = seq_fire(o + 4, wheels_end)
    o = seq_fire(o + 3, wheels_end)
    o = seq_undeploy(o + 6, wheels_end)
    a.frame_range = (1, o + 6)
    return (1, o + 6)

SHOW = build_showcase()
scene.frame_start, scene.frame_end = SHOW
print(f"[siege] showcase frames {SHOW}")

if has("--video"):
    setup_render((1280, 720), VSAMPLES)
    ground.hide_render = False
    rig.rotation_euler = (0, 0, radians(HERO_YAW))
    fwd = Matrix.Rotation(radians(HERO_YAW), 3, 'Z') @ Vector((0, 1, 0))
    iso_camera(fwd * 0.6 + Vector((0, 0, 1.2)), 17.0)
    rig.animation_data.action = bpy.data.actions["showcase"]
    r = scene.render
    r.image_settings.file_format = 'FFMPEG'
    r.ffmpeg.format = 'MPEG4'; r.ffmpeg.codec = 'H264'
    r.ffmpeg.constant_rate_factor = 'HIGH'; r.ffmpeg.ffmpeg_preset = 'GOOD'
    r.filepath = os.path.join(OUT, "renders", "siege_tank_showcase.mp4")
    bpy.ops.render.render(animation=True)
    print("[siege] wrote video")

# ----------------------------------------------------------------------------- save .blend
rig.location = (0, 0, 0); rig.rotation_euler = (0, 0, 0)
rig.animation_data.action = bpy.data.actions["showcase"]
scene.frame_set(1)
setup_render((1280, 720), 32)
iso_camera((0, 1.5, 1.2), 17.0, yaw=45)
cam.rotation_euler = Euler((radians(55), 0, radians(45 + 180)))
d = cam.rotation_euler.to_matrix() @ Vector((0, 0, -1)); cam.location = Vector((0, 1.5, 1.2)) - d * 60
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "siege_tank.blend"), compress=True)
print("[siege] saved .blend")
