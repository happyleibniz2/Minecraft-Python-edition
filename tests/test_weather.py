"""Headless, no-GL tests for the weather state machine.

The simulation half of ``WeatherSystem`` is pure Python, so the cycle, the
rain/snow resolution, lightning, strength ramping and save sync are all
exercised here without a device.  Rendering is only checked for its safe
early-outs (clear sky / no batch), never for GL output.
"""

import unittest
from types import SimpleNamespace

import settings
from game.world.Weather import (
    COLD_BIOMES, CLEAR, RAIN, SNOW, THUNDER, WeatherSystem,
)


def make_scene(biome="plains", player_y=64):
    player = SimpleNamespace(position=[0.0, float(player_y), 0.0], rotation=[0.0, 0.0])
    world = SimpleNamespace(sample_biome=lambda x, z: biome)
    cubes = SimpleNamespace(sky_heights={})
    return SimpleNamespace(player=player, worldGen=world, cubes=cubes)


def cycle_with(strength):
    return SimpleNamespace(weather_strength=strength)


class WeatherTests(unittest.TestCase):
    def setUp(self):
        self._enabled = settings.WEATHER_ENABLED
        settings.WEATHER_ENABLED = True

    def tearDown(self):
        settings.WEATHER_ENABLED = self._enabled

    def test_initial_state_is_clear(self):
        weather = WeatherSystem()
        self.assertFalse(weather.raining)
        self.assertEqual(weather.strength, 0.0)
        self.assertIsNone(weather.precipitation)
        self.assertEqual(weather.kind, CLEAR)
        self.assertEqual(weather.lightning, 0.0)

    def test_set_weather_commands(self):
        weather = WeatherSystem()
        self.assertEqual(weather.set_weather("rain"), RAIN)
        self.assertTrue(weather.raining)
        self.assertEqual(weather.set_weather("thunder"), THUNDER)
        self.assertTrue(weather.thunder)
        self.assertEqual(weather.set_weather("snow"), SNOW)
        self.assertTrue(weather.raining)
        # The precipitation type is resolved on the next update.
        weather.update(0.1, make_scene(biome="desert"))
        self.assertEqual(weather.precipitation, SNOW)
        self.assertEqual(weather.set_weather("clear"), CLEAR)
        self.assertFalse(weather.raining)
        self.assertFalse(weather.thunder)
        self.assertIsNone(weather.set_weather("hail"))  # unknown -> None

    def test_forced_snow_overrides_a_warm_biome(self):
        weather = WeatherSystem()
        weather.set_weather("snow")
        weather.update(0.1, make_scene(biome="desert"))
        self.assertEqual(weather.precipitation, SNOW)

    def test_precipitation_type_follows_the_local_biome(self):
        warm = WeatherSystem()
        warm.set_weather("rain")  # clear the forced override
        warm._forced_type = None
        warm.update(0.1, make_scene(biome="plains"))
        self.assertEqual(warm.precipitation, RAIN)

        cold = WeatherSystem()
        cold.set_weather("thunder")
        cold._forced_type = None
        cold.update(0.1, make_scene(biome="taiga"))
        self.assertEqual(cold.precipitation, SNOW)
        self.assertIn("taiga", COLD_BIOMES)

    def test_strength_ramps_up_when_rain_starts(self):
        weather = WeatherSystem()
        weather._time_to_next = 1e12  # isolate the ramp from the cycle
        weather.set_weather("rain")
        self.assertEqual(weather.strength, 0.0)
        weather.update(1.0, make_scene())
        self.assertGreater(weather.strength, 0.0)
        self.assertLess(weather.strength, 1.0)
        for _ in range(16):
            weather.update(1.0, make_scene())
        self.assertEqual(weather.strength, 1.0)

    def test_strength_ramps_down_when_rain_stops(self):
        weather = WeatherSystem()
        weather._time_to_next = 1e12
        weather.set_weather("rain")
        for _ in range(16):
            weather.update(1.0, make_scene())
        self.assertEqual(weather.strength, 1.0)
        weather.set_weather("clear")
        weather.update(1.0, make_scene())
        self.assertLess(weather.strength, 1.0)

    def test_cycle_toggles_weather_over_time(self):
        weather = WeatherSystem()
        weather._time_to_next = 1.0  # fires on the next update
        weather.update(1.0, make_scene())
        self.assertTrue(weather.raining)  # a wet spell begins
        weather._time_to_next = 1.0
        weather.update(1.0, make_scene())
        self.assertFalse(weather.raining)  # and clears again

    def test_lightning_flashes_and_decays_during_a_storm(self):
        weather = WeatherSystem()
        weather._time_to_next = 1e12
        weather.set_weather("thunder")
        weather._lightning_timer = 0.0
        weather.update(0.1, make_scene())
        self.assertGreater(weather.lightning, 0.0)
        weather._lightning_timer = 1000.0  # no re-flash while it decays
        for _ in range(20):
            weather.update(0.1, make_scene())
        self.assertEqual(weather.lightning, 0.0)

    def test_no_lightning_in_plain_rain(self):
        weather = WeatherSystem()
        weather._time_to_next = 1e12
        weather.set_weather("rain")
        weather._lightning_timer = 0.0
        weather.update(0.1, make_scene())
        self.assertEqual(weather.lightning, 0.0)

    def test_sync_from_holds_a_restored_strength(self):
        weather = WeatherSystem()
        weather.sync_from(cycle_with(0.6))
        self.assertEqual(weather.strength, 0.6)
        self.assertTrue(weather.raining)
        # A restored intensity is held stable until the cycle next changes it.
        weather._time_to_next = 1e12
        for _ in range(5):
            weather.update(1.0, make_scene())
        self.assertEqual(weather.strength, 0.6)

    def test_sync_from_clear_world_stays_clear(self):
        weather = WeatherSystem()
        weather.sync_from(cycle_with(0.0))
        self.assertEqual(weather.strength, 0.0)
        self.assertFalse(weather.raining)

    def test_update_is_safe_with_a_minimal_scene(self):
        weather = WeatherSystem()
        weather.set_weather("rain")
        # No worldGen/cubes: precipitation falls back to rain and nothing raises.
        weather.update(0.5, SimpleNamespace(player=SimpleNamespace(position=[0, 64, 0])))
        self.assertEqual(weather.precipitation, RAIN)
        weather.update(0.5, None)

    def test_render_early_returns_without_a_batch(self):
        weather = WeatherSystem()
        # Clear sky: no-op even without any scene.
        weather.render(None)
        # Wet but no stuffBatch: still a safe no-op.
        weather.set_weather("rain")
        weather.update(1.0, make_scene())
        weather.render(SimpleNamespace(stuffBatch=None, player=SimpleNamespace(
            position=[0, 64, 0], rotation=[0, 0])))

    def test_describe_mentions_the_current_weather(self):
        weather = WeatherSystem()
        self.assertIn("clear", weather.describe().lower())
        weather.set_weather("thunder")
        self.assertIn("thunder", weather.describe().lower())


if __name__ == "__main__":
    unittest.main()