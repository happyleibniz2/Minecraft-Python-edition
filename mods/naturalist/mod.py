"""Eager Naturalist wildlife adaptation for Minecraft Python Edition."""

from mods.naturalist import items as naturalist_items
from mods.naturalist import persistence, spawning
from mods.naturalist.entities import entity_factory
from mods.naturalist.runtime import strict_headless
from mods.naturalist.species import DEFINITIONS


MOD_INFO = {
    "id": "naturalist",
    "version": "2.0.7-py1",
    "dependencies": (),
}

ENTITY_FACTORIES = {}


def pre_init(api):
    """Register all 47 species and all event contracts before world init."""
    naturalist_items.register_logical_items()
    for definition in DEFINITIONS:
        texture_path = ""
        if definition.texture and not strict_headless():
            texture_path = api.get_asset_path("assets/entity/" + definition.texture)
        factory = entity_factory(definition, texture_path)
        ENTITY_FACTORIES[definition.entity_id] = factory
        api.register_entity(definition.entity_id, factory)
        # Strict headless keeps only the logical mapping; interactive mode also
        # generates the tinted icon. Neither path duplicates entity factories.
        api.register_spawn_egg(definition.entity_id, definition.primary, definition.secondary)
    naturalist_items.register_visual_items(api)

    api.subscribe("client_tick", client_tick)
    api.subscribe("item_used", item_used)
    api.subscribe("world_save", world_save)
    api.subscribe("world_load", world_load)
    api.subscribe("world_reset", world_reset)


def client_tick(scene, dt):
    return spawning.client_tick(scene, dt)


def item_used(scene, player, stack, slot, block, placement, entity):
    return naturalist_items.item_used(scene, player, stack, slot, block, placement, entity)


def world_save(scene):
    return persistence.world_save(scene)


def world_load(scene, data):
    return persistence.world_load(scene, data)


def world_reset(scene):
    return persistence.world_reset(scene)


__all__ = [
    "ENTITY_FACTORIES", "MOD_INFO", "client_tick", "item_used", "pre_init",
    "world_load", "world_reset", "world_save",
]
