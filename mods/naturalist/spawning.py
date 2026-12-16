"""Capped, biome-aware and bounded natural wildlife spawning."""

import math
import random

from mods.naturalist.species import AQUATIC, DEFINITIONS, FLYING, SPECIES


SPAWN_INTERVAL = 5.0
MAX_ATTEMPTS_PER_INTERVAL = 2
MAX_NEARBY_WILDLIFE = 56
SPAWN_RADIUS = (14.0, 32.0)
CAP_QUERY_RADIUS = 48.0


def _state(scene):
    state = getattr(scene, "_naturalist_spawn_state", None)
    if state is None:
        state = {"timer": 2.5, "attempts": 0, "spawned": 0}
        scene._naturalist_spawn_state = state
    return state


def reset_spawning(scene):
    scene._naturalist_spawn_state = {"timer": 2.5, "attempts": 0, "spawned": 0}


def _biome_at(scene, x, z):
    world = getattr(scene, "worldGen", None)
    sampler = getattr(world, "sample_biome", None)
    if sampler is not None:
        return sampler(int(round(x)), int(round(z)))
    cubes = getattr(scene, "cubes", None)
    getter = getattr(cubes, "_get_biome", None)
    if getter is not None:
        return getter(int(round(x)), int(round(z))).biome
    return "plains"


def _candidates(scene, position, radius):
    grid = getattr(scene, "entity_grid", None)
    if grid is not None:
        return grid.query_radius(position, radius)
    # Compatibility for small synthetic scenes.  The real engine always takes
    # the spatial-grid branch above; no pairwise entity behavior is performed.
    return getattr(scene, "entity", ())


def _cap_counts(scene, player_position):
    counts = {}
    total = 0
    for entity in _candidates(scene, player_position, CAP_QUERY_RADIUS):
        species_id = getattr(entity, "entity_id", "")
        if species_id not in SPECIES or getattr(entity, "is_dead", False):
            continue
        counts[species_id] = counts.get(species_id, 0) + 1
        total += 1
        if total >= MAX_NEARBY_WILDLIFE:
            break
    return counts, total


def _height(scene, x, z):
    cubes = getattr(scene, "cubes", None)
    heights = getattr(cubes, "sky_heights", None)
    key = (int(round(x)), int(round(z)))
    if heights is not None and key in heights:
        return int(heights[key])
    sampler = getattr(getattr(scene, "worldGen", None), "sample_height", None)
    if sampler is not None:
        return int(sampler(*key))
    player = getattr(scene, "player", None)
    return int(round(player.position[1] - 1.75)) if player is not None else 64


def _aquatic_position(scene, x, z):
    world = getattr(scene, "worldGen", None)
    sea = int(getattr(world, "SEA_LEVEL", 62))
    fluids = getattr(getattr(scene, "cubes", None), "fluids", None)
    if fluids is None:
        return [float(x), float(sea - 2), float(z)]
    # At most fourteen fluid lookups per attempt, never a world-fluid scan.
    for y in range(sea + 1, sea - 13, -1):
        if (int(round(x)), y, int(round(z))) in fluids:
            return [float(x), float(y), float(z)]
    return None


def _position_for(scene, definition, x, z):
    if definition.movement == AQUATIC:
        return _aquatic_position(scene, x, z)
    height = _height(scene, x, z)
    if definition.movement == FLYING:
        return [float(x), float(height + 5.5), float(z)]
    cubes = getattr(scene, "cubes", None)
    block_map = getattr(cubes, "cubes", None)
    ground_position = (int(round(x)), height, int(round(z)))
    if block_map:
        ground = block_map.get(ground_position)
        if ground is None or getattr(ground, "name", "") in ("water", "lava", "cactus"):
            return None
        # Two body blocks must be free.  This also prevents spawning in foliage.
        if any((ground_position[0], height + offset, ground_position[2]) in block_map
               for offset in (1, 2)):
            return None
    return [float(x), float(height + 1.75), float(z)]


def _spawn(scene, definition, position):
    spawned = scene.spawn_entity_by_id(definition.entity_id, position)
    if spawned is not None:
        spawned.natural_spawned = True
    return spawned


def _attempt(scene, counts, total):
    player = scene.player
    angle = random.random() * math.tau
    radius = random.uniform(*SPAWN_RADIUS)
    x = int(round(player.position[0] + math.sin(angle) * radius))
    z = int(round(player.position[2] + math.cos(angle) * radius))
    biome = _biome_at(scene, x, z)
    eligible = [definition for definition in DEFINITIONS
                if biome in definition.biomes and definition.spawn_weight > 0
                and counts.get(definition.entity_id, 0) < definition.spawn_cap]
    if not eligible:
        return total
    definition = random.choices(eligible, weights=[item.spawn_weight for item in eligible], k=1)[0]
    position = _position_for(scene, definition, x, z)
    if position is None:
        return total
    remaining = min(definition.spawn_cap - counts.get(definition.entity_id, 0),
                    MAX_NEARBY_WILDLIFE - total, 4)
    group_size = min(remaining, random.randint(*definition.group_size))
    created = 0
    for index in range(group_size):
        spawn_position = list(position)
        if index:
            spawn_position[0] += random.uniform(-1.5, 1.5)
            spawn_position[2] += random.uniform(-1.5, 1.5)
        if _spawn(scene, definition, spawn_position) is not None:
            created += 1
    counts[definition.entity_id] = counts.get(definition.entity_id, 0) + created
    return total + created


def spawn_tick(scene):
    """Run one bounded spawning interval; useful for deterministic harnesses."""
    if getattr(scene, "player", None) is None or not hasattr(scene, "spawn_entity_by_id"):
        return 0
    counts, total = _cap_counts(scene, scene.player.position)
    if total >= MAX_NEARBY_WILDLIFE:
        return 0
    before = total
    for _ in range(MAX_ATTEMPTS_PER_INTERVAL):
        if total >= MAX_NEARBY_WILDLIFE:
            break
        total = _attempt(scene, counts, total)
    return total - before


def client_tick(scene, dt):
    state = _state(scene)
    state["timer"] -= min(1.0, max(0.0, float(dt)))
    if state["timer"] > 0:
        return 0
    state["timer"] = SPAWN_INTERVAL
    state["attempts"] += 1
    created = spawn_tick(scene)
    state["spawned"] += created
    return created


__all__ = ["client_tick", "reset_spawning", "spawn_tick"]
