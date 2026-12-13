"""Conservative, revision-cached chunk adjacency/visibility graph."""

from collections import deque
from dataclasses import dataclass

import numpy as np


DIRECTIONS = (
    (-1, 0, 0), (1, 0, 0),
    (0, -1, 0), (0, 1, 0),
    (0, 0, -1), (0, 0, 1),
)

# Matching faces have identical row order in the render chunk's (y, z, x) arrays.
_FACE = {
    (-1, 0, 0): np.s_[:, :, 0], (1, 0, 0): np.s_[:, :, -1],
    (0, -1, 0): np.s_[0, :, :], (0, 1, 0): np.s_[-1, :, :],
    (0, 0, -1): np.s_[:, 0, :], (0, 0, 1): np.s_[:, -1, :],
}


@dataclass
class VisibilityNode:
    revision: int = -1
    dirty: bool = True
    portals: dict = None

    def __post_init__(self):
        if self.portals is None:
            self.portals = {}


class ChunkVisibilityGraph:
    """Precompute open section boundaries and traverse them from the camera.

    This is deliberately conservative: a closed portal still makes the first
    neighboring solid section visible, but traversal does not continue through
    that section. Dirty or unknown inputs disable culling rather than risking
    stale visibility.
    """

    def __init__(self):
        self.nodes = {}
        self.revision = 0
        self.portal_builds = 0
        self.queries = 0
        self.traversals = 0
        self._source_revision = None
        self._bfs_cache_key = None
        self._bfs_cache_visible = None

    @staticmethod
    def key_for_chunk(chunk):
        return chunk.cx, chunk.cy, chunk.cz

    @staticmethod
    def _open(cube):
        return cube is None or getattr(cube, "type", "solid") in ("alpha", "blend")

    @staticmethod
    def _face_positions(key, direction, size):
        cx, cy, cz = key
        dx, dy, dz = direction
        sx, sy, sz = size
        x0, y0, z0 = cx * sx, cy * sy, cz * sz
        if dx:
            x = x0 if dx < 0 else x0 + sx - 1
            for y in range(y0, y0 + sy):
                for z in range(z0, z0 + sz):
                    yield x, y, z
        elif dy:
            y = y0 if dy < 0 else y0 + sy - 1
            for x in range(x0, x0 + sx):
                for z in range(z0, z0 + sz):
                    yield x, y, z
        else:
            z = z0 if dz < 0 else z0 + sz - 1
            for x in range(x0, x0 + sx):
                for y in range(y0, y0 + sy):
                    yield x, y, z

    def sync(self, chunks, size):
        chunks = {self.key_for_chunk(chunk): chunk for chunk in chunks}
        stale = set(self.nodes) - set(chunks)
        invalidated = set()

        def invalidate_with_neighbors(key):
            invalidated.add(key)
            for direction in DIRECTIONS:
                invalidated.add(tuple(key[index] + direction[index] for index in range(3)))

        for key in stale:
            self.nodes.pop(key, None)
            invalidate_with_neighbors(key)
        for key, chunk in chunks.items():
            node = self.nodes.get(key)
            revision = int(getattr(chunk, "revision", 0))
            dirty = bool(getattr(chunk, "dirty", True))
            if node is None:
                node = self.nodes[key] = VisibilityNode()
            if node.revision != revision or node.dirty != dirty:
                node.revision = revision
                node.dirty = dirty
                invalidate_with_neighbors(key)
        if invalidated or stale:
            self.revision += 1
            for key in invalidated & set(chunks):
                # Both sides of an edited boundary must be recomputed.  Clear
                # old portals first so an open face that becomes solid cannot
                # leave a stale connection through the world.
                self.nodes[key].portals = {}
                self._build_portals(key, chunks, size)
        return self

    def _build_portals(self, key, chunks, size):
        node = self.nodes[key]
        chunk = chunks[key]
        for direction in DIRECTIONS:
            neighbor_key = tuple(key[index] + direction[index] for index in range(3))
            neighbor = chunks.get(neighbor_key)
            if neighbor is None:
                continue
            if node.dirty or getattr(neighbor, "dirty", True):
                node.portals[direction] = neighbor_key
                continue
            if hasattr(chunk, 'opaque') and hasattr(neighbor, 'opaque'):
                dx, dy, dz = direction
                closed = chunk.opaque[_FACE[direction]] | neighbor.opaque[_FACE[-dx, -dy, -dz]]
                if not closed.all():
                    node.portals[direction] = neighbor_key
                continue
            for position in self._face_positions(key, direction, size):
                adjacent = tuple(position[index] + direction[index] for index in range(3))
                if (self._open(chunk.cubes.get(position))
                        and self._open(neighbor.cubes.get(adjacent))):
                    node.portals[direction] = neighbor_key
                    break
        self.portal_builds += 1

    @staticmethod
    def camera_key(position, size):
        import math
        return tuple(
            math.floor((float(position[index]) + 0.5) / size[index])
            for index in range(3)
        )

    def visible_keys(self, camera_position, candidates, chunks, size, revision=None):
        """Return a conservative visible key set, or ``None`` to fail visible.

        ``revision`` is the owning CubeHandler's mesh revision. Supplying it
        avoids rescanning every historical chunk when nothing changed. The BFS
        itself is cached by camera section and graph revision; camera rotation
        only changes the candidate filter, not portal connectivity.
        """
        if revision is None:
            previous_graph_revision = self.revision
            self.sync(chunks, size)
            if self.revision != previous_graph_revision:
                self._bfs_cache_key = None
                self._bfs_cache_visible = None
        elif revision != self._source_revision:
            self.sync(chunks, size)
            self._source_revision = revision
            self._bfs_cache_key = None
            self._bfs_cache_visible = None
        self.queries += 1
        start = self.camera_key(camera_position, size)
        if start not in self.nodes:
            return None
        cache_key = (start, self.revision)
        if cache_key != self._bfs_cache_key:
            self.traversals += 1
            visible = {start}
            queued = {start}
            queue = deque((start,))
            while queue:
                key = queue.popleft()
                node = self.nodes[key]
                for direction in DIRECTIONS:
                    neighbor = tuple(key[index] + direction[index] for index in range(3))
                    if neighbor not in self.nodes:
                        continue
                    # The first solid surface is visible even through a closed portal.
                    visible.add(neighbor)
                    if node.portals.get(direction) == neighbor and neighbor not in queued:
                        queued.add(neighbor)
                        queue.append(neighbor)
            self._bfs_cache_key = cache_key
            self._bfs_cache_visible = frozenset(visible)
        visible = self._bfs_cache_visible
        result = set()
        for chunk in candidates:
            key = self.key_for_chunk(chunk)
            if key not in self.nodes or key in visible or getattr(chunk, "dirty", True):
                result.add(key)
        return result


__all__ = ["ChunkVisibilityGraph", "DIRECTIONS", "VisibilityNode"]
