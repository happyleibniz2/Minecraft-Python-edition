"""Headless procedural mod-menu interaction tests."""

import os
import tempfile
import unittest
from types import SimpleNamespace

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.GUI.mod_menu import ModMenu
from game.Mod.forge.mod_manager import ModManager
from tests.mod_test_utils import write_mod


class RecordingRenderer:
    def __init__(self):
        self.rectangles = []
        self.labels = []

    def rect(self, x, y, width, height, color=None, layer=10):
        self.rectangles.append((x, y, width, height, color, layer))

    def text(self, text, x, y, **kwargs):
        self.labels.append(str(text))

    def image(self, *_args, **_kwargs):
        raise AssertionError("The procedural mod menu must not read/draw images")


class ModMenuTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.mods_path = os.path.join(self.temp.name, "mods")
        os.makedirs(self.mods_path)
        self.manager = None

    def tearDown(self):
        if self.manager is not None:
            self.manager.close()
        self.temp.cleanup()
        assert_headless(self, image_modules=True)

    def make_menu(self, width=800, height=600):
        scene = SimpleNamespace(
            WIDTH=width, HEIGHT=height,
            gui=SimpleNamespace(renderer=RecordingRenderer()),
        )
        self.manager = ModManager(gl=SimpleNamespace(mod_entity_types={}),
                                  mods_path=self.mods_path)
        return ModMenu(scene, self.manager), scene.gui.renderer

    def test_entries_and_details_render_all_required_metadata(self):
        write_mod(
            self.mods_path, "detail_mod",
            {
                "author": "UI Author",
                "description": "Visible description",
                "documentation": "mods/docs/API.md",
                "permissions": ["network"],
            },
        )
        menu, renderer = self.make_menu()
        menu.draw()
        labels = "\n".join(renderer.labels)
        for expected in (
            "Detail Mod", "v1.0.0", "UI Author", "Visible description",
            "Enabled", "Docs: mods/docs/API.md", "Dependency tree", "network",
        ):
            self.assertIn(expected, labels)
        self.assertIn("network", menu._permission_hitboxes)
        permission_box = menu._permission_hitboxes["network"]
        menu.update(0, (permission_box[0] + 2, permission_box[1] + 2), 1)
        self.assertIn("network", self.manager.granted_permissions("detail_mod"))

    def test_scrolling_selection_and_toggle(self):
        for name in ("alpha", "beta", "gamma"):
            write_mod(self.mods_path, name)
        menu, _renderer = self.make_menu(width=640, height=240)
        self.assertEqual(menu.visible_rows, 1)
        menu.update(0, (20, 90), 5)
        self.assertEqual(menu.scroll, 1)
        menu.draw()
        row = menu._row_box(0)
        menu.update(0, (row[0] + 8, row[1] + 8), 1)
        self.assertEqual(menu.selected_id, "beta")
        toggle = menu._toggle_box(0)
        menu.update(0, (toggle[0] + 4, toggle[1] + 4), 1)
        self.assertFalse(self.manager.get_record("beta").enabled)
        self.assertEqual(menu.selected_id, "beta")

    def test_back_callback_and_empty_state(self):
        menu, renderer = self.make_menu()
        called = []
        menu.on_back = lambda: called.append(True)
        menu.draw()
        self.assertIn("No mods installed", renderer.labels)
        back = menu._back_box()
        menu.update(0, (back[0] + 4, back[1] + 4), 1)
        self.assertEqual(called, [True])

    def test_config_section_renders_and_edits_settings(self):
        write_mod(self.mods_path, "cfg_mod")
        menu, renderer = self.make_menu()
        self.manager.register_setting(
            "cfg_mod", "effects", "Particle effects", "bool", True)
        self.manager.register_setting(
            "cfg_mod", "quality", "Quality", "choice", "high",
            choices=["low", "high"])
        self.manager.register_setting(
            "cfg_mod", "radius", "Radius", "int", 32, minimum=8, maximum=64)
        menu.selected_id = "cfg_mod"
        menu.draw()
        labels = "\n".join(renderer.labels)
        for expected in ("Configuration", "Particle effects", "Quality", "Radius"):
            self.assertIn(expected, labels)
        self.assertEqual(
            set(menu._setting_hitboxes), {"effects", "quality", "radius"})

        # Bool row toggles on click.
        row = menu._setting_hitboxes["effects"]["row"]
        menu.update(0, (row[0] + 5, row[1] + 5), 1)
        self.assertFalse(self.manager.get_setting("cfg_mod", "effects"))

        # Choice row cycles to the next option.
        menu.draw()
        row = menu._setting_hitboxes["quality"]["row"]
        menu.update(0, (row[0] + 5, row[1] + 5), 1)
        self.assertEqual(self.manager.get_setting("cfg_mod", "quality"), "low")

        # Numeric row steps with the + / - buttons.
        menu.draw()
        plus = menu._setting_hitboxes["radius"]["plus"]
        menu.update(0, (plus[0] + 3, plus[1] + 3), 1)
        self.assertEqual(self.manager.get_setting("cfg_mod", "radius"), 33)
        menu.draw()
        minus = menu._setting_hitboxes["radius"]["minus"]
        menu.update(0, (minus[0] + 3, minus[1] + 3), 1)
        self.assertEqual(self.manager.get_setting("cfg_mod", "radius"), 32)

    def test_restart_prompt_appears_after_disabling(self):
        write_mod(self.mods_path, "toggle_mod")
        menu, renderer = self.make_menu()
        menu.draw()
        self.assertNotIn("Restart required", "\n".join(renderer.labels))
        self.manager.set_enabled("toggle_mod", False)
        menu.refresh()
        menu.draw()
        labels = "\n".join(renderer.labels)
        self.assertIn("Restart required", labels)
        self.assertIn("toggle_mod", labels)


if __name__ == "__main__":
    unittest.main()
