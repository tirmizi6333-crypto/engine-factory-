class_name BuildingMeshLayer
extends Node3D
## Instanced building GLBs in the isometric 3D world, next to UnitMeshLayer.
## A building def_id in the engine factory is drawn here. Buildings with no
## factory model are not drawn; selection and health bars stay on WorldView.
##
## The node sits on the footprint centre (sim x, y). The model's ground origin
## stays at world Y = 0. Sim facing 0 is +X; yaw = π/2 − facing, plus the
## entry's yaw_offset_deg (interceptor is 0). model.scale is applied as-is
## (interceptor is 1). An empty team_material is left untinted.
##
## Clips come from EngineFactory.action_clips. idle loops. deploy holds its
## last frame while the building is complete. undeploy and fire play once.
## destroyed plays once and holds its last frame. move: null is ignored.

const MAX_INSTANCES := 128
const CORPSE_CAP := 16
const CORPSE_LINGER := 1.6
const _LOGICAL := ["idle", "deploy", "undeploy", "fire", "destroyed"]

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
	var built: bool = false
	var prev_recoil: float = 0.0
	var fresh: bool = true
	var owner: int = -999
	var show: bool = true


static func yaw_from_facing(facing: float) -> float:
	return PI * 0.5 - facing


func setup() -> void:
	_load_factory()


func has_model(def_id: String) -> bool:
	var spec: _Spec = _any_spec(def_id)
	return spec != null and spec.ready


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
	var index: Dictionary = state.get("building_index", {})
	_drop.clear()
	var alive := 0
	for id in _rec.keys():
		var rec: _Rig = _rec[id] as _Rig
		if rec.corpse:
			_tick_corpse(id, rec, viewer, step)
			continue
		var b: Dictionary = index.get(id, {})
		if b.is_empty() or not bool(b.get("alive", false)) or bool(b.get("ghost", false)):
			_begin_corpse(id, rec)
			continue
		if str(b.def_id) != rec.def_id or _key_for(str(b.def_id), int(b.owner)) != rec.key:
			_drop.append(int(id))
			continue
		alive += 1
		_update_live(rec, b, viewer, step)
	for id in _drop:
		_free_rec(id)
	if alive >= MAX_INSTANCES:
		return
	var buildings: Array = state.get("buildings", [])
	for b in buildings:
		if alive >= MAX_INSTANCES:
			break
		if not bool(b.get("alive", false)) or bool(b.get("ghost", false)):
			continue
		var def_id := str(b.def_id)
		if _key_for(def_id, int(b.owner)) == "":
			continue
		var bid := int(b.id)
		if _rec.has(bid):
			continue
		if _adopt(b, viewer, step):
			alive += 1


func _load_factory() -> void:
	_specs.clear()
	for def_id in EngineFactory.ids():
		var entry := EngineFactory.get_entry(def_id)
		if entry.is_empty() or str(entry.get("kind", "")) != "building":
			continue
		var spec := _read_spec(def_id, entry)
		if spec != null:
			_specs[def_id] = spec


func _read_spec(def_id: String, entry: Dictionary) -> _Spec:
	var model: Dictionary = entry.get("model", {})
	var spec := _Spec.new()
	spec.glb = str(model.get("glb", ""))
	var mat_v: Variant = model.get("team_material", "")
	spec.team_material = "" if mat_v == null else str(mat_v)
	spec.scale = float(model.get("scale", 1.0))
	spec.yaw_offset = deg_to_rad(float(model.get("yaw_offset_deg", 0.0)))
	var clips: Dictionary = EngineFactory.action_clips(def_id)
	for logical in _LOGICAL:
		var clip_v: Variant = clips.get(logical, null)
		spec.anims[logical] = "" if clip_v == null else str(clip_v)
	if spec.glb == "" or not FileAccess.file_exists(spec.glb):
		push_warning("BuildingMeshLayer: %s GLB missing (%s)" % [def_id, spec.glb])
		return null
	var proto := EngineFactory.instantiate_glb(spec.glb)
	if proto == null:
		return null
	_share_resources(proto)
	var ap := _find_anim(proto)
	if ap != null:
		ap.autoplay = ""
		ap.playback_process_mode = AnimationPlayer.ANIMATION_PROCESS_MANUAL
		_bind_clips(def_id, spec, ap)
	if spec.team_material != "":
		spec.team_src = _find_team_mat(proto, spec.team_material)
		if spec.team_src == null:
			push_warning("BuildingMeshLayer: %s has no material %s" % [def_id, spec.team_material])
	spec.proto = proto
	spec.ready = true
	print("BuildingMeshLayer: %s ready scale=%.3f yaw_deg=%.2f team=%s clips=%s" % [
		def_id, spec.scale, rad_to_deg(spec.yaw_offset), spec.team_material, spec.anims,
	])
	return spec


func _bind_clips(def_id: String, spec: _Spec, ap: AnimationPlayer) -> void:
	var listed := ap.get_animation_list()
	for logical in _LOGICAL:
		var wanted := str(spec.anims[logical])
		if wanted == "":
			continue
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
			push_warning("BuildingMeshLayer: %s missing clip %s (have %s)" % [def_id, wanted, listed])
			continue
		var anim := ap.get_animation(resolved)
		if anim == null:
			spec.anims[logical] = ""
			continue
		anim.resource_local_to_scene = false
		spec.clip_len[logical] = anim.length
		if logical == "idle":
			anim.loop_mode = Animation.LOOP_LINEAR
		else:
			anim.loop_mode = Animation.LOOP_NONE


func _share_resources(root: Node) -> void:
	for mi in root.find_children("*", "MeshInstance3D", true, false):
		var mesh_inst := mi as MeshInstance3D
		if mesh_inst.mesh == null:
			continue
		mesh_inst.mesh.resource_local_to_scene = false
		for s in mesh_inst.mesh.get_surface_count():
			var mat := mesh_inst.mesh.surface_get_material(s)
			if mat != null:
				mat.resource_local_to_scene = false


func _adopt(b: Dictionary, viewer: int, step: float) -> bool:
	var key := _key_for(str(b.def_id), int(b.owner))
	var spec: _Spec = _specs.get(key, null)
	if spec == null or not spec.ready:
		return false
	var node := _make_node(spec, _owner_color(int(b.owner)))
	if node == null:
		return false
	node.name = "B%d" % int(b.id)
	add_child(node)
	var rec := _Rig.new()
	rec.node = node
	rec.anim = _find_anim(node)
	rec.def_id = str(b.def_id)
	rec.key = key
	rec.owner = int(b.owner)
	_rec[int(b.id)] = rec
	_update_live(rec, b, viewer, step)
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
	if spec.team_material != "":
		_tint_node(node, spec, color)
	return node


func _update_live(rec: _Rig, b: Dictionary, viewer: int, step: float) -> void:
	var spec: _Spec = _specs[rec.key]
	var owner := int(b.owner)
	if owner != rec.owner:
		rec.owner = owner
		if spec.team_material != "":
			_tint_node(rec.node, spec, _owner_color(owner))
	var x := float(b.x)
	var y := float(b.y)
	var facing := float(b.facing)
	_place(rec.node, spec, x, y, facing)
	var show := _should_show(b, viewer)
	rec.show = show
	rec.node.visible = show
	var built := float(b.get("construct_left", 0.0)) <= 0.0
	if rec.fresh:
		rec.fresh = false
		rec.x = x
		rec.y = y
		rec.facing = facing
		rec.built = built
		rec.prev_recoil = float(b.get("recoil", 0.0))
		if built:
			_hold(rec, spec, "deploy")
		else:
			_play(rec, spec, "idle", false)
		if show:
			_advance(rec, step)
		return
	rec.x = x
	rec.y = y
	rec.facing = facing
	var toggled := built != rec.built
	rec.built = built
	var recoil := float(b.get("recoil", 0.0))
	var firing := recoil > rec.prev_recoil + 0.02
	rec.prev_recoil = recoil
	if toggled:
		_play(rec, spec, "deploy" if built else "undeploy", true)
	elif firing:
		_play(rec, spec, "fire", true)
	elif rec.oneshot and rec.anim != null and rec.anim.is_playing():
		if show:
			_advance(rec, step)
		return
	else:
		rec.oneshot = false
		if built:
			_hold(rec, spec, "deploy")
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
	node.transform = Transform3D(basis, Vector3(x, 0.0, z))


func _should_show(b: Dictionary, viewer: int) -> bool:
	if bool(b.get("ghost", false)):
		return false
	return _visible_at(int(b.owner), float(b.x), float(b.y), viewer)


func _visible_at(owner: int, x: float, y: float, viewer: int) -> bool:
	if owner == viewer:
		return true
	var state := _state()
	var fog: Variant = state.get("fog", [])
	if viewer < 0 or not (fog is Array) or viewer >= (fog as Array).size():
		return true
	var row: Variant = (fog as Array)[viewer]
	if not (row is PackedByteArray):
		return true
	var tx := clampi(Scale.tile_of(x), 0, Scale.MAP_TILES - 1)
	var ty := clampi(Scale.tile_of(y), 0, Scale.MAP_TILES - 1)
	var i := Scale.tile_index(tx, ty)
	var bytes := row as PackedByteArray
	if i < 0 or i >= bytes.size():
		return true
	return bytes[i] != 0


func _tint_node(node: Node, spec: _Spec, color: Color) -> void:
	if spec.team_material == "" or spec.team_src == null:
		return
	var mat := _team_material(spec, color)
	if mat == null:
		return
	for mi in node.find_children("*", "MeshInstance3D", true, false):
		var mesh_inst := mi as MeshInstance3D
		if mesh_inst.mesh == null:
			continue
		for s in mesh_inst.mesh.get_surface_count():
			var src := mesh_inst.mesh.surface_get_material(s)
			if src == spec.team_src or _named_team(src, spec.team_material):
				mesh_inst.set_surface_override_material(s, mat)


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


func _named_team(src: Material, mat_name: String) -> bool:
	if src == null or mat_name == "":
		return false
	var n := src.resource_name
	return n == mat_name or n.ends_with(mat_name)


func _find_team_mat(root: Node, mat_name: String) -> Material:
	if mat_name == "":
		return null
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
	return null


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
