"""Tests for world-folder discovery and non-destructive world creation."""

import os
import tempfile
import unittest

from game.world.WorldLibrary import WorldLibrary, touch_world


class WorldLibraryTests(unittest.TestCase):
    def test_create_list_and_legacy_world_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            library = WorldLibrary(root)
            first = library.create_world("My World", 123)
            second = library.create_world("My World", 456)
            self.assertNotEqual(first.path, second.path)
            self.assertEqual(second.name, "My World")
            self.assertFalse(first.has_save)

            with open(os.path.join(first.path, "world.dat"), "wb") as handle:
                handle.write(b"save")
            touch_world(first.path, first.name, first.seed, timestamp=100)
            touch_world(second.path, second.name, second.seed, timestamp=200)

            legacy = os.path.join(root, "Current_world")
            os.makedirs(legacy)
            with open(os.path.join(legacy, "world.dat"), "wb") as handle:
                handle.write(b"legacy")
            touch_world(legacy, timestamp=50)

            worlds = library.list_worlds()
            self.assertEqual(worlds[0].name, "My World")
            self.assertEqual(worlds[0].last_played, 200)
            self.assertTrue(library.entry(first.path).has_save)
            legacy_entry = library.entry(legacy)
            self.assertEqual(legacy_entry.name, "Current World")

    def test_empty_and_invalid_directories_are_ignored(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "not_a_world"))
            self.assertEqual(WorldLibrary(root).list_worlds(), [])


if __name__ == "__main__":
    unittest.main()
