"""Deterministic procedural structures for NumPy ``uint8`` chunk volumes.

``decorate_chunk`` is a pure post-terrain pass apart from its in-place volume
and palette mutations.  Dungeon anchors live in fixed regions; every call
examines all neighboring regions whose structures can reach the chunk.  A
blueprint therefore clips to exactly the same global blocks regardless of
which chunks were decorated previously.

Volume layout is ``(y, x, z)`` and ``origin`` is the chunk's world ``(x, z)``.
The palette can be a mutable name sequence (IDs are indices) or a mutable
``name -> integer ID`` mapping.  New names are always appended in a fixed
order.  Entity metadata is emitted only by the chunk containing its position;
structure summaries are emitted by every chunk their bounds intersect.
"""

from __future__ import annotations

import random
from collections.abc import MutableMapping, MutableSequence
from numbers import Integral

import numpy as np

from game.world.Loot import generate_loot_metadata


STRUCTURE_BLOCKS = (
    "chest",
    "spawner",
    "cobblestone",
    "cobblestone_mossy",
    "stone_bricks",
    "obsidian",
    "netherrack",
    "lever",
    "wire",
    "logic_and",
    "logic_not",
    "door",
    "lamp",
)
REGION_SIZE = 64
_DUNGEON_REACH = 16
_MASK64 = (1 << 64) - 1


def coordinate_seed(seed, x, y, z, salt=0):
    """Stable 64-bit coordinate hash; unlike ``hash``, process-independent."""
    value = (
        int(seed)
        ^ int(salt)
        ^ (int(x) * 0x9E3779B185EBCA87)
        ^ (int(y) * 0xC2B2AE3D27D4EB4F)
        ^ (int(z) * 0x165667B19E3779F9)
    ) & _MASK64
    value ^= value >> 30
    value = (value * 0xBF58476D1CE4E5B9) & _MASK64
    value ^= value >> 27
    value = (value * 0x94D049BB133111EB) & _MASK64
    return value ^ (value >> 31)


class _Palette:
    def __init__(self, palette):
        self.palette = palette
        self.is_mapping = isinstance(palette, MutableMapping)
        if not self.is_mapping and not isinstance(palette, MutableSequence):
            raise TypeError("palette must be a mutable name sequence or name-to-ID mapping")
        required = ("air", "bedrock") + STRUCTURE_BLOCKS
        existing = self._names()
        missing = [name for name in required if name not in existing]
        next_id = max(existing.values(), default=-1) + 1
        if next_id + len(missing) > 256:
            raise ValueError("The structure palette requires more than 256 block IDs")
        if "air" in missing and existing and 0 in existing.values():
            raise ValueError("palette must reserve ID 0 for air")
        for name in missing:
            self._append(name, next_id)
            next_id += 1
        self.ids = self._names()
        if self.ids["air"] != 0:
            raise ValueError("palette must reserve ID 0 for air")
        self.names = {block_id: name for name, block_id in self.ids.items()}

    def _names(self):
        if self.is_mapping:
            result = {}
            for name, block_id in self.palette.items():
                if not isinstance(name, str) or isinstance(block_id, bool) or not isinstance(block_id, Integral):
                    raise TypeError("A palette mapping must contain string names and integer IDs")
                block_id = int(block_id)
                if not 0 <= block_id <= 255:
                    raise ValueError("Palette IDs must fit uint8")
                result[name] = block_id
            return result
        result = {}
        for index, name in enumerate(self.palette):
            if not isinstance(name, str):
                raise TypeError("A palette sequence must contain block names")
            if name not in result:
                result[name] = index
        if len(self.palette) > 256:
            raise ValueError("Palette IDs must fit uint8")
        return result

    def _append(self, name, block_id):
        if self.is_mapping:
            self.palette[name] = block_id
        else:
            self.palette.append(name)

    def __getitem__(self, name):
        return self.ids[name]


class _Blueprint:
    def __init__(self, structure_id, kind):
        self.structure = {
            "id": structure_id,
            "type": kind,
            "chest_ids": [],
            "spawner_ids": [],
            "puzzle_ids": [],
        }
        self.blocks = {}
        self.chests = []
        self.spawners = []
        self.puzzles = []

    @property
    def structure_id(self):
        return self.structure["id"]

    def put(self, position, block):
        self.blocks[tuple(int(value) for value in position)] = block

    def finish(self):
        if not self.blocks:
            raise ValueError("A structure blueprint cannot be empty")
        xs = [position[0] for position in self.blocks]
        ys = [position[1] for position in self.blocks]
        zs = [position[2] for position in self.blocks]
        self.structure["bounds"] = [
            [min(xs), min(ys), min(zs)],
            [max(xs), max(ys), max(zs)],
        ]
        return self

    def chest(self, seed, chest_id, position, table):
        self.put(position, "chest")
        self.chests.append(
            {
                "id": chest_id,
                "structure_id": self.structure_id,
                "position": list(position),
                "block": "chest",
                "table": table,
                "loot": generate_loot_metadata(seed, chest_id, table),
            }
        )
        self.structure["chest_ids"].append(chest_id)


def _rotate(x, z, rotation):
    if rotation == 0:
        return x, z
    if rotation == 1:
        return -z, x
    if rotation == 2:
        return -x, -z
    return z, -x


def _dungeon_anchor(seed, region_x, region_z, min_y):
    rng = random.Random(coordinate_seed(seed, region_x, 0, region_z, 0xD06E))
    # The margin keeps separate regional dungeons from overwriting each other.
    x = region_x * REGION_SIZE + 20 + rng.randrange(24)
    z = region_z * REGION_SIZE + 20 + rng.randrange(24)
    y = int(min_y) + 8 + rng.randrange(32)
    rotation = rng.randrange(4)
    return x, y, z, rotation


def _add_room(interior, center_x, base_y, center_z, radius):
    for x in range(center_x - radius, center_x + radius + 1):
        for z in range(center_z - radius, center_z + radius + 1):
            for y in range(base_y + 1, base_y + 5):
                interior.add((x, y, z))


def _add_corridor(interior, start, end, base_y):
    x, z = start
    end_x, end_z = end
    points = [(x, z)]
    step = 1 if end_x >= x else -1
    while x != end_x:
        x += step
        points.append((x, z))
    step = 1 if end_z >= z else -1
    while z != end_z:
        z += step
        points.append((x, z))
    for x, z in points:
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for y in range(base_y + 1, base_y + 5):
                    interior.add((x + dx, y, z + dz))


def _build_dungeon(seed, region_x, region_z, min_y):
    origin_x, base_y, origin_z, rotation = _dungeon_anchor(
        seed, region_x, region_z, min_y
    )
    structure_id = f"dungeon:{region_x}:{region_z}"
    blueprint = _Blueprint(structure_id, "dungeon")
    blueprint.structure["origin"] = [origin_x, base_y, origin_z]
    blueprint.structure["region"] = [region_x, region_z]
    blueprint.structure["rotation"] = rotation

    def global_position(x, y, z):
        rotated_x, rotated_z = _rotate(x, z, rotation)
        return origin_x + rotated_x, y, origin_z + rotated_z

    rooms = ((0, 0, 3), (11, 0, 3), (0, 11, 2))
    interior_local = set()
    for center_x, center_z, radius in rooms:
        _add_room(interior_local, center_x, base_y, center_z, radius)
    _add_corridor(interior_local, (0, 0), (11, 0), base_y)
    _add_corridor(interior_local, (0, 0), (0, 11), base_y)
    interior = {global_position(*position) for position in interior_local}

    room_descriptors = []
    for index, (center_x, center_z, radius) in enumerate(rooms):
        center = global_position(center_x, base_y + 1, center_z)
        room_descriptors.append(
            {
                "id": f"{structure_id}:room:{index}",
                "center": list(center),
                "size": [radius * 2 + 1, 4, radius * 2 + 1],
            }
        )
    blueprint.structure["rooms"] = room_descriptors
    blueprint.structure["corridors"] = [
        {
            "from": list(global_position(0, base_y + 2, 0)),
            "to": list(global_position(11, base_y + 2, 0)),
            "width": 3,
        },
        {
            "from": list(global_position(0, base_y + 2, 0)),
            "to": list(global_position(0, base_y + 2, 11)),
            "width": 3,
        },
    ]

    shell = set()
    for x, y, z in interior:
        for neighbor in (
            (x - 1, y, z),
            (x + 1, y, z),
            (x, y - 1, z),
            (x, y + 1, z),
            (x, y, z - 1),
            (x, y, z + 1),
        ):
            if neighbor not in interior:
                shell.add(neighbor)

    puzzle_x, puzzle_z = _rotate(11, 0, rotation)
    puzzle_x += origin_x
    puzzle_z += origin_z
    for position in sorted(shell):
        x, y, z = position
        mossy = coordinate_seed(seed, x, y, z, 0xC0BB) % 100 < 28
        block = "cobblestone_mossy" if mossy else "cobblestone"
        if (
            abs(x - puzzle_x) <= 4
            and abs(z - puzzle_z) <= 4
            and coordinate_seed(seed, x, y, z, 0xB21C) % 4 == 0
        ):
            block = "stone_bricks"
        blueprint.put(position, block)
    for position in sorted(interior):
        blueprint.put(position, "air")

    # A full-height barrier leaves one two-block door as the only route into
    # the puzzle room.  Solving the metadata circuit opens that door.
    for z in (-1, 0, 1):
        for y in range(base_y + 1, base_y + 5):
            blueprint.put(global_position(6, y, z), "stone_bricks")
    door_positions = [
        list(global_position(6, base_y + 1, 0)),
        list(global_position(6, base_y + 2, 0)),
    ]
    for position in door_positions:
        blueprint.put(position, "door")

    spawner_id = f"{structure_id}:spawner:0"
    spawner_position = list(global_position(0, base_y + 1, 0))
    blueprint.put(spawner_position, "spawner")
    blueprint.spawners.append(
        {
            "id": spawner_id,
            "structure_id": structure_id,
            "position": spawner_position,
            "block": "spawner",
            "entity": "zombie",
            "cooldown": 20,
            "cap": 4,
            "max_nearby": 4,
            "spawn_radius": 3,
            "activation_range": 24,
            "spawn_attempts": 4,
        }
    )
    blueprint.structure["spawner_ids"].append(spawner_id)

    chest_positions = ((2, 2), (13, 2), (2, 11))
    for index, (x, z) in enumerate(chest_positions):
        position = list(global_position(x, base_y + 1, z))
        blueprint.chest(
            seed, f"{structure_id}:chest:{index}", position, "dungeon"
        )

    lever_positions = {
        "lever_a": list(global_position(9, base_y + 1, -2)),
        "lever_b": list(global_position(13, base_y + 1, -2)),
    }
    for position in lever_positions.values():
        blueprint.put(position, "lever")
    wire_positions = [
        list(global_position(x, base_y + 1, -2)) for x in (10, 11, 12)
    ] + [list(global_position(11, base_y + 1, 0))]
    for position in wire_positions:
        blueprint.put(position, "wire")
    and_position = list(global_position(11, base_y + 1, -1))
    not_position = list(global_position(12, base_y + 1, -1))
    lamp_position = list(global_position(13, base_y + 1, -1))
    blueprint.put(and_position, "logic_and")
    blueprint.put(not_position, "logic_not")
    blueprint.put(lamp_position, "lamp")

    puzzle_id = f"{structure_id}:puzzle:0"
    blueprint.puzzles.append(
        {
            "id": puzzle_id,
            "structure_id": structure_id,
            "type": "and_not",
            "position": and_position,
            "levers": [
                {
                    "id": f"{puzzle_id}:{node}",
                    "node": node,
                    "position": position,
                    "block": "lever",
                }
                for node, position in lever_positions.items()
            ],
            "wires": [
                {"position": position, "block": "wire"}
                for position in wire_positions
            ],
            "gates": [
                {
                    "id": "and",
                    "type": "logic_and",
                    "position": and_position,
                    "inputs": ["lever_a", "lever_b"],
                    "output": "door",
                },
                {
                    "id": "not",
                    "type": "logic_not",
                    "position": not_position,
                    "inputs": ["and"],
                    "output": "lamp",
                },
            ],
            "door": {
                "id": f"{puzzle_id}:door",
                "input": "and",
                "position": door_positions[0],
                "positions": door_positions,
                "block": "door",
                "open_when": True,
            },
            "lamp": {
                "input": "not",
                "position": lamp_position,
                "block": "lamp",
            },
            "initial_state": {"lever_a": False, "lever_b": False},
            "solution": {"lever_a": True, "lever_b": True},
            "solved_outputs": {"door": True, "lamp": False},
        }
    )
    blueprint.structure["puzzle_ids"].append(puzzle_id)
    return blueprint.finish()


def _owns(position, origin, chunk_size):
    return (
        origin[0] <= position[0] < origin[0] + chunk_size[0]
        and origin[1] <= position[2] < origin[1] + chunk_size[1]
    )


def _intersects(bounds, origin, min_y, chunk_size, height):
    low, high = bounds
    return not (
        high[0] < origin[0]
        or low[0] >= origin[0] + chunk_size[0]
        or high[2] < origin[1]
        or low[2] >= origin[1] + chunk_size[1]
        or high[1] < min_y
        or low[1] > min_y + height - 1
    )


def _empty_metadata():
    return {"structures": [], "chests": [], "spawners": [], "puzzles": []}


def _stamp(blueprint, volume, origin, min_y, chunk_size, palette, metadata):
    if not _intersects(
        blueprint.structure["bounds"], origin, min_y, chunk_size, volume.shape[0]
    ):
        return
    metadata["structures"].append(blueprint.structure)
    x0, z0 = origin
    size_x, size_z = chunk_size
    bedrock_id = palette["bedrock"]
    for (x, y, z), block in sorted(blueprint.blocks.items()):
        local_x = x - x0
        local_y = y - min_y
        local_z = z - z0
        if not (
            0 <= local_x < size_x
            and 0 <= local_y < volume.shape[0]
            and 0 <= local_z < size_z
        ):
            continue
        # Never carve or replace bedrock, including the bottom world plane.
        if y <= min_y or int(volume[local_y, local_x, local_z]) == bedrock_id:
            continue
        volume[local_y, local_x, local_z] = palette[block]

    for chest in blueprint.chests:
        if _owns(chest["position"], origin, chunk_size):
            metadata["chests"].append(chest)
    for spawner in blueprint.spawners:
        if _owns(spawner["position"], origin, chunk_size):
            metadata["spawners"].append(spawner)
    # A puzzle is a single logical entity even when its wires cross a border.
    if _owns(blueprint.structure["origin"], origin, chunk_size):
        metadata["puzzles"].extend(blueprint.puzzles)


_SURFACE_IGNORE = frozenset(
    (
        "air",
        "log_oak",
        "log_birch",
        "log_acacia",
        "leaves_oak",
        "leaves_taiga",
        "tall_grass",
        "sapling",
        "cactus",
        "torch",
    )
    + STRUCTURE_BLOCKS
)


def _surface_column(volume, local_x, local_z, palette):
    for local_y in range(volume.shape[0] - 1, -1, -1):
        block_id = int(volume[local_y, local_x, local_z])
        name = palette.names.get(block_id, "air" if block_id == 0 else "unknown")
        if name in ("water", "lava"):
            return None
        if name not in _SURFACE_IGNORE:
            return local_y
    return None


def _build_portal(seed, region_x, region_z, origin, volume, min_y, chunk_size, palette):
    size_x, size_z = chunk_size
    if size_x < 3 or size_z < 2:
        return None
    rng = random.Random(coordinate_seed(seed, region_x, 1, region_z, 0xA17A))
    min_chunk_x = (region_x * REGION_SIZE) // size_x
    max_chunk_x = ((region_x + 1) * REGION_SIZE - 1) // size_x
    min_chunk_z = (region_z * REGION_SIZE) // size_z
    max_chunk_z = ((region_z + 1) * REGION_SIZE - 1) // size_z
    anchor_chunk = (
        rng.randrange(min_chunk_x, max_chunk_x + 1) * size_x,
        rng.randrange(min_chunk_z, max_chunk_z + 1) * size_z,
    )
    if anchor_chunk != origin:
        return None

    center_x = size_x // 2
    center_z = size_z // 2
    if not (1 <= center_x < size_x - 1 and 1 <= center_z < size_z):
        return None
    footprint = [
        (center_x + dx, center_z + dz)
        for dx in (-1, 0, 1)
        for dz in (-1, 0)
    ]
    surface_locals = [
        _surface_column(volume, x, z, palette) for x, z in footprint
    ]
    if any(surface is None for surface in surface_locals):
        return None
    surface = max(surface_locals)
    base_y = min_y + surface + 1
    max_y = min_y + volume.shape[0] - 1
    if base_y <= min_y or base_y + 5 > max_y:
        return None

    structure_id = f"ruined_portal:{region_x}:{region_z}"
    blueprint = _Blueprint(structure_id, "ruined_portal")
    portal_x = origin[0] + center_x
    portal_z = origin[1] + center_z
    blueprint.structure["origin"] = [portal_x, base_y, portal_z]
    blueprint.structure["region"] = [region_x, region_z]
    blueprint.structure["decorative"] = True

    for dx in (-1, 0, 1):
        for dz in (-1, 0):
            blueprint.put((portal_x + dx, base_y, portal_z + dz), "netherrack")
    for dx in (-1, 1):
        blueprint.put((portal_x + dx, base_y + 1, portal_z - 1), "netherrack")
    for y in range(base_y + 1, base_y + 5):
        blueprint.put((portal_x, y, portal_z), "air")

    frame = [(portal_x, base_y, portal_z)]
    for dx in (-1, 1):
        frame.extend(
            (portal_x + dx, y, portal_z)
            for y in range(base_y + 1, base_y + 5)
        )
    frame.extend(
        (portal_x + dx, base_y + 5, portal_z) for dx in (-1, 0, 1)
    )
    retained = []
    for position in frame:
        if coordinate_seed(seed, *position, 0x0B51) % 100 >= 22:
            retained.append(position)
    if len(retained) < 6:
        retained = frame[:6]
    for position in retained:
        blueprint.put(position, "obsidian")

    chest_id = f"{structure_id}:chest:0"
    blueprint.chest(
        seed,
        chest_id,
        (portal_x, base_y + 1, portal_z - 1),
        "ruined_portal",
    )
    return blueprint.finish()


def decorate_chunk(seed, origin, volume, palette, min_y, chunk_size):
    """Stamp structures into one post-terrain chunk and return JSON metadata.

    Call this exactly once after all terrain/cave writes for each generated
    chunk.  Decorating before a later terrain refill would, as with any voxel
    decorator, allow that refill to undo deliberately carved air.
    """
    if not isinstance(volume, np.ndarray) or volume.dtype != np.uint8 or volume.ndim != 3:
        raise TypeError("volume must be a three-dimensional numpy.uint8 array")
    if len(chunk_size) == 2:
        chunk_size = (int(chunk_size[0]), int(chunk_size[1]))
    elif len(chunk_size) == 3:
        chunk_size = (int(chunk_size[0]), int(chunk_size[2]))
    else:
        raise ValueError("chunk_size must be (x, z) or (x, height, z)")
    if chunk_size[0] <= 0 or chunk_size[1] <= 0:
        raise ValueError("chunk dimensions must be positive")
    if volume.shape[1:] != chunk_size:
        raise ValueError(
            f"volume horizontal shape {volume.shape[1:]!r} != chunk_size {chunk_size!r}"
        )
    if len(origin) != 2:
        raise ValueError("origin must contain world x and z")
    origin = (int(origin[0]), int(origin[1]))
    min_y = int(min_y)
    palette = _Palette(palette)
    metadata = _empty_metadata()

    # Formula-based region inspection includes every anchor that can reach the
    # current bounds; it does not depend on a mutable anchor cache.
    first_region_x = (origin[0] - _DUNGEON_REACH) // REGION_SIZE
    last_region_x = (origin[0] + chunk_size[0] - 1 + _DUNGEON_REACH) // REGION_SIZE
    first_region_z = (origin[1] - _DUNGEON_REACH) // REGION_SIZE
    last_region_z = (origin[1] + chunk_size[1] - 1 + _DUNGEON_REACH) // REGION_SIZE
    regions = [
        (region_x, region_z)
        for region_x in range(first_region_x, last_region_x + 1)
        for region_z in range(first_region_z, last_region_z + 1)
    ]
    for region_x, region_z in regions:
        dungeon = _build_dungeon(seed, region_x, region_z, min_y)
        _stamp(
            dungeon, volume, origin, min_y, chunk_size, palette, metadata
        )

    # A portal's surface is sampled only in its anchor chunk.  Its compact 3x2
    # foundation is contained there, so no hidden cross-chunk height cache is
    # needed.  Dungeons provide the arbitrarily cross-chunk/carving pass.
    for region_x, region_z in regions:
        portal = _build_portal(
            seed, region_x, region_z, origin, volume, min_y, chunk_size, palette
        )
        if portal is not None:
            _stamp(
                portal, volume, origin, min_y, chunk_size, palette, metadata
            )

    for key in ("structures", "chests", "spawners", "puzzles"):
        metadata[key].sort(key=lambda descriptor: descriptor["id"])
    return metadata


def evaluate_puzzle(puzzle, lever_states=None):
    """Evaluate a generated circuit without requiring a redstone engine."""
    states = dict(puzzle.get("initial_state", {}))
    if lever_states is not None:
        states.update(lever_states)
    values = {
        lever["node"]: bool(states.get(lever["node"], False))
        for lever in puzzle["levers"]
    }
    pending = list(puzzle["gates"])
    while pending:
        progressed = False
        for gate in pending[:]:
            if not all(node in values for node in gate["inputs"]):
                continue
            inputs = [values[node] for node in gate["inputs"]]
            if gate["type"] == "logic_and":
                values[gate["id"]] = all(inputs)
            elif gate["type"] == "logic_not":
                if len(inputs) != 1:
                    raise ValueError("logic_not requires exactly one input")
                values[gate["id"]] = not inputs[0]
            else:
                raise ValueError(f"Unknown logic gate: {gate['type']!r}")
            pending.remove(gate)
            progressed = True
        if not progressed:
            raise ValueError("Puzzle contains an unresolved or cyclic logic input")
    door_input = puzzle["door"]["input"]
    lamp_input = puzzle["lamp"]["input"]
    return {
        "door": values[door_input] == puzzle["door"].get("open_when", True),
        "lamp": values[lamp_input],
        "gates": {
            gate["id"]: bool(values[gate["id"]]) for gate in puzzle["gates"]
        },
    }


def puzzle_is_solvable(puzzle):
    return bool(evaluate_puzzle(puzzle, puzzle["solution"])["door"])


__all__ = [
    "STRUCTURE_BLOCKS",
    "REGION_SIZE",
    "coordinate_seed",
    "decorate_chunk",
    "evaluate_puzzle",
    "puzzle_is_solvable",
]
