"""Phase 5 text-free anime HUD assets and native-label integration tests."""

import gc
import unittest

from PIL import Image

from rendering.visual_styles.anime_hud import ASSET_DIR, AnimeHUD
from tests.headless import assert_no_gl_error, capture_back, create_host
from tests.test_utils import compare_screenshots, verify_shader_compiled
from tests.visual_style_harness import (
    close_style_world,
    create_style_world,
    draw_style_frame,
)
from tests.world_harness import create_world, draw_world


class AnimeHUDTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(160, 120)
        cls.scene = create_world(cls.host)
        draw_world(cls.scene, 0.0, flip=False)
        gc.collect()
        draw_world(cls.scene, 0.0, flip=False)
        cls.original = capture_back(cls.host, "phase5_original_hud.png")
        cls.scene, cls.manager = create_style_world(
            cls.host, scene=cls.scene, world=True, hud=True,
        )
        # Capture the Phase 5 creation regression at that exact boundary, not
        # after unrelated shader/text/switch tests have exercised the renderer.
        draw_style_frame(cls.scene)
        cls.original_after_creation = capture_back(
            cls.host, "phase5_original_hud_after.png"
        )

    @classmethod
    def tearDownClass(cls):
        close_style_world(cls.scene)

    def setUp(self):
        self.manager.set_active("original", persist=False)
        self.scene.player.hurt_time = 0
        self.scene.gui.hideText()

    def test_hud_shaders_compile(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.assertTrue(verify_shader_compiled(self.manager.get_shader("ui/panel")))
        assert_no_gl_error("anime HUD panel shader")

    def test_textures_load(self):
        self.assertEqual(set(self.manager.anime_hud.textures), set(AnimeHUD.TEXTURE_FILES))
        for name, texture in self.manager.anime_hud.textures.items():
            with self.subTest(texture=name):
                self.assertGreater(texture.id, 0)
                self.assertGreater(texture.width, 0)
                self.assertGreater(texture.height, 0)

    def test_original_hud_unchanged(self):
        self.assertTrue(compare_screenshots(
            str(self.original), str(self.original_after_creation)
        ))
        assert_no_gl_error("original HUD after anime HUD creation")

    def test_anime_hud_renders(self):
        self.manager.set_active("anime_illustration", persist=False)
        self.scene.updateScene(0.0)
        self.assertTrue(self.manager.draw_hud())
        self.assertGreater(len(self.manager.anime_hud._quads), 0)
        self.manager.before_flip()
        anime = capture_back(self.host, "phase5_anime_hud.png")
        self.assertFalse(compare_screenshots(str(self.original), str(anime)))
        self.assertEqual(self.manager.anime_hud._quads, [])
        assert_no_gl_error("anime world and HUD frame")

    def test_no_text_in_textures(self):
        """Check size/alpha and PNG text chunks; this is not an OCR claim."""
        for name, relative in AnimeHUD.TEXTURE_FILES.items():
            path = ASSET_DIR / relative
            with self.subTest(texture=name):
                self.assertTrue(path.is_file())
                self.assertGreater(path.stat().st_size, 16)
                self.assertLess(path.stat().st_size, 1_000_000)
                with Image.open(path) as image:
                    self.assertEqual(image.format, "PNG")
                    self.assertGreaterEqual(min(image.size), 8)
                    self.assertLessEqual(max(image.size), 1024)
                    self.assertFalse(getattr(image, "text", {}), "PNG contains a text chunk")
                    alpha = image.convert("RGBA").getchannel("A")
                    self.assertGreater(alpha.getextrema()[1], 0, "Texture is fully transparent")

    def test_style_switch_no_residual(self):
        draw_style_frame(self.scene)
        before_switch = capture_back(self.host, "phase5_original_hud_before_switch.png")
        self.manager.set_active("anime_illustration", persist=False)
        draw_style_frame(self.scene)
        self.manager.set_active("original", persist=False)
        draw_style_frame(self.scene)
        restored = capture_back(self.host, "phase5_original_hud_restored.png")
        self.assertTrue(compare_screenshots(str(before_switch), str(restored)))
        self.assertEqual(self.manager.anime_hud._quads, [])
        assert_no_gl_error("anime/original HUD round trip")

    def test_native_text_renderer_is_used(self):
        inventory = self.scene.player.inventory
        previous = list(inventory.inventory[0])
        try:
            inventory.inventory[0] = ["stone", 2]
            self.scene.gui.showText("stone")
            self.manager.set_active("anime_illustration", persist=False)
            self.manager.anime_hud.begin_frame()
            self.manager.draw_hud()
            labels = [
                drawable for drawable in self.scene.gui.renderer._drawables
                if hasattr(drawable, "text")
            ]
            self.assertTrue(any(label.text == "2" for label in labels))
            self.assertTrue(any(label.text == "stone" for label in labels))
            self.manager.before_flip()
        finally:
            inventory.inventory[0] = previous
            self.scene.gui.hideText()
            self.scene.gui.renderer.begin_frame()
            self.manager.anime_hud.clear()


if __name__ == "__main__":
    unittest.main()
