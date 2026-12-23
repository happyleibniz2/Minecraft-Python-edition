"""Ambient biome particles: fireflies, falling leaves and dust motes.

A lightweight atmosphere layer that complements the weather system.  The mix
is chosen from the local biome and the time of day:

* **fireflies** drift and blink at night over grassy biomes,
* **falling leaves** drift down through forest and taiga canopy by day,
* **dust motes** hang in the air everywhere, subtly.

Like precipitation, particles live in a CPU pool around the player and are
drawn as coloured billboards through the shared ``stuffBatch``; the quality
setting scales how many are alive.  ``update`` is pure Python (headless safe)
and ``render`` early-outs when the effect is off or no batch exists.
"""

import math
import random

import settings

# Fireflies need some darkness; leaves want a canopy biome.
NIGHT_BRIGHTNESS = 0.42
LEAF_BIOMES = frozenset({"forest", "taiga", "big_mountains"})
FIREFLY_BIOMES = frozenset({"forest", "plains", "taiga"})
DESIERT_BIOMES = frozenset({"desert", "ocean"})

RADIUS = 13
TOP = 9
BOTTOM = 4
POOL = 220
RENDER_DISTANCE = 34.0

FIREFLY_COLOR = (0.75, 1.0, 0.45)
LEAF_COLORS = ((0.55, 0.42, 0.20), (0.62, 0.50, 0.24), (0.40, 0.52, 0.26))
DUST_COLOR = (0.85, 0.85, 0.82)


class AmbientParticles:
    def __init__(self, gl=None, rng=None):
        self.gl = gl
        self._rng = rng or random.Random()
        # Each particle: [x, y, z, vx, vy, vz, life, max_life, kind, phase]
        self.particles = []
        self._time = 0.0

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _strength():
        return settings.effect_strength(settings.FX_AMBIENT_PARTICLES,
                                        0.34, 0.67, 1.0)

    def _local_biome(self, scene):
        world = getattr(scene, "worldGen", None)
        player = getattr(scene, "player", None)
        sampler = getattr(world, "sample_biome", None)
        position = getattr(player, "position", None)
        if not callable(sampler) or position is None:
            return None
        try:
            return sampler(int(round(position[0])), int(round(position[2])))
        except Exception:
            return None

    def _night(self, scene):
        cycle = getattr(scene, "dayNight", None)
        brightness = getattr(cycle, "sky_brightness", 1.0) if cycle else 1.0
        try:
            return float(brightness) < NIGHT_BRIGHTNESS
        except (TypeError, ValueError):
            return False

    def _choose_kind(self, biome, night):
        if night and (biome is None or biome in FIREFLY_BIOMES) \
                and biome not in DESIERT_BIOMES:
            return "firefly"
        if biome in LEAF_BIOMES:
            return "leaf"
        if biome in DESIERT_BIOMES and not night:
            return "dust"
        return "dust"

    def _target_count(self):
        return int(POOL * self._strength())

    def _spawn(self, kind, px, py, pz):
        rng = self._rng
        if kind == "firefly":
            x = px + rng.uniform(-RADIUS, RADIUS)
            y = py + rng.uniform(-2, TOP)
            z = pz + rng.uniform(-RADIUS, RADIUS)
            life = rng.uniform(6.0, 14.0)
            return [x, y, z, rng.uniform(-0.25, 0.25), rng.uniform(-0.12, 0.2),
                    rng.uniform(-0.25, 0.25), life, life, "firefly",
                    rng.uniform(0, math.tau)]
        if kind == "leaf":
            x = px + rng.uniform(-RADIUS, RADIUS)
            y = py + rng.uniform(2, TOP + 3)
            z = pz + rng.uniform(-RADIUS, RADIUS)
            life = rng.uniform(6.0, 11.0)
            return [x, y, z, rng.uniform(-0.2, 0.2), rng.uniform(-0.9, -0.45),
                    rng.uniform(-0.2, 0.2), life, life, "leaf",
                    rng.uniform(0, math.tau)]
        # dust
        x = px + rng.uniform(-RADIUS, RADIUS)
        y = py + rng.uniform(-3, TOP)
        z = pz + rng.uniform(-RADIUS, RADIUS)
        life = rng.uniform(4.0, 9.0)
        return [x, y, z, rng.uniform(-0.06, 0.06), rng.uniform(-0.03, 0.05),
                rng.uniform(-0.06, 0.06), life, life, "dust",
                rng.uniform(0, math.tau)]

    # ----------------------------------------------------------- simulation
    def update(self, dt, scene=None):
        dt = max(0.0, float(dt))
        self._time += dt
        strength = self._strength()
        if strength <= 0.0:
            if self.particles:
                self.particles.clear()
            return
        scene = scene if scene is not None else self.gl
        player = getattr(scene, "player", None)
        position = getattr(player, "position", None)
        if position is None:
            return
        px, py, pz = position
        biome = self._local_biome(scene)
        night = self._night(scene)
        kind = self._choose_kind(biome, night)

        # Maintain the target population, respawning out-of-range/dead ones.
        target = self._target_count()
        while len(self.particles) < target:
            self.particles.append(self._spawn(kind, px, py, pz))
        if len(self.particles) > target:
            del self.particles[target:]

        limit = RADIUS + 4
        for particle in self.particles:
            particle[6] -= dt
            x, y, z = particle[0], particle[1], particle[2]
            pkind = particle[8]
            if pkind == "firefly":
                # gentle wander + blink handled at render via phase
                particle[3] += self._rng.uniform(-0.4, 0.4) * dt
                particle[5] += self._rng.uniform(-0.4, 0.4) * dt
                particle[3] = max(-0.5, min(0.5, particle[3]))
                particle[5] = max(-0.5, min(0.5, particle[5]))
                x += particle[3] * dt
                y += particle[4] * dt + math.sin(self._time * 1.5 + particle[9]) * 0.15 * dt
                z += particle[5] * dt
            elif pkind == "leaf":
                x += (particle[3] + math.sin(self._time * 1.2 + particle[9]) * 0.5) * dt
                y += particle[4] * dt
                z += (particle[5] + math.cos(self._time * 1.0 + particle[9]) * 0.5) * dt
            else:  # dust
                x += particle[3] * dt
                y += particle[4] * dt
                z += particle[5] * dt
            particle[0], particle[1], particle[2] = x, y, z
            expired = particle[6] <= 0
            out_of_range = (abs(x - px) > limit or abs(z - pz) > limit
                            or y > py + TOP + 6 or y < py - BOTTOM - 4)
            if expired or out_of_range:
                particle[:] = self._spawn(kind, px, py, pz)

    # ----------------------------------------------------------------- draw
    def _texture(self, scene):
        return getattr(getattr(scene, "particles", None), "texture", None)

    def render(self, scene=None):
        if self._strength() <= 0.0 or not self.particles:
            return
        scene = scene if scene is not None else self.gl
        batch = getattr(scene, "stuffBatch", None)
        player = getattr(scene, "player", None)
        position = getattr(player, "position", None)
        if batch is None or position is None:
            return
        texture = self._texture(scene)
        if texture is None:
            return
        from OpenGL.GL import GL_QUADS

        px, py, pz = position
        yaw = math.radians(player.rotation[1])
        pitch = math.radians(player.rotation[0])
        right = (math.cos(yaw), 0.0, math.sin(yaw))
        up = (-math.sin(yaw) * math.sin(pitch), math.cos(pitch),
              math.cos(yaw) * math.sin(pitch))
        limit = RENDER_DISTANCE * RENDER_DISTANCE
        vertices = []
        colors = []
        for particle in self.particles:
            x, y, z = particle[0], particle[1], particle[2]
            dx, dy, dz = x - px, y - py, z - pz
            if dx * dx + dy * dy + dz * dz > limit:
                continue
            kind = particle[8]
            life_ratio = particle[6] / max(0.001, particle[7])
            fade = min(1.0, life_ratio * 4.0) * min(1.0, (1.0 - life_ratio) * 6.0 + 0.2)
            if kind == "firefly":
                blink = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(self._time * 3.0 + particle[9]))
                size = 0.10
                color = (FIREFLY_COLOR[0], FIREFLY_COLOR[1], FIREFLY_COLOR[2],
                         min(1.0, blink * fade))
            elif kind == "leaf":
                size = 0.16
                base = LEAF_COLORS[int(particle[9]) % len(LEAF_COLORS)]
                color = (base[0], base[1], base[2], min(0.95, fade))
            else:
                size = 0.05
                color = (DUST_COLOR[0], DUST_COLOR[1], DUST_COLOR[2],
                         min(0.30, fade * 0.30))
            rx, ry, rz = (component * size for component in right)
            ux, uy, uz = (component * size for component in up)
            vertices.extend((
                x - rx - ux, y - ry - uy, z - rz - uz,
                x + rx - ux, y + ry - uy, z + rz - uz,
                x + rx + ux, y + ry + uy, z + rz + uz,
                x - rx + ux, y - ry + uy, z - rz + uz,
            ))
            colors.extend(color * 4)
        if not vertices:
            return
        count = len(vertices) // 3
        batch.add(count, GL_QUADS, texture,
                  ('v3f', vertices),
                  ('t2f', (0, 0, 1, 0, 1, 1, 0, 1) * (count // 4)),
                  ('c4f', colors))

    def clear(self):
        self.particles.clear()


__all__ = ["AmbientParticles"]