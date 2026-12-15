class_name Scale
const MAP_TILES := 96
static func tile_of(m: float) -> int:
	return int(floor(m / 10.0))
static func tile_index(tx: int, ty: int) -> int:
	return ty * MAP_TILES + tx
