"""Strict headless tests for both world-selection presentations."""

import json
import os
import tempfile
import unittest
from types import SimpleNamespace

import settings
from game.GUI.world_menu import WorldMenu
from game.world.WorldLibrary import WorldEntry


class _Renderer:
    def __init__(self):
        self.rectangles = []
        self.labels = []

    def rect(self, x, y, width, height, color=None, layer=10):
        self.rectangles.append((x, y, width, height, color, layer))

    def text(self, text, *_args, **_kwargs):
        self.labels.append(str(text))


class _Library:
    def __init__(self):
        self.worlds = [
            WorldEntry("/tmp/first", "First World", 1, 20, True),
            WorldEntry("/tmp/second", "Second World", 2, 10, False),
        ]

    def list_worlds(self):
        return list(self.worlds)


class WorldMenuTests(unittest.TestCase):
    def make_menu(self, style="minecraft"):
        renderer = _Renderer()
        scene = SimpleNamespace(WIDTH=854, HEIGHT=480)
        scene.gui = SimpleNamespace(renderer=renderer)
        played = []
        created = []
        menu = WorldMenu(
            scene, _Library(), on_play=played.append,
            on_create=lambda: created.append(True),
            style_provider=lambda: style,
        )
        menu.show()
        return menu, renderer, played, created

    def test_classic_is_default_and_selection_play_works(self):
        menu, renderer, played, _created = self.make_menu()
        self.assertEqual(menu.style, "minecraft")
        menu.update(0.2, (0, 0), None)
        menu.draw()
        self.assertIn("Minecraft interface", renderer.labels)
        self.assertIn("First World", renderer.labels)
        second_row = menu._row_box(1)
        menu.update(0.2, (second_row[0] + 5, second_row[1] + 5), 1)
        self.assertEqual(menu.selected.name, "Second World")
        play = menu._button_boxes()["play"]
        menu.update(0.2, (play[0] + 5, play[1] + 5), 1)
        self.assertEqual([entry.name for entry in played], ["Second World"])

    def test_modern_draw_and_create_callback(self):
        menu, renderer, _played, created = self.make_menu("modern")
        menu.update(0.2, (0, 0), None)
        menu.draw()
        self.assertIn("Modern interface", renderer.labels)
        create = menu._button_boxes()["create"]
        menu.update(0.2, (create[0] + 5, create[1] + 5), 1)
        self.assertEqual(created, [True])

    def test_style_validation_and_persistence(self):
        self.assertEqual(settings.validate_world_menu_style("invalid"), "minecraft")
        previous_file = settings.OPTIONS_FILE
        previous_style = settings.WORLD_MENU_STYLE
        try:
            with tempfile.TemporaryDirectory() as directory:
                settings.OPTIONS_FILE = os.path.join(directory, "options.json")
                settings.set_world_menu_style("modern")
                with open(settings.OPTIONS_FILE, encoding="utf-8") as handle:
                    self.assertEqual(json.load(handle)["world_menu_style"], "modern")
        finally:
            settings.OPTIONS_FILE = previous_file
            settings.WORLD_MENU_STYLE = previous_style

    def test_empty_world_list_disables_play(self):
        renderer = _Renderer()
        scene = SimpleNamespace(WIDTH=800, HEIGHT=600)
        scene.gui = SimpleNamespace(renderer=renderer)
        library = _Library()
        library.worlds = []
        menu = WorldMenu(scene, library)
        menu.show()
        menu.update(0.2, (0, 0), None)
        menu.draw()
        self.assertIn("No worlds yet", renderer.labels)
        self.assertIn("Create New World to begin.", renderer.labels)


if __name__ == "__main__":
    unittest.main()
