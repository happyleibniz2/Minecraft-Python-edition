"""Strict headless tests for modern procedural UI and animations."""

import sys
import time
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
pyglet.options["headless"] = True
pyglet.options["audio"] = ("silent",)

from game.GUI.animation import AnimatedValue, ScreenTransition, UIParticlePool
from game.GUI.Button import Button
from game.GUI.modern import ModernButton, ModernCanvas, ToggleSwitch


class RecordingRenderer:
    def __init__(self):
        self.rectangles = []
        self.labels = []
        self.circles = []

    def rect(self, x, y, width, height, color=None, layer=10):
        self.rectangles.append((x, y, width, height, color, layer))

    def text(self, text, x, y, **kwargs):
        self.labels.append((str(text), kwargs.get("opacity", 1.0)))

    def circle(self, x, y, radius, color, layer=80, segments=8):
        self.circles.append((x, y, radius, color, layer, segments))

    def image(self, *_args, **_kwargs):
        raise AssertionError("Modern widgets must use procedural shapes")


class FakeTexture:
    def __init__(self, width=200, height=40):
        self.width = width
        self.height = height


class ModernUITests(unittest.TestCase):
    def tearDown(self):
        self.assertTrue(pyglet.options["headless"])
        self.assertNotIn("pyglet.window", sys.modules)
        self.assertNotIn("pyglet.image", sys.modules)
        self.assertNotIn("pyglet.resource", sys.modules)

    def make_scene(self):
        renderer = RecordingRenderer()
        scene = SimpleNamespace(WIDTH=800, HEIGHT=600)
        scene.gui = SimpleNamespace(renderer=renderer)
        return scene, renderer, ModernCanvas(scene, renderer)

    def test_easing_transition_and_interruption(self):
        value = AnimatedValue(0.0, duration=1.0)
        value.set_target(1.0)
        value.update(0.5)
        self.assertAlmostEqual(value.value, 0.5)
        value.set_target(0.0, duration=0.5)
        value.update(0.25)
        self.assertAlmostEqual(value.value, 0.25)
        value.update(0.25)
        self.assertEqual(value.value, 0.0)
        self.assertTrue(value.settled)

        transition = ScreenTransition(duration=0.2)
        transition.enter()
        self.assertEqual(transition.alpha, 0.0)
        self.assertEqual(transition.offset, 24.0)
        transition.update(0.1)
        self.assertGreater(transition.alpha, 0.8)
        transition.update(0.1)
        self.assertEqual(transition.alpha, 1.0)
        self.assertEqual(transition.offset, 0.0)

    def test_particle_pool_reuses_fixed_storage(self):
        pool = UIParticlePool(capacity=24, seed=7)
        identities = {id(particle) for particle in pool.particles}
        pool.spawn(100, 100, count=20)
        pool.spawn(110, 110, count=20, burst=True)
        self.assertEqual(len(pool.particles), 24)
        self.assertEqual({id(particle) for particle in pool.particles}, identities)
        self.assertLessEqual(pool.active_count, 24)
        pool.update(0.1)
        self.assertTrue(all(particle.life <= particle.maximum_life
                            for particle in pool.particles))
        for _ in range(20):
            pool.update(0.1)
        self.assertEqual(pool.active_count, 0)

    def test_modern_button_and_toggle_feedback(self):
        scene, renderer, canvas = self.make_scene()
        pool = UIParticlePool(capacity=32)
        clicked = []
        button = ModernButton("Play", 20, 20, 200, 42,
                              callback=lambda: clicked.append(True))
        button.update(1 / 60, (30, 30), None, pool)
        self.assertTrue(button.hovered)
        self.assertGreater(pool.active_count, 0)
        self.assertTrue(button.update(1 / 60, (30, 30), 1, pool))
        self.assertEqual(clicked, [True])
        button.draw(canvas, alpha=0.75, offset_y=3)
        self.assertTrue(renderer.rectangles)
        self.assertEqual(renderer.labels[-1][0], "Play")
        self.assertEqual(renderer.labels[-1][1], 0.75)

        toggled = []
        toggle = ToggleSwitch(20, 90, False, callback=toggled.append)
        self.assertTrue(toggle.update(1 / 60, (25, 95), 1, pool))
        self.assertEqual(toggled, [True])
        toggle.update(0.08, (0, 0), None)
        self.assertGreater(toggle.animation.value, 0.0)
        toggle.update(0.08, (0, 0), None)
        self.assertEqual(toggle.animation.value, 1.0)

    def test_legacy_button_uses_modern_path_without_audio_or_images(self):
        scene, renderer, canvas = self.make_scene()
        pool = UIParticlePool(capacity=32)
        transition = ScreenTransition()
        vars(scene.gui).update({
            "modern": True,
            "frame_dt": 1 / 60,
            "particles": pool,
            "transition": transition,
            "modern_canvas": canvas,
            "GUI_TEXTURES": {
                "button_bg": FakeTexture(),
                "button_bg_hover": FakeTexture(),
            },
        })
        scene.sound = SimpleNamespace(
            playGuiSound=lambda _name: (_ for _ in ()).throw(
                AssertionError("Modern UI must not access audio")
            )
        )
        clicked = []
        button = Button(scene, "Mods", 20, 20)
        button.setEvent(lambda: clicked.append(True))
        button.update((30, 30), 1)
        self.assertEqual(clicked, [True])
        self.assertTrue(renderer.labels)
        self.assertFalse(renderer.circles)  # Pool draws once at frame end, not per button.

    def test_fake_render_update_performance(self):
        _scene, renderer, canvas = self.make_scene()
        pool = UIParticlePool(capacity=96)
        button = ModernButton("Performance", 10, 10, 220, 42)
        frames = 600
        started = time.perf_counter()
        for index in range(frames):
            renderer.rectangles.clear()
            renderer.labels.clear()
            renderer.circles.clear()
            button.update(1 / 60, (20, 20), 1 if index % 60 == 0 else None, pool)
            pool.update(1 / 60)
            button.draw(canvas, alpha=1.0)
            pool.draw(renderer, 600)
        average_ms = (time.perf_counter() - started) * 1000 / frames
        self.assertLess(average_ms, 33.0)
        self.assertLessEqual(len(pool.particles), 96)
        print(f"PHASE 2 UI PERFORMANCE: {average_ms:.3f} ms/frame over {frames} frames")


if __name__ == "__main__":
    unittest.main()
