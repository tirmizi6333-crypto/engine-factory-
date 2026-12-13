"""
'From raw GLB' source stage (Meshy / photogrammetry / any single-mesh GLB).
  blender -b --factory-startup --python nopipe/glb_ingest.py -- <unit_config.json> <workdir/source>
Import -> real-world scale -> forward to +Y -> origin at base centre -> pre-decimate ->
bisect + split into rigid parts -> per-part decimate -> shared smart-UV -> bake (colour, metal-rough,
normal) from the untouched high-poly -> team mask from the bake -> rigid bone-parented armature ->
standard actions. Saves <workdir/source>/source.blend for nopipe/blender_stage.py.
The incoming GLB is only read, never written.
"""
import bpy, bmesh, sys, os, json, time, colorsys
from math import radians, pi, sin, cos
from mathutils import Vector, Matrix
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nopipe import conventions as C

argv = sys.argv[sys.argv.index("--") + 1:]
CFG = json.load(open(argv[0])); OUT = os.path.abspath(argv[1]); os.makedirs(OUT, exist_ok=True)
SRC = CFG["source"]; T0 = time.time()
STATS = {}
TEX = os.path.join(OUT, "textures"); os.makedirs(TEX, exist_ok=True)


def log(*a):
    print("[ingest %5.1fs]" % (time.time() - T0), *a, flush=True)


def ntris(ob):
    return sum(len(p.vertices) - 2 for p in ob.data.polygons)


def verts_np(ob):
    co = np.empty(len(ob.data.vertices) * 3); ob.data.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def apply_matrix(ob, M):
    ob.data.transform(M); ob.data.update()


# ------------------------------------------------------------------ 1. import
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = C.FPS
scene.unit_settings.system = 'METRIC'; scene.unit_settings.scale_length = C.METRES_PER_BU
bpy.ops.import_scene.gltf(filepath=SRC["path"], merge_vertices=True)
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
for o in meshes:                                   # bake node transforms into the mesh, unparent
    apply_matrix(o, o.matrix_world); o.parent = None; o.matrix_world = Matrix()
for o in [o for o in bpy.data.objects if o.type != 'MESH']:
    bpy.data.objects.remove(o, do_unlink=True)
if len(meshes) > 1:
    with bpy.context.temp_override(active_object=meshes[0], selected_editable_objects=meshes):
        bpy.ops.object.join()
HIGH = meshes[0]; HIGH.name = "HIGH_source"
STATS["tris_source"] = ntris(HIGH)
co = verts_np(HIGH); lo, hi = co.min(0), co.max(0)
STATS["raw_bbox_m"] = [lo.round(5).tolist(), hi.round(5).tolist()]
log("imported", STATS["tris_source"], "tris, raw size", (hi - lo).round(4).tolist())

# ------------------------------------------------------------------ 2. scale, forward, origin
rs = SRC["real_size"]
ext = hi - lo
AUTH = SRC.get("authoring_footprint_m")   # geometry config (boxes, planes, pivots) is written at this size; final size = real_size, applied as K before rigging
K = (rs["value_m"] / AUTH) if (AUTH and rs["mode"] == "footprint_m") else 1.0
if rs["mode"] == "footprint_m":   s = (AUTH or rs["value_m"]) / max(ext[0], ext[1])
elif rs["mode"] == "height_m":    s = rs["value_m"] / ext[2]
elif rs["mode"] == "length_m":    s = rs["value_m"] / max(ext[0], ext[1])
elif rs["mode"] == "factor":      s = rs["value"]
else: raise SystemExit("real_size.mode?")
fwd = SRC.get("forward_axis", "+Y")
yaw = {"+Y": 0.0, "-Y": pi, "+X": pi / 2, "-X": -pi / 2}[fwd]       # rotate source forward onto +Y
M = Matrix.Rotation(yaw, 4, 'Z') @ Matrix.Scale(s, 4)
apply_matrix(HIGH, M)
co = verts_np(HIGH)
band = SRC.get("origin_band_m", [0.0, 0.5])
zmin = co[:, 2].min()
sel = co[(co[:, 2] - zmin) <= band[1]] if SRC.get("origin") == "base_bbox_centre" else co
cx, cy = (sel[:, 0].min() + sel[:, 0].max()) / 2, (sel[:, 1].min() + sel[:, 1].max()) / 2
apply_matrix(HIGH, Matrix.Translation((-cx, -cy, -zmin)))
co = verts_np(HIGH); lo, hi = co.min(0), co.max(0)
STATS.update(scale_factor=round(s, 5), forward_axis_in_source=fwd, yaw_applied_deg=round(yaw * 180 / pi, 1),
             bbox_authoring_m=[lo.round(3).tolist(), hi.round(3).tolist()], size_m=(hi - lo).round(3).tolist())
log("scaled x%.3f, forward %s -> +Y, size" % (s, fwd), (hi - lo).round(3).tolist())

# ------------------------------------------------------------------ 3. pre-decimate a working copy
import hashlib
_ck = hashlib.sha1(json.dumps([os.path.getsize(SRC["path"]), os.path.getmtime(SRC["path"]), SRC["path"],
                               round(s, 6), fwd, SRC.get("origin"), band, SRC.get("predecimate_tris", 140000)]).encode()).hexdigest()[:12]
CACHE = os.path.join(os.path.dirname(HERE), "work", "_ingest_cache"); os.makedirs(CACHE, exist_ok=True)
cfile = os.path.join(CACHE, f"{CFG['unit_key']}_{_ck}.blend")
if os.path.exists(cfile):
    with bpy.data.libraries.load(cfile) as (src_, dst_):
        dst_.meshes = ["LOW_work"]
    LOW = bpy.data.objects.new("LOW_work", dst_.meshes[0]); scene.collection.objects.link(LOW)
    STATS["predecimate_cache"] = cfile
else:
    LOW = HIGH.copy(); LOW.data = HIGH.data.copy(); LOW.name = "LOW_work"; scene.collection.objects.link(LOW)
    m = LOW.modifiers.new("pre", 'DECIMATE'); m.decimate_type = 'COLLAPSE'; m.use_collapse_triangulate = True
    m.ratio = min(1.0, SRC.get("predecimate_tris", 140000) / max(1, ntris(LOW)))
    with bpy.context.temp_override(object=LOW, active_object=LOW):
        bpy.ops.object.modifier_apply(modifier="pre")
    LOW.data.name = "LOW_work"; LOW.data.materials.clear()
    bpy.data.libraries.write(cfile, {LOW.data}, compress=True)
STATS["tris_predecimate"] = ntris(LOW)
log("pre-decimate ->", STATS["tris_predecimate"])


# ------------------------------------------------------------------ 4. bisect + split
def plane(p):
    co_, no_ = Vector(p[0]), Vector(p[1]).normalized()
    off = p[2] if len(p) > 2 else 0.0
    return co_ + no_ * off, no_


bm = bmesh.new(); bm.from_mesh(LOW.data)
for p in SRC.get("bisect_planes", []):
    c0, n0 = plane(p)
    geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
    bmesh.ops.bisect_plane(bm, geom=geom, plane_co=c0, plane_no=n0, dist=1e-5)
bm.faces.ensure_lookup_table()
parts = SRC["parts"]
labels = np.full(len(bm.faces), -1, int)
cent = np.array([tuple(f.calc_center_median()) for f in bm.faces])
for pi_, part in enumerate(parts):
    ok = labels < 0
    b0, b1 = np.array(part["box"][0]), np.array(part["box"][1])
    ok &= np.all((cent >= b0) & (cent <= b1), axis=1)
    for hs in part.get("half_spaces", []):
        c0, n0 = plane(hs)
        ok &= (cent - np.array(c0)) @ np.array(n0) > 0
    labels[ok] = pi_
assert (labels >= 0).all(), "faces left without a part (base box must catch all)"
# light cleanup: tiny islands that ended up alone in an upper part go back to the part below
# (scan noise cut off by a plane); measured per part, islands < 0.2% of that part's faces
bm.to_mesh(LOW.data); bm.free()
LOW.data.polygons.foreach_set("material_index", labels.astype(np.int32))
LOW.data.update()

objs = {}
for pi_, part in enumerate(parts):
    ob = LOW.copy(); ob.data = LOW.data.copy(); ob.name = part["name"]; ob.data.name = part["name"]
    scene.collection.objects.link(ob)
    bm = bmesh.new(); bm.from_mesh(ob.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index != pi_], context='FACES')
    loose = [v for v in bm.verts if not v.link_faces]; bmesh.ops.delete(bm, geom=loose, context='VERTS')
    # drop crumbs: islands below 0.3% of the part (scan noise that a plane cut off)
    bm.faces.ensure_lookup_table(); seen = set(); islands = []
    for f in bm.faces:
        if f.index in seen: continue
        st = [f]; seen.add(f.index); isl = []
        while st:
            x = st.pop(); isl.append(x)
            for e in x.edges:
                for g in e.link_faces:
                    if g.index not in seen: seen.add(g.index); st.append(g)
        islands.append(isl)
    n = len(bm.faces); crumbs = [f for isl in islands if len(isl) < 0.003 * n for f in isl]
    if crumbs: bmesh.ops.delete(bm, geom=crumbs, context='FACES')
    for f in bm.faces: f.material_index = 0
    bm.to_mesh(ob.data); bm.free()
    part["_islands"] = len(islands); part["_crumbs_removed"] = len(crumbs)
    objs[part["name"]] = ob
bpy.data.objects.remove(LOW, do_unlink=True)

# ------------------------------------------------------------------ 5. per-part decimate
STATS["parts"] = {}
for part in parts:
    ob = objs[part["name"]]; before = ntris(ob)
    if before > part["tris"]:
        m = ob.modifiers.new("dec", 'DECIMATE'); m.decimate_type = 'COLLAPSE'; m.use_collapse_triangulate = True
        m.ratio = part["tris"] / before
        with bpy.context.temp_override(object=ob, active_object=ob):
            bpy.ops.object.modifier_apply(modifier="dec")
    cob = verts_np(ob)
    STATS["parts"][part["name"]] = {"bone": part["bone"], "tris_after_split": before, "tris": ntris(ob),
                                    "islands": part["_islands"], "crumb_faces_removed": part["_crumbs_removed"],
                                    "bbox": [cob.min(0).round(3).tolist(), cob.max(0).round(3).tolist()],
                                    "note": part.get("note", "")}
    log("part", part["name"], before, "->", ntris(ob))
STATS["tris_low"] = sum(p["tris"] for p in STATS["parts"].values())

# ------------------------------------------------------------------ 6. shared UVs + bake
low_objs = [objs[p["name"]] for p in parts]
for o in low_objs:
    while o.data.uv_layers: o.data.uv_layers.remove(o.data.uv_layers[0])
    o.data.uv_layers.new(name="UVMap")
    o.data.materials.clear()
bpy.ops.object.select_all(action='DESELECT')
for o in low_objs: o.select_set(True)
bpy.context.view_layer.objects.active = low_objs[0]
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.uv.smart_project(angle_limit=radians(60), island_margin=0.004, area_weight=0.0, scale_to_bounds=False)
bpy.ops.uv.pack_islands(margin=0.004, rotate=True)
bpy.ops.object.mode_set(mode='OBJECT')
log("smart UV done")

bk = SRC.get("bake", {})
def new_img(name, size, non_color):
    im = bpy.data.images.new(name, size, size, alpha=False, float_buffer=False)
    im.colorspace_settings.name = 'Non-Color' if non_color else 'sRGB'
    im.generated_color = (0.5, 0.5, 1.0, 1) if "normal" in name else (0, 0, 0, 1)
    return im

pk = CFG["unit_key"]
img_col = new_img(f"{pk}_basecolor", bk.get("size", 2048), False)
img_mr = new_img(f"{pk}_metal_rough", bk.get("mr_size", 1024), True)
img_nrm = new_img(f"{pk}_normal", bk.get("normal_size", 2048), True)

# final material for the low parts (glTF-friendly node layout)
mat = bpy.data.materials.new(f"{pk}_baked"); mat.use_nodes = True
nt = mat.node_tree; P = nt.nodes["Principled BSDF"]
uvn = nt.nodes.new("ShaderNodeUVMap"); uvn.uv_map = "UVMap"
tc = nt.nodes.new("ShaderNodeTexImage"); tc.image = img_col
tm = nt.nodes.new("ShaderNodeTexImage"); tm.image = img_mr
tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = img_nrm
for t in (tc, tm, tn): nt.links.new(uvn.outputs["UV"], t.inputs["Vector"])
sep = nt.nodes.new("ShaderNodeSeparateColor")
nm = nt.nodes.new("ShaderNodeNormalMap"); nm.uv_map = "UVMap"
nt.links.new(tc.outputs["Color"], P.inputs["Base Color"])
nt.links.new(tm.outputs["Color"], sep.inputs["Color"])
nt.links.new(sep.outputs["Green"], P.inputs["Roughness"]); nt.links.new(sep.outputs["Blue"], P.inputs["Metallic"])
nt.links.new(tn.outputs["Color"], nm.inputs["Color"]); nt.links.new(nm.outputs["Normal"], P.inputs["Normal"])
for o in low_objs: o.data.materials.append(mat)
nt.nodes.active = tc   # viewport/Workbench texture = colour

# high material: find its textures by socket
hm = HIGH.active_material; hnt = hm.node_tree; HP = [n for n in hnt.nodes if n.type == 'BSDF_PRINCIPLED'][0]
def src_tex(sock):
    stack = [l.from_node for l in HP.inputs[sock].links]
    while stack:
        n = stack.pop()
        if n.type == 'TEX_IMAGE': return n
        for i in n.inputs: stack += [l.from_node for l in i.links]
hc, hmr, hn = src_tex("Base Color"), src_tex("Roughness") or src_tex("Metallic"), src_tex("Normal")
STATS["source_textures"] = {k: (list(n.image.size) if n else None) for k, n in
                            (("basecolor", hc), ("metal_rough", hmr), ("normal", hn))}
out_node = [n for n in hnt.nodes if n.type == 'OUTPUT_MATERIAL'][0]
emis = hnt.nodes.new("ShaderNodeEmission")

scene.render.engine = 'CYCLES'; scene.cycles.device = 'CPU'; scene.cycles.samples = 1
scene.cycles.use_denoising = False
bs = scene.render.bake
bs.use_selected_to_active = True; bs.cage_extrusion = bk.get("extrusion", 0.04)
bs.max_ray_distance = bk.get("max_ray", 0.2); bs.margin = bk.get("margin", 6); bs.margin_type = 'EXTEND'
bs.target = 'IMAGE_TEXTURES'

def set_target(img):
    for t in (tc, tm, tn): t.select = False
    tgt = {img_col: tc, img_mr: tm, img_nrm: tn}[img]; tgt.select = True; nt.nodes.active = tgt

def bake_all(kind, img):
    set_target(img)
    for i, o in enumerate(low_objs):
        bpy.ops.object.select_all(action='DESELECT')
        HIGH.select_set(True); o.select_set(True); bpy.context.view_layer.objects.active = o
        bs.use_clear = (i == 0)
        if kind == 'EMIT': bpy.ops.object.bake(type='EMIT', use_clear=(i == 0))
        else: bpy.ops.object.bake(type='NORMAL', normal_space='TANGENT', use_clear=(i == 0))
    log("baked", img.name, list(img.size))

# colour: source base colour -> emission
hnt.links.new(hc.outputs["Color"], emis.inputs["Color"]); hnt.links.new(emis.outputs[0], out_node.inputs["Surface"])
bake_all('EMIT', img_col)
# metal-rough: source MR texture -> emission (non-colour data passes straight)
if hmr:
    hnt.links.new(hmr.outputs["Color"], emis.inputs["Color"]); bake_all('EMIT', img_mr)
# normal: restore the original principled (normal map included) and bake tangent normals
hnt.links.new(HP.outputs[0], out_node.inputs["Surface"])
bake_all('NORMAL', img_nrm)

def save(img, fmt, q=90):
    ext_ = {"JPEG": "jpg", "PNG": "png"}[fmt]
    fp = os.path.join(TEX, f"{img.name}.{ext_}")
    img.filepath_raw = fp; img.file_format = fmt
    scene.render.image_settings.quality = q
    img.save(); img.pack()
    return fp
STATS["textures"] = {"basecolor": [save(img_col, "JPEG", 90), list(img_col.size)],
                     "metal_rough": [save(img_mr, "PNG"), list(img_mr.size)],
                     "normal": [save(img_nrm, "PNG"), list(img_nrm.size)]}

# ------------------------------------------------------------------ 6b. cap cut seams (after bake)
# The scan is fused, so the plinth has no top surface under the turret. Fill the open loops the cut
# left on parts listed in source.cap_parts and give the caps the UV of a nearby up-facing face
# (plinth deck colour), so a turned turret does not reveal a black hole.
STATS["caps"] = {}
for cp in SRC.get("cap_parts", []):
    ob = objs[cp["part"]]; bm = bmesh.new(); bm.from_mesh(ob.data); uvl = bm.loops.layers.uv.active
    zlo = cp.get("z_min", -1e9)
    bnd = [e for e in bm.edges if e.is_boundary and min(v.co.z for v in e.verts) >= zlo]
    nf0 = len(bm.faces)
    res = bmesh.ops.holes_fill(bm, edges=bnd, sides=0)
    new = res["faces"]
    if new:
        bmesh.ops.triangulate(bm, faces=new)
    # loops holes_fill could not close (non-manifold corners): cover them with a flat plate just
    # under the loop, vertices ordered by angle round the loop centre (fine for blocky footprints)
    left = [e for e in bm.edges if e.is_boundary and min(v.co.z for v in e.verts) >= zlo]
    seen = set(); plates = 0
    import math as _m
    for e in left:
        if e in seen: continue
        st = [e]; seen.add(e); comp = set()
        while st:
            x = st.pop()
            for v in x.verts:
                comp.add(v)
                for y in v.link_edges:
                    if y.is_boundary and y not in seen and min(w.co.z for w in y.verts) >= zlo: seen.add(y); st.append(y)
        if len(comp) < 3: continue
        cxy = sum((v.co for v in comp), Vector()) / len(comp); z0 = min(v.co.z for v in comp) - 0.003
        pts = sorted(((v.co.x, v.co.y) for v in comp), key=lambda q: _m.atan2(q[1] - cxy.y, q[0] - cxy.x))
        nv = [bm.verts.new((x, y, z0)) for x, y in pts]
        try:
            f = bm.faces.new(nv); f.normal_update()
            if f.normal.z < 0: f.normal_flip()
            bmesh.ops.triangulate(bm, faces=[f]); plates += 1
        except ValueError:
            pass
    bm.faces.ensure_lookup_table()
    capf = [f for f in bm.faces[nf0:]]
    ref = [f for f in bm.faces[:nf0] if f.normal.z > 0.95 and cp.get("ref_z", [-1e9, 1e9])[0] <= f.calc_center_median().z <= cp.get("ref_z", [-1e9, 1e9])[1]]
    if ref and capf:
        rf = max(ref, key=lambda f: f.calc_area())
        uv0 = sum((l[uvl].uv for l in rf.loops), Vector((0, 0))) / len(rf.loops)
        for f in capf:
            f.material_index = 0; f.smooth = False
            for l in f.loops: l[uvl].uv = uv0
    bm.normal_update(); bm.to_mesh(ob.data); bm.free()
    STATS["caps"][cp["part"]] = {"cap_faces": len(capf), "cover_plates": plates, "ref_faces": len(ref)}
    STATS["parts"][cp["part"]]["tris"] = ntris(ob)
    log("cap", cp["part"], len(capf), "faces")
STATS["tris_low"] = sum(p["tris"] for p in STATS["parts"].values())

# ------------------------------------------------------------------ 7. team mask from the bake
tmk = SRC.get("team_mask")
if tmk and C.sprites_on(CFG):     # texture team mask only feeds the (optional, default-off) sprite team strip
    sz = img_col.size[0]
    px = np.array(img_col.pixels[:]).reshape(sz, sz, 4)[:, :, :3]
    # pixels[] of an sRGB image are in linear here? Blender returns the stored (display-referred) bytes as floats
    import colorsys as _c
    r, g, b = px[..., 0], px[..., 1], px[..., 2]
    mx, mn = px.max(-1), px.min(-1); d = mx - mn + 1e-6
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    sat = d / (mx + 1e-6)
    mask = np.zeros(mx.shape, bool)
    for h0, h1 in tmk["hue_ranges_deg"]:
        mask |= (h >= h0) & (h <= h1)
    mask &= (sat >= tmk.get("sat_min", 0.25)) & (mx >= tmk.get("val_min", 0.1))
    # soften: 3x3 box blur so edges are not jagged
    mf = mask.astype(np.float32); pad = np.pad(mf, 1, mode="edge")
    mf = sum(pad[1 + dy:1 + dy + sz, 1 + dx:1 + dx + sz] for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9.0
    ms = tmk.get("size", 1024)
    mimg = bpy.data.images.new(f"{pk}_team_mask", sz, sz, alpha=False)
    mimg.colorspace_settings.name = 'Non-Color'
    flat = np.dstack([mf, mf, mf, np.ones_like(mf)]).ravel()
    mimg.pixels.foreach_set(flat.astype(np.float32))
    if ms != sz: mimg.scale(ms, ms)
    STATS["team_mask"] = {"path": save(mimg, "PNG"), "size": list(mimg.size),
                          "coverage": round(float(mask.mean()), 4), "rule": tmk}
    mimg.use_fake_user = True
    log("team mask coverage", STATS["team_mask"]["coverage"])

# drop the high-poly and its 4K images from the work file
src_imgs = [n.image for n in hnt.nodes if n.type == 'TEX_IMAGE' and n.image]
bpy.data.objects.remove(HIGH, do_unlink=True)
for im in src_imgs: bpy.data.images.remove(im)
bpy.data.materials.remove(hm)

# ------------------------------------------------------------------ 8. armature
pv = dict(SRC["pivots"])
def part_base_centre(pn):
    c = verts_np(objs[pn]); z0 = c[:, 2].min(); b = c[c[:, 2] < z0 + 0.12]
    return [round(float((b[:, 0].min() + b[:, 0].max()) / 2), 3), round(float((b[:, 1].min() + b[:, 1].max()) / 2), 3), round(float(z0), 3)]
for k, v in list(pv.items()):
    if isinstance(v, str) and v.startswith("auto_part_base:"):
        pv[k] = part_base_centre(v.split(":")[1])
# sockets: extreme points of the gun part along its axis, split left/right
sk = SRC.get("sockets", {}); sockets = {}
if sk:
    a = radians(sk.get("axis_deg_from_y", 0.0)); axis = np.array([0, cos(a), sin(a)])
    c = verts_np(objs[sk["part"]]); proj = c @ axis
    names = sk["names"]
    groups = [c[:, 0] < 0, c[:, 0] >= 0] if sk.get("split_x") else [np.ones(len(c), bool)]
    for nm_, g in zip(names, groups):
        cg = c[g]; pg = proj[g]; top = cg[pg >= np.percentile(pg, 99.0)]
        p = top.mean(0)
        # centre of the pod end face: use the face's x/z mid of the end-cap verts
        cap = cg[pg >= pg.max() - 0.06]
        perp = np.array([0, -sin(a), cos(a)])                      # 'up' across the launcher end face
        u = cap @ perp; half = sk.get("pod_half_thickness_m")
        uu = (u.max() - half) if half else (u.min() + u.max()) / 2
        p = axis * pg.max() + perp * uu
        p[0] = (cap[:, 0].min() + cap[:, 0].max()) / 2
        sockets[nm_] = p.round(3).tolist()
if K != 1.0:                                   # final game scale: meshes, pivots and sockets (rig/actions follow via K)
    for _o in objs.values(): apply_matrix(_o, Matrix.Scale(K, 4))
    pv = {k_: [round(c * K, 4) for c in v_] for k_, v_ in pv.items()}
    sockets = {k_: [round(c * K, 4) for c in v_] for k_, v_ in sockets.items()}
    STATS["scale_factor"] = round(s * K, 5); STATS["authoring_scale_factor"] = round(s, 5); STATS["game_scale_k"] = round(K, 5)
    log("game scale K x%.4f applied (authoring %.3f m -> %.3f m footprint)" % (K, AUTH, rs["value_m"]))
STATS["pivots"] = pv; STATS["sockets"] = sockets

arm = bpy.data.armatures.new(CFG["rig"]); RIG = bpy.data.objects.new(CFG["rig"], arm)
scene.collection.objects.link(RIG); bpy.context.view_layer.objects.active = RIG
bpy.ops.object.select_all(action='DESELECT'); RIG.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
E = arm.edit_bones
def bone(name, head, length, parent=None, direction=(0, 1, 0)):
    b = E.new(name); b.head = Vector(head); b.tail = Vector(head) + Vector(direction).normalized() * length * K
    b.roll = 0.0
    if parent: b.parent = E[parent]
    b.use_deform = False
    return b
body = CFG.get("body_bone", "base")
bone("root", (0, 0, 0), 1.0)
bone(body, (0, 0, 0.05), 0.8, "root")
bone("turret", pv["turret"], 0.8, body)
bone("gun_elevation", pv["gun_elevation"], 0.6, "turret")
if "radar_spin" in pv: bone("radar_spin", pv["radar_spin"], 0.3, "turret")
a = radians(sk.get("axis_deg_from_y", 0.0)) if sk else 0.0
for nm_, p in sockets.items():
    bone(nm_, p, 0.25, "gun_elevation", direction=(0, cos(a), sin(a)))
bpy.ops.object.mode_set(mode='OBJECT')
for pb in RIG.pose.bones: pb.rotation_mode = 'XYZ'
bpy.context.view_layer.update()
for part in parts:
    ob = objs[part["name"]]; b = RIG.data.bones[part["bone"]]; pb = RIG.pose.bones[part["bone"]]
    mw = ob.matrix_world.copy()
    ob.parent = RIG; ob.parent_type = 'BONE'; ob.parent_bone = part["bone"]
    ob.matrix_parent_inverse = (RIG.matrix_world @ pb.matrix @ Matrix.Translation((0, b.length, 0))).inverted()
    ob.matrix_basis = mw
bpy.context.view_layer.update()
STATS["bones"] = [b.name for b in arm.bones]
log("rig:", STATS["bones"])

# ------------------------------------------------------------------ 9. actions (static defence set)
RIG.animation_data_create()
PB = RIG.pose.bones
ANIM = [b for b in ("root", body, "turret", "gun_elevation", "radar_spin") if b in PB]
def act(name, f0, f1, cyclic=False):
    a = bpy.data.actions.new(name); a.use_fake_user = True; RIG.animation_data.action = a
    a["nopipe_range"] = [f0, f1]
    return a
def k(bn, path, idx, f, v):
    v = v * K if path == "location" else v      # location keys are authored in authoring metres
    pb = PB[bn]; getattr(pb, path)[idx] = v; pb.keyframe_insert(path, index=idx, frame=f, group=bn)
def zero(f, bones=ANIM):
    for bn in bones:
        for i in range(3):
            k(bn, "location", i, f, 0.0); k(bn, "rotation_euler", i, f, 0.0)
def finish(a, f0, f1, cyclic=False, linear=()):
    a.frame_range = (f0, f1); a.use_frame_range = True; a.use_cyclic = cyclic
    for fc in a.fcurves:
        for kp in fc.keyframe_points:
            if fc.group and fc.group.name in linear and fc.data_path == "rotation_euler": kp.interpolation = 'LINEAR'
    for pb in PB: pb.location = (0, 0, 0); pb.rotation_euler = (0, 0, 0)

AN = {}
STOW = radians(-18.0)                      # pods lowered for deploy/undeploy (12 deg above horizontal)
# idle 1-96, loops: radar head one full turn, turret slow scan +-10 deg
a = act("idle", 1, 96); zero(1)
if "radar_spin" in PB:
    k("radar_spin", "rotation_euler", 2, 97, -2 * pi)
for f, d in ((25, 10.0), (49, 0.0), (73, -10.0), (97, 0.0)):
    k("turret", "rotation_euler", 2, f, radians(d))
zero(97, [b for b in ANIM if b not in ("turret", "radar_spin")])
finish(a, 1, 96, True, linear=("radar_spin",)); AN["idle"] = [1, 96]
# deploy 1-36: pods from stowed (-18) to ready (rest); radar starts turning
a = act("deploy", 1, 36); zero(1); k("gun_elevation", "rotation_euler", 0, 1, STOW)
k("gun_elevation", "rotation_euler", 0, 30, radians(1.5)); k("gun_elevation", "rotation_euler", 0, 36, 0.0)
if "radar_spin" in PB: k("radar_spin", "rotation_euler", 2, 36, -pi / 2)
finish(a, 1, 36); AN["deploy"] = [1, 36]
# undeploy 1-30: ready -> stowed, turret recentres
a = act("undeploy", 1, 30); zero(1); k("gun_elevation", "rotation_euler", 0, 30, STOW)
if "radar_spin" in PB: k("radar_spin", "rotation_euler", 2, 30, 0.0)
finish(a, 1, 30); AN["undeploy"] = [1, 30]
# fire 1-24: launch at frame 3 (left) and 9 (right); pod kick up + turret shudder
a = act("fire", 1, 24); zero(1)
for f, d in ((3, 2.5), (6, 0.4), (9, 2.0), (13, 0.3), (24, 0.0)):
    k("gun_elevation", "rotation_euler", 0, f, radians(d))
for f, d in ((3, 0.6), (5, -0.4), (9, 0.5), (11, -0.3), (16, 0.0), (24, 0.0)):
    k("turret", "rotation_euler", 2, f, radians(d))
for f, dz in ((3, -0.015), (7, 0.0), (9, -0.012), (13, 0.0)):
    k(body, "location", 2, f, dz)
finish(a, 1, 24); AN["fire"] = [1, 24]
# destroyed 1-40: jolt, sink 0.3 m, list 5 deg; turret knocked 32 deg and tipped; pods droop; holds last frame
a = act("destroyed", 1, 40); zero(1)
k("root", "location", 2, 4, 0.05); k("root", "location", 2, 32, -0.30); k("root", "location", 2, 40, -0.30)
for f, (rx, ry) in ((32, (2.0, -5.0)), (40, (2.0, -5.0))):
    k("root", "rotation_euler", 0, f, radians(rx)); k("root", "rotation_euler", 1, f, radians(ry))
k("turret", "rotation_euler", 2, 22, radians(32.0)); k("turret", "rotation_euler", 2, 40, radians(32.0))
k("turret", "rotation_euler", 1, 22, radians(6.0)); k("turret", "rotation_euler", 1, 40, radians(6.0))
k("turret", "location", 2, 6, 0.12); k("turret", "location", 2, 22, -0.03); k("turret", "location", 2, 40, -0.03)
k("gun_elevation", "rotation_euler", 0, 28, radians(-22.0)); k("gun_elevation", "rotation_euler", 0, 40, radians(-22.0))
if "radar_spin" in PB:
    k("radar_spin", "rotation_euler", 1, 18, radians(-25.0)); k("radar_spin", "rotation_euler", 1, 40, radians(-25.0))
finish(a, 1, 40); AN["destroyed"] = [1, 40]
RIG.animation_data.action = None
for pb in PB: pb.location = (0, 0, 0); pb.rotation_euler = (0, 0, 0)
STATS["actions"] = AN
STATS["no_move_note"] = "No `move`: static emplacement on a fixed plinth (no wheels/tracks)."

for t in (tc, tm, tn): t.select = False
tc.select = True; nt.nodes.active = tc
bpy.ops.outliner.orphans_purge(do_recursive=True)
scene.frame_start, scene.frame_end = 1, 96
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "source.blend"), compress=True)
json.dump(STATS, open(os.path.join(OUT, "ingest_stats.json"), "w"), indent=2)
log("saved", os.path.join(OUT, "source.blend"))
