"""Minecraft-like weather: clear spells, rain, snow and thunderstorms.

The day/night cycle already exposes a single ``weather_strength`` value that
the clouds, the lighting shader and the night sky use to overcast the world.
This module supplies the piece that was missing: a state machine that evolves
the weather over time, decides whether precipitation falls as rain or snow from
the local biome, renders the precipitation around the player, and flashes
lightning during thunderstorms.

Design notes
------------
* ``update`` is pure Python and runs headless; only ``render`` touches OpenGL
  and it early-outs while the sky is clear, so existing deterministic render
  fixtures (which never advance enough game time for weather to change) are
  untouched.
* ``weather_strength`` remains the single source of truth consumed by
  ``Scene.updateScene`` -> clouds/light.  This system drives it through
  ``DayNightCycle.set_weather`` and adopts a restored value via ``sync_from``
  so a world saved mid-rain keeps its intensity instead of snapping to clear.
* Precipitation particles are gated per column by ``sky_heights``: rain never
  falls indoors or underground, and the player's own column decides rain vs
  snow, matching vanilla's local-precipitation model.
"""

import math
import random

import settings

TICKS_PER_SECOND = 20.0

CLEAR = "clear"
RAIN = "rain"
SNOW = "snow"
THUNDER = "thunder"

# Biomes where precipitation falls as snow instead of rain.
COLD_BIOMES = frozenset({"taiga", "mountains", "big_mountains"})

# Weather event durations, in game ticks (20 ticks per real second).
CLEAR_MIN_TICKS = 12000.0
CLEAR_MAX_TICKS = 24000.0
WET_MIN_TICKS = 8000.0
WET_MAX_TICKS = 16000.0
# Real seconds for strength to ramp between clear and full precipitation.
RAMP_SECONDS = 8.0
THUNDER_CHANCE = 0.3

# Precipitation particle pool and volume around the player.
POOL_SIZE = 640
RADIUS = 9
TOP = 16
BOTTOM = 10
RAIN_SPEED = 13.0
SNOW_SPEED = 2.6
SNOW_DRIFT = 0.7
RENDER_DISTANCE = 40.0
RAIN_COLOR = (0.55, 0.66, 0.95)
SNOW_COLOR = (0.93, 0.95, 1.0)


class WeatherSystem:
    """Evolves weather, resolves precipitation type and renders it."""

    def __init__(self, gl=None, rng=None):
        self.gl = gl
        self._rng = rng or random.Random()
        self.raining = False
        self.thunder = False
        self.strength = 0.0          # 0..1, mirrors DayNightCycle.weather_strength
        self.precipitation = None    # "rain"/"snow" at the player, None when dry
        self.lightning = 0.0         # 0..1 flash intensity, decays each update
        self._forced_type = None     # command override: "rain"/"snow"/None
        self._time_to_next = self._duration(CLEAR_MIN_TICKS, CLEAR_MAX_TICKS)
        self._lightning_timer = self._rng.uniform(3.0, 9.0)
        self._settled = False        # hold a restored strength until next change
        self._time = 0.0
        self._particles = [
            [0.0, 0.0, 0.0, self._rng.uniform(0.0, math.tau)]
            for _ in range(POOL_SIZE)
        ]

    # ------------------------------------------------------------- helpers
    def _duration(self, low, high):
        return self._rng.uniform(low, high)

    @property
    def kind(self):
        """Human-readable current weather: clear/rain/snow/thunder."""
        if not self.raining:
            return CLEAR
        if self.thunder:
            return THUNDER
        return self.precipitation or RAIN

    def _active_count(self):
        return min(POOL_SIZE, int(POOL_SIZE * max(0.0, min(1.0, self.strength))))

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

    # ----------------------------------------------------------- simulation
    def update(self, dt, scene=None):
        """Advance the weather cycle. Pure Python; safe to call headless."""
        dt = max(0.0, float(dt))
        self._time += dt

        target = 1.0 if self.raining else 0.0
        if self._settled:
            # A restored intensity is held stable until weather next changes.
            pass
        elif self.strength < target:
            self.strength = min(target, self.strength + dt / RAMP_SECONDS)
        elif self.strength > target:
            self.strength = max(target, self.strength - dt / RAMP_SECONDS)

        if getattr(settings, "WEATHER_ENABLED", True):
            self._time_to_next -= dt * TICKS_PER_SECOND
            if self._time_to_next <= 0.0:
                self._advance_weather()

        if self.raining:
            if self._forced_type:
                self.precipitation = self._forced_type
            else:
                biome = self._local_biome(scene)
                self.precipitation = SNOW if biome in COLD_BIOMES else RAIN
        elif self.strength <= 0.01:
            self.precipitation = None
        # else: keep the last type so precipitation fades out with strength.

        if self.raining and self.thunder:
            self._lightning_timer -= dt
            if self._lightning_timer <= 0.0:
                self.lightning = 1.0
                self._lightning_timer = self._rng.uniform(2.0, 9.0)
        self.lightning = max(0.0, self.lightning - dt * 4.0)

        self._update_particles(dt, scene)

    def _advance_weather(self):
        self._settled = False
        if self.raining:
            self.raining = False
            self.thunder = False
            self._forced_type = None
            self._time_to_next = self._duration(CLEAR_MIN_TICKS, CLEAR_MAX_TICKS)
        else:
            self.raining = True
            self.thunder = self._rng.random() < THUNDER_CHANCE
            self._time_to_next = self._duration(WET_MIN_TICKS, WET_MAX_TICKS)

    def set_weather(self, name):
        """Force a weather kind (from ``/weather``). Returns the resolved kind."""
        key = str(name).strip().lower()
        self._settled = False
        if key in ("clear", "off", "stop", "none", "0", "sunny"):
            self.raining = False
            self.thunder = False
            self._forced_type = None
            self.precipitation = None
            self._time_to_next = self._duration(CLEAR_MIN_TICKS, CLEAR_MAX_TICKS)
            return CLEAR
        if key in ("rain", "raining", "1", "r"):
            self.raining = True
            self.thunder = False
            self._forced_type = RAIN
            self._time_to_next = self._duration(WET_MIN_TICKS, WET_MAX_TICKS)
            return RAIN
        if key in ("snow", "snowing", "snowy", "2"):
            self.raining = True
            self.thunder = False
            self._forced_type = SNOW
            self._time_to_next = self._duration(WET_MIN_TICKS, WET_MAX_TICKS)
            return SNOW
        if key in ("thunder", "storm", "thunderstorm", "3"):
            self.raining = True
            self.thunder = True
            self._forced_type = None
            self._time_to_next = self._duration(WET_MIN_TICKS, WET_MAX_TICKS)
            return THUNDER
        return None

    # -------------------------------------------------------- precipitation
    def _respawn(self, particle, px, py, pz):
        particle[0] = px + self._rng.uniform(-RADIUS, RADIUS)
        particle[2] = pz + self._rng.uniform(-RADIUS, RADIUS)
        particle[1] = py + TOP
        particle[3] = self._rng.uniform(0.0, math.tau)

    def _update_particles(self, dt, scene):
        if self.precipitation is None or self.strength <= 0.01 or dt <= 0.0:
            return
        player = getattr(scene, "player", None)
        position = getattr(player, "position", None)
        if position is None:
            return
        px, py, pz = position
        sky = getattr(getattr(scene, "cubes", None), "sky_heights", None)
        snow = self.precipitation == SNOW
        speed = SNOW_SPEED if snow else RAIN_SPEED
        floor = settings.WORLD_MIN_Y - 1
        for index in range(self._active_count()):
            particle = self._particles[index]
            particle[1] -= speed * dt
            if snow:
                particle[0] += math.sin(self._time * 1.3 + particle[3]) * SNOW_DRIFT * dt
                particle[2] += math.cos(self._time * 1.1 + particle[3]) * SNOW_DRIFT * dt
            ground = floor
            if sky is not None:
                ground = sky.get((int(particle[0]), int(particle[2])), floor)
            if (particle[1] <= ground or particle[1] < py - BOTTOM
                    or particle[1] > py + TOP
                    or abs(particle[0] - px) > RADIUS
                    or abs(particle[2] - pz) > RADIUS):
                self._respawn(particle, px, py, pz)

    @staticmethod
    def _precipitation_texture(scene):
        """Reuse the shared particle texture; Weather owns no GL resources."""
        return getattr(getattr(scene, "particles", None), "texture", None)

    def render(self, scene=None):
        """Draw rain/snow around the player. No-op while the sky is clear."""
        if self.precipitation is None or self.strength <= 0.01:
            return
        if not getattr(settings, "WEATHER_PRECIPITATION", True):
            return
        scene = scene if scene is not None else self.gl
        batch = getattr(scene, "stuffBatch", None)
        player = getattr(scene, "player", None)
        position = getattr(player, "position", None)
        if batch is None or position is None:
            return
        texture = self._precipitation_texture(scene)
        if texture is None:
            return
        from OpenGL.GL import GL_QUADS

        px, py, pz = position
        sky = getattr(getattr(scene, "cubes", None), "sky_heights", None)
        yaw = math.radians(player.rotation[1])
        pitch = math.radians(player.rotation[0])
        right = (math.cos(yaw), 0.0, math.sin(yaw))
        up = (-math.sin(yaw) * math.sin(pitch), math.cos(pitch),
              math.cos(yaw) * math.sin(pitch))
        snow = self.precipitation == SNOW
        alpha = min(1.0, 0.35 + self.strength * 0.55)
        color = (SNOW_COLOR[0], SNOW_COLOR[1], SNOW_COLOR[2], alpha) if snow \
            else (RAIN_COLOR[0], RAIN_COLOR[1], RAIN_COLOR[2], min(0.72, alpha))
        floor = settings.WORLD_MIN_Y - 1
        limit = RENDER_DISTANCE * RENDER_DISTANCE
        vertices = []
        for index in range(self._active_count()):
            particle = self._particles[index]
            x, y, z = particle[0], particle[1], particle[2]
            dx, dy, dz = x - px, y - py, z - pz
            if dx * dx + dy * dy + dz * dz > limit:
                continue
            if sky is not None and y <= sky.get((int(x), int(z)), floor):
                continue  # below a roof or the terrain: not visible
            if snow:
                size = 0.13
                rx, ry, rz = (component * size for component in right)
                ux, uy, uz = (component * size for component in up)
                vertices.extend((
                    x - rx - ux, y - ry - uy, z - rz - uz,
                    x + rx - ux, y + ry - uy, z + rz - uz,
                    x + rx + ux, y + ry + uy, z + rz + uz,
                    x - rx + ux, y - ry + uy, z - rz + uz,
                ))
            else:
                length, width = 0.85, 0.03
                rx, ry, rz = (component * width for component in right)
                vertices.extend((
                    x - rx, y, z - rz,
                    x + rx, y, z + rz,
                    x + rx, y - length, z + rz,
                    x - rx, y - length, z - rz,
                ))
        if not vertices:
            return
        count = len(vertices) // 3
        colors = color * count
        batch.add(count, GL_QUADS, texture,
                  ('v3f', vertices),
                  ('t2f', (0, 0, 1, 0, 1, 1, 0, 1) * (count // 4)),
                  ('c4f', colors))

    # ---------------------------------------------------------- persistence
    def sync_from(self, cycle):
        """Adopt a ``weather_strength`` restored from a save.

        The restored intensity is held stable (``_settled``) until the cycle
        next changes the weather, so a world saved mid-rain keeps its strength
        instead of snapping to clear or immediately ramping.
        """
        strength = max(0.0, min(1.0, float(getattr(cycle, "weather_strength", 0.0))))
        self.strength = strength
        self.raining = strength > 0.01
        self.thunder = False
        self._forced_type = None
        self.precipitation = None
        self._settled = True
        self._time_to_next = self._duration(CLEAR_MIN_TICKS, CLEAR_MAX_TICKS)
        self._lightning_timer = self._rng.uniform(3.0, 9.0)
        self.lightning = 0.0

    def describe(self):
        pages = {
            CLEAR: "The sky is clear.",
            RAIN: "Rain is falling.",
            SNOW: "Snow is falling.",
            THUNDER: "A thunderstorm rages.",
        }
        return pages.get(self.kind, "The sky is clear.")


__all__ = ["WeatherSystem", "CLEAR", "RAIN", "SNOW", "THUNDER", "COLD_BIOMES"]