"""Headless render smoke test for weather precipitation (needs one GL context).

Forces each weather kind, ramps its strength, then draws a full frame through
the real scene pipeline so rain/snow billboards and the lightning flash are
submitted to OpenGL.  Asserts only that rendering is error-free and produces a
non-flat frame; the weather state machine itself is covered headlessly in
``test_weather.py``.
"""

import unittest

import numpy as np
from PIL import Image

from tests.headless import assert_no_gl_error, capture_back, create_host, log
from tests.world_harness import close_world, create_world, draw_world


class WeatherRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(320, 240)
        cls.scene = create_world(cls.host)

    @classmethod
    def tearDownClass(cls):
        close_world(cls.scene)

    def _force(self, kind):
        weather = self.scene.weather
        weather.set_weather(kind)
        for _ in range(12):  # ramp strength to full and seed particles
            weather.update(1.0, self.scene)
        self.assertGreater(weather.strength, 0.5)
        self.assertIsNotNone(weather.precipitation)
        return weather

    def _render(self, filename):
        draw_world(self.scene, 0.0, flip=False)  # warm-up pass
        draw_world(self.scene, 0.0, flip=False)
        path = capture_back(self.host, filename)
        assert_no_gl_error(filename)
        with Image.open(path) as image:
            rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
        self.assertGreater(len(np.unique(rgb.reshape(-1, 3), axis=0)), 50,
                           "Weather frame is unexpectedly flat")
        log(f"Rendered weather frame {filename}")

    def test_01_rain_renders(self):
        self._force("rain")
        self._render("weather_rain.png")

    def test_02_snow_renders(self):
        self._force("snow")
        self._render("weather_snow.png")

    def test_03_thunder_flash_renders(self):
        weather = self._force("thunder")
        weather.lightning = 1.0  # force a flash through the 2D overlay
        self._render("weather_thunder.png")

    def test_04_clear_sky_renders_no_precipitation(self):
        weather = self.scene.weather
        weather.set_weather("clear")
        weather.strength = 0.0
        weather.precipitation = None
        weather.lightning = 0.0
        self._render("weather_clear.png")


if __name__ == "__main__":
    unittest.main()