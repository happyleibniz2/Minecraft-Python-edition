"""Zero-window regression tests for the F3 debug overlay."""

import unittest
from types import SimpleNamespace

from game.DebugOverlay import DebugOverlay


class _Noise:
    def __call__(self, _x, _z):
        return 1.0


class _Renderer:
    def __init__(self):
        self.labels = []

    def text(self, text, x, y, **kwargs):
        self.labels.append((text, x, y, kwargs))


def make_scene():
    renderer = _Renderer()
    return SimpleNamespace(
        WIDTH=1280,
        HEIGHT=720,
        player=SimpleNamespace(
            position=[12.34, 65.12345, -7.89],
            rotation=[-12.0, 90.0],
        ),
        worldGen=SimpleNamespace(generated_count=42, perlinBiomes=_Noise()),
        lookingAt="0 64 -2 (stone)",
        entity=[object(), object()],
        gui=SimpleNamespace(renderer=renderer),
    )


class DebugOverlayTests(unittest.TestCase):
    def test_toggle_and_debug_values(self):
        scene = make_scene()
        overlay = DebugOverlay("Test 1.0")
        self.assertFalse(overlay.draw(scene, 60.0))
        self.assertEqual(scene.gui.renderer.labels, [])

        self.assertTrue(overlay.toggle())
        lines = overlay.lines(scene, 59.94)
        self.assertEqual(lines[0], "Minecraft Test 1.0")
        self.assertEqual(lines[1], "59.9 fps")
        self.assertIn("XYZ: 12.340 / 65.12345 / -7.890", lines)
        self.assertIn("Block: 12 / 65 / -8", lines)
        self.assertIn("Chunk: 0 / 4 / -1", lines)
        self.assertTrue(lines[5].startswith("Facing: east"), lines[5])
        self.assertIn("Biome: forest", lines)
        self.assertIn("Loaded chunks: 42", lines)
        self.assertIn("Entities: 2", lines)

        self.assertTrue(overlay.draw(scene, 60.0))
        labels = scene.gui.renderer.labels
        self.assertEqual(len(labels), len(lines))
        self.assertEqual(labels[0][1:3], (8, scene.HEIGHT - 8))
        self.assertEqual(labels[0][3]["anchor_y"], "top")
        self.assertFalse(overlay.toggle())
        self.assertFalse(overlay.draw(scene, 60.0))


if __name__ == "__main__":
    unittest.main()
