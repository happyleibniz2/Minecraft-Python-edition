"""Zero-window deterministic procedural-structure tests."""

import json
import unittest
from collections import deque

import numpy as np

from game.world.Loot import generate_loot_metadata
from game.world.Structures import (
    decorate_chunk,
    evaluate_puzzle,
    puzzle_is_solvable,
)


SEED = 1
MIN_Y = -64
CHUNK_SIZE = (4, 144, 4)
BASE_PALETTE = ["air", "bedrock", "stone", "grass"]


def terrain_volume():
    volume = np.zeros((144, 4, 4), dtype=np.uint8)
    volume[0] = 1
    volume[1:128] = 2
    volume[128] = 3
    return volume


def generate_chunks(origins, order=None):
    palette = BASE_PALETTE.copy()
    volumes = {origin: terrain_volume() for origin in origins}
    metadata = {}
    for origin in order or origins:
        metadata[origin] = decorate_chunk(
            SEED, origin, volumes[origin], palette, MIN_Y, CHUNK_SIZE
        )
    return volumes, metadata, palette


class StructureGenerationTests(unittest.TestCase):
    def test_cross_chunk_order_carving_and_metadata_are_identical(self):
        origins = [
            (x, z)
            for x in range(20, 44, 4)
            for z in range(24, 44, 4)
        ]
        forward_volumes, forward_metadata, forward_palette = generate_chunks(origins)
        reverse_volumes, reverse_metadata, reverse_palette = generate_chunks(
            origins, list(reversed(origins))
        )
        self.assertEqual(forward_palette, reverse_palette)
        for origin in origins:
            np.testing.assert_array_equal(
                forward_volumes[origin], reverse_volumes[origin]
            )
            self.assertEqual(forward_metadata[origin], reverse_metadata[origin])
            self.assertTrue(np.all(forward_volumes[origin][0] == 1))

        dungeon = next(
            structure
            for metadata in forward_metadata.values()
            for structure in metadata["structures"]
            if structure["type"] == "dungeon"
        )
        self.assertEqual(dungeon["id"], "dungeon:0:0")
        low, high = dungeon["bounds"]
        carved = set()
        names = set()
        for (origin_x, origin_z), volume in forward_volumes.items():
            for local_y in range(low[1] - MIN_Y, high[1] - MIN_Y + 1):
                for local_x in range(4):
                    for local_z in range(4):
                        x = origin_x + local_x
                        z = origin_z + local_z
                        if not (low[0] <= x <= high[0] and low[2] <= z <= high[2]):
                            continue
                        block_id = int(volume[local_y, local_x, local_z])
                        name = forward_palette[block_id]
                        names.add(name)
                        if block_id == 0:
                            carved.add((x, MIN_Y + local_y, z))
        self.assertGreater(len(carved), 100)
        self.assertGreater(len({x // 4 for x, _y, _z in carved}), 1)
        self.assertGreater(len({z // 4 for _x, _y, z in carved}), 1)
        self.assertTrue(
            any(
                (x + 1, y, z) in carved and x // 4 != (x + 1) // 4
                for x, y, z in carved
            )
        )
        self.assertTrue(
            {
                "air",
                "chest",
                "spawner",
                "cobblestone",
                "cobblestone_mossy",
                "stone_bricks",
                "lever",
                "wire",
                "logic_and",
                "logic_not",
                "door",
                "lamp",
            }.issubset(names)
        )

        chests = [
            chest
            for metadata in forward_metadata.values()
            for chest in metadata["chests"]
        ]
        spawners = [
            spawner
            for metadata in forward_metadata.values()
            for spawner in metadata["spawners"]
        ]
        puzzles = [
            puzzle
            for metadata in forward_metadata.values()
            for puzzle in metadata["puzzles"]
        ]
        self.assertEqual(len(chests), 3)
        self.assertEqual(len({chest["id"] for chest in chests}), 3)
        self.assertEqual(len(spawners), 1)
        self.assertEqual(len(puzzles), 1)
        self.assertEqual(spawners[0]["entity"], "zombie")
        for chest in chests:
            self.assertEqual(len(chest["loot"]), 27)
        json.dumps([forward_metadata[origin] for origin in origins])

    def test_rooms_and_corridors_are_connected_when_door_is_solved(self):
        origins = [
            (x, z)
            for x in range(20, 44, 4)
            for z in range(24, 44, 4)
        ]
        volumes, metadata, palette = generate_chunks(origins)
        dungeon = next(
            structure
            for value in metadata.values()
            for structure in value["structures"]
        )
        low, high = dungeon["bounds"]
        walkable = {"air", "door"}
        start = tuple(dungeon["rooms"][0]["center"])
        start = (start[0], start[1] + 1, start[2])
        visited = {start}
        queue = deque([start])
        while queue:
            x, y, z = queue.popleft()
            for neighbor in (
                (x - 1, y, z),
                (x + 1, y, z),
                (x, y, z - 1),
                (x, y, z + 1),
            ):
                nx, _ny, nz = neighbor
                if neighbor in visited or not (
                    low[0] <= nx <= high[0] and low[2] <= nz <= high[2]
                ):
                    continue
                origin = (nx // 4 * 4, nz // 4 * 4)
                if origin not in volumes:
                    continue
                block_id = int(
                    volumes[origin][y - MIN_Y, nx - origin[0], nz - origin[1]]
                )
                if palette[block_id] in walkable:
                    visited.add(neighbor)
                    queue.append(neighbor)
        for room in dungeon["rooms"]:
            target = tuple(room["center"])
            target = (target[0], target[1] + 1, target[2])
            self.assertIn(target, visited)

    def test_puzzle_has_physical_components_and_a_unique_and_solution(self):
        palette = BASE_PALETTE.copy()
        volume = terrain_volume()
        metadata = decorate_chunk(
            SEED, (36, 28), volume, palette, MIN_Y, CHUNK_SIZE
        )
        self.assertEqual(len(metadata["puzzles"]), 1)
        puzzle = metadata["puzzles"][0]
        self.assertTrue(puzzle_is_solvable(puzzle))
        self.assertEqual(
            evaluate_puzzle(puzzle),
            {"door": False, "lamp": True, "gates": {"and": False, "not": True}},
        )
        for first in (False, True):
            for second in (False, True):
                result = evaluate_puzzle(
                    puzzle, {"lever_a": first, "lever_b": second}
                )
                self.assertEqual(result["door"], first and second)
                self.assertEqual(result["lamp"], not (first and second))
        self.assertEqual(
            evaluate_puzzle(puzzle, puzzle["solution"])["door"],
            puzzle["solved_outputs"]["door"],
        )
        self.assertEqual(
            {gate["type"] for gate in puzzle["gates"]},
            {"logic_and", "logic_not"},
        )
        json.dumps(puzzle)

    def test_surface_portal_loot_and_repeated_decoration_are_deterministic(self):
        first_palette = BASE_PALETTE.copy()
        first_volume = terrain_volume()
        first = decorate_chunk(
            SEED, (60, 60), first_volume, first_palette, MIN_Y, CHUNK_SIZE
        )
        second_palette = BASE_PALETTE.copy()
        second_volume = terrain_volume()
        second = decorate_chunk(
            SEED, (60, 60), second_volume, second_palette, MIN_Y, CHUNK_SIZE
        )
        np.testing.assert_array_equal(first_volume, second_volume)
        self.assertEqual(first, second)
        self.assertEqual(first_palette, second_palette)
        portal = next(
            structure for structure in first["structures"]
            if structure["type"] == "ruined_portal"
        )
        self.assertTrue(portal["decorative"])
        self.assertEqual(portal["origin"][1], 65)
        present = {first_palette[int(block_id)] for block_id in np.unique(first_volume)}
        self.assertTrue({"obsidian", "netherrack", "chest"}.issubset(present))
        self.assertEqual(len(first["chests"]), 1)
        chest = first["chests"][0]
        self.assertEqual(
            chest["loot"],
            generate_loot_metadata(SEED, chest["id"], "ruined_portal"),
        )

        before = first_volume.copy()
        repeated = decorate_chunk(
            SEED, (60, 60), first_volume, first_palette, MIN_Y, CHUNK_SIZE
        )
        np.testing.assert_array_equal(first_volume, before)
        self.assertEqual(repeated, first)
        self.assertTrue(np.all(first_volume[0] == 1))
        json.dumps(first)

    def test_mapping_palette_matches_sequence_and_bedrock_is_protected(self):
        sequence_palette = BASE_PALETTE.copy()
        mapping_palette = {name: index for index, name in enumerate(BASE_PALETTE)}
        sequence_volume = terrain_volume()
        mapping_volume = terrain_volume()
        # Even a bedrock block above the bottom plane cannot be replaced.
        sequence_volume[32, 0, 0] = 1
        mapping_volume[32, 0, 0] = 1
        sequence = decorate_chunk(
            SEED, (36, 28), sequence_volume, sequence_palette, MIN_Y, CHUNK_SIZE
        )
        mapping = decorate_chunk(
            SEED, (36, 28), mapping_volume, mapping_palette, MIN_Y, CHUNK_SIZE
        )
        np.testing.assert_array_equal(sequence_volume, mapping_volume)
        self.assertEqual(sequence, mapping)
        self.assertEqual(sequence_volume[32, 0, 0], 1)
        self.assertEqual(mapping_palette["air"], 0)
        self.assertEqual(len(sequence_palette), len(mapping_palette))


if __name__ == "__main__":
    unittest.main()
