"""Hidden-window rendering smoke tests for custom content and new screens."""

import unittest

import pyglet

pyglet.options["shadow_window"] = False

from game.GUI.startup import StartupProgress, StartupScreen
from game.GUI.world_menu import WorldMenu
from game.entity.Sparrow import Sparrow
from game.world.WorldLibrary import WorldLibrary
from tests.headless import assert_no_gl_error, capture_back, create_host
from tests.world_harness import close_world, create_world, draw_world


class CustomContentRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(320, 240)
        cls.scene = create_world(cls.host)

    @classmethod
    def tearDownClass(cls):
        close_world(cls.scene)

    def test_custom_textures_and_spawn_egg_load(self):
        for name in ("lamp", "water_bottle", "glass_bottle", "book_and_quill"):
            with self.subTest(texture=name):
                self.assertIn(name, self.scene.inventory_textures)
        self.assertEqual(
            self.scene.spawn_egg_items.get("sparrow_spawn_egg"), "sparrow",
        )
        self.assertIs(self.scene.entity_types()["sparrow"], Sparrow)

    def test_sparrow_spawn_and_render(self):
        player_position = self.scene.player.position
        sparrow = self.scene.spawn_entity_by_id(
            "sparrow", [player_position[0], player_position[1], player_position[2] - 3],
        )
        self.assertIsInstance(sparrow, Sparrow)
        sparrow.update(1 / 60)
        draw_world(self.scene, 0.0, flip=False)
        self.assertGreater(sparrow.flap_time, 0.0)
        capture_back(self.host, "custom_sparrow_render.png")
        assert_no_gl_error("sparrow model render")
        sparrow.die()

    def test_startup_and_both_world_menu_styles_render(self):
        progress = StartupProgress()
        progress.update(0.5, "Loading mods", "init: sparrow", "1/1: sparrow")
        startup = StartupScreen(self.scene, progress)
        self.scene.set2d()
        logo = pyglet.resource.image("gui/mojang_studios.jpg")
        startup.draw(logo)
        self.scene.gui.renderer.render()
        capture_back(self.host, "custom_startup_progress.png")

        for style in ("minecraft", "modern"):
            with self.subTest(style=style):
                menu = WorldMenu(
                    self.scene, WorldLibrary("saves"), style_provider=lambda: style,
                )
                menu.show()
                menu.update(0.2, (0, 0), None)
                self.scene.set2d()
                menu.draw()
                self.scene.gui.renderer.render()
        capture_back(self.host, "custom_world_menus.png")
        assert_no_gl_error("startup and world selector rendering")


if __name__ == "__main__":
    unittest.main()
