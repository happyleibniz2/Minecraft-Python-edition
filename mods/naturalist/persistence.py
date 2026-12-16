"""Versioned Naturalist entity persistence hooks."""

import math

from mods.naturalist.species import SPECIES
from mods.naturalist.spawning import reset_spawning


SAVE_VERSION = 1
MAX_SAVED_ENTITIES = 2048


def _position(value):
    return (isinstance(value, (list, tuple)) and len(value) == 3
            and all(isinstance(component, (int, float)) and math.isfinite(component)
                    for component in value))


def world_save(scene):
    """Return a pickle-friendly payload; the host chooses where to store it."""
    entities = []
    for entity in getattr(scene, "entity", ()):
        if len(entities) >= MAX_SAVED_ENTITIES:
            break
        if (getattr(entity, "entity_id", None) in SPECIES
                and not getattr(entity, "is_dead", False)
                and hasattr(entity, "to_record") and _position(entity.position)):
            entities.append(entity.to_record())
    return {"mod": "naturalist", "version": SAVE_VERSION, "entities": entities}


def _remove_without_loot(entity):
    entity._suppress_drops = True
    entity.die()


def _clear(scene):
    for entity in list(getattr(scene, "entity", ())):
        if getattr(entity, "entity_id", None) in SPECIES:
            _remove_without_loot(entity)


def _spawn(scene, species_id, position):
    spawn = getattr(scene, "spawn_entity_by_id", None)
    if spawn is not None:
        return spawn(species_id, position)
    entity_types = getattr(scene, "entity_types", None)
    register = getattr(scene, "_register_entity", None)
    if entity_types is None or register is None:
        return None
    factory = entity_types().get(species_id)
    if factory is None:
        return None
    entity = factory(scene)
    entity.position = list(position)
    return register(entity)


def world_load(scene, data):
    """Replace Naturalist entities from ``world_save`` and return loaded count.

    Both the direct payload and ``{"naturalist": payload}`` are accepted so a
    host can merge this result into a larger mod-state dictionary.
    """
    if isinstance(data, dict) and "naturalist" in data:
        data = data["naturalist"]
    if isinstance(data, (list, tuple)):
        records = data
    elif isinstance(data, dict):
        records = data.get("entities", ())
    else:
        return 0
    if not isinstance(records, (list, tuple)):
        return 0
    _clear(scene)
    reset_spawning(scene)
    loaded = 0
    for record in records[:MAX_SAVED_ENTITIES]:
        if not isinstance(record, dict):
            continue
        species_id = record.get("species", record.get("entity_id"))
        position = record.get("position")
        if species_id not in SPECIES or not _position(position):
            continue
        entity = _spawn(scene, species_id, position)
        if entity is None:
            continue
        try:
            entity.restore_record(record)
        except (TypeError, ValueError, OverflowError):
            _remove_without_loot(entity)
            continue
        rotation = record.get("rotation")
        if (isinstance(rotation, (list, tuple)) and len(rotation) == 3
                and all(isinstance(value, (int, float)) and math.isfinite(value)
                        for value in rotation)):
            entity.rotation = list(rotation)
        loaded += 1
    return loaded


def world_reset(scene):
    """Drop only this mod's entities and natural-spawn counters, without loot."""
    _clear(scene)
    reset_spawning(scene)


__all__ = ["world_load", "world_reset", "world_save"]
