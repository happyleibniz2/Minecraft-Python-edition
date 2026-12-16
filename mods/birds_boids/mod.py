"""Eager Forge-style entry point for the Birds Boids Python adaptation."""

# Absolute imports are required: the engine loads this file under a random
# module name rather than as part of a stable Python package.
from mods.birds_boids.bird import Bird, ENTITY_ID
from mods.birds_boids.runtime import (
    client_tick,
    world_load,
    world_reset,
    world_save,
)


MOD_INFO = {
    "id": "birds_boids",
    "version": "1.3.1+26.1.python.1",
    "dependencies": (),
}

EGG_PRIMARY = 0x607D5A
EGG_SECONDARY = 0xD7C59A


def pre_init(api):
    """Register all content and events eagerly, including in strict headless."""
    api.register_entity(ENTITY_ID, Bird)
    # The core registry preserves the logical mapping without decoding images
    # in strict headless mode and creates the normal tinted icon interactively.
    api.register_spawn_egg(ENTITY_ID, EGG_PRIMARY, EGG_SECONDARY)

    api.subscribe("client_tick", client_tick)
    api.subscribe("world_save", world_save)
    api.subscribe("world_load", world_load)
    api.subscribe("world_reset", world_reset)


__all__ = ["MOD_INFO", "pre_init"]
