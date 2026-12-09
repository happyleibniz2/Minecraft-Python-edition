"""GL-free tests for safe GLSL include expansion."""

import tempfile
import unittest
from pathlib import Path

from game.shader_utils import resolve_shader_includes


class ShaderIncludeTests(unittest.TestCase):
    def test_absolute_and_relative_includes_expand_recursively(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "nested").mkdir()
            (root / "config.glsl").write_text("const int VALUE = 7;\n", encoding="utf-8")
            (root / "nested" / "local.glsl").write_text(
                '#include "/config.glsl"\nconst int LOCAL = 3;\n', encoding="utf-8"
            )
            source = resolve_shader_includes(
                '#version 330 core\n#include "nested/local.glsl"\nvoid main() {}\n', root
            )
        self.assertEqual(
            source,
            "#version 330 core\nconst int VALUE = 7;\n\n"
            "const int LOCAL = 3;\n\nvoid main() {}\n",
        )

    def test_include_cycle_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.glsl").write_text('#include "b.glsl"', encoding="utf-8")
            (root / "b.glsl").write_text('#include "a.glsl"', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Cyclic shader include"):
                resolve_shader_includes('#include "a.glsl"', root)

    def test_include_cannot_escape_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "shaders"
            root.mkdir()
            with self.assertRaisesRegex(ValueError, "escapes"):
                resolve_shader_includes('#include "../secret.glsl"', root)


if __name__ == "__main__":
    unittest.main()
