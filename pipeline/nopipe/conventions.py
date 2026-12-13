"""
New Order shared 3D conventions. Pure Python (no bpy), so both Blender and
system Python import it. Matches Saladin2020/poleshift (Godot 4.7), read 2026-12-07:
  godot/scripts/world/WorldView.gd  (PPM, iso_dir, UNIT_SPR, unit_span, _draw_unit)
  godot/assets/art/manifest.json    (frame sizes, ax/ay/refW)
  art-source/artist-drop/_MANIFEST.csv + skill/_GUIDE (pack layout, axes, budgets)

AUTHORING (inside Blender)
  1 BU = 1 m, METRIC, scale_length 1.0
  +Y forward, +Z up, vehicle left = -X, origin = ground centre of the HULL footprint
  rest pose = travel pose, 24 fps
DELIVERY (glTF / Godot)
  +Y up, +Z forward. The exporter rotates the rig 180 deg about Blender Z and
  applies it, then exports with export_yup=True:  Blender -Y -> glTF +Z.

BONE NAMING SCHEME (rigid vehicles; bones are parent/control bones, not skin)
  root                       ground centre; keyed only by `destroyed` (sink/tilt), never by move
  hull | chassis             body parent: `hull` for tracked, `chassis` for wheeled
  turret                     yaw-only
  gun_elevation              pitch-only
  barrel_recoil              local -Y slide
  socket_<name>              attach points the engine reads (socket_muzzle, socket_msl_0..n)
  <part>_L / <part>_R        sided parts = the vehicle's own left/right (L is -X in Blender authoring, +X in the delivered glTF)
  <part>_<i>                 numbered repeats, 0 = front-most (wheel_L_0..6)
  wheels_L/R, wheels         spin controllers (drivers baked on export)
  ctrl_*                     helper bones that are not meant for engine code
  lowercase snake_case, ASCII only, no Blender ".001" suffixes.
"""

PPM = 3.2                 # Scale.BASE_PIXELS_PER_METRE
ISO_ELEV_DEG = 30.0       # IsoTerrain3DLayer.gd: ortho, 30 deg above horizontal
ISO_YAW_DEG = 45.0
FPS = 24
METRES_PER_BU = 1.0

STANDARD_ACTIONS = ["idle", "move", "deploy", "undeploy", "fire", "destroyed"]
ACTION_ALIASES = {
    "travel_drive": "move", "drive": "move",
    "pack_up": "undeploy",
    "fire_salvo": "fire",
    "death": "destroyed", "dead": "destroyed",
}

# WorldView.iso_dir: E = 0, clockwise in screen space (y down).
DIR_NAMES = ["E", "SE", "S", "SW", "W", "NW", "N", "NE"]

# WorldView.UNIT_SPR / manifest.json "units"
UNIT_SPR = {
    "infantry": {"fw": 78,  "fh": 112, "dirs": 8, "frames": 3, "ax": 0.5, "ay": 0.9369, "ref_w": 0.6667},
    "tank":     {"fw": 160, "fh": 97,  "dirs": 8, "frames": 1, "ax": 0.5, "ay": 0.5726, "ref_w": 0.8688},
    "truck":    {"fw": 160, "fh": 117, "dirs": 8, "frames": 1, "ax": 0.5, "ay": 0.4895, "ref_w": 0.975},
    "drone":    {"fw": 160, "fh": 104, "dirs": 8, "frames": 1, "ax": 0.5, "ay": 0.5129, "ref_w": 0.8375},
}

TRI_BUDGET = {"infantry": 3000, "vehicle": 8000, "building": 15000}
MAX_TEXTURE = 2048
MAX_GLB_MB = 100

MANIFEST_HEADER = ["id", "category", "game_id", "title", "priority", "status",
                   "version", "folder", "notes", "updated"]


def span_factor(domain):
    """WorldView.unit_span at zoom 1, in iso-px per metre of game length."""
    return {"infantry": None, "air": 1.3 * PPM}.get(domain, 1.25 * PPM)


def frame_px_per_metre(sprite_class, game_length_m, domain="vehicle"):
    """
    Frame pixels per screen-plane metre so the unit's game length fills ref_w of
    the frame, exactly how WorldView scales it:  w = span / ref_w, span = L*1.25*PPM.
    I.e. the strip's ref_w*fw pixels correspond to the game length L.
    """
    s = UNIT_SPR[sprite_class]
    return s["fw"] * s["ref_w"] / game_length_m


def pack_name(prefix, game_id, version, status):
    return f"{prefix}_{game_id}_v{int(version):02d}_{status}"


# WorldView.BLDG_SPR (8-dir "dirs" strips only are useful for rotating turrets).
# Buildings are drawn feet-on-south-tip:  w = max(tw,th)*MPT*PPM*hypot(ISO_X,ISO_Y)*1.05*fill,
# rect = (centre.x - w/2, south_tip.y - h, w, h). The building centre therefore lands at a fixed
# frame pixel (x = fw/2, y = fh - 8*T*fw/w_iso) that does not depend on the footprint size T.
MPT = 10.0
ISO_X, ISO_Y = 0.5, 0.25
BLDG_SPR = {
    "turret": {"fw": 284, "fh": 285, "count": 8, "mode": "dirs"},
}


def building_spec(spr_id, fill=1.0):
    d = BLDG_SPR[spr_id]
    fw, fh = d["fw"], d["fh"]
    iso_w_per_tile = MPT * PPM * (ISO_X ** 2 + ISO_Y ** 2) ** 0.5 * 1.05 * fill   # iso px of frame width per tile
    south_drop_iso_per_tile = MPT * PPM * ISO_Y                                 # centre -> south tip, iso px per tile
    from_bottom = south_drop_iso_per_tile / iso_w_per_tile * fw                  # frame px, T cancels
    return {"fw": fw, "fh": fh, "dirs": d["count"], "frames": 1, "ax": 0.5,
            "ay": round(1.0 - from_bottom / fh, 4), "ref_w": None, "mode": d["mode"],
            "_iso_w_per_tile": iso_w_per_tile}


def building_px_per_metre(spr_id, tiles, fill=1.0):
    """Frame px per screen-plane metre at the size WorldView draws the strip for a TxT footprint.
    Iso px per screen metre for the 30 deg / 45 deg ortho camera = PPM / sqrt(2)."""
    s = building_spec(spr_id, fill)
    return s["fw"] / (s["_iso_w_per_tile"] * tiles) * PPM / 2 ** 0.5


def sprite_spec(cfg):
    """Frame spec for cfg['sprite_class']: a UNIT_SPR class or 'bldg_<BLDG_SPR id>'."""
    sc = cfg["sprite_class"]
    if sc.startswith("bldg_"):
        return building_spec(sc[5:], cfg.get("sprite_fill", 1.0))
    return dict(UNIT_SPR[sc])


# 2026-12-07: Sami: the game is going 3D-only; 2D sprite strips + team masks are OFF by default.
# Code kept; turn back on per unit with  "sprites": true  in units/<name>.json.
# Previews (preview.png, 8-direction contact sheet of the 3D model, rig pose sheet) always render.
SPRITES_DEFAULT = False


def sprites_on(cfg):
    return bool(cfg.get("sprites", SPRITES_DEFAULT))
