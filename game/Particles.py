import math
from random import choice, uniform
from OpenGL.GL import *
from functions import *
from game.pooling import WorldParticlePool
from game.texture_utils import get_mipmapped_texture


class Particles:
    MAX_PARTICLES = 512
    RENDER_DISTANCE = 48

    def __init__(self, gl):
        self.pool = WorldParticlePool(self.MAX_PARTICLES)
        # Compatibility for callers that only checked len(...)/truthiness.
        self.particles = self.pool
        self.gl = gl
        texture = get_mipmapped_texture(pyglet.image.load("particles/particle.png"))
        self.texture = pyglet.graphics.TextureGroup(texture)
        # Creating a TextureGroup does not bind its texture.  Set parameters on
        # the texture we just created, not whatever happened to be bound (or on
        # texture 0, which raises GL_INVALID_OPERATION on core contexts).
        glBindTexture(texture.target, texture.id)
        glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_NEAREST)

    def addParticle(self, p, cubeClass, direction=None, numbers=None, count=30):
        if numbers is None:
            numbers = range(-5, 5)
        count = min(int(count), self.MAX_PARTICLES - len(self.pool))
        spawned = 0
        for _index in range(max(0, count)):
            dx, dy, dz = choice(numbers), choice(numbers), choice(numbers)
            acceleration = randint(4, 8) / 1000
            slot = self.pool.spawn(
                p, cubeClass, randint(1, 4) / 10, (dx, dy, dz), direction,
                vertical_speed=0.02, acceleration=acceleration,
            )
            if slot < 0:
                break
            spawned += 1
        return spawned

    def add_splash(self, position, water_cube, speed=1.0, count=None):
        """Spawn a bounded burst of ballistic, water-tinted droplets."""
        if water_cube is None:
            return 0
        renderer = getattr(getattr(self.gl, "cubes", None), "water_renderer", None)
        multiplier = getattr(renderer, "splash_multiplier", 1.0)
        speed = max(0.2, abs(float(speed)))
        if count is None:
            count = round((10 + min(12.0, speed) * 1.5) * multiplier)
        count = min(int(count), self.MAX_PARTICLES - len(self.pool))
        spawned = 0
        for _index in range(max(0, count)):
            angle = uniform(0.0, math.tau)
            horizontal = uniform(0.35, 1.15) * min(2.0, 0.65 + speed * 0.12)
            velocity = (
                math.cos(angle) * horizontal,
                uniform(2.0, 3.8) + min(3.0, speed * 0.22),
                math.sin(angle) * horizontal,
            )
            slot = self.pool.spawn(
                position, water_cube, uniform(0.35, 0.85), velocity, "splash",
                vertical_speed=0.0, acceleration=0.0,
            )
            if slot < 0:
                break
            spawned += 1
        return spawned

    def add_spark(self, position, color, count=8, spread=0.25, life=1.0,
                  rise=0.0, drift=0.06, direction="no"):
        """Spawn a burst of soft, tinted particles for ambient/magic effects.

        ``color`` is an ``(r, g, b)`` tuple in 0..1.  ``rise`` and ``drift`` are
        velocities in the pool's tick units (a value near 0.45 moves a particle
        roughly one block over a unit lifetime), so small values give a gentle
        float.  Particles fade out as their life runs down, which suits
        sparkles, soul fire, charge wisps and similar Visuality-style effects.
        Returns the number of particles spawned.
        """
        if color is None:
            return 0
        color = (float(color[0]), float(color[1]), float(color[2]))
        count = min(int(count), self.MAX_PARTICLES - len(self.pool))
        spawned = 0
        for _index in range(max(0, count)):
            pos = (
                position[0] + uniform(-spread, spread),
                position[1] + uniform(-spread, spread) * 0.5,
                position[2] + uniform(-spread, spread),
            )
            velocity = (
                uniform(-drift, drift),
                rise + uniform(0.0, drift),
                uniform(-drift, drift),
            )
            slot = self.pool.spawn(
                pos, None, life, velocity, direction,
                vertical_speed=0.0, acceleration=0.0, color=color,
            )
            if slot < 0:
                break
            spawned += 1
        return spawned

    def add_ring(self, position, color, radius=2.0, count=16, life=1.0,
                 expand=0.5):
        """Spawn an expanding horizontal ring of tinted particles.

        Used for water-surface ripples: the ring grows outward by ``expand``
        blocks over its lifetime while fading.  Returns the particle count.
        """
        if color is None or count <= 0:
            return 0
        color = (float(color[0]), float(color[1]), float(color[2]))
        count = min(int(count), self.MAX_PARTICLES - len(self.pool))
        spawned = 0
        for index in range(max(0, count)):
            angle = math.tau * index / count
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            pos = (
                position[0] + cos_a * radius,
                position[1],
                position[2] + sin_a * radius,
            )
            # Outward drift scaled so the ring grows by ~``expand`` blocks while
            # its life runs out (life decays 0.009 per 1/60s step; the "no"
            # direction moves position by velocity / 50 per step).
            speed = expand * 0.45 / max(0.001, float(life))
            velocity = (cos_a * speed, 0.0, sin_a * speed)
            slot = self.pool.spawn(
                pos, None, life, velocity, "no",
                vertical_speed=0.0, acceleration=0.0, color=color,
            )
            if slot < 0:
                break
            spawned += 1
        return spawned

    def drawParticles(self, dt):
        if not self.pool:
            return
        yaw = math.radians(self.gl.player.rotation[1])
        pitch = math.radians(self.gl.player.rotation[0])
        right = (math.cos(yaw), 0.0, math.sin(yaw))
        up = (-math.sin(yaw) * math.sin(pitch), math.cos(pitch),
              math.cos(yaw) * math.sin(pitch))
        player = self.gl.player.position
        self.pool.update(
            dt, collision=lambda position: roundPos(position) in self.gl.cubes.cubes,
        )

        # A splash often has dozens of droplets with the same texture. Submit
        # consecutive billboards together, retaining their original alpha order.
        vertices = []
        colors = []
        texture = None
        tinted = False

        def submit():
            count = len(vertices) // 3
            attributes = [('v3f', vertices), ('t2f', (0, 0, 1, 0, 1, 1, 0, 1) * (count // 4))]
            if tinted:
                attributes.append(('c4f', colors))
            self.gl.stuffBatch.add(count, GL_QUADS, texture, *attributes)

        for particle in self.pool.active():
            x, y, z = particle.position
            dx, dy, dz = x - player[0], y - player[1], z - player[2]
            if dx * dx + dy * dy + dz * dz > self.RENDER_DISTANCE ** 2:
                continue
            is_splash = particle.direction == "splash"
            color = getattr(particle, "color", None)
            wants_tint = is_splash or color is not None
            # Coloured particles draw with the soft particle texture; legacy
            # particles keep their cube texture, so existing behaviour is
            # unchanged when no colour is set.
            group = self.texture if color is not None else particle.cube.t[4]
            if vertices and (group is not texture or wants_tint != tinted):
                submit()
                vertices, colors = [], []
            texture, tinted = group, wants_tint
            size = particle.life * (0.35 if is_splash else 1.0)
            rx, ry, rz = (component * size for component in right)
            ux, uy, uz = (component * size for component in up)
            vertices.extend((
                x - rx - ux, y - ry - uy, z - rz - uz,
                x + rx - ux, y + ry - uy, z + rz - uz,
                x + rx + ux, y + ry + uy, z + rz + uz,
                x - rx + ux, y - ry + uy, z - rz + uz,
            ))
            if wants_tint:
                alpha = min(1.0, particle.life * 2.5)
                if color is not None:
                    colors.extend((color[0], color[1], color[2], alpha) * 4)
                else:
                    colors.extend((0.48, 0.78, 1.0, alpha) * 4)
        if vertices:
            submit()

    def clear(self):
        self.pool.clear()
