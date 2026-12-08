"""Scene-independent authoritative world and replication data structures."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from threading import RLock
from typing import Iterable, Mapping

from .protocol import validate_block_name

BlockPosition = tuple[int, int, int]
ChunkPosition = tuple[int, int, int]


@dataclass(frozen=True)
class WorldBounds:
    """Integer block bounds; ``maximum`` is exclusive."""

    minimum: BlockPosition
    maximum: BlockPosition

    def __post_init__(self) -> None:
        if len(self.minimum) != 3 or len(self.maximum) != 3:
            raise ValueError("world bounds must be three-dimensional")
        if any(isinstance(value, bool) or not isinstance(value, int) for value in self.minimum + self.maximum):
            raise ValueError("world bounds must contain integers")
        if any(high <= low for low, high in zip(self.minimum, self.maximum)):
            raise ValueError("world maximum must be greater than minimum")

    def contains(self, position: Iterable[int]) -> bool:
        coordinates = tuple(position)
        return len(coordinates) == 3 and all(
            low <= coordinate < high
            for coordinate, low, high in zip(coordinates, self.minimum, self.maximum)
        )

    def contains_player(self, position: tuple[float, float, float], half_width: float, height: float) -> bool:
        x, y, z = position
        epsilon = 1e-7
        return (
            self.minimum[0] - epsilon <= x - half_width
            and x + half_width <= self.maximum[0] + epsilon
            and self.minimum[1] - epsilon <= y
            and y + height <= self.maximum[1] + epsilon
            and self.minimum[2] - epsilon <= z - half_width
            and z + half_width <= self.maximum[2] + epsilon
        )


class WorldAdapter(ABC):
    """Minimal adapter contract between multiplayer and any scene/world engine.

    Implementations must be safe to call from the server tick and network
    threads.  Multiplayer code only calls these methods with server-selected
    block names.  Client-supplied inventory or block identifiers never reach
    this interface.
    """

    bounds: WorldBounds
    spawn: tuple[float, float, float]

    @abstractmethod
    def get_block(self, position: BlockPosition) -> str:
        """Return the internal block identifier at an in-bounds position."""

    @abstractmethod
    def set_block(self, position: BlockPosition, block: str) -> None:
        """Set an in-bounds block using a trusted server-side identifier."""

    def is_solid(self, block: str) -> bool:
        return block not in {"air", "water"}

    def is_replaceable(self, block: str) -> bool:
        return block in {"air", "water"}

    def is_breakable(self, block: str) -> bool:
        return block not in {"bedrock", "minecraft:bedrock"}


class MemoryWorld(WorldAdapter):
    """Small thread-safe flat world useful for tests and standalone servers."""

    def __init__(
        self,
        bounds: WorldBounds | None = None,
        spawn: tuple[float, float, float] | None = None,
        blocks: Mapping[BlockPosition, str] | None = None,
        ground: bool = True,
    ) -> None:
        self.bounds = bounds or WorldBounds((-32, 0, -32), (32, 32, 32))
        self.spawn = spawn or (
            (self.bounds.minimum[0] + self.bounds.maximum[0]) / 2,
            float(self.bounds.minimum[1] + 1),
            (self.bounds.minimum[2] + self.bounds.maximum[2]) / 2,
        )
        self._lock = RLock()
        self._blocks: dict[BlockPosition, str] = {}
        if ground:
            y = self.bounds.minimum[1]
            for x in range(self.bounds.minimum[0], self.bounds.maximum[0]):
                for z in range(self.bounds.minimum[2], self.bounds.maximum[2]):
                    self._blocks[(x, y, z)] = "bedrock"
        for position, block in (blocks or {}).items():
            self.set_block(tuple(position), block)
        if not self.bounds.contains(tuple(math.floor(value) for value in self.spawn)):
            raise ValueError("spawn must be inside world bounds")

    def get_block(self, position: BlockPosition) -> str:
        coordinates = tuple(position)
        if not self.bounds.contains(coordinates):
            raise ValueError(f"block position out of bounds: {coordinates}")
        with self._lock:
            return self._blocks.get(coordinates, "air")

    def set_block(self, position: BlockPosition, block: str) -> None:
        coordinates = tuple(position)
        if not self.bounds.contains(coordinates):
            raise ValueError(f"block position out of bounds: {coordinates}")
        validate_block_name(block)
        with self._lock:
            if block == "air":
                self._blocks.pop(coordinates, None)
            else:
                self._blocks[coordinates] = block

    def copy_blocks(self) -> dict[BlockPosition, str]:
        with self._lock:
            return dict(self._blocks)


@dataclass(frozen=True)
class ChunkSnapshot:
    chunk: ChunkPosition
    revision: int
    world_revision: int
    size: int
    palette: tuple[str, ...]
    runs: tuple[tuple[int, int], ...]

    def as_message(self) -> dict[str, object]:
        return {
            "type": "chunk_snapshot",
            "chunk": list(self.chunk),
            "revision": self.revision,
            "world_revision": self.world_revision,
            "size": self.size,
            "palette": list(self.palette),
            "runs": [list(run) for run in self.runs],
        }

    def decode_blocks(self) -> list[str]:
        blocks: list[str] = []
        for palette_index, count in self.runs:
            blocks.extend([self.palette[palette_index]] * count)
        if len(blocks) != self.size**3:
            raise ValueError("corrupt chunk snapshot")
        return blocks


@dataclass(frozen=True)
class BlockChange:
    position: BlockPosition
    block: str
    revision: int
    chunk: ChunkPosition
    chunk_revision: int

    def as_message(self) -> dict[str, object]:
        return {
            "type": "block_delta",
            "position": list(self.position),
            "block": self.block,
            "revision": self.revision,
            "chunk": list(self.chunk),
            "chunk_revision": self.chunk_revision,
        }


def chunk_for_block(position: Iterable[int], chunk_size: int) -> ChunkPosition:
    coordinates = tuple(position)
    return tuple(coordinate // chunk_size for coordinate in coordinates)  # type: ignore[return-value]


def block_index(position: Iterable[int], chunk: ChunkPosition, chunk_size: int) -> int:
    """Return an index in x-fastest, then z, then y chunk order."""
    x, y, z = tuple(position)
    local_x = x - chunk[0] * chunk_size
    local_y = y - chunk[1] * chunk_size
    local_z = z - chunk[2] * chunk_size
    if not all(0 <= value < chunk_size for value in (local_x, local_y, local_z)):
        raise ValueError("block is not in the supplied chunk")
    return local_x + chunk_size * (local_z + chunk_size * local_y)


def position_for_index(index: int, chunk: ChunkPosition, chunk_size: int) -> BlockPosition:
    if not 0 <= index < chunk_size**3:
        raise ValueError("chunk block index is out of range")
    local_x = index % chunk_size
    local_z = (index // chunk_size) % chunk_size
    local_y = index // (chunk_size * chunk_size)
    return (
        chunk[0] * chunk_size + local_x,
        chunk[1] * chunk_size + local_y,
        chunk[2] * chunk_size + local_z,
    )


class AuthoritativeWorld:
    """Revisioned world wrapper owned by the server, never by a client."""

    def __init__(self, adapter: WorldAdapter, chunk_size: int = 16) -> None:
        if not 1 <= chunk_size <= 32:
            raise ValueError("chunk size must be between 1 and 32")
        self.adapter = adapter
        self.chunk_size = chunk_size
        self._lock = RLock()
        self._revision = 0
        self._chunk_revisions: dict[ChunkPosition, int] = {}

    @property
    def bounds(self) -> WorldBounds:
        return self.adapter.bounds

    @property
    def spawn(self) -> tuple[float, float, float]:
        return self.adapter.spawn

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def get_block(self, position: BlockPosition) -> str:
        with self._lock:
            return self.adapter.get_block(position)

    def snapshot(self, chunk: ChunkPosition) -> ChunkSnapshot:
        with self._lock:
            palette: list[str] = []
            palette_indices: dict[str, int] = {}
            runs: list[tuple[int, int]] = []
            previous_index = -1
            for index in range(self.chunk_size**3):
                position = position_for_index(index, chunk, self.chunk_size)
                if self.bounds.contains(position):
                    block = self.adapter.get_block(position)
                else:
                    # Out-of-bounds cells are immutable from the protocol's
                    # perspective and are represented as bedrock in snapshots.
                    block = "bedrock"
                validate_block_name(block)
                palette_index = palette_indices.get(block)
                if palette_index is None:
                    palette_index = len(palette)
                    palette_indices[block] = palette_index
                    palette.append(block)
                if palette_index == previous_index and runs:
                    run_index, count = runs[-1]
                    runs[-1] = (run_index, count + 1)
                else:
                    runs.append((palette_index, 1))
                previous_index = palette_index
            return ChunkSnapshot(
                chunk=chunk,
                revision=self._chunk_revisions.get(chunk, 0),
                world_revision=self._revision,
                size=self.chunk_size,
                palette=tuple(palette),
                runs=tuple(runs),
            )

    def set_block(self, position: BlockPosition, block: str) -> BlockChange | None:
        """Apply a trusted server mutation and return its replication delta."""
        validate_block_name(block)
        with self._lock:
            if not self.bounds.contains(position):
                raise ValueError("cannot mutate an out-of-bounds block")
            if self.adapter.get_block(position) == block:
                return None
            self.adapter.set_block(position, block)
            self._revision += 1
            chunk = chunk_for_block(position, self.chunk_size)
            chunk_revision = self._chunk_revisions.get(chunk, 0) + 1
            self._chunk_revisions[chunk] = chunk_revision
            return BlockChange(position, block, self._revision, chunk, chunk_revision)

    def initial_chunks(self, radius: int = 0) -> tuple[ChunkPosition, ...]:
        """Return chunks around spawn, clipped to the world's chunk extent."""
        if not 0 <= radius <= 4:
            raise ValueError("initial chunk radius must be between 0 and 4")
        size = self.chunk_size
        spawn_chunk = chunk_for_block(tuple(math.floor(value) for value in self.spawn), size)
        minimum_chunk = tuple(value // size for value in self.bounds.minimum)
        # maximum is exclusive; its final block determines the final chunk.
        maximum_chunk = tuple((value - 1) // size for value in self.bounds.maximum)
        chunks: list[ChunkPosition] = []
        for cx in range(spawn_chunk[0] - radius, spawn_chunk[0] + radius + 1):
            for cy in range(spawn_chunk[1] - radius, spawn_chunk[1] + radius + 1):
                for cz in range(spawn_chunk[2] - radius, spawn_chunk[2] + radius + 1):
                    chunk = (cx, cy, cz)
                    if all(
                        minimum_chunk[axis] <= chunk[axis] <= maximum_chunk[axis]
                        for axis in range(3)
                    ):
                        chunks.append(chunk)
        return tuple(chunks)
