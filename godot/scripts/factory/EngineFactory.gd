extends Node
## Autoload. Loads res://resources/engine_factory/factory.json, merges each
## entry with its class template (one level deep), and caches GLB PackedScenes.
## Pending entries (the "pending" table, or status pending_game_id) are skipped.
## unit_models.json stays as the UnitMeshLayer fallback for ids not listed here.

const FACTORY_PATH := "res://resources/engine_factory/factory.json"

var _entries: Dictionary = {}
var _scenes: Dictionary = {}
var _tints: Dictionary = {}
var _loaded: bool = false


func _ready() -> void:
	ensure_loaded()


func ensure_loaded() -> void:
	if _loaded:
		return
	_loaded = true
	if not FileAccess.file_exists(FACTORY_PATH):
		push_warning("EngineFactory: missing %s" % FACTORY_PATH)
		return
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(FACTORY_PATH))
	if not (parsed is Dictionary):
		push_warning("EngineFactory: %s is not an object" % FACTORY_PATH)
		return
	var root: Dictionary = parsed
	var templates: Dictionary = root.get("templates", {})
	for table in ["units", "buildings"]:
		var rows: Variant = root.get(table, {})
		if not (rows is Dictionary):
			continue
		for id in (rows as Dictionary).keys():
			var raw: Variant = (rows as Dictionary)[id]
			if not (raw is Dictionary):
				continue
			var entry := raw as Dictionary
			var status := str(entry.get("status", ""))
			if status == "pending_game_id" or status.begins_with("pending"):
				continue
			_entries[str(id)] = _merge(_template(templates, entry), entry)


func ids() -> PackedStringArray:
	ensure_loaded()
	var out := PackedStringArray()
	for id in _entries.keys():
		out.append(str(id))
	return out


## Merged catalogue entry, or {} when the id is absent (including pending ids).
func get_entry(id: String) -> Dictionary:
	ensure_loaded()
	if not _entries.has(id):
		return {}
	return (_entries[id] as Dictionary).duplicate(true)


## Game action -> GLB clip name. A missing clip is null.
func action_clips(id: String) -> Dictionary:
	var actions: Variant = get_entry(id).get("actions", {})
	var out := {}
	if not (actions is Dictionary):
		return out
	for action_name in (actions as Dictionary).keys():
		var spec: Variant = (actions as Dictionary)[action_name]
		if spec is Dictionary:
			out[str(action_name)] = (spec as Dictionary).get("clip", null)
		else:
			out[str(action_name)] = null
	return out


## Instantiated model: scale and yaw offset applied, team colour on team_material.
## `team` is the player colour (same tint UnitMeshLayer applies).
func spawn_model(id: String, team: Color) -> Node3D:
	var entry := get_entry(id)
	if entry.is_empty():
		return null
	var model: Dictionary = entry.get("model", {})
	var glb := str(model.get("glb", ""))
	var node := instantiate_glb(glb)
	if node == null:
		return null
	var scale := float(model.get("scale", 1.0))
	var yaw := deg_to_rad(float(model.get("yaw_offset_deg", 0.0)))
	var basis := Basis(Vector3.UP, yaw)
	if not is_equal_approx(scale, 1.0):
		basis = basis.scaled(Vector3(scale, scale, scale))
	node.transform = Transform3D(basis, Vector3.ZERO)
	var ap := _find_anim(node)
	if ap != null:
		ap.autoplay = ""
	_tint(node, glb, _material_name(model), team)
	return node


## Cached GLB as a new Node3D. UnitMeshLayer uses this for its prototype.
func instantiate_glb(path: String) -> Node3D:
	var packed := _packed_scene(path)
	if packed == null:
		return null
	var gen: Node = packed.instantiate()
	if gen is Node3D:
		return gen as Node3D
	if gen == null:
		return null
	var wrap := Node3D.new()
	wrap.add_child(gen)
	return wrap


func _template(templates: Dictionary, entry: Dictionary) -> Dictionary:
	var name := str(entry.get("template", ""))
	var base: Variant = templates.get(name, {})
	if base is Dictionary:
		return base
	return {}


func _merge(base: Dictionary, over: Dictionary) -> Dictionary:
	var out := base.duplicate(true)
	for key in over.keys():
		var value: Variant = over[key]
		if value is Dictionary and out.get(key) is Dictionary:
			var nested: Dictionary = (out[key] as Dictionary).duplicate(true)
			for nkey in (value as Dictionary).keys():
				nested[nkey] = (value as Dictionary)[nkey]
			out[key] = nested
		else:
			out[key] = value
	return out


func _packed_scene(path: String) -> PackedScene:
	if path == "":
		return null
	if _scenes.has(path):
		return _scenes[path] as PackedScene
	if not FileAccess.file_exists(path):
		push_warning("EngineFactory: GLB missing (%s)" % path)
		return null
	var loaded := _load_gltf(path)
	if loaded == null:
		return null
	_share_resources(loaded)
	_claim_owners(loaded)
	var packed := PackedScene.new()
	var err := packed.pack(loaded)
	loaded.free()
	if err != OK:
		push_warning("EngineFactory: pack %s err=%s" % [path, err])
		return null
	_scenes[path] = packed
	return packed


func _load_gltf(path: String) -> Node3D:
	var abs_path := ProjectSettings.globalize_path(path)
	var use_path := abs_path if FileAccess.file_exists(abs_path) else path
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err: Error = doc.append_from_file(use_path, state)
	if err != OK:
		push_warning("EngineFactory: append_from_file %s err=%s" % [path, err])
		return null
	var gen: Node = doc.generate_scene(state)
	if gen is Node3D:
		return gen as Node3D
	if gen == null:
		return null
	var wrap := Node3D.new()
	wrap.add_child(gen)
	return wrap


## pack() only keeps descendants whose owner is the packed root.
func _claim_owners(root: Node) -> void:
	for child in root.find_children("*", "", true, false):
		child.owner = root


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


## Empty or null team_material means the GLB has no tint target. That is not an error.
func _material_name(model: Dictionary) -> String:
	var raw: Variant = model.get("team_material", "")
	if raw == null:
		return ""
	return str(raw)


func _tint(node: Node, glb: String, mat_name: String, color: Color) -> void:
	if mat_name == "":
		return
	var src := _find_team_mat(node, mat_name)
	if src == null or not (src is BaseMaterial3D):
		push_warning("EngineFactory: %s has no material %s" % [glb, mat_name])
		return
	var key := "%s|%s|%s" % [glb, mat_name, color.to_html(false)]
	var mat: Material = _tints.get(key, null)
	if mat == null:
		var dup := (src as BaseMaterial3D).duplicate() as BaseMaterial3D
		if dup == null:
			return
		dup.albedo_color = color
		dup.resource_local_to_scene = false
		_tints[key] = dup
		mat = dup
	for mi in node.find_children("*", "MeshInstance3D", true, false):
		var mesh_inst := mi as MeshInstance3D
		if mesh_inst.mesh == null:
			continue
		for s in mesh_inst.mesh.get_surface_count():
			var surface := mesh_inst.mesh.surface_get_material(s)
			if surface == src or _named_team(surface, mat_name):
				mesh_inst.set_surface_override_material(s, mat)


func _find_team_mat(root: Node, mat_name: String) -> Material:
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


func _named_team(src: Material, mat_name: String) -> bool:
	if src == null or mat_name == "":
		return false
	var n := src.resource_name
	return n == mat_name or n.ends_with(mat_name)


func _find_anim(root: Node) -> AnimationPlayer:
	if root is AnimationPlayer:
		return root as AnimationPlayer
	var found: Array = root.find_children("*", "AnimationPlayer", true, false)
	if found.is_empty():
		return null
	return found[0] as AnimationPlayer
