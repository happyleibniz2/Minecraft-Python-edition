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
    """Queue-based diffuse propagation; no recursive flood fill is used."""

    @staticmethod
    def _propagate(channel, opacity, sky=False):
        queue = deque(np.nonzero(channel)[0].tolist())
        while queue:
            index = queue.popleft()
            level = int(channel[index])
            if level <= 0:
                continue
            x, y, z = coordinates(index)
            for dx, dy, dz in DIRECTIONS:
                nx, ny, nz = x + dx, y + dy, z + dz
                if not (0 <= nx < SECTION_SIZE and 0 <= ny < SECTION_SIZE
                        and 0 <= nz < SECTION_SIZE):
                    continue
                neighbor = flat_index(nx, ny, nz)
                if opacity[neighbor]:
                    continue
                next_level = (level if sky and dy < 0 and level == 15 else level - 1)
                if next_level > channel[neighbor]:
                    channel[neighbor] = next_level
                    queue.append(neighbor)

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
        for direction in DIRECTIONS:
            dx, dy, dz = direction
            outgoing = {}
            for index in range(SECTION_CELLS):
                x, y, z = coordinates(index)
                nx, ny, nz = x + dx, y + dy, z + dz
                if (0 <= nx < SECTION_SIZE and 0 <= ny < SECTION_SIZE
                        and 0 <= nz < SECTION_SIZE):
                    continue
                sky_level = int(sky[index])
                block_level = int(block[index])
                next_sky = sky_level if dy < 0 and sky_level == 15 else sky_level - 1
                next_block = block_level - 1
                if next_sky <= 0 and next_block <= 0:
                    continue
                neighbor = flat_index(nx % SECTION_SIZE, ny % SECTION_SIZE,
                                      nz % SECTION_SIZE)
                outgoing[neighbor] = (max(0, next_sky), max(0, next_block))
            if outgoing:
                edges[direction] = outgoing
        sky.setflags(write=False)
        block.setflags(write=False)
        return SectionLight(
            snapshot.key, snapshot.revision, snapshot.version, snapshot.world_token,
            sky, block, edges,
        )


class VoxelLightingEngine:
    """Versioned worker jobs with main-thread-only light commits."""

    def __init__(self, snapshot_provider=None, asynchronous=True, workers=1,
                 on_commit=None):
        self.snapshot_provider = snapshot_provider
        self.on_commit = on_commit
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
        snapshot = SectionSnapshot(
            tuple(key), int(revision), self._version(), self.world_token,
            self._readonly(opacity, bool), self._readonly(emission, np.uint8),
            self._readonly(sky_exposure, bool), dict(sky_seeds or {}),
            dict(block_seeds or {}),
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

    def _merge_incoming(self, key):
        sky_seeds = {}
        block_seeds = {}
        for direction in DIRECTIONS:
            values = self.incoming.get((key, direction), {})
            for index, (sky, block) in values.items():
                sky_seeds[index] = max(sky_seeds.get(index, 0), sky)
                block_seeds[index] = max(block_seeds.get(index, 0), block)
        return sky_seeds, block_seeds

    def _propagate_edges(self, result):
        for direction, values in result.edges.items():
            target = tuple(result.key[index] + direction[index] for index in range(3))
            if target not in self.latest:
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
        sky_seeds, block_seeds = self._merge_incoming(key)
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
            self.committed[result.key] = result
            self.commits += 1
            committed += 1
            if self.on_commit is not None:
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
        key = section_key(position)
        light = self.committed.get(key)
        if light is None:
            return float(default_sky), 0.0
        local = [int(math.floor(float(position[index]) + 0.5)) - key[index] * SECTION_SIZE
                 for index in range(3)]
        index = flat_index(*local)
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
