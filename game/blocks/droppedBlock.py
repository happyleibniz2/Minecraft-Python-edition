import math
from OpenGL.GL import *
import numpy as np
from functions import roundPos
from game.blocks.ItemPool import ItemEntityPool


class droppedBlock:
    BASE_VERTICES = np.array((
        ((.25, 0, 0), (0, 0, 0), (0, .25, 0), (.25, .25, 0)),
        ((0, 0, .25), (.25, 0, .25), (.25, .25, .25), (0, .25, .25)),
        ((0, 0, 0), (0, 0, .25), (0, .25, .25), (0, .25, 0)),
        ((.25, 0, .25), (.25, 0, 0), (.25, .25, 0), (.25, .25, .25)),
        ((0, 0, 0), (.25, 0, 0), (.25, .25, 0), (0, .25, 0)),
        ((0, .25, .25), (.25, .25, .25), (.25, .25, 0), (0, .25, 0)),
    ), dtype=np.float64)

    def __init__(self, gl):
        self.gl = gl
        self.pool = ItemEntityPool(capacity=512)
        self.blocks = self.pool.blocks
        self._rotated = np.zeros((6, 4, 3), dtype=np.float64)

    def addBlock(self, coords, name, dr=True, velocity=None, pickup_delay=0.0, count=1,
                 metadata=None):
        return self.pool.add(coords, name, dr, velocity, pickup_delay, count, metadata)

    def update(self, dt):
        for entry in self.pool.active():
            entry.pickup_delay = max(0.0, entry.pickup_delay - dt)
            self._update_physics(entry, dt)
            player = self.gl.player
            feet_y = player.position[1] - player.FEET_OFFSET
            pp = (player.position[0], feet_y, player.position[2])
            dx = pp[0] - entry.position[0]
            dy = pp[1] - entry.position[1]
            dz = pp[2] - entry.position[2]
            if entry.pickup_delay <= 0 and dx * dx + dy * dy + dz * dz <= 2.25 and player.hp > 0:
                leftover = player.inventory.addBlock(
                    entry.name, entry.count, metadata=entry.metadata,
                )
                if leftover < entry.count:
                    self.gl.blockSound.playPickUpSound()
                if leftover <= 0:
                    self.pool.release(entry.entity_id)
                else:
                    entry.count = leftover
                continue

            entry.rotation += dt * 0.5
            entry.bob[0] += (0.003 if entry.bob[1] == "+" else -0.003) * dt * 60
            if entry.bob[0] < -0.1:
                entry.bob[1] = "+"
            if entry.bob[0] > 0.1:
                entry.bob[1] = "-"
            if entry.position[1] < -90:
                self.pool.release(entry.entity_id)
                continue
            self._add_to_batch(entry)

    def render(self):
        for entry in self.pool.active():
            self._add_to_batch(entry)

    def _add_to_batch(self, entry):
        # Preserve the legacy homogeneous-matrix translation while computing all
        # six faces in one reusable array instead of six matrix products.
        kx = entry.position[0] - entry.spread
        ky = entry.position[1] + 0.1 + entry.bob[0]
        kz = entry.position[2] + entry.spread
        cosine = math.cos(entry.rotation)
        sine = math.sin(entry.rotation)
        base = self.BASE_VERTICES
        centred_x = base[:, :, 0] - 0.125
        centred_z = base[:, :, 2] - 0.125
        self._rotated[:, :, 0] = centred_x * cosine + centred_z * sine + kx
        self._rotated[:, :, 1] = base[:, :, 1] + ky
        self._rotated[:, :, 2] = -centred_x * sine + centred_z * cosine + kz
        vertexes = [tuple(face.reshape(-1)) for face in self._rotated]

        name = entry.name
        tex_coords = ('t2f', (0, 0, 1, 0, 1, 1, 0, 1))
        block = self.gl.block.get(name)
        if block is not None and name != "torch":
            self.gl.stuffBatch.add(4, GL_QUADS, block[4], ('v3f', vertexes[0]), tex_coords)
            if entry.render_all:
                for face, texture in zip(vertexes[1:], (block[5], block[0], block[1], block[2], block[3])):
                    self.gl.stuffBatch.add(4, GL_QUADS, texture, ('v3f', face), tex_coords)
            return
        item = self.gl.texture.get(name)
        if item is not None:
            self.gl.stuffBatch.add(4, GL_QUADS, item, ('v3f', vertexes[0]), tex_coords)

    def _update_physics(self, entry, dt):
        velocity = entry.velocity
        dt = max(0.0, float(dt))
        steps = max(1, math.ceil(dt / 0.01))
        step_dt = dt / steps
        for _ in range(steps):
            x, y, z = entry.position
            velocity[1] = max(-30.0, velocity[1] - 9.8 * step_dt)
            drag = 0.98 ** (step_dt * 20)
            velocity[0] *= drag
            velocity[2] *= drag
            nx = x + velocity[0] * step_dt
            ny = y + velocity[1] * step_dt
            nz = z + velocity[2] * step_dt
            floor = roundPos((nx, ny - 0.05, nz))
            if floor in self.gl.cubes.collidable and velocity[1] <= 0:
                ny = floor[1] + 0.51
                velocity[1] = -velocity[1] * 0.25 if abs(velocity[1]) > 0.8 else 0.0
                velocity[0] *= 0.6
                velocity[2] *= 0.6
            entry.position[:] = (nx, ny, nz)

    def clear(self):
        self.pool.clear()
