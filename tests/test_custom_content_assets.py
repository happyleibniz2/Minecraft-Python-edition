"""Validate the original pixel-art assets without comparing vanilla textures."""

import unittest
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]


class CustomContentAssetTests(unittest.TestCase):
    def test_item_and_block_texture_sizes_and_colors(self):
        paths = {
            "textures/blocks/lamp.png": (16, 16),
            "textures/items/water_bottle.png": (16, 16),
            "textures/items/glass_bottle.png": (16, 16),
            "textures/items/book_and_quill.png": (16, 16),
        }
        for relative, size in paths.items():
            with self.subTest(texture=relative):
                with Image.open(ROOT / relative) as image:
                    self.assertEqual(image.size, size)
                    rgba = image.convert("RGBA")
                    self.assertGreater(len(rgba.getcolors(maxcolors=256) or ()), 4)

    def test_sparrow_uv_texture_has_transparency_and_detail(self):
        with Image.open(ROOT / "textures/mobs/sparrow/sparrow.png") as image:
            self.assertEqual(image.size, (64, 32))
            rgba = image.convert("RGBA")
            alpha = rgba.getchannel("A")
            self.assertEqual(alpha.getextrema(), (0, 255))
            self.assertGreater(len(rgba.getcolors(maxcolors=256) or ()), 8)


if __name__ == "__main__":
    unittest.main()
