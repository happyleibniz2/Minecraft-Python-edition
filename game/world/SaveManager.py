"""Versioned, atomic world persistence shared by the launcher and tests."""

import os
import pickle
from itertools import islice

from game.world.WorldLibrary import touch_world

SAVE_VERSION = 4
SAVE_FILENAME = "world.dat"


def save_world(save_path, world_gen, scene, name=None):
    """Persist current blocks, fluid levels, generated chunks and player state."""
    os.makedirs(save_path, exist_ok=True)
    finish_partial = getattr(world_gen, 'finish_partial_chunk', None)
    if finish_partial is not None:
        finish_partial()
    cubes = scene.cubes
    player = scene.player
    inventory = player.inventory
    # Keep data belonging to disabled optional content. Re-saving a world
    # without MTR must not silently erase its network and service positions.
    mod_state = dict(getattr(world_gen, '_saved_mod_state', {}))
    mod_loader = getattr(scene, "mod_loader", None)
    if mod_loader is not None:
        results = mod_loader.post(
            "world_save", scene=scene, include_owners=True,
        )
        for mod_id, state in results:
            if mod_id and state is not None:
                mod_state[mod_id] = state
    data = {
        "version": SAVE_VERSION,
        "mod_state": mod_state,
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
    world_gen._saved_mod_state = mod_state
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


class WorldRestore:
    """Incrementally restore a save while the loading screen keeps drawing."""

    def __init__(self, scene, data):
        from game.world.worldGenerator import worldGenerator

        self.scene = scene
        self.data = data
        seed = data.get("seed")
        if seed is None:
            seed = getattr(scene.worldGen, "seed", 43242)
        self.world_gen = worldGenerator(scene, seed)
        self.world_gen._saved_mod_state = dict(data.get('mod_state', {}))
        scene.worldGen = self.world_gen
        self.world_gen.blocks = dict(data["blocks"])

        generated = {
            tuple(origin) for origin in data.get("generated_chunks", ())
            if isinstance(origin, (tuple, list)) and len(origin) == 2
        }
        self.world_gen.generated_chunks = generated
        self.world_gen.queued_chunks.difference_update(generated)
        self.world_gen.queue = type(self.world_gen.queue)(
            origin for origin in self.world_gen.queue if origin not in generated
        )

        self.fluid_data = data.get("fluids", {})
        self.block_states = data.get("block_states", {})
        if not isinstance(self.block_states, dict):
            raise ValueError("World save has invalid block state")
        self._entries = iter(self.world_gen.blocks.items())
        self.total_blocks = len(self.world_gen.blocks)
        self.loaded_blocks = 0
        self._blocks_finished = False
        self.complete = False

    @property
    def progress(self):
        if self.complete:
            return 1.0
        if not self.total_blocks:
            return 0.0
        return min(1.0, self.loaded_blocks / self.total_blocks)

    def step(self, block_budget=2048, lighting_budget=2):
        """Insert a bounded block/light batch and return whether restore is done."""
        if self.complete:
            return True
        cubes = self.scene.cubes
        if not self._blocks_finished:
            if block_budget is None:
                batch = self._entries
                count = self.total_blocks - self.loaded_blocks
            else:
                batch = list(islice(self._entries, max(1, int(block_budget))))
                count = len(batch)
            if count:
                cubes.add_generated_blocks(
                    batch, fluid_data=self.fluid_data,
                    block_states=self.block_states, defer_lighting=True,
                )
                self.loaded_blocks += count
                if block_budget is not None:
                    return False
            self._blocks_finished = True

        if cubes._pending_lighting_sections:
            cubes.flush_generated_lighting(max_sections=lighting_budget)
            if cubes._pending_lighting_sections:
                return False
        self._finish()
        return True

    def _finish(self):
        # Revalidate only non-source flow. Natural/source water stays dormant
        # until a neighbouring edit, while edited flow settles normally.
        for position, state in self.scene.cubes.fluids.items():
            if not state.source:
                self.scene.cubes._schedule_fluid(position)

        player_data = self.data.get("player")
        if player_data:
            player = self.scene.player
            player.reset_for_world(player_data.get("position", (0, -90, 0)))
            player.rotation = list(player_data.get("rotation", (0, 0)))
            player.hp = max(1, player_data.get("hp", 20))
            inventory = player.inventory
            for slot in inventory.inventory:
                inventory.inventory[slot] = ["", 0]
            inventory.draggingItem = []
            inventory.activeInventory = max(0, min(8, int(player_data.get("active_slot", 0))))
            for slot, stack in player_data.get("inventory", {}).items():
                if slot in inventory.inventory:
                    restored = [stack[0], int(stack[1])]
                    if len(stack) > 2:
                        restored.append(stack[2])
                    inventory.inventory[slot] = restored
            inventory.durability = {
                slot: int(value) for slot, value in player_data.get("durability", {}).items()
            }
            self.scene.startPlayerPos = list(player.position)
            player.lastPlayerPosOnGround = list(player.position)
        mod_loader = getattr(self.scene, "mod_loader", None)
        if mod_loader is not None:
            mod_loader.post(
                "world_load", scene=self.scene,
                data=self.data.get("mod_state", {}), data_by_owner=True,
            )
        self.complete = True


def restore_world(scene, data):
    """Synchronously restore a save using the incremental restore machinery."""
    task = WorldRestore(scene, data)
    task.step(block_budget=None, lighting_budget=None)
    return task.world_gen
