"""Fixed-size object/vector pools used by hot world update paths."""

import threading
from contextlib import contextmanager
from dataclasses import dataclass


class TemporaryVectorPool:
    """Thread-local reusable list vectors with deterministic reset semantics."""

    def __init__(self, capacity=64):
        self.local = threading.local()
        self.capacity = int(capacity)

    def _storage(self):
        storage = getattr(self.local, "storage", None)
        if storage is None:
            storage = self.local.storage = {
                "vectors": [[0.0, 0.0, 0.0] for _ in range(self.capacity)],
                "free": list(range(self.capacity - 1, -1, -1)),
            }
        return storage

    @contextmanager
    def vector3(self, values=(0.0, 0.0, 0.0)):
        storage = self._storage()
        if not storage["free"]:
            # A bounded fallback prevents unbounded pool growth; nested hot paths
            # should size their pool once instead of reaching this branch.
            vector = [0.0, 0.0, 0.0]
            pooled = False
        else:
            index = storage["free"].pop()
            vector = storage["vectors"][index]
            pooled = True
        vector[0], vector[1], vector[2] = values
        try:
            yield vector
        finally:
            vector[0] = vector[1] = vector[2] = 0.0
            if pooled:
                storage["free"].append(index)


TEMPORARY_VECTORS = TemporaryVectorPool()


@dataclass
class ParticleSlot:
    active: bool = False
    position: list = None
    cube: object = None
    life: float = 0.0
    velocity: list = None
    direction: object = None
    vertical_speed: float = 0.02
    acceleration: float = 0.001
    # Optional (r, g, b) tint for soft, colourable particles.  ``None`` keeps the
    # legacy cube-texture rendering path untouched.
    color: object = None

    def __post_init__(self):
        if self.position is None:
            self.position = [0.0, 0.0, 0.0]
        if self.velocity is None:
            self.velocity = [0.0, 0.0, 0.0]

    def reset(self, position, cube, life, velocity, direction, vertical_speed,
              acceleration, color=None):
        self.active = True
        self.position[:] = position
        self.cube = cube
        self.life = float(life)
        self.velocity[:] = velocity
        self.direction = direction
        self.vertical_speed = float(vertical_speed)
        self.acceleration = float(acceleration)
        self.color = color

    def clear(self):
        self.active = False
        self.cube = None
        self.direction = None
        self.life = 0.0
        self.position[:] = (0.0, 0.0, 0.0)
        self.velocity[:] = (0.0, 0.0, 0.0)
        self.vertical_speed = 0.02
        self.acceleration = 0.001
        self.color = None


class WorldParticlePool:
    """Fixed particle objects and active-index storage; no per-frame alive list."""

    def __init__(self, capacity=512):
        self.capacity = max(1, int(capacity))
        self.slots = [ParticleSlot() for _ in range(self.capacity)]
        self.free = list(range(self.capacity - 1, -1, -1))
        self.active_indices = [0] * self.capacity
        self.active_count = 0
        self.spawns = 0
        self.releases = 0

    def __len__(self):
        return self.active_count

    def spawn(self, position, cube, life, velocity, direction,
              vertical_speed=0.02, acceleration=0.001, color=None):
        if not self.free:
            return -1
        index = self.free.pop()
        self.slots[index].reset(
            position, cube, life, velocity, direction, vertical_speed,
            acceleration, color=color,
        )
        self.active_indices[self.active_count] = index
        self.active_count += 1
        self.spawns += 1
        return index

    def release_at(self, active_position):
        index = self.active_indices[active_position]
        self.active_count -= 1
        self.active_indices[active_position] = self.active_indices[self.active_count]
        self.active_indices[self.active_count] = 0
        self.slots[index].clear()
        self.free.append(index)
        self.releases += 1
        return index

    def update(self, dt, collision=None):
        dt = max(0.0, float(dt))
        step = dt * 60.0
        active_position = 0
        while active_position < self.active_count:
            slot = self.slots[self.active_indices[active_position]]
            direction = slot.direction
            if direction == "splash":
                # Splash velocities use blocks/second and a ballistic arc. The
                # legacy block-particle directions retain their tick units.
                slot.velocity[1] -= 9.8 * dt
                for axis in range(3):
                    slot.position[axis] += slot.velocity[axis] * dt
            elif direction != "no":
                current = (slot.position[0], slot.position[1], slot.position[2])
                blocked = collision(current) if collision is not None else False
                if not blocked:
                    if direction in ("down", "up"):
                        slot.position[1] += slot.vertical_speed * step
                        slot.position[0] += slot.velocity[0] / 100 * step
                        slot.position[2] += slot.velocity[2] / 100 * step
                        slot.vertical_speed += ((-1 if direction == "down" else 1)
                                                * slot.acceleration * step)
                    elif direction in ("left", "right"):
                        slot.position[0] += slot.vertical_speed * step
                        slot.position[1] += slot.velocity[1] / 100 * step
                        slot.position[2] += slot.vertical_speed * step
                        slot.vertical_speed += ((-1 if direction == "left" else 1)
                                                * slot.acceleration * step)
            else:
                slot.position[0] += slot.velocity[0] / 50 * step
                slot.position[2] += slot.velocity[2] / 50 * step
            slot.life -= 0.009 * step
            if slot.life <= 0:
                self.release_at(active_position)
            else:
                active_position += 1

    def active(self):
        for index in range(self.active_count):
            yield self.slots[self.active_indices[index]]

    def clear(self):
        while self.active_count:
            self.release_at(self.active_count - 1)


__all__ = ["ParticleSlot", "TEMPORARY_VECTORS", "TemporaryVectorPool", "WorldParticlePool"]
