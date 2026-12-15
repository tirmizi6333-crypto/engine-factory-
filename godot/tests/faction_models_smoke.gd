extends Node
## 1) every faction entry spawns and has its clips. 2) the layers pick the
## owner's faction variant, fall back to the plain entry, and swap on capture.
func _ready() -> void:
	await get_tree().process_frame
	var ef: Node = get_tree().root.get_node("EngineFactory")
	var fails := 0
	var n := 0
	for id in ef.ids():
		if not str(id).contains("@") or OS.get_environment("SKIP_SPAWN") != "":
			continue
		n += 1
		var node: Node3D = ef.spawn_model(id, Color.RED)
		if node == null:
			print("FAIL spawn ", id); fails += 1; continue
		var ap: AnimationPlayer = null
		var found := node.find_children("*", "AnimationPlayer", true, false)
		if not found.is_empty(): ap = found[0]
		var want: Dictionary = ef.action_clips(id)
		var have: PackedStringArray = ap.get_animation_list() if ap else PackedStringArray()
		var missing := []
		for a in want.keys():
			if want[a] != null and not have.has(str(want[a])): missing.append(want[a])
		var aabb := AABB()
		for mi in node.find_children("*", "MeshInstance3D", true, false):
			aabb = aabb.merge((mi as MeshInstance3D).get_aabb())
		print("%s %s clips=%s size=%s" % ["FAIL" if missing else "PASS", id, ",".join(have), aabb.size * float(ef.get_entry(id).model.get("scale", 1.0))])
		if missing: fails += 1
		node.free()
	# layer test
	var sim: Node = get_tree().root.get_node("MatchSim")
	var players := [{"color": "#3060ff", "faction": "usa"}, {"color": "#ff3030", "faction": "russia"}, {"color": "#30ff30", "faction": "china"}]
	var units := []
	var buildings := []
	var uid := 1
	var defs := {}
	for id in ef.ids():
		var e: Dictionary = ef.get_entry(id)
		defs[str(id).split("@")[0]] = str(e.get("kind", ""))
	for d in defs.keys():
		for owner in 3:
			var rec := {"id": uid, "def_id": d, "owner": owner, "alive": true, "x": 100.0 + uid, "y": 100.0, "facing": 0.0, "deployed": false, "recoil": 0.0}
			if defs[d] == "unit": units.append(rec)
			else: buildings.append(rec)
			uid += 1
	var index := {}
	for u in units: index[u.id] = u
	var bindex := {}
	for b in buildings: bindex[b.id] = b
	sim.state = {"players": players, "units": units, "unit_index": index, "buildings": buildings, "building_index": bindex}
	var ul := UnitMeshLayer.new(); get_tree().root.add_child(ul); ul.setup(PackedFloat32Array()); ul.sync(0, 0.016)
	var bl := BuildingMeshLayer.new(); get_tree().root.add_child(bl); bl.setup(); bl.sync(0, 0.016)
	var picks := 0
	for layer in [ul, bl]:
		for id in layer._rec.keys():
			var r = layer._rec[id]
			var owner_f: String = players[r.owner].faction
			var want: String = "%s@%s" % [r.def_id, owner_f]
			var expect: String = want if layer._specs.has(want) else r.def_id
			if r.key != expect:
				print("FAIL pick ", r.def_id, " owner ", owner_f, " got ", r.key, " want ", expect); fails += 1
			else:
				picks += 1
	# capture: a USA-owned russian-variant unit should switch model
	var cap = null
	for u in units:
		if u.owner == 1 and ul._specs.has("%s@russia" % u.def_id) and ul._specs.has("%s@usa" % u.def_id):
			cap = u; break
	if cap != null:
		cap.owner = 0
		ul.sync(0, 0.016); ul.sync(0, 0.016)
		var r = ul._rec.get(int(cap.id))
		var ok: bool = r != null and r.key == "%s@usa" % cap.def_id
		print("%s capture swap %s -> %s" % ["PASS" if ok else "FAIL", cap.def_id, r.key if r else "none"])
		if not ok: fails += 1
	print("SUMMARY entries=%d picks_ok=%d fails=%d" % [n, picks, fails])
	get_tree().quit(1 if fails else 0)
