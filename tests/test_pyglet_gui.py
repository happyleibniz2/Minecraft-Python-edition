"""Native pyglet GUI smoke, image, performance, regression, and state tests."""

import unittest
from types import SimpleNamespace

from tests.headless import assert_no_gl_error, capture, create_host, log, measure_frames
from game.GUI.GUI import GUI
from game.GUI.Button import Button
from game.GUI.Editarea import Editarea
from game.GUI.Sliderbox import Sliderbox
from game.GUI.styles import STYLES
import pyglet
pyglet.options["shadow_window"] = False
from pyglet.window import key


class PygletGUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = create_host(320, 240)

    def setUp(self):
        self.scene = SimpleNamespace(
            WIDTH=320, HEIGHT=240, host=self.host,
            sound=SimpleNamespace(playGuiSound=lambda _name: None),
            allowEvents={name: True for name in (
                "keyboardAndMouse", "grabMouse", "movePlayer", "showCrosshair",
            )},
            updateEvents=[],
        )
        self.gui = GUI(self.scene)
        self.scene.gui = self.gui
        self.gui.loadTextures()
        self.host.before_flip = self.gui.renderer.render

    def tearDown(self):
        self.gui.renderer.begin_frame()
        # Finish with an empty UI pass to restore Pyglet's projection/view and
        # shader state before another fixture uses the shared GL context.
        self.host.flip()
        self.host.before_flip = None
        self.host.keys_down.clear()
        self.host.mouse_buttons = (False, False, False)
        self.host.mbclicked = None
        # Do not retain each test's scene/font/shape graph through bound host
        # callbacks and unittest instances for the rest of the rendering suite.
        self.scene = None
        self.gui = None

    def _frame(self, style="original"):
        from OpenGL.GL import GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, glClear, glClearColor
        glClearColor(0, 0, 0, 1)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self.gui.set_style(style)
        renderer = self.gui.renderer
        renderer.rect(0, 0, 320, 240, layer=0)
        renderer.text("Minecraft Python Edition", 160, 208, size=13,
                      anchor_x="center", layer=20)
        Button(self.scene, "Singleplayer", 60, 80).update((0, 0), None)
        Button(self.scene, "Options", 60, 130).update((0, 0), None)
        renderer.text(style, 160, 28, size=11, anchor_x="center", layer=20)

    def test_01_smoke_screenshot_and_original_regression(self):
        self._frame("original")
        self.host.flip()
        first = capture(self.host, "gui_original.png")
        from PIL import Image
        with Image.open(first) as image:
            reference = image.convert("RGBA").tobytes()
        self.assertGreater(len(set(reference)), 1)
        assert_no_gl_error("native GUI smoke frame")

        for style in ("dark", "contrast"):
            self._frame(style)
            self.host.flip()
            capture(self.host, f"gui_{style}.png")
            self.assertEqual(self.gui.renderer.style.name, style)
            self.assertEqual(self.gui.renderer._drawables, [])

        self._frame("original")
        self.host.flip()
        restored = capture(self.host, "gui_original_restored.png")
        with Image.open(restored) as image:
            self.assertEqual(reference, image.convert("RGBA").tobytes(),
                             "Original style changed after style round-trip")
        log("PASS: GUI smoke/screenshot/regression/state styles")

    def test_02_widget_state_and_text_input(self):
        clicked = []
        button = Button(self.scene, "Test", 20, 20)
        button.setEvent(lambda: clicked.append(True))
        button.update((30, 30), 1)
        self.assertEqual(clicked, [True])

        edit = Editarea(self.scene, "Seed", 20, 70)
        edit.update((30, 80), 1, [])
        self.assertTrue(edit.focused)
        self.host.keys_down.add(key.LSHIFT)
        edit.update((30, 80), None, [key.A, key.BACKSPACE, key.B])
        self.assertEqual(edit.text, "B")
        self.host.keys_down.clear()

        slider = Sliderbox(self.scene, "Volume", 100, 20, 130)
        self.host.mouse_buttons = (True, False, False)
        slider.update((20 + slider.bg.width / 2, 140))
        self.host.mouse_buttons = (False, False, False)
        slider.update((20 + slider.bg.width / 2, 140))
        self.assertEqual(slider.val, 50)
        self.host.flip()
        capture(self.host, "gui_widgets.png")
        assert_no_gl_error("GUI widget state frame")
        log("PASS: button/edit/slider state")

    def test_03_gui_performance_100_frames(self):
        metrics = measure_frames(lambda: (self._frame("original"), self.host.flip()))
        self.assertLess(metrics["average_ms"], 33.0)
        capture(self.host, "gui_performance_final.png")
        assert_no_gl_error("100 native GUI frames")

    def test_04_modal_inventory_render_and_state(self):
        from game.entity.Inventory import Inventory
        self.scene.inventory_textures = {"stone": self.gui.GUI_TEXTURES["button_bg_half"]}
        self.scene.player = SimpleNamespace(hp=20, is_spectator=False, inventory=None)
        inventory = Inventory(self.scene)
        self.scene.player.inventory = inventory
        inventory.initWindow()
        origin_x = self.scene.WIDTH // 2 - inventory.window.window.width // 2
        origin_y = self.scene.HEIGHT // 2 - inventory.window.window.height // 2
        slot_x, slot_y = origin_x + 14, origin_y + 282
        for offset_x, offset_y in ((1, 1), (34, 1), (1, 34), (34, 34), (17, 17)):
            with self.subTest(slot_offset=(offset_x, offset_y)):
                self.assertEqual(
                    inventory.window.cell_at((slot_x + offset_x, slot_y + offset_y)), 0,
                )
        self.assertIsNone(inventory.window.cell_at((-1000, -1000)))
        inventory.inventory[0] = ["stone", 2]
        inventory.showWindow()
        inventory.window.drawWindow()
        self.assertTrue(inventory.window.visible)
        self.assertFalse(self.scene.allowEvents["keyboardAndMouse"])
        self.host.flip()
        capture(self.host, "gui_inventory_modal.png")
        inventory.window.destroyWindow()
        self.assertTrue(self.scene.allowEvents["keyboardAndMouse"])
        assert_no_gl_error("modal inventory")

    def test_05_touch_shapes_and_input_state(self):
        from game.TouchControls import TouchControls
        self.scene.set2d = lambda: None
        player = SimpleNamespace(
            inventory=SimpleNamespace(window=None, showWindow=lambda: None),
            look=lambda _dx, _dy: None,
            mouseEvent=lambda *_args: None,
            touch_input=None,
        )
        controls = TouchControls(self.scene, player, is_gameplay=lambda: True, enabled=True)
        x, y = controls.joy_center
        controls.handle_mouse_press(x, y, 1)
        controls.handle_mouse_motion(x + controls.joy_radius * 0.7, y, True)
        self.assertGreater(player.touch_input.strafe, 0)
        controls.render()
        self.host.flip()
        capture(self.host, "gui_touch_controls.png")
        controls.handle_mouse_release(x, y, 1)
        self.assertEqual(player.touch_input.strafe, 0)
        assert_no_gl_error("touch controls")

    def test_06_pyglet_methods_are_not_monkey_patched(self):
        self.assertNotIn("fixed_function", pyglet.image.Texture.blit.__name__)
        self.assertNotIn("synced", pyglet.text.layout.TextLayout.draw.__name__)

    def test_07_escape_is_handled_without_closing_window(self):
        pressed = []
        self.host.event_handler = SimpleNamespace(
            on_key_press=lambda symbol, _modifiers: pressed.append(symbol),
        )
        try:
            self.host.window.dispatch_event("on_key_press", key.ESCAPE, 0)
            # Win32Window queues synthetic events; pump the queue just like the
            # real host loop instead of assuming dispatch_event is synchronous.
            self.host.window.dispatch_events()
            self.assertEqual(pressed, [key.ESCAPE])
            self.assertFalse(self.host.closed)
        finally:
            self.host.event_handler = None
            self.host.on_key_release(key.ESCAPE, 0)
            self.host.closed = False

    def test_08_drawable_cache_reuses_and_prunes(self):
        renderer = self.gui.renderer
        texture = self.gui.GUI_TEXTURES["black"]
        image = renderer.image(texture, 1, 2)
        label = renderer.text("HP", 3, 4)
        self.assertEqual(len(renderer._cache), 3)  # image, label, and shadow
        renderer.render()

        self.assertIs(renderer.image(texture, 1, 2), image)
        self.assertIs(renderer.text("HP", 3, 4), label)
        renderer.render()
        self.assertEqual(len(renderer._cache), 3)

        # No new draw calls means every cached object is stale after this pass.
        renderer.render()
        self.assertEqual(renderer._cache, {})
        self.assertEqual(renderer._drawables, [])

    def test_09_animated_text_scale_reuses_glyphs(self):
        renderer = self.gui.renderer
        label = renderer.text("Splash", 40, 40, size=30, scale=1.0)
        base_positions = label._ui_base_positions
        original = [positions[:] for _, positions in base_positions]
        renderer.render()

        scaled = renderer.text("Splash", 40, 40, size=30, scale=1.01)
        self.assertIs(scaled, label)
        self.assertIs(scaled._ui_base_positions, base_positions)
        self.assertEqual(scaled._ui_scale, 1.01)
        for vertex_list, positions in zip(scaled._vertex_lists, original):
            self.assertNotEqual(vertex_list.position[:], positions)
        renderer.render()

        restored = renderer.text("Splash", 40, 40, size=30, scale=1.0)
        self.assertIs(restored, label)
        for vertex_list, positions in zip(restored._vertex_lists, original):
            self.assertEqual(vertex_list.position[:], positions)


if __name__ == "__main__":
    unittest.main()
