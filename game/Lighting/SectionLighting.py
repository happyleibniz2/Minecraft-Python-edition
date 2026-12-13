"""Asynchronous, iterative 16^3 sky/block voxel lighting."""

import logging
import math
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, replace

import numpy as np


SECTION_SIZE = 16
SECTION_CELLS = SECTION_SIZE ** 3
BLOCK_EMISSION = {"torch": 14, "glowstone": 15, "lamp": 15, "lava": 12}
DIRECTIONS = (
    (-1, 0, 0), (1, 0, 0), (0, -1, 0),
    (0, 1, 0), (0, 0, -1), (0, 0, 1),
)


def flat_index(x, y, z):
    return int(x) + SECTION_SIZE * (int(z) + SECTION_SIZE * int(y))


def coordinates(index):
    y, remainder = divmod(int(index), SECTION_SIZE * SECTION_SIZE)
    z, x = divmod(remainder, SECTION_SIZE)
    return x, y, z


def section_key(position):
    return tuple(math.floor((float(value) + 0.5) / SECTION_SIZE) for value in position)


@dataclass(frozen=True)
class SectionSnapshot:
    key: tuple
    revision: int
    version: int
    world_token: int
    opacity: np.ndarray
    emission: np.ndarray
    sky_exposure: np.ndarray
    sky_seeds: dict
    block_seeds: dict
    local_sky_seeds: dict = None
    local_block_seeds: dict = None


@dataclass(frozen=True)
class SectionLight:
    key: tuple
    revision: int
    version: int
    world_token: int
    sky: np.ndarray
    block: np.ndarray
    edges: dict


class SectionLightingSolver:
    """Diffuse light over a section in native array operations.

    The worker shares Python's GIL with the rendering thread. Walking every
    voxel and all six neighbors in Python can stall even unrelated GL calls.
    The arrays use the same (y, z, x) layout as flat_index().
    """

    _indices = np.arange(SECTION_CELLS).reshape((SECTION_SIZE,) * 3)
    # Corresponding source/destination face indices, in DIRECTIONS order.
    _faces = ((_indices[:, :, 0], _indices[:, :, -1]),
              (_indices[:, :, -1], _indices[:, :, 0]),
              (_indices[0], _indices[-1]), (_indices[-1], _indices[0]),
              (_indices[:, 0], _indices[:, -1]), (_indices[:, -1], _indices[:, 0]))

    @staticmethod
    def _propagate(channel, opacity, sky=False):
        if not channel.any():
            return
        light = channel.reshape((SECTION_SIZE,) * 3)
        solid = opacity.reshape(light.shape)
        if sky and np.all(solid | (light == 15)):
            return
        incoming = np.empty_like(light)
        while True:
            # Start at 1 so attenuation saturates at 0 instead of wrapping a byte.
            incoming.fill(1)
            np.maximum(incoming[:, :, 1:], light[:, :, :-1], out=incoming[:, :, 1:])
            np.maximum(incoming[:, :, :-1], light[:, :, 1:], out=incoming[:, :, :-1])
            np.maximum(incoming[:, 1:], light[:, :-1], out=incoming[:, 1:])
            np.maximum(incoming[:, :-1], light[:, 1:], out=incoming[:, :-1])
            np.maximum(incoming[1:], light[:-1], out=incoming[1:])
            np.maximum(incoming[:-1], light[1:], out=incoming[:-1])
            incoming -= 1
            if sky:
                # Direct level-15 skylight does not attenuate downwards.
                incoming[:-1][light[1:] == 15] = 15
            incoming[solid] = 0
            if not np.any(incoming > light):
                return
            np.maximum(light, incoming, out=light)

    @classmethod
    def solve(cls, snapshot):
        opacity = np.asarray(snapshot.opacity, dtype=bool).reshape(SECTION_CELLS)
        emission = np.asarray(snapshot.emission, dtype=np.uint8).reshape(SECTION_CELLS)
        exposure = np.asarray(snapshot.sky_exposure, dtype=bool).reshape(SECTION_CELLS)

        # Separate sky pass: direct-sky seeds plus incoming neighbor seeds.
        sky = np.zeros(SECTION_CELLS, dtype=np.uint8)
        direct = exposure & ~opacity
        sky[direct] = 15
        for index, level in snapshot.sky_seeds.items():
            if not opacity[index]:
                sky[index] = max(int(sky[index]), int(level))
        cls._propagate(sky, opacity, sky=True)

        # Separate block-light pass, seeded only by emission/neighbor inputs.
        block = np.zeros(SECTION_CELLS, dtype=np.uint8)
        block[:] = np.minimum(emission, 15)
        for index, level in snapshot.block_seeds.items():
            if not opacity[index]:
                block[index] = max(int(block[index]), int(level))
        cls._propagate(block, opacity, sky=False)

        edges = {}
        for direction, (source, target) in zip(DIRECTIONS, cls._faces):
            sky_face = sky[source]
            block_face = block[source]
            lit = (sky_face > 1) | (block_face > 1)
            if lit.any():
                next_sky = np.maximum(sky_face[lit], 1) - 1
                if direction[1] < 0:
                    next_sky[sky_face[lit] == 15] = 15
                next_block = np.maximum(block_face[lit], 1) - 1
                edges[direction] = dict(zip(target[lit].tolist(),
                                            zip(next_sky.tolist(), next_block.tolist())))
        sky.setflags(write=False)
        block.setflags(write=False)
        return SectionLight(
            snapshot.key, snapshot.revision, snapshot.version, snapshot.world_token,
            sky, block, edges,
        )


class VoxelLightingEngine:
    """Versioned worker jobs with main-thread-only light commits."""

    def __init__(self, snapshot_provider=None, asynchronous=True, workers=1,
                 on_commit=None, notify_unchanged=True):
        self.snapshot_provider = snapshot_provider
        self.on_commit = on_commit
        self.notify_unchanged = notify_unchanged
        self.world_token = 1
        self.next_version = 0
        self.revisions = {}
        self.latest = {}
        self.committed = {}
        self.pending = {}
        self.scheduled = set()
        self.completed = deque()
        self.incoming = {}
        self.closed = False
        self.executor = (ThreadPoolExecutor(max_workers=max(1, int(workers)),
                                            thread_name_prefix="voxel-light")
                         if asynchronous else None)
        self.submitted = 0
        self.commits = 0
        self.stale_results = 0
        self.worker_errors = 0

    def _version(self):
        self.next_version += 1
        return self.next_version

    @staticmethod
    def _readonly(array, dtype):
        value = np.array(array, dtype=dtype, copy=True).reshape(SECTION_CELLS)
        value.setflags(write=False)
        return value

    def submit_section(self, key, opacity, emission=None, sky_exposure=None,
                       revision=0, sky_seeds=None, block_seeds=None):
        if self.closed:
            return 0
        emission = np.zeros(SECTION_CELLS, dtype=np.uint8) if emission is None else emission
        sky_exposure = (np.zeros(SECTION_CELLS, dtype=bool) if sky_exposure is None
                        else sky_exposure)
        key = tuple(key)
        # A new section can appear after its neighbor already committed. Also
        # retain border light on re-snapshot even if no neighbor changes again.
        for dx, dy, dz in DIRECTIONS:
            neighbor = self.committed.get((key[0] - dx, key[1] - dy, key[2] - dz))
            if neighbor is not None and (dx, dy, dz) in neighbor.edges:
                self.incoming[key, (dx, dy, dz)] = neighbor.edges[dx, dy, dz]
        opacity = self._readonly(opacity, bool)
        emission = self._readonly(emission, np.uint8)
        sky_exposure = self._readonly(sky_exposure, bool)
        local_sky = dict(sky_seeds) if sky_seeds else None
        local_block = dict(block_seeds) if block_seeds else None
        incoming_sky, incoming_block = self._merge_incoming(key, opacity, sky_exposure, emission,
                                                            local_sky, local_block)
        snapshot = SectionSnapshot(
            tuple(key), int(revision), self._version(), self.world_token,
            opacity, emission, sky_exposure, incoming_sky, incoming_block, local_sky, local_block,
        )
        self.latest[tuple(key)] = snapshot
        self._request(tuple(key))
        return snapshot.version

    def invalidate_section(self, key, revision=None):
        if self.closed or self.snapshot_provider is None:
            return 0
        key = tuple(key)
        if revision is None:
            revision = self.revisions.get(key, 0) + 1
        self.revisions[key] = max(self.revisions.get(key, 0), int(revision))
        raw = self.snapshot_provider(key, self.revisions[key])
        if raw is None:
            return 0
        return self.submit_section(
            key, raw["opacity"], raw.get("emission"), raw.get("sky_exposure"),
            self.revisions[key], raw.get("sky_seeds"), raw.get("block_seeds"),
        )

    def invalidate_position(self, position):
        key = section_key(position)
        keys = {key}
        local = [int(math.floor(float(position[index]) + 0.5)) - key[index] * SECTION_SIZE
                 for index in range(3)]
        for axis in range(3):
            if local[axis] == 0 or local[axis] == SECTION_SIZE - 1:
                for direction in DIRECTIONS:
                    if direction[axis] and ((local[axis] == 0 and direction[axis] < 0)
                                            or (local[axis] == SECTION_SIZE - 1 and direction[axis] > 0)):
                        keys.add(tuple(key[index] + direction[index] for index in range(3)))
        versions = [self.invalidate_section(current) for current in sorted(keys)]
        return max(versions, default=0)

    def _request(self, key):
        self.scheduled.add(key)
        self._pump(key)

    def _pump(self, key):
        if self.closed or key in self.pending or key not in self.scheduled:
            return
        self.scheduled.discard(key)
        snapshot = self.latest.get(key)
        if snapshot is None:
            return
        self.submitted += 1
        if self.executor is None:
            try:
                self.completed.append(SectionLightingSolver.solve(snapshot))
            except Exception:
                self.worker_errors += 1
                logging.exception("Synchronous lighting failed for %s", key)
        else:
            self.pending[key] = self.executor.submit(SectionLightingSolver.solve, snapshot)

    def _harvest(self):
        for key, future in list(self.pending.items()):
            if not future.done():
                continue
            self.pending.pop(key, None)
            try:
                self.completed.append(future.result())
            except Exception:
                self.worker_errors += 1
                logging.exception("Asynchronous lighting failed for %s", key)
            if key in self.latest:
                self._pump(key)

    def _merge_incoming(self, key, opacity, exposure, emission, local_sky, local_block):
        # A border lighting an already sunlit or solid voxel doesn't change
        # the solve. Keep the unfiltered border for future block/roof edits.
        sky_seeds = dict(local_sky or {})
        block_seeds = dict(local_block or {})
        for direction in DIRECTIONS:
            values = self.incoming.get((key, direction), {})
            for index, (sky, block) in values.items():
                if opacity[index]:
                    continue
                if sky and not exposure[index] and sky > sky_seeds.get(index, 0):
                    sky_seeds[index] = sky
                if block and block > emission[index] and block > block_seeds.get(index, 0):
                    block_seeds[index] = block
        return sky_seeds, block_seeds

    def _propagate_edges(self, result):
        for direction, values in result.edges.items():
            target = tuple(result.key[index] + direction[index] for index in range(3))
            if target not in self.latest:
                continue
            if self.incoming.get((target, direction)) == values:
                continue
            self.incoming[(target, direction)] = values
            self._refresh_neighbor(target)
        # Empty edge dictionaries also remove stale light from a neighbor.
        for direction in DIRECTIONS:
            if direction in result.edges:
                continue
            target = tuple(result.key[index] + direction[index] for index in range(3))
            if target not in self.latest:
                continue
            if self.incoming.pop((target, direction), None) is not None:
                self._refresh_neighbor(target)

    def _refresh_neighbor(self, key):
        snapshot = self.latest[key]
        sky_seeds, block_seeds = self._merge_incoming(
            key, snapshot.opacity, snapshot.sky_exposure, snapshot.emission,
            snapshot.local_sky_seeds, snapshot.local_block_seeds,
        )
        if snapshot.sky_seeds == sky_seeds and snapshot.block_seeds == block_seeds:
            return
        updated = replace(
            snapshot, version=self._version(), sky_seeds=sky_seeds,
            block_seeds=block_seeds,
        )
        self.latest[key] = updated
        self._request(key)

    def poll(self, max_commits=8):
        """Commit completed results on the caller's (render/main) thread."""
        self._harvest()
        committed = 0
        while self.completed and committed < max_commits:
            result = self.completed.popleft()
            latest = self.latest.get(result.key)
            if (result.world_token != self.world_token or latest is None
                    or latest.version != result.version):
                self.stale_results += 1
                self._pump(result.key)
                continue
            previous = self.committed.get(result.key)
            self.committed[result.key] = result
            self.commits += 1
            committed += 1
            if self.on_commit is not None and (self.notify_unchanged or previous is None
                    or not np.array_equal(previous.sky, result.sky)
                    or not np.array_equal(previous.block, result.block)):
                try:
                    self.on_commit(result)
                except Exception:
                    logging.exception("Light commit callback failed for %s", result.key)
            self._propagate_edges(result)
        for key in list(self.scheduled):
            self._pump(key)
        return committed

    def flush(self, timeout=5.0):
        """Deterministic test/loading barrier; normal frames use ``poll``."""
        deadline = time.perf_counter() + timeout
        while ((self.pending or self.scheduled or self.completed)
               and time.perf_counter() < deadline):
            if self.pending:
                wait(list(self.pending.values()), timeout=max(0.0, deadline - time.perf_counter()))
            self.poll(max_commits=256)
        return not (self.pending or self.scheduled or self.completed)

    def sample(self, position, default_sky=15):
        x = math.floor(position[0] + 0.5)
        y = math.floor(position[1] + 0.5)
        z = math.floor(position[2] + 0.5)
        size = SECTION_SIZE
        light = self.committed.get((x // size, y // size, z // size))
        if light is None:
            return float(default_sky), 0.0
        index = x % size + size * (z % size + size * (y % size))
        return float(light.sky[index]), float(light.block[index])

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.world_token += 1
        self.latest.clear()
        self.scheduled.clear()
        self.completed.clear()
        for future in self.pending.values():
            future.cancel()
        self.pending.clear()
        if self.executor is not None:
            self.executor.shutdown(wait=False, cancel_futures=True)


__all__ = [
    "DIRECTIONS", "SECTION_CELLS", "SECTION_SIZE", "SectionLight",
    "SectionLightingSolver", "SectionSnapshot", "VoxelLightingEngine",
    "coordinates", "flat_index", "section_key",
]
