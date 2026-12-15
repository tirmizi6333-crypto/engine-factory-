class_name UnitMeshLayer
extends Node3D
## Instanced unit GLBs inside the isometric 3D world (same camera and metres as
## the Hormuz terrain). A unit def_id in the engine factory
## (res://resources/engine_factory/factory.json) is drawn here. An id that is
## not in the factory falls back to res://resources/unit_models.json. Units
## with neither entry are not drawn (selection still uses sim data).
##
## Add another unit by dropping its GLB under res://assets/models/units/ and
## adding one factory entry (or, until then, one object under "units" in
## unit_models.json):
##   "miner": { "glb": "res://assets/models/units/u_miner.glb", "team_material": "paint_crimson" }
## Optional keys: scale, yaw_offset_deg, height_m, muzzle_forward_m,
## muzzle_height_m, anims { idle, move, fire, deploy, undeploy, destroyed }.
## Clip names default to those keys. idle and move loop; the others play once.
## Models are metres, origin at ground centre, nose +Z, up +Y.
##
## Sim facing 0 is +X. yaw = π/2 - facing turns model +Z onto that heading.
## Position is the sim (x, y) on the terrain height grid (3D X, height, Z).
##
## Meshes and the per-team tint material are shared. Each instance has its own
## AnimationPlayer (rigid parts, not a skin). The cap is draw calls: a heavy is
## ~36 mesh parts, so the comfortable range is a few dozen visible tanks, not
## the sprite army. Past MAX_INSTANCES the extras keep their sprites.
## Fog-hidden units are not animated. The sim deletes a corpse the same tick it
## dies, so a wreck is kept locally for the destroyed clip and a short hold.

const REGISTRY_PATH := "res://resources/unit_models.json"
const MAX_INSTANCES := 96
const CORPSE_CAP := 24
const CORPSE_LINGER := 1.6
const MOVE_HOLD := 0.22
const HEIGHT_CELL := 2.5
const MAP_M := 960.0
const _LOGICAL := ["idle", "move", "fire", "deploy", "undeploy", "destroyed"]

var _cap: int = MAX_INSTANCES
var _grid: PackedFloat32Array = PackedFloat32Array()
var _grid_n: int = 0
var _specs: Dictionary = {}
var _rec: Dictionary = {}
var _bound_state: Dictionary = {}
var _time: float = 0.0
var _corpses: int = 0
var _drop: Array[int] = []


class _Spec:
	var glb: String = ""
	var team_material: String = ""
	var scale: float = 1.0
	var yaw_offset: float = 0.0
	var height_m: float = 0.0
	var muzzle_forward_m: float = 0.0
	var muzzle_height_m: float = 0.0
	var anims: Dictionary = {}
	var clip_len: Dictionary = {}
	var proto: Node3D = null
	var team_src: Material = null
	var team_mats: Dictionary = {}
	var ready: bool = false


class _Rig:
	var node: Node3D
	var anim: AnimationPlayer
	var def_id: String = ""
	var key: String = ""
	var clip: String = ""
	var oneshot: bool = false
	var holding: bool = false
	var corpse: bool = false
	var corpse_until: float = 0.0
	var x: float = 0.0
	var y: float = 0.0
	var facing: float = 0.0
	var deployed: bool = false
	var prev_recoil: float = 0.0
	var moved_at: float = -1000.0
	var fresh: bool = true
	var owner: int = -999
	var show: bool = true


## Basis(UP, yaw) sends local +Z to (sin yaw, 0, cos yaw). Facing 0 is +X.
static func yaw_from_facing(facing: float) -> float:
	return PI * 0.5 - facing


func setup(height_grid: PackedFloat32Array) -> void:
	_grid = height_grid
	_grid_n = 0
	if not _grid.is_empty():
		var n: int = int(MAP_M / HEIGHT_CELL) + 1
		if _grid.size() >= n * n:
			_grid_n = n
	_load_registry()


func is_drawn(unit_id: int) -> bool:
	if not _rec.has(unit_id):
		return false
	return not (_rec[unit_id] as _Rig).corpse


func clip_of(unit_id: int) -> String:
	if not _rec.has(unit_id):
		return ""
	return str((_rec[unit_id] as _Rig).clip)


func height_m(def_id: String) -> float:
	var spec: _Spec = _any_spec(def_id)
	if spec == null or not spec.ready:
		return 0.0
	return spec.height_m


func muzzle_forward_m(def_id: String) -> float:
	var spec: _Spec = _any_spec(def_id)
	if spec == null or not spec.ready:
		return 0.0
	return spec.muzzle_forward_m


func muzzle_height_m(def_id: String) -> float:
	var spec: _Spec = _any_spec(def_id)
	if spec == null or not spec.ready:
		return 0.0
	return spec.muzzle_height_m


func has_model(def_id: String) -> bool:
	var spec: _Spec = _any_spec(def_id)
	return spec != null and spec.ready


## Still pose for the preview scene. seek_sec < 0 keeps the clip start.
## hold_end parks on the last frame (deployed / destroyed).
func spawn_posed(
	def_id: String, x: float, z: float, facing: float, color: Color,
	clip: String, seek_sec: float, hold_end: bool
) -> Node3D:
	var spec: _Spec = _specs.get(def_id, null)
	if spec == null or not spec.ready:
		return null
	var node := _make_node(spec, color)
	if node == null:
		return null
	_place(node, spec, x, z, facing)
	add_child(node)
	var ap := _find_anim(node)
	var logical := clip if clip != "" else "idle"
	var anim_name := str(spec.anims.get(logical, ""))
	if ap != null and anim_name != "":
		ap.play(anim_name)
		var length: float = float(spec.clip_len.get(logical, ap.current_animation_length))
		var at: float = length if hold_end else seek_sec
		if at >= 0.0:
			ap.seek(minf(at, length), true)
		if hold_end:
			ap.pause()
		ap.advance(0.0)
	return node


func sync(viewer: int, dt: float) -> void:
	if _specs.is_empty():
		return
	var state := _state()
	if state.is_empty():
		if not _rec.is_empty():
			_clear_all()
		return
	if not is_same(state, _bound_state):
		_clear_all()
		_bound_state = state
	var sim := _sim()
	var paused := sim != null and bool(sim.get("paused"))
	var step: float = 0.0 if paused else minf(dt, 0.1)
	if step > 0.0:
		_time += step
	var index: Dictionary = state.unit_index
	_drop.clear()
	var alive := 0
	for id in _rec.keys():
		var rec: _Rig = _rec[id] as _Rig
		if rec.corpse:
			_tick_corpse(id, rec, viewer, step)
			continue
		var u: Dictionary = index.get(id, {})
		if u.is_empty() or not bool(u.get("alive", false)):
			_begin_corpse(id, rec)
			continue
		if str(u.def_id) != rec.def_id or _key_for(str(u.def_id), int(u.owner)) != rec.key:
			_drop.append(int(id))
			continue
		alive += 1
		_update_live(rec, u, viewer, step)
	for id in _drop:
		_free_rec(id)
	if alive >= _cap:
		return
	for u in state.units:
		if alive >= _cap:
			break
		if not bool(u.get("alive", false)):
			continue
		var def_id := str(u.def_id)
		if _key_for(def_id, int(u.owner)) == "":
			continue
		var uid := int(u.id)
		if _rec.has(uid):
			continue
		if _adopt(u, viewer, step):
			alive += 1


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

func _load_registry() -> void:
	_specs.clear()
	_load_factory_entries()
	_load_unit_models_fallback()


func _load_factory_entries() -> void:
	for def_id in EngineFactory.ids():
		var entry := EngineFactory.get_entry(def_id)
		if entry.is_empty() or str(entry.get("kind", "unit")) != "unit":
			continue
		var spec := _read_spec(def_id, _flat_factory_entry(entry))
		if spec != null:
			_specs[def_id] = spec


## Same flat shape as unit_models.json, taken from a merged factory entry.
func _flat_factory_entry(entry: Dictionary) -> Dictionary:
	var model: Dictionary = entry.get("model", {})
	var rig: Dictionary = entry.get("rig", {})
	var actions: Dictionary = entry.get("actions", {})
	var anims := {}
	for logical in _LOGICAL:
		var action: Variant = actions.get(logical, {})
		var clip: String = str(logical)
		if action is Dictionary:
			var clip_v: Variant = (action as Dictionary).get("clip", logical)
			clip = "" if clip_v == null else str(clip_v)
		anims[logical] = clip
	return {
		"glb": str(model.get("glb", "")),
		"team_material": str(model.get("team_material", "")),
		"scale": float(model.get("scale", 1.0)),
		"yaw_offset_deg": float(model.get("yaw_offset_deg", 0.0)),
		"height_m": float(model.get("height_m", 0.0)),
		"muzzle_forward_m": float(rig.get("muzzle_forward_m", 0.0)),
		"muzzle_height_m": float(rig.get("muzzle_height_m", 0.0)),
		"anims": anims,
	}


func _load_unit_models_fallback() -> void:
	if not FileAccess.file_exists(REGISTRY_PATH):
		if _specs.is_empty():
			push_warning("UnitMeshLayer: missing %s" % REGISTRY_PATH)
		return
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(REGISTRY_PATH))
	if not (parsed is Dictionary):
		push_warning("UnitMeshLayer: %s is not an object" % REGISTRY_PATH)
		return
	var units: Dictionary = (parsed as Dictionary).get("units", {})
	for def_id in units.keys():
		var id := str(def_id)
		if _specs.has(id):
			continue
		var entry: Variant = units[def_id]
		if not (entry is Dictionary):
			continue
		var spec := _read_spec(id, entry as Dictionary)
		if spec != null:
			_specs[id] = spec


func _read_spec(def_id: String, entry: Dictionary) -> _Spec:
	var spec := _Spec.new()
	spec.glb = str(entry.get("glb", ""))
	spec.team_material = str(entry.get("team_material", ""))
	spec.scale = float(entry.get("scale", 1.0))
	spec.yaw_offset = deg_to_rad(float(entry.get("yaw_offset_deg", 0.0)))
	spec.height_m = float(entry.get("height_m", 0.0))
	spec.muzzle_forward_m = float(entry.get("muzzle_forward_m", 0.0))
	spec.muzzle_height_m = float(entry.get("muzzle_height_m", 0.0))
	var anims: Dictionary = entry.get("anims", {})
	for logical in _LOGICAL:
		spec.anims[logical] = str(anims.get(logical, logical))
	if spec.glb == "" or not FileAccess.file_exists(spec.glb):
		push_warning("UnitMeshLayer: %s GLB missing (%s)" % [def_id, spec.glb])
		return null
	var proto := _load_scene(spec.glb)
	if proto == null:
		return null
	_share_resources(proto)
	var ap := _find_anim(proto)
	if ap != null:
		ap.autoplay = ""
		ap.playback_process_mode = AnimationPlayer.ANIMATION_PROCESS_MANUAL
		_bind_clips(def_id, spec, ap)
	spec.team_src = _find_team_mat(proto, spec.team_material)
	if spec.team_material != "" and spec.team_src == null:
		push_warning("UnitMeshLayer: %s has no material %s" % [def_id, spec.team_material])
	spec.proto = proto
	spec.ready = true
	print("UnitMeshLayer: %s ready scale=%.3f team=%s clips=%s" % [
		def_id, spec.scale, spec.team_material, spec.anims,
	])
	return spec


func _bind_clips(def_id: String, spec: _Spec, ap: AnimationPlayer) -> void:
	var listed := ap.get_animation_list()
	for logical in _LOGICAL:
		var wanted := str(spec.anims[logical])
		var resolved := ""
		if ap.has_animation(wanted):
			resolved = wanted
		else:
			var suffix := "/" + wanted
			for n in listed:
				var name := str(n)
				if name == wanted or name.ends_with(suffix):
					resolved = name
					break
		spec.anims[logical] = resolved
		if resolved == "":
			push_warning("UnitMeshLayer: %s missing clip %s (have %s)" % [def_id, wanted, listed])
			continue
		var anim := ap.get_animation(resolved)
		if anim == null:
			spec.anims[logical] = ""
			continue
		anim.resource_local_to_scene = false
		spec.clip_len[logical] = anim.length
		if logical == "idle" or logical == "move":
			anim.loop_mode = Animation.LOOP_LINEAR
		else:
			anim.loop_mode = Animation.LOOP_NONE


func _share_resources(root: Node) -> void:
	for mi in root.find_children("*", "MeshInstance3D", true, false):
		var mesh_inst := mi as MeshInstance3D
		if mesh_inst.mesh != null:
			mesh_inst.mesh.resource_local_to_scene = false
		if mesh_inst.mesh == null:
			continue
		for s in mesh_inst.mesh.get_surface_count():
			var mat := mesh_inst.mesh.surface_get_material(s)
			if mat != null:
				mat.resource_local_to_scene = false


func _find_team_mat(root: Node, mat_name: String) -> Material:
	if mat_name == "":
		return null
	var fallback: Material = null
	for mi in root.find_children("*", "MeshInstance3D", true, false):
		var mesh: Mesh = (mi as MeshInstance3D).mesh
		if mesh == null:
			continue
		for s in mesh.get_surface_count():
			var mat := mesh.surface_get_material(s)
			if mat == null:
				continue
			var n := mat.resource_name
			if n == mat_name or n.ends_with(mat_name):
				return mat
			if fallback == null and mat is BaseMaterial3D and mat_name == "paint_crimson":
				var c: Color = (mat as BaseMaterial3D).albedo_color
				if absf(c.r - 0.21) < 0.06 and c.g < 0.06 and c.b < 0.06:
					fallback = mat
	return fallback


func _load_scene(path: String) -> Node3D:
	return EngineFactory.instantiate_glb(path)


# ---------------------------------------------------------------------------
# Instances
# ---------------------------------------------------------------------------

func _adopt(u: Dictionary, viewer: int, step: float) -> bool:
	var key := _key_for(str(u.def_id), int(u.owner))
	var spec: _Spec = _specs.get(key, null)
	if spec == null or not spec.ready:
		return false
	var node := _make_node(spec, _owner_color(int(u.owner)))
	if node == null:
		return false
	node.name = "U%d" % int(u.id)
	add_child(node)
	var rec := _Rig.new()
	rec.node = node
	rec.anim = _find_anim(node)
	rec.def_id = str(u.def_id)
	rec.key = key
	rec.owner = int(u.owner)
	_rec[int(u.id)] = rec
	_update_live(rec, u, viewer, step)
	return true


func _make_node(spec: _Spec, color: Color) -> Node3D:
	if spec.proto == null:
		return null
	var node := spec.proto.duplicate() as Node3D
	if node == null:
		return null
	var ap := _find_anim(node)
	if ap != null:
		ap.autoplay = ""
		ap.playback_process_mode = AnimationPlayer.ANIMATION_PROCESS_MANUAL
	_tint_node(node, spec, color)
	return node


func _tint_node(node: Node, spec: _Spec, color: Color) -> int:
	var mat := _team_material(spec, color)
	if mat == null:
		return 0
	var n := 0
	for mi in node.find_children("*", "MeshInstance3D", true, false):
		var mesh_inst := mi as MeshInstance3D
		if mesh_inst.mesh == null:
			continue
		for s in mesh_inst.mesh.get_surface_count():
			var src := mesh_inst.mesh.surface_get_material(s)
			if src == spec.team_src or _named_team(src, spec.team_material):
				mesh_inst.set_surface_override_material(s, mat)
				n += 1
	return n


func _named_team(src: Material, mat_name: String) -> bool:
	if src == null or mat_name == "":
		return false
	var n := src.resource_name
	return n == mat_name or n.ends_with(mat_name)


func _team_material(spec: _Spec, color: Color) -> Material:
	if spec.team_src == null or not (spec.team_src is BaseMaterial3D):
		return null
	var key := color.to_html(false)
	if spec.team_mats.has(key):
		return spec.team_mats[key]
	var dup := (spec.team_src as BaseMaterial3D).duplicate() as BaseMaterial3D
	if dup == null:
		return null
	dup.albedo_color = color
	dup.resource_local_to_scene = false
	spec.team_mats[key] = dup
	return dup


func _update_live(rec: _Rig, u: Dictionary, viewer: int, step: float) -> void:
	var spec: _Spec = _specs[rec.key]
	var owner := int(u.owner)
	if owner != rec.owner:
		rec.owner = owner
		_tint_node(rec.node, spec, _owner_color(owner))
	var x := float(u.x)
	var y := float(u.y)
	var facing := float(u.facing)
	_place(rec.node, spec, x, y, facing)
	var show := _should_show(u, viewer)
	rec.show = show
	rec.node.visible = show
	if int(u.get("garrisoned_in", 0)) != 0:
		rec.node.visible = false
		show = false
	if rec.fresh:
		rec.fresh = false
		rec.x = x
		rec.y = y
		rec.facing = facing
		rec.deployed = bool(u.deployed)
		rec.prev_recoil = float(u.recoil)
		rec.moved_at = -1000.0
		if rec.deployed:
			_hold(rec, spec, "deploy")
		else:
			_play(rec, spec, "idle", false)
		if show:
			_advance(rec, step)
		return
	var moved := absf(x - rec.x) + absf(y - rec.y) > 0.03
	rec.x = x
	rec.y = y
	rec.facing = facing
	if moved:
		rec.moved_at = _time
	var moving := _time - rec.moved_at < MOVE_HOLD
	var deployed := bool(u.deployed)
	var toggled := deployed != rec.deployed
	rec.deployed = deployed
	var recoil := float(u.recoil)
	var firing := recoil > rec.prev_recoil + 0.02
	rec.prev_recoil = recoil
	if toggled:
		_play(rec, spec, "deploy" if deployed else "undeploy", true)
	elif firing:
		_play(rec, spec, "fire", true)
	elif rec.oneshot and rec.anim != null and rec.anim.is_playing():
		if show:
			_advance(rec, step)
		return
	else:
		rec.oneshot = false
		if deployed and not moving:
			_hold(rec, spec, "deploy")
		elif moving:
			_play(rec, spec, "move", false)
		else:
			_play(rec, spec, "idle", false)
	if show:
		_advance(rec, step)


func _tick_corpse(id: int, rec: _Rig, viewer: int, step: float) -> void:
	if _time >= rec.corpse_until:
		_drop.append(id)
		return
	var show := _visible_at(rec.owner, rec.x, rec.y, viewer)
	rec.node.visible = show
	if rec.anim != null and not rec.anim.is_playing() and not rec.holding:
		var spec: _Spec = _specs.get(rec.key, null)
		if spec != null:
			_hold(rec, spec, "destroyed")
	elif show:
		_advance(rec, step)


func _begin_corpse(id: int, rec: _Rig) -> void:
	if _corpses >= CORPSE_CAP:
		_drop.append(id)
		return
	var spec: _Spec = _specs.get(rec.key, null)
	if spec == null or str(spec.anims.get("destroyed", "")) == "":
		_drop.append(id)
		return
	rec.corpse = true
	rec.oneshot = true
	rec.holding = false
	_corpses += 1
	var length: float = float(spec.clip_len.get("destroyed", 1.5))
	rec.corpse_until = _time + length + CORPSE_LINGER
	_play(rec, spec, "destroyed", true)
	if rec.show:
		_advance(rec, 0.0)


func _play(rec: _Rig, spec: _Spec, logical: String, oneshot: bool) -> bool:
	if rec.anim == null:
		rec.clip = logical
		rec.oneshot = false
		rec.holding = false
		return false
	if not oneshot and rec.clip == logical and not rec.holding and rec.anim.is_playing():
		return true
	var anim_name := str(spec.anims.get(logical, ""))
	if anim_name == "":
		return false
	rec.anim.play(anim_name)
	rec.clip = logical
	rec.oneshot = oneshot
	rec.holding = false
	return true


func _hold(rec: _Rig, spec: _Spec, logical: String) -> void:
	if rec.holding and rec.clip == logical:
		return
	var anim_name := str(spec.anims.get(logical, ""))
	if rec.anim == null or anim_name == "":
		rec.clip = logical
		rec.holding = true
		rec.oneshot = false
		return
	var length: float = float(spec.clip_len.get(logical, 0.0))
	rec.anim.play(anim_name)
	rec.anim.seek(length, true)
	rec.anim.pause()
	rec.clip = logical
	rec.oneshot = false
	rec.holding = true


func _advance(rec: _Rig, step: float) -> void:
	if rec.anim == null or rec.holding or step < 0.0:
		return
	if step == 0.0 and not rec.anim.is_playing():
		return
	rec.anim.advance(step)


func _place(node: Node3D, spec: _Spec, x: float, z: float, facing: float) -> void:
	var yaw := yaw_from_facing(facing) + spec.yaw_offset
	var basis := Basis(Vector3.UP, yaw)
	if not is_equal_approx(spec.scale, 1.0):
		basis = basis.scaled(Vector3(spec.scale, spec.scale, spec.scale))
	node.transform = Transform3D(basis, Vector3(x, _height(x, z), z))


func _should_show(u: Dictionary, viewer: int) -> bool:
	if int(u.get("garrisoned_in", 0)) != 0:
		return false
	return _visible_at(int(u.owner), float(u.x), float(u.y), viewer)


func _visible_at(owner: int, x: float, y: float, viewer: int) -> bool:
	if owner == viewer:
		return true
	var sim := _sim()
	if sim == null:
		return true
	var fog: Array = _state().get("fog", [])
	if viewer < 0 or viewer >= fog.size():
		return true
	return bool(sim.call("can_see", viewer, x, y))


func _height(x: float, z: float) -> float:
	if _grid_n < 2:
		return 0.0
	var n := _grid_n
	var fx: float = clampf(x / HEIGHT_CELL, 0.0, n - 1.001)
	var fz: float = clampf(z / HEIGHT_CELL, 0.0, n - 1.001)
	var ix: int = int(fx)
	var iz: int = int(fz)
	var tx: float = fx - ix
	var tz: float = fz - iz
	var a: float = lerpf(_grid[iz * n + ix], _grid[iz * n + ix + 1], tx)
	var b: float = lerpf(_grid[(iz + 1) * n + ix], _grid[(iz + 1) * n + ix + 1], tx)
	return lerpf(a, b, tz)


func _sim() -> Node:
	if not is_inside_tree():
		return null
	return get_tree().root.get_node_or_null("MatchSim")


func _state() -> Dictionary:
	var sim := _sim()
	if sim == null:
		return {}
	var st: Variant = sim.get("state")
	if st is Dictionary:
		return st
	return {}


func _owner_color(owner: int) -> Color:
	var state := _state()
	if owner < 0 or state.is_empty():
		return Color("#d9d3c7")
	var players: Array = state.get("players", [])
	if owner < players.size():
		return Color(str(players[owner].get("color", "#ffffff")))
	return Color.WHITE


func _find_anim(root: Node) -> AnimationPlayer:
	if root is AnimationPlayer:
		return root as AnimationPlayer
	var found: Array = root.find_children("*", "AnimationPlayer", true, false)
	if found.is_empty():
		return null
	return found[0] as AnimationPlayer


func _free_rec(id: int) -> void:
	if not _rec.has(id):
		return
	var rec: _Rig = _rec[id] as _Rig
	if rec.corpse:
		_corpses = maxi(_corpses - 1, 0)
	if rec.node != null and is_instance_valid(rec.node):
		rec.node.queue_free()
	_rec.erase(id)


func _clear_all() -> void:
	for id in _rec.keys():
		var rec: _Rig = _rec[id] as _Rig
		if rec.node != null and is_instance_valid(rec.node):
			rec.node.queue_free()
	_rec.clear()
	_corpses = 0
	_drop.clear()


# ---------------------------------------------------------------------------
# Faction variants: a factory entry "<def_id>@<faction>" (e.g. "miner@usa")
# wins over the plain "<def_id>" entry for units owned by that faction.
# ---------------------------------------------------------------------------

func _faction_of(owner: int) -> String:
	var state := _state()
	if owner < 0 or state.is_empty():
		return ""
	var players: Array = state.get("players", [])
	if owner < players.size() and players[owner] is Dictionary:
		return str((players[owner] as Dictionary).get("faction", ""))
	return ""


## Spec key for this def_id and owner, or "" when nothing can be drawn.
func _key_for(def_id: String, owner: int) -> String:
	var faction := _faction_of(owner)
	if faction != "":
		var variant := "%s@%s" % [def_id, faction]
		var vs: _Spec = _specs.get(variant, null)
		if vs != null and vs.ready:
			return variant
	var spec: _Spec = _specs.get(def_id, null)
	if spec != null and spec.ready:
		return def_id
	return ""


## Plain entry, else any faction variant (for per-def queries such as height).
func _any_spec(def_id: String) -> _Spec:
	var spec: _Spec = _specs.get(def_id, null)
	if spec != null and spec.ready:
		return spec
	var prefix := def_id + "@"
	for key in _specs.keys():
		if str(key).begins_with(prefix):
			var vs: _Spec = _specs[key]
			if vs != null and vs.ready:
				return vs
	return null
