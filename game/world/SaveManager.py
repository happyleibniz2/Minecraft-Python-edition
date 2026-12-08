"""Versioned, atomic world persistence shared by the launcher and tests."""

import os
import pickle

from game.blocks.Water import FluidState
from game.world.WorldLibrary import touch_world

SAVE_VERSION = 3
SAVE_FILENAME = "world.dat"


def save_world(save_path, world_gen, scene, name=None):
    """Persist current blocks, fluid levels, generated chunks and player state."""
    os.makedirs(save_path, exist_ok=True)
    cubes = scene.cubes
    player = scene.player
    inventory = player.inventory
    data = {
        "version": SAVE_VERSION,
        "seed": world_gen.seed,
        # Read the live cube handler, not the generator's original terrain map.
        "blocks": {position: cube.name for position, cube in cubes.cubes.items()},
        "block_states": {
            position: dict(state) for position, state in cubes.block_states.items()
            if state
        },
        "fluids": {
            position: (state.level, state.source, state.falling)
            for position, state in cubes.fluids.items()
        },
        "generated_chunks": sorted(world_gen.generated_chunks),
        "player": {
            "position": list(player.position),
            "rotation": list(player.rotation),
            "hp": player.hp,
            "active_slot": inventory.activeInventory,
            "inventory": {
                slot: list(stack) for slot, stack in inventory.inventory.items()
            },
            "durability": dict(inventory.durability),
        },
    }
    filename = os.path.join(save_path, SAVE_FILENAME)
    temporary = filename + ".tmp"
    with open(temporary, "wb") as handle:
        pickle.dump(data, handle, protocol=pickle.HIGHEST_PROTOCOL)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, filename)
    touch_world(save_path, name=name, seed=world_gen.seed)
    return filename


def read_world(save_path):
    """Read a current save or the legacy raw block dictionary."""
    filename = os.path.join(save_path, SAVE_FILENAME)
    with open(filename, "rb") as handle:
        data = pickle.load(handle)
    if not isinstance(data, dict):
        raise ValueError("World save is not a dictionary")
    if "blocks" not in data:
        # Pre-versioned saves contained only position -> name entries.
        data = {"version": 1, "seed": None, "blocks": data}
    if not isinstance(data["blocks"], dict):
        raise ValueError("World save has an invalid block table")
    return data


def restore_world(scene, data):
    """Restore a save into the freshly initialized scene and return its generator."""
    from game.world.worldGenerator import worldGenerator

    seed = data.get("seed")
    if seed is None:
        seed = getattr(scene.worldGen, "seed", 43242)
    world_gen = worldGenerator(scene, seed)
    scene.worldGen = world_gen
    world_gen.blocks = dict(data["blocks"])

    generated = {
        tuple(origin) for origin in data.get("generated_chunks", ())
        if isinstance(origin, (tuple, list)) and len(origin) == 2
    }
    world_gen.generated_chunks = generated
    world_gen.queued_chunks.difference_update(generated)
    world_gen.queue = type(world_gen.queue)(
        origin for origin in world_gen.queue if origin not in generated
    )

    fluid_data = data.get("fluids", {})
    for position, name in world_gen.blocks.items():
        position = tuple(position)
        level, source, falling = fluid_data.get(position, (0, None, False))
        scene.cubes.add(
            position, name, fluid_level=level,
            fluid_source=source, fluid_falling=falling,
        )

    block_states = data.get("block_states", {})
    if not isinstance(block_states, dict):
        raise ValueError("World save has invalid block state")
    scene.cubes.restore_block_states(block_states)

    # Revalidate only non-source flow. Natural/source water stays dormant until
    # a neighbouring edit, while edited flow settles without becoming sources.
    for position, state in scene.cubes.fluids.items():
        if not state.source:
            scene.cubes._schedule_fluid(position)

    player_data = data.get("player")
    if player_data:
        scene.player.reset_for_world(player_data.get("position", (0, -90, 0)))
        scene.player.rotation = list(player_data.get("rotation", (0, 0)))
        scene.player.hp = max(1, player_data.get("hp", 20))
        inventory = scene.player.inventory
        for slot in inventory.inventory:
            inventory.inventory[slot] = ["", 0]
        inventory.draggingItem = []
        inventory.activeInventory = max(0, min(8, int(player_data.get("active_slot", 0))))
        for slot, stack in player_data.get("inventory", {}).items():
            if slot in inventory.inventory:
                inventory.inventory[slot] = [stack[0], int(stack[1])]
        inventory.durability = {
            slot: int(value) for slot, value in player_data.get("durability", {}).items()
        }
        scene.startPlayerPos = list(scene.player.position)
        scene.player.lastPlayerPosOnGround = list(scene.player.position)
    return world_gen
