"""Headless render coverage for the creative inventory (needs one GL context).

Uses the shared invisible context from ``tests.headless`` exactly like the
other GUI render tests, so the creative window is exercised through the real
pyglet renderer with no visible window and no audio.
"""

import unittest
from types import SimpleNamespace

from tests.headless import assert_no_gl_error, capture, create_host, log
from game.GUI.GUI import GUI
from game.entity.Inventory import Inventory
from game.entity.CreativeInventory import CreativeInventory


class CreativeRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(640, 480)

    def setUp(self):
        self.scene = SimpleNamespace(
            WIDTH=640, HEIGHT=480, host=self.host,
            allowEvents={name: True for name in (
                "keyboardAndMouse", "grabMouse", "movePlayer", "showCrosshair",
            )},
            updateEvents=[],
            block={}, spawn_egg_items={},
        )
        self.scene.gui = GUI(self.scene)
        self.scene.gui.loadTextures()
        textures = self.scene.gui.GUI_TEXTURES
        # Placeholder icons so the palette/hotbar have something to draw.
        icon = textures["button_bg_half"]
        self.scene.inventory_textures = {
            name: icon for name in ("stone", "torch", "wooden_pickaxe", "dirt")
        }
        self.scene.player = SimpleNamespace(
            position=[0, 0, 0], is_creative=True,
        )
        self.scene.player.inventory = Inventory(self.scene)
        self.scene.player.inventory.initWindow()
        self.host.before_flip = self.scene.gui.renderer.render

    def tearDown(self):
        for window in (getattr(self.scene, "creative_window", None),
                       self.scene.player.inventory.window):
            if window is not None:
                window.destroyWindow()

    def test_creative_textures_are_cropped_and_doubled(self):
        textures = self.scene.gui.GUI_TEXTURES
        for key in ("creative_items", "creative_inventory", "creative_search"):
            self.assertIn(key, textures)
            self.assertEqual((textures[key].width, textures[key].height),
                             (390, 272), key)

    def _render_tab(self, tab, filename):
        creative = CreativeInventory(self.scene)
        creative.initWindow()
        creative.items = ["stone", "torch", "wooden_pickaxe", "dirt"]
        creative.set_tab(tab)
        creative.show()
        self.scene.creative_window = creative.window
        creative.window.drawWindow()
        self.host.flip()
        capture(self.host, filename)
        assert_no_gl_error(f"creative render {tab}")
        # the modal must own input while open and release it on close
        self.assertFalse(self.scene.allowEvents["keyboardAndMouse"])
        creative.window.destroyWindow()
        self.assertTrue(self.scene.allowEvents["keyboardAndMouse"])
        log(f"Rendered creative tab '{tab}'")

    def test_renders_items_tab(self):
        self._render_tab("items", "creative_items_tab.png")

    def test_renders_inventory_tab(self):
        self._render_tab("inventory", "creative_inventory_tab.png")

    def test_renders_search_tab(self):
        self._render_tab("search", "creative_search_tab.png")

    def test_search_tab_renders_query_text(self):
        creative = CreativeInventory(self.scene)
        creative.initWindow()
        creative.items = ["stone", "torch", "wooden_pickaxe", "dirt"]
        creative.set_tab("search")
        for character in "stone":
            creative.keyEvent(ord(character), 0)
        creative.show()
        self.scene.creative_window = creative.window
        creative.window.drawWindow()
        self.host.flip()
        capture(self.host, "creative_search_query.png")
        assert_no_gl_error("creative search query render")
        self.assertEqual(creative.page_items(), ["stone"])


if __name__ == "__main__":
    unittest.main()