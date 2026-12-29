"""Strict no-window tests for the unified atmosphere / wind state.

The atmosphere is the shared breeze the anime sky's clouds (and, later, grass,
rain and water) ride.  These tests lock its contract: it veers and gusts over
time, storms strengthen it, cloud drift accumulates, rain slant stays bounded,
and it is deterministic and resettable.  Pure Python, so it runs in the strict
zero-window suite.
"""

import math
import unittest

from game.world.Atmosphere import AtmosphereState


class AtmosphereStateTests(unittest.TestCase):
    def test_starts_calm(self):
        a = AtmosphereState(seed_direction=0.7)
        self.assertEqual(a.direction, 0.7)
        self.assertEqual(a.cloud_drift(), (0.0, 0.0))
        self.assertEqual(a.gust(), 0.0)
        # At zero weather the speed is exactly base + (zero) gust.
        self.assertAlmostEqual(a.wind_speed(), AtmosphereState.BASE_STRENGTH,
                               places=6)

    def test_wind_veers_and_gusts_over_time(self):
        a = AtmosphereState()
        directions = set()
        speeds = []
        for _ in range(600):  # 10 s at 60 Hz
            a.update(1 / 60)
            directions.add(round(a.direction, 4))
            speeds.append(a.wind_speed())
        self.assertGreater(len(directions), 1, "direction never veered")
        self.assertGreater(max(speeds) - min(speeds), 0.5, "no gust variation")

    def test_wind_vector_matches_speed_and_direction(self):
        a = AtmosphereState()
        for _ in range(120):
            a.update(1 / 60)
        wx, wz = a.wind_vector()
        self.assertAlmostEqual(math.hypot(wx, wz), a.wind_speed(), places=6)
        self.assertAlmostEqual(math.atan2(wz, wx) % math.tau,
                               a.direction % math.tau, places=6)

    def test_storm_strengthens_the_breeze(self):
        calm = AtmosphereState()
        storm = AtmosphereState()
        for _ in range(300):
            calm.update(1 / 60, 0.0)
            storm.update(1 / 60, 1.0)
        self.assertGreater(storm.wind_speed(), calm.wind_speed())
        self.assertEqual(storm.weather_strength, 1.0)

    def test_cloud_drift_accumulates_with_the_wind(self):
        a = AtmosphereState()
        for _ in range(300):
            a.update(1 / 60)
        dx, dz = a.cloud_drift()
        self.assertGreater(math.hypot(dx, dz), 0.0, "clouds never drifted")

    def test_rain_slant_is_bounded_even_in_a_storm(self):
        a = AtmosphereState()
        for _ in range(900):
            a.update(1 / 60, 1.0)
        sx, sz = a.rain_slant()
        self.assertLess(math.hypot(sx, sz), 1.0, "rain slant unbounded")

    def test_reset_returns_to_a_calm_deterministic_state(self):
        a = AtmosphereState()
        for _ in range(300):
            a.update(1 / 60, 1.0)
        a.reset()
        self.assertEqual(a.time, 0.0)
        self.assertEqual(a.cloud_drift(), (0.0, 0.0))
        self.assertEqual(a.weather_strength, 0.0)
        self.assertEqual(a.gust(), 0.0)

    def test_zero_dt_is_a_noop(self):
        a = AtmosphereState()
        a.update(1 / 60)
        before = (a.direction, a.time, a.cloud_drift())
        a.update(0.0)
        self.assertEqual((a.direction, a.time, a.cloud_drift()), before)

    def test_deterministic_for_identical_input(self):
        a, b = AtmosphereState(), AtmosphereState()
        for _ in range(240):
            a.update(1 / 60, 0.4)
            b.update(1 / 60, 0.4)
        self.assertEqual(a.direction, b.direction)
        self.assertEqual(a.cloud_drift(), b.cloud_drift())


if __name__ == "__main__":
    unittest.main()