"""Forest spawning and event-based persistence for the Birds Boids adaptation."""

import math
import random

from mods.birds_boids.bird import ENTITY_ID, Bird, block_position, terrain_surface_y


EGG_ITEM_NAME = ENTITY_ID + "_spawn_egg"
SAVE_VERSION = 1
SPAWN_TIMER_ATTRIBUTE = "_birds_boids_spawn_remaining"

INITIAL_SPAWN_DELAY = 3.0
SPAWN_INTERVAL = 6.0
SPAWN_MIN_DISTANCE = 16.0
SPAWN_MAX_DISTANCE = 36.0
SPAWN_ATTEMPTS = 6
MAX_NATURAL_PER_TICK = 3
GLOBAL_POPULATION_CAP = 32
LOCAL_POPULATION_CAP = 12
LOCAL_POPULATION_RADIUS = 48.0
MAX_LOADED_BIRDS = 1024
FOREST_BIOMES = {"forest", "flower_forest"}


def ensure_spawn_mapping(scene):
    """Install the logical egg mapping without generating or decoding an image."""
    if scene is None:
        return False
    mapping = getattr(scene, "spawn_egg_items", None)
    if mapping is None:
        try:
            mapping = {}
            scene.spawn_egg_items = mapping
        except (AttributeError, TypeError):
            return False
    try:
        mapping[EGG_ITEM_NAME] = ENTITY_ID
    except (AttributeError, TypeError):
        return False
    return True


def _is_bird(entity):
    return (
        getattr(entity, "entity_id", None) == ENTITY_ID
        and not getattr(entity, "is_dead", False)
    )


def _entities(scene):
    entities = getattr(scene, "entity", None)
    if entities is None:
        return ()
    try:
        return tuple(entities)
    except TypeError:
        return ()


def _forest_at(scene, x, z):
    world = getattr(scene, "worldGen", None)
    sample = getattr(world, "sample_biome", None)
    biome = None
    if callable(sample):
        try:
            biome = sample(int(math.floor(x + 0.5)), int(math.floor(z + 0.5)))
        except (TypeError, ValueError, ArithmeticError):
            return False
    else:
        # Compatibility with older engine snapshots and small test scenes.
        perlin = getattr(world, "perlinBiomes", None)
        if callable(perlin):
            try:
                from game.world.Biomes import getBiomeByTemp
                biome = getBiomeByTemp(perlin(x, z) * 3.0)
            except (TypeError, ValueError, ArithmeticError):
                return False
    if biome is None:
        biome = getattr(world, "biome", None)
    biome = getattr(biome, "biome", biome)
    if not isinstance(biome, str):
        return False
    name = biome.strip().lower().replace("-", "_")
    if ":" in name:
        name = name.rsplit(":", 1)[-1]
    return name in FOREST_BIOMES


def _clear_for_bird(scene, position):
    cubes = getattr(scene, "cubes", None)
    if cubes is None:
        return True
    collidable = getattr(cubes, "collidable", {})
    fluids = getattr(cubes, "fluids", {})
    x, y, z = position
    for offset in (-0.3, 0.3):
        key = block_position((x, y + offset, z))
        if key in collidable or key in fluids:
            return False
    return True


def _population(scene, centre):
    """Count birds only at spawn time, never as part of each bird's AI tick."""
    birds = [entity for entity in _entities(scene) if _is_bird(entity)]
    if not birds:
        grid = getattr(scene, "entity_grid", None)
        query = getattr(grid, "query_radius", None)
        if callable(query):
            try:
                birds = [
                    entity for entity in query(centre, LOCAL_POPULATION_RADIUS)
                    if _is_bird(entity)
                ]
            except (AttributeError, TypeError, ValueError, ArithmeticError):
                birds = []
    radius_squared = LOCAL_POPULATION_RADIUS * LOCAL_POPULATION_RADIUS
    local = 0
    for bird in birds:
        try:
            distance_squared = sum(
                (float(bird.position[index]) - float(centre[index])) ** 2
                for index in range(3)
            )
        except (AttributeError, TypeError, ValueError, IndexError, OverflowError):
            continue
        if distance_squared <= radius_squared:
            local += 1
    return len(birds), local


def _spawn_at(scene, position):
    spawn = getattr(scene, "spawn_entity_by_id", None)
    if not callable(spawn):
        return None
    bird = spawn(ENTITY_ID, list(position))
    if bird is None:
        return None

    # Scene.spawn_entity_by_id already performs both operations.  These guarded
    # fallbacks also make lightweight event harnesses behave consistently.
    entities = getattr(scene, "entity", None)
    if entities is not None:
        try:
            if not any(entity is bird for entity in entities):
                entities.append(bird)
        except (AttributeError, TypeError):
            pass
    grid = getattr(scene, "entity_grid", None)
    add = getattr(grid, "add", None)
    if callable(add):
        try:
            add(bird)
        except (AttributeError, TypeError, ValueError):
            pass
    return bird


def _natural_spawn_group(scene):
    player = getattr(scene, "player", None)
    centre = getattr(player, "position", None)
    if centre is None or len(centre) != 3:
        return 0
    try:
        centre = tuple(float(value) for value in centre)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not all(math.isfinite(value) for value in centre):
        return 0

    total, local = _population(scene, centre)
    available = min(GLOBAL_POPULATION_CAP - total, LOCAL_POPULATION_CAP - local)
    if available <= 0:
        return 0
    target = min(random.randint(1, MAX_NATURAL_PER_TICK), available)
    spawned = 0

    # A fixed attempt budget bounds biome/noise work and actual spawns per event.
    for _ in range(SPAWN_ATTEMPTS):
        if spawned >= target:
            break
        angle = random.uniform(0.0, math.pi * 2.0)
        distance = random.uniform(SPAWN_MIN_DISTANCE, SPAWN_MAX_DISTANCE)
        x = centre[0] + math.sin(angle) * distance
        z = centre[2] + math.cos(angle) * distance
        if not _forest_at(scene, x, z):
            continue

        column = (math.floor(x + 0.5), math.floor(z + 0.5))
        cubes = getattr(scene, "cubes", None)
        sky_heights = getattr(cubes, "sky_heights", None)
        if sky_heights and column not in sky_heights:
            # Do not populate an unloaded column merely because its procedural
            # height can be sampled.
            continue
        ground = terrain_surface_y(scene, x, z)
        if ground is None:
            continue
        y = ground + random.uniform(Bird.MIN_ALTITUDE + 1.0, Bird.MAX_ALTITUDE - 1.0)
        world = getattr(scene, "worldGen", None)
        minimum_y = getattr(world, "MIN_Y", None)
        maximum_y = getattr(world, "MAX_Y", None)
        if isinstance(minimum_y, (int, float)) and y <= minimum_y + 1:
            continue
        if isinstance(maximum_y, (int, float)) and y >= maximum_y - 1:
            continue
        position = [x, y, z]
        if not _clear_for_bird(scene, position):
            continue

        bird = _spawn_at(scene, position)
        if bird is None:
            break
        bird.natural = True
        bird.cruise_altitude = max(
            Bird.MIN_ALTITUDE,
            min(Bird.MAX_ALTITUDE, y - ground),
        )
        spawned += 1
    return spawned


def client_tick(scene, dt):
    """Run only the low-frequency natural spawner; birds tick in Scene.entity."""
    try:
        dt = float(dt)
    except (TypeError, ValueError, OverflowError):
        return
    if not math.isfinite(dt) or dt <= 0.0:
        return
    remaining = getattr(scene, SPAWN_TIMER_ATTRIBUTE, INITIAL_SPAWN_DELAY)
    try:
        remaining = float(remaining)
    except (TypeError, ValueError, OverflowError):
        remaining = INITIAL_SPAWN_DELAY
    if not math.isfinite(remaining):
        remaining = INITIAL_SPAWN_DELAY
    remaining -= dt
    if remaining > 0.0:
        scene._birds_boids_spawn_remaining = remaining
        return
    scene._birds_boids_spawn_remaining = SPAWN_INTERVAL
    _natural_spawn_group(scene)


def world_save(scene):
    """Serialize live birds and the spawner clock using builtin values only."""
    records = []
    for entity in _entities(scene):
        if not _is_bird(entity):
            continue
        serialize = getattr(entity, "to_dict", None)
        if callable(serialize):
            record = serialize()
            if isinstance(record, dict):
                records.append(record)
    remaining = getattr(scene, SPAWN_TIMER_ATTRIBUTE, INITIAL_SPAWN_DELAY)
    try:
        remaining = float(remaining)
    except (TypeError, ValueError, OverflowError):
        remaining = INITIAL_SPAWN_DELAY
    if not math.isfinite(remaining):
        remaining = INITIAL_SPAWN_DELAY
    return {
        "version": SAVE_VERSION,
        "spawn_remaining": remaining,
        "birds": records,
    }


def _remove_all_birds(scene):
    """Despawn without loot; replacing/resetting a world is not bird death."""
    entities = getattr(scene, "entity", None)
    grid = getattr(scene, "entity_grid", None)
    remove_from_grid = getattr(grid, "remove", None)
    removed = []
    for entity in _entities(scene):
        if not _is_bird(entity) and getattr(entity, "entity_id", None) != ENTITY_ID:
            continue
        removed.append(entity)
        entity.is_dead = True
        if callable(remove_from_grid):
            try:
                remove_from_grid(entity)
            except (AttributeError, TypeError, ValueError):
                pass
    if entities is not None and removed:
        try:
            entities[:] = [entity for entity in entities if entity not in removed]
        except (AttributeError, TypeError):
            for entity in removed:
                try:
                    entities.remove(entity)
                except (AttributeError, TypeError, ValueError):
                    pass


def world_load(scene, data):
    """Replace this mod's live state with saved state, without duplicating birds."""
    _remove_all_birds(scene)
    if not isinstance(data, dict):
        scene._birds_boids_spawn_remaining = INITIAL_SPAWN_DELAY
        return

    records = data.get("birds", ())
    if not isinstance(records, (list, tuple)):
        records = ()
    seen_ids = set()
    loaded = 0
    for record in records:
        if loaded >= MAX_LOADED_BIRDS:
            break
        if not isinstance(record, dict):
            continue
        persistence_id = record.get("id")
        if isinstance(persistence_id, str) and persistence_id:
            if persistence_id in seen_ids:
                continue
            seen_ids.add(persistence_id)
        position = record.get("position")
        if not isinstance(position, (list, tuple)) or len(position) != 3:
            continue
        try:
            position = [float(value) for value in position]
        except (TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(value) for value in position):
            continue

        bird = _spawn_at(scene, position)
        if bird is None:
            break
        apply_state = getattr(bird, "apply_state", None)
        if callable(apply_state):
            apply_state(record)
        loaded += 1

    remaining = data.get("spawn_remaining", INITIAL_SPAWN_DELAY)
    try:
        remaining = float(remaining)
    except (TypeError, ValueError, OverflowError):
        remaining = INITIAL_SPAWN_DELAY
    scene._birds_boids_spawn_remaining = (
        remaining if math.isfinite(remaining) else INITIAL_SPAWN_DELAY
    )
    ensure_spawn_mapping(scene)


def world_reset(scene):
    _remove_all_birds(scene)
    scene._birds_boids_spawn_remaining = INITIAL_SPAWN_DELAY
    ensure_spawn_mapping(scene)


# Explicit event-style aliases are convenient for direct harnesses.
on_client_tick = client_tick
on_world_save = world_save
on_world_load = world_load
on_world_reset = world_reset


__all__ = [
    "EGG_ITEM_NAME", "client_tick", "world_save", "world_load", "world_reset",
    "on_client_tick", "on_world_save", "on_world_load", "on_world_reset",
    "ensure_spawn_mapping",
]
