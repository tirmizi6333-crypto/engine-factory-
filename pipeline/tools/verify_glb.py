#!/usr/bin/env python3
"""Read a GLB back (no Blender) and check New Order delivery rules.
usage: verify_glb.py <file.glb> [stage_stats.json] -> prints JSON, writes <glb>.verify.json"""
import json, struct, sys, os
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nopipe import conventions as C

path = sys.argv[1]
st = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else {}
data = open(path, "rb").read()
magic, ver, length = struct.unpack_from("<III", data, 0)
assert magic == 0x46546C67, "not a GLB"
jl, jt = struct.unpack_from("<II", data, 12)
G = json.loads(data[20:20 + jl])


def trs(n):
    if "matrix" in n:
        return np.array(n["matrix"], dtype=float).reshape(4, 4).T
    t = n.get("translation", [0, 0, 0]); r = n.get("rotation", [0, 0, 0, 1]); s = n.get("scale", [1, 1, 1])
    x, y, z, w = r
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4); M[:3, :3] = R * np.array(s); M[:3, 3] = t
    return M


nodes = G["nodes"]; world = {}
def walk(i, P):
    M = P @ trs(nodes[i]); world[i] = M
    for c in nodes[i].get("children", []): walk(c, M)
roots = G["scenes"][G.get("scene", 0)]["nodes"]
for r in roots: walk(r, np.eye(4))

lo = np.full(3, 1e9); hi = np.full(3, -1e9); tris = 0; mesh_nodes = 0
for i, n in enumerate(nodes):
    if "mesh" not in n: continue
    mesh_nodes += 1
    for p in G["meshes"][n["mesh"]]["primitives"]:
        a = G["accessors"][p["attributes"]["POSITION"]]
        mn, mx = np.array(a["min"]), np.array(a["max"])
        corners = np.array([[x, y, z, 1] for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])])
        wc = (world[i] @ corners.T).T[:, :3]
        lo = np.minimum(lo, wc.min(0)); hi = np.maximum(hi, wc.max(0))
        cnt = G["accessors"][p["indices"]]["count"] if "indices" in p else a["count"]
        tris += cnt // 3 if p.get("mode", 4) == 4 else 0

bones = set(st.get("bones", []))
named = {n.get("name"): i for i, n in enumerate(nodes)}
root_info = [{"name": nodes[r].get("name"), "translation": nodes[r].get("translation", [0, 0, 0]),
              "rotation": nodes[r].get("rotation", [0, 0, 0, 1]), "scale": nodes[r].get("scale", [1, 1, 1])} for r in roots]
res = {"file": path, "bytes": len(data), "mb": round(len(data) / 1e6, 2),
       "root_nodes": root_info, "mesh_nodes": mesh_nodes, "triangles": tris,
       "bone_nodes": sum(1 for n in nodes if n.get("name") in bones and "mesh" not in n),
       "aabb_min": lo.round(3).tolist(), "aabb_max": hi.round(3).tolist(),
       "size_xyz": (hi - lo).round(3).tolist(),
       "animations": [a["name"] for a in G.get("animations", [])],
       "images": len(G.get("images", [])), "materials": len(G.get("materials", []))}
checks = {}
checks["y_up_ground_at_0"] = abs(lo[1]) < 0.05 and hi[1] > 1.0
checks["length_along_z"] = (hi[2] - lo[2]) > (hi[0] - lo[0])
for probe in ["socket_muzzle", "gun_elevation", "turret"] + sorted(n for n in named if n and n.startswith("socket_muzzle_")):
    if probe in named:
        pos = world[named[probe]][:3, 3]
        res[f"{probe}_world"] = pos.round(3).tolist()
vc = st.get("verify_cfg", {})
mz = [v for k, v in res.items() if k.startswith("socket_muzzle") and k.endswith("_world")]
if "socket_muzzle_world" in res:
    checks["muzzle_at_plus_z"] = res["socket_muzzle_world"][2] > 3.0
elif mz:   # several muzzles (launchers): every muzzle ahead of the origin = +Z forward
    gz = res.get("gun_elevation_world", [0, 0, 0])[2]
    checks["muzzle_at_plus_z"] = all(v[2] > gz + 0.3 for v in mz)   # muzzles ahead of the pitch pivot
checks["plus_z_forward_extent"] = hi[2] > -lo[2]       # long gun end is the front
checks["root_identity_rotation"] = all(abs(a - b) < 1e-4 for r in root_info for a, b in zip(r["rotation"], [0, 0, 0, 1]))
checks["tris_under_budget"] = tris < vc.get("tri_budget", C.TRI_BUDGET["vehicle"])
checks["actions_standard"] = sorted(res["animations"]) == sorted(vc.get("expected_actions", C.STANDARD_ACTIONS))
checks["glb_under_100mb"] = len(data) < C.MAX_GLB_MB * 1e6
# embedded images: read PNG/JPEG headers for the 2K cap
sizes = []
for im in G.get("images", []):
    bv = G["bufferViews"][im["bufferView"]]; off = 20 + jl + 8 + bv.get("byteOffset", 0); b = data[off:off + bv["byteLength"]]
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", b[16:24])
    else:      # JPEG: scan for SOF0/2
        i = 2; w = h = 0
        while i < len(b):
            if b[i] != 0xFF: i += 1; continue
            mk = b[i + 1]; ln = struct.unpack(">H", b[i + 2:i + 4])[0]
            if mk in (0xC0, 0xC1, 0xC2): h, w = struct.unpack(">HH", b[i + 5:i + 9]); break
            i += 2 + ln
    sizes.append([im.get("name", ""), im.get("mimeType"), w, h, bv["byteLength"]])
res["image_sizes"] = sizes
checks["textures_max_2k"] = all(max(w, h) <= C.MAX_TEXTURE for _, _, w, h, _ in sizes)
for k in vc.get("checks_off", []):
    if k in checks: res.setdefault("checks_skipped", {})[k] = bool(checks.pop(k))
checks = {k: bool(v) for k, v in checks.items()}
res["checks"] = checks
res["pass"] = all(checks.values())
json.dump(res, open(path + ".verify.json", "w"), indent=2)
print(json.dumps(res, indent=1))
