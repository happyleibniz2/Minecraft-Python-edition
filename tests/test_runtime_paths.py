"""Headless tests for freeze-aware runtime path resolution.

Covers both worlds without ever launching a window: running from a source
checkout (project root anchors everything) and running as a compiled executable
(the executable directory anchors writable data, the bundle anchors read-only
assets), including first-run installation of bundled default mods.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game import runtime_paths


class SourcePathTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self)

    def test_not_frozen_from_source(self):
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertFalse(runtime_paths.is_frozen())

    def test_project_root_anchors_everything(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(runtime_paths.__file__)))
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertEqual(runtime_paths.game_base_dir(), root)
            self.assertEqual(runtime_paths.resource_dir(), root)
            self.assertEqual(runtime_paths.mods_dir(), os.path.join(root, "mods"))
            self.assertEqual(runtime_paths.logs_dir(), os.path.join(root, "logs"))
            self.assertEqual(runtime_paths.saves_dir(), os.path.join(root, "saves"))
            self.assertEqual(runtime_paths.options_file(),
                             os.path.join(root, "gui", "options.json"))

    def test_install_default_mods_is_noop_from_source(self):
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertEqual(runtime_paths.install_default_mods(), [])

    def test_shaderpacks_and_resourcepacks_dirs(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(runtime_paths.__file__)))
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertEqual(runtime_paths.shaderpacks_dir(),
                             os.path.join(root, "shaderpacks"))
            self.assertEqual(runtime_paths.resourcepacks_dir(),
                             os.path.join(root, "resourcepacks"))
            self.assertEqual(runtime_paths.install_default_shaderpacks(), [])


class FrozenPathTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = os.path.realpath(self.temp.name)
        self.exe_dir = os.path.join(root, "game")
        self.bundle = os.path.join(root, "bundle")
        os.makedirs(self.exe_dir)
        os.makedirs(self.bundle)
        self.exe = os.path.join(self.exe_dir, "game.exe")

    def tearDown(self):
        self.temp.cleanup()
        assert_headless(self)

    def _frozen(self):
        return (
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "executable", self.exe, create=True),
            mock.patch.object(sys, "_MEIPASS", self.bundle, create=True),
        )

    def test_frozen_resolution(self):
        first, second, third = self._frozen()
        with first, second, third:
            self.assertTrue(runtime_paths.is_frozen())
            self.assertEqual(runtime_paths.game_base_dir(), self.exe_dir)
            self.assertEqual(runtime_paths.resource_dir(), self.bundle)
            self.assertEqual(runtime_paths.bundle_dir(), self.bundle)
            self.assertEqual(runtime_paths.mods_dir(), os.path.join(self.exe_dir, "mods"))
            self.assertEqual(runtime_paths.logs_dir(), os.path.join(self.exe_dir, "logs"))
            self.assertEqual(runtime_paths.saves_dir(), os.path.join(self.exe_dir, "saves"))

    def test_frozen_without_bundle_falls_back_to_exe_dir(self):
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable", self.exe, create=True), \
                mock.patch.object(sys, "_MEIPASS", None, create=True):
            self.assertIsNone(runtime_paths.bundle_dir())
            self.assertEqual(runtime_paths.resource_dir(), self.exe_dir)

    def test_install_default_mods_copies_bundled_folder(self):
        bundled = os.path.join(self.bundle, "mods", "demo_mod")
        os.makedirs(bundled)
        with open(os.path.join(bundled, "mod.json"), "w", encoding="utf-8") as handle:
            handle.write('{"id":"demo_mod"}')
        first, second, third = self._frozen()
        with first, second, third:
            self.assertEqual(runtime_paths.install_default_mods(), ["demo_mod"])
            self.assertTrue(os.path.isfile(os.path.join(
                self.exe_dir, "mods", "demo_mod", "mod.json")))

    def test_install_default_mods_never_overwrites_player_mods(self):
        os.makedirs(os.path.join(self.exe_dir, "mods", "player_mod"))
        os.makedirs(os.path.join(self.bundle, "mods", "demo_mod"))
        first, second, third = self._frozen()
        with first, second, third:
            self.assertEqual(runtime_paths.install_default_mods(), [])
            self.assertFalse(os.path.exists(os.path.join(
                self.exe_dir, "mods", "demo_mod")))

    def test_frozen_shaderpacks_and_resourcepacks_dirs(self):
        first, second, third = self._frozen()
        with first, second, third:
            self.assertEqual(runtime_paths.shaderpacks_dir(),
                             os.path.join(self.exe_dir, "shaderpacks"))
            self.assertEqual(runtime_paths.resourcepacks_dir(),
                             os.path.join(self.exe_dir, "resourcepacks"))

    def test_install_default_shaderpacks_seeds_bundled(self):
        os.makedirs(os.path.join(self.bundle, "shaderpacks", "Amber", "shaders"))
        first, second, third = self._frozen()
        with first, second, third:
            self.assertEqual(runtime_paths.install_default_shaderpacks(), ["Amber"])
            self.assertTrue(os.path.isdir(os.path.join(
                self.exe_dir, "shaderpacks", "Amber")))

    def test_ensure_runtime_dirs_creates_writable_tree(self):
        first, second, third = self._frozen()
        with first, second, third:
            runtime_paths.ensure_runtime_dirs()
            for name in ("mods", "shaderpacks", "resourcepacks", "logs",
                         "saves", "gui"):
                self.assertTrue(os.path.isdir(os.path.join(self.exe_dir, name)))


if __name__ == "__main__":
    unittest.main()