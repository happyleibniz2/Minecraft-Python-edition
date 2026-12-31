"""Headless tests for the shaderpack system.

Covers the engine-level pieces added for the selectable-shaderpack feature:
format detection (native ``shaderpack.json`` vs OptiFine/Iris ``shaders/``),
terrain-source loading, ``settings.SHADERPACK`` persistence, and the
Iris-style selection menu (draw + click-to-activate + back).
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from zipfile import ZipFile

import pyglet
pyglet.options["shadow_window"] = False
from tests.strict_mode import assert_headless, configure_pyglet
configure_pyglet(pyglet)

import settings
from game import runtime_paths, shaderpacks
from game.GUI.shaderpack_menu import ShaderpackMenu


VERTEX = "#version 120\nvoid main() { gl_Position = ftransform(); }"
FRAGMENT = "#version 120\nvoid main() { gl_FragColor = vec4(1.0); }"


def make_pack(root, name, native=False, description=""):
    pack = Path(root) / name
    (pack / "shaders").mkdir(parents=True, exist_ok=True)
    (pack / "shaders" / "gbuffers_terrain.vsh").write_text(VERTEX, encoding="utf-8")
    (pack / "shaders" / "gbuffers_terrain.fsh").write_text(FRAGMENT, encoding="utf-8")
    if native:
        (pack / "shaderpack.json").write_text(
            json.dumps({"name": name, "description": description}),
            encoding="utf-8")
    return pack


class RecordingRenderer:
    def __init__(self):
        self.rectangles = []
        self.labels = []

    def rect(self, x, y, width, height, color=None, layer=10):
        self.rectangles.append((x, y, width, height, color, layer))

    def text(self, text, x, y, **kwargs):
        self.labels.append(str(text))

    def image(self, *_args, **_kwargs):
        raise AssertionError("The shaderpack menu must not draw images")


class ShaderpackDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()
        assert_headless(self)

    def test_detects_native_and_optifine_formats(self):
        make_pack(self.root, "bsl_like", native=False)
        make_pack(self.root, "my_native", native=True, description="Mine")
        (self.root / "broken").mkdir()  # no shaders -> unusable
        packs = {pack.name: pack for pack in shaderpacks.discover(self.root)}
        self.assertEqual(set(packs), {"bsl_like", "my_native"})
        self.assertEqual(packs["bsl_like"].type, shaderpacks.OPTIFINE)
        self.assertFalse(packs["bsl_like"].is_native)
        self.assertTrue(packs["my_native"].is_native)
        self.assertEqual(packs["my_native"].description, "Mine")

    def test_missing_root_is_empty(self):
        self.assertEqual(shaderpacks.discover(self.root / "nope"), [])

    def test_terrain_sources_load(self):
        make_pack(self.root, "pack")
        info = shaderpacks.discover(self.root)[0]
        vertex, fragment = shaderpacks.terrain_sources(info)
        self.assertIn("gl_Position", vertex)
        self.assertIn("gl_FragColor", fragment)


class ShaderpackZipTests(unittest.TestCase):
    """Modrinth/CurseForge packs arrive as .zip archives; they must load."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()
        assert_headless(self)

    @staticmethod
    def _write_zip(zip_path, entries):
        with ZipFile(zip_path, "w") as archive:
            for name, content in entries.items():
                archive.writestr(name, content)

    @staticmethod
    def _terrain_entries(prefix=""):
        return {
            f"{prefix}shaders/gbuffers_terrain.vsh": VERTEX,
            f"{prefix}shaders/gbuffers_terrain.fsh": FRAGMENT,
        }

    def test_discover_and_load_optifine_zip(self):
        self._write_zip(self.root / "bsl.zip", self._terrain_entries())
        packs = shaderpacks.discover(self.root)
        self.assertEqual([pack.name for pack in packs], ["bsl"])
        self.assertEqual(packs[0].type, shaderpacks.OPTIFINE)
        vertex, fragment = shaderpacks.terrain_sources(packs[0])
        self.assertIn("gl_Position", vertex)
        self.assertIn("gl_FragColor", fragment)
        # Extraction lives in a hidden folder, so it is never re-discovered.
        self.assertTrue((self.root / ".extracted" / "bsl").is_dir())

    def test_discover_nested_zip_layout(self):
        # Some archives nest everything under a single top-level folder.
        self._write_zip(self.root / "nested.zip",
                        self._terrain_entries(prefix="Complimentary-1.3/"))
        packs = shaderpacks.discover(self.root)
        self.assertEqual([pack.name for pack in packs], ["nested"])
        self.assertIn("gl_Position", shaderpacks.terrain_sources(packs[0])[0])

    def test_native_manifest_zip(self):
        entries = self._terrain_entries()
        entries["shaderpack.json"] = json.dumps({"description": "Zipped"})
        self._write_zip(self.root / "native.zip", entries)
        packs = shaderpacks.discover(self.root)
        self.assertEqual(packs[0].type, shaderpacks.NATIVE)
        self.assertEqual(packs[0].description, "Zipped")

    def test_zip_without_shaders_is_ignored(self):
        self._write_zip(self.root / "junk.zip", {"readme.txt": "hi"})
        self.assertEqual(shaderpacks.discover(self.root), [])

    def test_corrupt_zip_is_ignored(self):
        (self.root / "broken.zip").write_bytes(b"not a zip")
        self.assertEqual(shaderpacks.discover(self.root), [])

    def test_edited_zip_is_reextracted(self):
        zip_path = self.root / "pack.zip"
        self._write_zip(zip_path, self._terrain_entries())
        packs = shaderpacks.discover(self.root)
        self.assertIn("gl_Position", shaderpacks.terrain_sources(packs[0])[0])
        # A changed archive (size and mtime) invalidates the extraction marker.
        entries = self._terrain_entries()
        entries["shaders/gbuffers_terrain.vsh"] = \
            "#version 120\nvoid main() { gl_Position = vec4(9.0); }"
        self._write_zip(zip_path, entries)
        os.utime(zip_path, (1000000000, 1000000000))
        packs = shaderpacks.discover(self.root)
        self.assertIn("vec4(9.0)", shaderpacks.terrain_sources(packs[0])[0])

    def test_zip_slip_entries_are_skipped(self):
        entries = self._terrain_entries()
        entries["../escaped.txt"] = "bad"
        self._write_zip(self.root / "evil.zip", entries)
        packs = shaderpacks.discover(self.root)
        self.assertEqual([pack.name for pack in packs], ["evil"])
        self.assertFalse((self.root / ".extracted" / "escaped.txt").exists())


class ShaderpackSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self._options = settings.OPTIONS_FILE
        self._shaderpack = settings.SHADERPACK
        settings.OPTIONS_FILE = os.path.join(self.temp.name, "options.json")

    def tearDown(self):
        settings.OPTIONS_FILE = self._options
        settings.SHADERPACK = self._shaderpack
        self.temp.cleanup()
        assert_headless(self)

    def test_shaderpack_persists(self):
        settings.set_shaderpack("bsl_like")
        self.assertEqual(settings.SHADERPACK, "bsl_like")
        self.assertEqual(settings.load_options().get("shaderpack"), "bsl_like")
        settings.set_shaderpack(None)
        self.assertIsNone(settings.SHADERPACK)


class ShaderpackMenuTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        make_pack(self.root, "amber", native=False)
        make_pack(self.root, "native_demo", native=True, description="Demo")
        self._dir = mock.patch.object(runtime_paths, "shaderpacks_dir",
                                      lambda: str(self.root))
        self._dir.start()
        self._options = settings.OPTIONS_FILE
        self._shaderpack = settings.SHADERPACK
        settings.OPTIONS_FILE = os.path.join(self.temp.name, "options.json")
        settings.SHADERPACK = None

    def tearDown(self):
        self._dir.stop()
        settings.OPTIONS_FILE = self._options
        settings.SHADERPACK = self._shaderpack
        self.temp.cleanup()
        assert_headless(self)

    def make_menu(self, width=800, height=600, on_back=None):
        renderer = RecordingRenderer()
        scene = SimpleNamespace(WIDTH=width, HEIGHT=height,
                                gui=SimpleNamespace(renderer=renderer))
        return ShaderpackMenu(scene, on_back=on_back), renderer

    def _row_of(self, menu, name):
        for index in range(len(menu.packs)):
            if menu.packs[index].name == name:
                return menu._row_box(index)
        return None

    def test_draw_lists_packs_with_formats(self):
        menu, renderer = self.make_menu()
        menu.draw()
        labels = "\n".join(renderer.labels)
        self.assertIn("amber", labels)
        self.assertIn("native_demo", labels)
        self.assertIn("OptiFine / Iris", labels)
        self.assertIn("Demo", labels)

    def test_click_activates_pack(self):
        menu, _renderer = self.make_menu()
        menu.draw()
        box = self._row_of(menu, "amber")
        self.assertIsNotNone(box)
        event = menu.update(0, (box[0] + box[2] / 2, box[1] + box[3] / 2), 1)
        self.assertEqual(event, "select")
        self.assertEqual(settings.SHADERPACK, "amber")
        self.assertEqual(menu.selected, "amber")

    def test_click_active_pack_clears_selection(self):
        settings.SHADERPACK = "amber"
        menu, _renderer = self.make_menu()
        menu.draw()
        box = self._row_of(menu, "amber")
        menu.update(0, (box[0] + 5, box[1] + 5), 1)
        self.assertIsNone(settings.SHADERPACK)

    def test_back_button(self):
        called = []
        menu, _renderer = self.make_menu(on_back=lambda: called.append(True))
        menu.draw()
        back = menu.back_box()
        menu.update(0, (back[0] + 5, back[1] + 5), 1)
        self.assertEqual(called, [True])


if __name__ == "__main__":
    unittest.main()