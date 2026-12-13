#!/usr/bin/env python3
"""Downsample supersampled frames into game strips + team mask + contact sheet + preview.
usage: compose_strips.py <unit_config.json> <workdir>"""
import json, os, sys
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nopipe import conventions as C

cfg = json.load(open(sys.argv[1])); work = sys.argv[2]
st = json.load(open(os.path.join(work, "stage_stats.json")))
spec = C.sprite_spec(cfg); fw, fh = spec["fw"], spec["fh"]
name = cfg["sprite_name"]
out = os.path.join(work, "sprites")
if st.get("sprites_on", C.sprites_on(cfg)): os.makedirs(out, exist_ok=True)


def load(fp):
    im = Image.open(fp).convert("RGBA")
    # premultiply before resampling so transparent edges don't get dark fringes
    r, g, b, a = im.split()
    pm = Image.merge("RGBA", [Image.composite(c, Image.new("L", im.size, 0), a) for c in (r, g, b)] + [a])
    pm = pm.resize((fw, fh), Image.LANCZOS)
    r, g, b, a = pm.split()
    def un(c):
        return Image.eval(Image.merge("LA", (c, a)), lambda v: v).split()[0]
    px = pm.load(); w, h = pm.size
    res = Image.new("RGBA", (w, h))
    rp = res.load()
    for y in range(h):
        for x in range(w):
            R, G, B, A = px[x, y]
            if A: rp[x, y] = (min(255, R * 255 // A), min(255, G * 255 // A), min(255, B * 255 // A), A)
    return res


def strip(files, team=False):
    S = Image.new("RGBA", (fw * len(files), fh), (0, 0, 0, 0))
    for i, fp in enumerate(files):
        f = load(fp)
        if team:
            # repo convention: mask is drawn on top of the colour strip, modulated by team colour
            # -> greyscale shading in RGB (white = full team colour), alpha = coverage
            r, g, b, a = f.split()
            lum = Image.merge("RGB", (r, g, b)).convert("L")
            lum = Image.eval(lum, lambda v: min(255, int(v * 1.15 + 20)))
            f = Image.merge("RGBA", (lum, lum, lum, a))
        S.paste(f, (i * fw, 0))
    return S


res = {}
SPR_ON = st.get("sprites_on", C.sprites_on(cfg))
for key, suffix in (("color", ""), ("team", "_team"), ("color_deployed", "_deployed"), ("team_deployed", "_deployed_team")):
    if key in st["frames"] and SPR_ON:
        S = strip(st["frames"][key], team=key.startswith("team"))
        fp = os.path.join(out, f"spr-{name}{suffix}.png"); S.save(fp, optimize=True)
        res[key] = {"path": fp, "size": list(S.size)}

# contact sheet for review: 8 dirs, colour over checker + team tint preview, 3x nearest
if SPR_ON:
    col = Image.open(res["color"]["path"]); team = Image.open(res["team"]["path"])
else:   # 3D-only: preview sheet straight from the colour frames, no strip files, no team row
    col = strip(st["frames"]["color"]); team = None
Z = 3 if fw <= 200 else 2; pad = 6; lab = 16
ROWS = 2 if team is not None else 1
W = 4 * (fw * Z + pad) + pad; H = 2 * (ROWS * fh * Z + lab + pad) + pad + 28
sheet = Image.new("RGB", (W, H), (34, 36, 40)); d = ImageDraw.Draw(sheet)
try:
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13)
    big = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 15)
except Exception:
    font = big = ImageFont.load_default()
sp = st["sprite"]
piv = ("yellow=building centre (engine pivot)" if cfg["sprite_class"].startswith("bldg_")
       else "yellow=length-centre pivot (ax,ay)  cyan=hull origin")
hdr = (f"{st['pack']}  spr-{name}.png {col.size[0]}x{col.size[1]} ({fw}x{fh} x8, 0=E clockwise)  " if SPR_ON
       else f"{st['pack']}  3D preview, 8 directions (0=E clockwise), Cycles {sp['samples']} spp  ")
d.text((pad, 6), hdr + (f"| {piv}  | {sp['k_used_px_per_m']:.2f} px/m ({sp['scale_vs_game']*100:.0f}% of game)" if SPR_ON else ""),
       fill=(230, 230, 230), font=big)
tint = (60, 120, 230)
hull_px = sp.get("hull_origin_px") or {}
clip = {}
for i in range(8):
    cx = pad + (i % 4) * (fw * Z + pad); cy = 28 + pad + (i // 4) * (ROWS * fh * Z + lab + pad)
    bg = Image.new("RGBA", (fw, fh), (92, 98, 84, 255))
    fr = col.crop((i * fw, 0, (i + 1) * fw, fh))
    tm = team.crop((i * fw, 0, (i + 1) * fw, fh)) if team is not None else Image.new("RGBA", (fw, fh))
    a = Image.alpha_composite(bg, fr)
    r, g, b, al = tm.split()
    tcol = Image.merge("RGBA", (r.point(lambda v: v * tint[0] // 255), g.point(lambda v: v * tint[1] // 255),
                                b.point(lambda v: v * tint[2] // 255), al))
    t = Image.alpha_composite(a, tcol)
    # clip report on the colour frame (alpha)
    arr = fr.split()[-1]
    bb = arr.getbbox()
    # edge-touch: any opaque pixel on the 1-px border
    edge = {"L": False, "R": False, "T": False, "B": False}
    px = arr.load()
    for y in range(fh):
        if px[0, y] > 8: edge["L"] = True
        if px[fw - 1, y] > 8: edge["R"] = True
    for x in range(fw):
        if px[x, 0] > 8: edge["T"] = True
        if px[x, fh - 1] > 8: edge["B"] = True
    clip[C.DIR_NAMES[i]] = {"bbox": list(bb) if bb else None, "edge": edge,
                            "margin": None if not bb else [bb[0], bb[1], fw - bb[2], fh - bb[3]]}
    for im in (a, t):
        dd = ImageDraw.Draw(im)
        px_, py_ = spec["ax"] * fw, spec["ay"] * fh
        dd.line((px_ - 3, py_, px_ + 3, py_), fill=(255, 220, 0, 255)); dd.line((px_, py_ - 3, px_, py_ + 3), fill=(255, 220, 0, 255))
        hp = hull_px.get(C.DIR_NAMES[i])
        if hp:
            hx, hy = hp
            dd.line((hx - 3, hy, hx + 3, hy), fill=(80, 220, 255, 255)); dd.line((hx, hy - 3, hx, hy + 3), fill=(80, 220, 255, 255))
    sheet.paste(a.convert("RGB").resize((fw * Z, fh * Z), Image.NEAREST), (cx, cy + lab))
    if team is not None:
        sheet.paste(t.convert("RGB").resize((fw * Z, fh * Z), Image.NEAREST), (cx, cy + lab + fh * Z))
    d.text((cx, cy), f"{i} = {C.DIR_NAMES[i]}", fill=(255, 210, 120), font=font)
cs = os.path.join(work, "contact_sheet_8dir.png"); sheet.save(cs)
res["contact_sheet"] = {"path": cs, "size": list(sheet.size)}
res["clip"] = clip
pv = os.path.join(work, "preview.png"); Image.open(st["preview_raw"]).save(pv)
res["preview"] = {"path": pv}
json.dump(res, open(os.path.join(work, "sprites.json"), "w"), indent=2)
print(json.dumps(res, indent=1))
