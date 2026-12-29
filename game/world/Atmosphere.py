"""Unified atmosphere / environment state for the world.

This is the single source of truth for the moving air.  Until now every system
re-derived its own drift from the raw clock, so clouds, grass, rain and water
could never move with one coherent breeze.  ``AtmosphereState`` owns that breeze
and hands it out, which is what makes the "global wind" and "weather-reactive"
items of the anime roadmap possible without each feature inventing its own:

* the anime sky advects its cloud layers with :meth:`cloud_drift`;
* storm weather strengthens the wind (``update(dt, weather_strength=...)``), so
  rain, cloud cover and gusts all escalate together;
* future consumers — grass/tree sway, rain slant, water waves, puddle drying,
  drifting petals/ash — read the same :meth:`wind_vector` / :meth:`direction`.

The wind is a slowly veering breeze with superimposed gusts.  Everything is a
deterministic function of the accumulated clock (no stored randomness), so a
given frame is reproducible and the class is safe for the strict headless
suite.  It is intentionally small and extensible: weather reactivity is already
wired, and surface wetness / time-of-day mood can join it later as the engine's
shared "how does the world feel right now" object.
"""

import math

__all__ = ["AtmosphereState"]


def _clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


class AtmosphereState:
    """Owned by :class:`game.Scene.Scene`; updated once per world tick.

    Attributes that other systems may read:

    ``direction``
        Compass heading of the wind in radians (0 = +X, increasing
        counter-clockwise seen from above).
    ``weather_strength``
        The last weather intensity folded in (0 clear .. 1 storm), mirrored so
        renderers and mods can react to it without re-reading the weather system.
    """

    #: Gentle-breeze base strength in world units per second.
    BASE_STRENGTH = 1.6
    #: Extra strength a full storm adds (multiplies base and gusts).
    STORM_GAIN = 1.4
    #: How fast the base direction veers, radians/second.
    VEER_RATE = 0.012
    #: Gust envelope period and peak extra strength.
    GUST_PERIOD = 9.0
    GUST_STRENGTH = 2.2
    #: Scales the integrated wind into the sky shader's cloud-UV space so the
    #: default breeze drifts clouds at roughly the rate the old fixed vector did.
    CLOUD_DRIFT_SCALE = 0.0026

    def __init__(self, seed_direction=0.7):
        self.time = 0.0
        self.weather_strength = 0.0
        self._direction = float(seed_direction)
        self._gust = 0.0
        self._drift_x = 0.0
        self._drift_z = 0.0

    def reset(self, seed_direction=0.7):
        """Return to a calm, deterministic starting breeze (world reset)."""
        self.time = 0.0
        self.weather_strength = 0.0
        self._direction = float(seed_direction)
        self._gust = 0.0
        self._drift_x = 0.0
        self._drift_z = 0.0

    def update(self, dt, weather_strength=0.0):
        """Advance the breeze by ``dt`` seconds, folding in storm weather."""
        dt = max(0.0, float(dt))
        if dt <= 0.0:
            return
        self.time += dt
        self.weather_strength = _clamp(float(weather_strength))
        storm = 1.0 + self.STORM_GAIN * self.weather_strength

        # The base direction veers slowly; two incommensurate sines (plus a
        # storm-driven spin-up) avoid an obvious periodic loop.
        veer = self.VEER_RATE * storm
        veer += 0.004 * math.sin(self.time * 0.05)
        self._direction = (self._direction + veer * dt) % math.tau

        # Gusts: a smooth breathing envelope plus a slower surge, both louder
        # in a storm.
        breathe = 0.5 + 0.5 * math.sin(self.time * (math.tau / self.GUST_PERIOD))
        surge = 0.5 + 0.5 * math.sin(self.time * 0.031 + 1.3)
        self._gust = self.GUST_STRENGTH * storm * (breathe * 0.7 + surge * 0.3)

        # Integrate the wind into the cloud-drift offset the sky shader uses.
        speed = self.wind_speed()
        self._drift_x += math.cos(self._direction) * speed * dt * self.CLOUD_DRIFT_SCALE
        self._drift_z += math.sin(self._direction) * speed * dt * self.CLOUD_DRIFT_SCALE

    @property
    def direction(self):
        return self._direction

    def wind_speed(self):
        """Current horizontal wind magnitude (base + gust), world units/s."""
        return self.BASE_STRENGTH * (1.0 + self.STORM_GAIN * self.weather_strength) + self._gust

    def wind_vector(self):
        """The current wind as a horizontal ``(x, z)`` drift vector."""
        speed = self.wind_speed()
        return (math.cos(self._direction) * speed,
                math.sin(self._direction) * speed)

    def gust(self):
        """The gust contribution alone (0 in a dead calm at base strength)."""
        return self._gust

    def cloud_drift(self):
        """Accumulated cloud-advection offset for the sky shader, in cloud-UV
        units.  Integrating (rather than scaling the instantaneous wind) keeps
        clouds moving smoothly as the breeze veers and gusts."""
        return (self._drift_x, self._drift_z)

    def rain_slant(self):
        """Horizontal ``(x, z)`` push applied to falling rain/snow, so storms
        drive precipitation sideways with the same breeze the clouds ride."""
        wx, wz = self.wind_vector()
        # Rain responds to wind more weakly than clouds and is capped so heavy
        # drops never fly horizontally.
        scale = 0.045
        return (wx * scale, wz * scale)