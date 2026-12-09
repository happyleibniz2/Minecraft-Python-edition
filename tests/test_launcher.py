"""Launcher side-effect and dependency-manifest regression tests."""

import ast
import sys
import unittest
from pathlib import Path
from unittest import mock

import start


ROOT = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def test_main_only_imports_the_game(self):
        fake_game = object()
        with mock.patch.dict(sys.modules, {"minecraft_main_program": fake_game}):
            self.assertIsNone(start.main())

    def test_launcher_has_no_install_or_system_probe_side_effects(self):
        source = (ROOT / "start.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        self.assertEqual(imported, {"minecraft_main_program"})
        for forbidden in ("subprocess", "psutil", "wmi", "systeminfo"):
            self.assertNotIn(forbidden, source)

    def test_multiplayer_dependency_is_declared(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        self.assertIn("cryptography>=41", requirements)


if __name__ == "__main__":
    unittest.main()
