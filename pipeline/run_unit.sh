#!/usr/bin/env bash
# New Order 3D pipeline: one unit, whole chain.
#   ./run_unit.sh units/heavy_siege_tank.json
# source build/copy -> clean -> reduce -> actions -> sprites+mask -> GLB -> verify -> strips -> pack + registry
set -euo pipefail
cd "$(dirname "$0")"
CFG="$1"
BL="${BLENDER:-/workspace/neworder-3d/blender-4.2/blender}"
KEY=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['unit_key'])" "$CFG")
WORK="work/$KEY"
rm -rf "$WORK"; mkdir -p "$WORK/source"
echo "== [1/5] source -> $WORK/source"
python3 - "$CFG" "$WORK/source" <<'PY'
import json, sys, os, shutil, subprocess
cfg = json.load(open(sys.argv[1])); out = os.path.abspath(sys.argv[2]); src = cfg["source"]
bl = os.environ.get("BLENDER", "/workspace/neworder-3d/blender-4.2/blender")
if src["type"] == "build_script":
    shutil.copy2(src["script"], out)                         # never run in Leo's folder
    env = dict(os.environ)
    for k, v in src.get("env", {}).items(): env[k] = str(v).format(**cfg)
    env["PWD"] = out
    r = subprocess.run([bl, "-b", "--python", os.path.join(out, os.path.basename(src["script"]))], cwd=out, env=env,
                       capture_output=True, text=True)
    open(os.path.join(out, "build.log"), "w").write(r.stdout + r.stderr)
    if r.returncode: sys.exit("source build failed, see build.log")
    shutil.move(os.path.join(out, src["blend_out"]), os.path.join(out, "source.blend"))
elif src["type"] == "blend":
    shutil.copy2(src["path"], os.path.join(out, "source.blend"))   # work on a copy
elif src["type"] == "glb":
    # raw GLB (Meshy etc.): import, scale, split, reduce, bake, rig, actions -> source.blend
    here = os.getcwd()
    r = subprocess.run([bl, "-b", "--factory-startup", "--python", os.path.join(here, "nopipe", "glb_ingest.py"), "--",
                        os.path.abspath(sys.argv[1]), out], capture_output=True, text=True)
    open(os.path.join(out, "ingest.log"), "w").write(r.stdout + r.stderr)
    print("\n".join(l for l in r.stdout.splitlines() if l.startswith("[ingest")))
    if r.returncode or not os.path.exists(os.path.join(out, "source.blend")): sys.exit("glb ingest failed, see ingest.log")
else:
    sys.exit("source type not supported yet: " + src["type"])
PY
echo "== [2/5] blender stage (clean, reduce, actions, sprites, GLB)"
"$BL" -b "$WORK/source/source.blend" --python nopipe/blender_stage.py -- "$CFG" "$WORK" > "$WORK/stage.log" 2>&1 \
  || { grep -E "Error|Traceback" -A5 "$WORK/stage.log" | head -40; exit 1; }
grep "\[nopipe\]" "$WORK/stage.log"
echo "== [3/5] verify GLB"
GLB=$(python3 -c "import json;print(json.load(open('$WORK/stage_stats.json'))['glb'])")
python3 tools/verify_glb.py "$GLB" "$WORK/stage_stats.json" > "$WORK/verify.txt" || true
python3 -c "import json;d=json.load(open('$GLB.verify.json'));print('tris',d['triangles'],'size',d['size_xyz'],'anims',d['animations']);print('checks',d['checks']);print('PASS' if d['pass'] else 'FAIL')"
echo "== [4/5] previews (8-dir contact sheet; game strips only if sprites on)"
python3 tools/compose_strips.py "$CFG" "$WORK" > "$WORK/sprites.txt"
if python3 -c "import json,sys;sys.exit(0 if json.load(open(sys.argv[1])).get('pose_sheet') else 1)" "$CFG"; then
  echo "== [4b] rig pose sheet (Workbench)"
  CLEAN=$(python3 -c "import json;print(json.load(open('$WORK/stage_stats.json'))['clean_blend'])")
  PSCRIPT=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('pose_sheet_script','tools/pose_sheet.py'))" "$CFG")
  "$BL" -b "$CLEAN" --python "$PSCRIPT" -- "$CFG" "$WORK/pose_sheet.png" > "$WORK/pose_sheet.log" 2>&1 \
    || { grep -E "Error|Traceback" -A5 "$WORK/pose_sheet.log" | head -20; exit 1; }
  python3 tools/compose_pose_sheet.py "$WORK/pose_sheet.png" "$KEY: rig poses (Workbench, cheap)"
fi
VS=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('verify_script',''))" "$CFG")
if [ -n "$VS" ]; then
  echo "== [4c] class verification ($VS)"
  CLEAN=$(python3 -c "import json;print(json.load(open('$WORK/stage_stats.json'))['clean_blend'])")
  "$BL" -b "$CLEAN" --python "$VS" -- "$CFG" "$GLB" "$WORK/verify_tel.json" > "$WORK/verify_tel.log" 2>&1 || { grep -E "Error|Traceback" -A5 "$WORK/verify_tel.log" | head -20; exit 1; }
  python3 -c "import json;d=json.load(open('$WORK/verify_tel.json'));c=d['clearance'];g=d['glb'];print('clearance: poses',c['poses_sampled'],'clip_free',c['clip_free'],'| glb round trip',g['pass'],'| ALL','PASS' if d['pass'] else 'FAIL')"
fi
echo "== [5/5] pack + manifest + registry"
python3 tools/write_pack.py "$CFG" "$WORK"
