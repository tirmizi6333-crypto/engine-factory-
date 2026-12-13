#!/usr/bin/env python3
"""Pipeline registry -> engine factory entries.

Reads pipeline/registry.json (art-source/pipeline/registry.json in poleshift) (written by run_unit.sh) and writes or updates
godot/resources/engine_factory/entries/<game_id>.json (schema: docs/engine-factory/DESIGN.md).
Optionally merges the entry into godot/resources/engine_factory/factory.json (--update-factory),
which is the file EngineFactory.gd actually reads.

Pipeline-owned fields (rewritten every run): model.glb, model.source_pack, model.pipeline_key,
model.height_m/length_m/width_m, rig.bones, rig.sockets, actions.<name>.clip.
Hand-set fields (kept if the entry already exists): status, model.scale, model.yaw_offset_deg,
model.team_material, rig.muzzle_*, stats, sounds, footprint, notes.

usage (from the repo root or anywhere; --repo-root defaults to three levels above this file):
  python3 pipeline/tools/export_factory_entries.py                 # every registry model
  python3 pipeline/tools/export_factory_entries.py --only interceptor --update-factory
  python3 pipeline/tools/export_factory_entries.py --check         # no writes, exit 1 on any difference
"""
import argparse, copy, json, re, sys
from pathlib import Path

BUILDING_CLASSES = ("building", "static_defence")
ENTRY_ORDER = ["template", "kind", "class", "status", "model", "rig", "actions", "stats", "sounds", "footprint", "notes"]
REQUIRED = ["template", "kind", "class", "status", "model", "rig", "actions", "stats", "sounds", "footprint"]


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def dump(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False)  # no trailing newline, same as the existing repo files


def kind_of(m):
    return m.get("kind") or ("building" if m["unit_class"] in BUILDING_CLASSES else "unit")


def sockets_from_bones(names):
    out = {}
    for b in names:
        mt = re.match(r"^socket_(.+?)(?:_([LR]))?$", b)
        if mt:
            out[mt.group(1) + ("_" + mt.group(2).lower() if mt.group(2) else "")] = b
    return out


def footprint_for(kind, gid, m, game_data, existing):
    if existing and existing.get("footprint") is not None:
        return existing["footprint"]
    if kind != "building":
        return None
    t = m.get("footprint_tiles")
    if t:
        return {"w_tiles": t["w"], "h_tiles": t["h"]}
    b = (game_data or {}).get("BUILDINGS", {}).get(gid)
    return {"w_tiles": b["w"], "h_tiles": b["h"]} if b else {"w_tiles": 0, "h_tiles": 0}


def build_entry(key, m, templates, existing, game_data):
    cls = m["unit_class"]
    if cls not in templates:
        raise SystemExit("%s: no template for class %r in factory.json" % (key, cls))
    kind = kind_of(m); gid = m["game_id"]
    tpl = copy.deepcopy(templates[cls])
    for k in [k for k in tpl if k.startswith("_")]:
        tpl.pop(k)
    e = copy.deepcopy(existing) if existing else {}
    out = {}
    out["template"] = e.get("template", cls)
    out["kind"] = kind
    out["class"] = cls
    out["status"] = e.get("status", m.get("status", "wip"))
    # model
    model = copy.deepcopy(tpl.get("model", {})); model.update(e.get("model", {}))
    dims = m.get("dimensions_m", {})
    sub = "buildings" if kind == "building" else "units"
    model["glb"] = "res://assets/models/%s/%s.glb" % (sub, m["pack"])
    model["source_pack"] = m["paths"]["repo_folder"].rstrip("/") + "/"
    model["pipeline_key"] = key
    model["height_m"] = round(dims.get("height", 0.0), 2)
    model["length_m"] = round(dims.get("length", 0.0), 2)
    model["width_m"] = round(dims.get("width", 0.0), 2)
    out["model"] = model
    # rig: roles from the class template, kept only if the bone exists in the exported rig
    names = set(m["bone_names"])
    rig = copy.deepcopy(tpl.get("rig", {})); rig.update({k: v for k, v in e.get("rig", {}).items() if k not in ("bones", "sockets")})
    rig["bones"] = {role: b for role, b in tpl.get("rig", {}).get("bones", {}).items() if b in names}
    rig["sockets"] = sockets_from_bones(m["bone_names"])
    out["rig"] = rig
    # actions: clip name = action name when the GLB has it, else null
    actions = {}
    for name in list(tpl.get("actions", {}).keys()) + [a for a in m["actions"] if a not in tpl.get("actions", {})]:
        spec = copy.deepcopy(tpl.get("actions", {}).get(name, {"loop": False, "hold_end": False}))
        spec.update({k: v for k, v in e.get("actions", {}).get(name, {}).items() if k != "clip"})
        spec = {"clip": name if name in m["actions"] else None, **{k: v for k, v in spec.items() if k != "clip"}}
        actions[name] = spec
    out["actions"] = actions
    out["stats"] = e.get("stats") or {"table": "BUILDINGS" if kind == "building" else "UNITS", "id": gid}
    out["sounds"] = e.get("sounds") or copy.deepcopy(tpl.get("sounds", {}))
    out["footprint"] = footprint_for(kind, gid, m, game_data, e)
    out["notes"] = e.get("notes", "")
    return {k: out[k] for k in ENTRY_ORDER if k in out}


def validate(gid, entry, root, game_data):
    problems = []
    for f in REQUIRED:
        if f not in entry:
            problems.append("missing field " + f)
    glb = entry["model"]["glb"]
    if not glb.startswith("res://"):
        problems.append("model.glb is not a res:// path")
    elif not (root / "godot" / glb[len("res://"):]).exists():
        problems.append("GLB not in repo yet: godot/" + glb[len("res://"):])
    if game_data:
        table = game_data.get(entry["stats"]["table"], {})
        if entry["stats"]["id"] not in table:
            problems.append("stats id %r not in game_data.json %s" % (entry["stats"]["id"], entry["stats"]["table"]))
        elif entry["kind"] == "building" and entry["footprint"]:
            b = table[entry["stats"]["id"]]
            if (entry["footprint"]["w_tiles"], entry["footprint"]["h_tiles"]) != (b.get("w"), b.get("h")):
                problems.append("footprint %s differs from game_data.json w=%s h=%s" % (entry["footprint"], b.get("w"), b.get("h")))
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = Path(__file__).resolve()
    # repo root = nearest parent that holds godot/ (poleshift: art-source/pipeline/tools -> 3 up;
    # standalone layout: pipeline/tools -> 2 up). Falls back to the poleshift depth.
    root_default = next((p for p in here.parents if (p / "godot").is_dir()), here.parents[3])
    ap.add_argument("--repo-root", default=str(root_default), help="repo root (contains godot/ and pipeline/)")
    ap.add_argument("--registry", help="default: <tools>/../registry.json")
    ap.add_argument("--only", action="append", help="game_id (or registry key) to export; repeatable")
    ap.add_argument("--update-factory", action="store_true", help="also merge each entry into factory.json (units/buildings) and drop matching pending entries")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 if any entry file would change")
    a = ap.parse_args()
    root = Path(a.repo_root)
    reg = load(a.registry or here.parent.parent / "registry.json")["models"]
    ef = root / "godot/resources/engine_factory"
    factory = load(ef / "factory.json"); templates = factory["templates"]
    gd_path = root / "godot/resources/game_data.json"
    game_data = load(gd_path) if gd_path.exists() else None
    (ef / "entries").mkdir(parents=True, exist_ok=True)
    changed = 0; bad = 0
    for key, m in reg.items():
        gid = m["game_id"]
        if m.get("game_id_is_working_name"):
            print("skip %s: game id %r is only a working name" % (key, gid)); continue
        if a.only and gid not in a.only and key not in a.only:
            continue
        path = ef / "entries" / (gid + ".json")
        existing = load(path) if path.exists() else None
        entry = build_entry(key, m, templates, existing, game_data)
        probs = validate(gid, entry, root, game_data)
        text = dump(entry); old = path.read_text(encoding="utf-8") if path.exists() else None
        state = "unchanged" if old == text else ("new" if old is None else "updated")
        if state != "unchanged":
            changed += 1
            if not a.check:
                path.write_text(text, encoding="utf-8")
        print("%-9s %s -> %s" % (state, gid, path.relative_to(root)))
        for p in probs:
            print("  WARN", p); bad += 1
        if a.update_factory and not a.check:
            table = "buildings" if entry["kind"] == "building" else "units"
            factory.setdefault(table, {})[gid] = entry
            for pk in [pk for pk, pe in factory.get("pending", {}).items() if gid in pe.get("game_id_candidates", [])]:
                factory["pending"].pop(pk); print("  removed pending entry", pk)
    if a.update_factory and not a.check:
        (ef / "factory.json").write_text(dump(factory), encoding="utf-8")
        print("factory.json updated")
    if a.check and changed:
        sys.exit(1)


if __name__ == "__main__":
    main()
