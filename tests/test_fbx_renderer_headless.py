"""Strict automated coverage for the shared FBX renderer and character mod."""

import unittest
from pathlib import Path

from tests.fbx_harness import run_fbx_headless_test


class FBXRendererHeadlessTests(unittest.TestCase):
    def test_mod_discovers_self_contained_character_assets(self):
        import importlib.util

        root = Path(__file__).resolve().parents[1]
        entry = root / "mods" / "GenshinCharacters" / "mod.py"
        spec = importlib.util.spec_from_file_location("genshin_character_discovery", entry)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        definitions = module.discover_character_models()
        asset_root = root / "mods" / "GenshinCharacters" / "assets" / "Characters"
        copied_models = [path for path in asset_root.rglob("*") if path.suffix.lower() == ".fbx"]
        self.assertEqual(len(copied_models), 117)
        self.assertEqual(len(definitions), 116)
        self.assertEqual(len({Path(item[1]).relative_to(asset_root).parts[0] for item in definitions}), 96)
        self.assertEqual(len({item[0] for item in definitions}), len(definitions))
        self.assertTrue(all(Path(item[1]).is_file() for item in definitions))
        self.assertTrue(all("assets" in Path(item[1]).parts for item in definitions))

        class Registry:
            def __init__(self):
                self.entities = {}

            def register_entity(self, entity_id, factory):
                self.entities[entity_id] = factory

            def register_spawn_egg(self, *args):
                raise AssertionError("Headless registration attempted an image load")

        registry = Registry()
        previous = module.pyglet.options["headless"]
        module.pyglet.options["headless"] = True
        try:
            module.pre_init(registry)
        finally:
            module.pyglet.options["headless"] = previous
        self.assertEqual(len(registry.entities), len(definitions))

    def test_load_placeholder_render_frame_and_verify_geometry(self):
        stats = run_fbx_headless_test()
        self.assertGreater(stats["vertex_count"], 0)
        self.assertGreater(stats["triangle_count"], 0)
        self.assertEqual(stats["texture_resolution"], 4)
        self.assertTrue(stats["headless"])
        self.assertEqual(stats["audio"], ("silent",))
        self.assertEqual(stats["external_image_loads"], 0)
        self.assertEqual(stats["pyglet_windows"], 0)
        self.assertGreater(stats["changed_pixels"], 20)


if __name__ == "__main__":
    unittest.main()
