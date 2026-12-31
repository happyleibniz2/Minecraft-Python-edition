"""Run the zero-window, no-audio engine overhaul suite."""

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["MINECRAFT_STRICT_HEADLESS"] = "1"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pyglet
pyglet.options["shadow_window"] = False
pyglet.options["headless"] = True
pyglet.options["audio"] = ("silent",)
pyglet.options["debug_gl"] = False


MODULES = (
    "tests.test_mod_manager",
    "tests.test_content_api",
    "tests.test_mod_menu",
    "tests.test_modern_ui",
    "tests.test_sodium_renderer",
    "tests.test_lithium_logic",
    "tests.test_starlight_lighting",
    "tests.test_memory_management",
    "tests.test_visual_effects_settings",
    "tests.test_mod_archives",
    "tests.test_audio_disabled",
    "tests.test_debug_overlay",
    "tests.test_lighting_regressions",
    "tests.test_startup_screen",
    "tests.test_world_library",
    "tests.test_world_menu",
    "tests.test_custom_content",
    "tests.test_launcher",
    "tests.test_shader_includes",
    "tests.test_integrated_engine",
    "tests.test_origin_mods",
    "tests.test_wildlife_mail",
    "tests.test_terrain_replay",
    "tests.test_client_ports",
    "tests.test_creative_inventory",
    "tests.test_gamemode_combat",
    "tests.test_player_quality",
    "tests.test_atmosphere",
    "tests.test_render_policy",
    "tests.test_weather",
    "tests.test_ambient",
    "tests.test_baked_ao",
    "tests.test_block_expansion",
    "tests.test_unloaded_terrain_guard",
    "tests.test_transit",
    "tests.test_train_motion",
    "tests.test_ysm_jei",
    "tests.test_dependency_update",
    "tests.test_checkpoint_gameplay",
    "tests.test_visuality_mod",
    "tests.test_tacz_mod",
    "tests.test_supplementaries_mod",
    "tests.test_placeholder_mod",
    "tests.test_runtime_paths",
    "tests.test_shaderpacks",
    "tests.test_xaerominimap",
    "tests.test_xaeroworldmap",
    "tests.test_visualworkbench",
    "tests.test_forgeconfigapiport",
    "tests.test_puzzleslib",
)


def main():
    # Fail before a regressed import can initialize a display or audio backend.
    forbidden_modules = {'pyglet.window', 'pyglet.media', 'pyglet.image', 'pyglet.resource', 'pyglet.display'}
    class NoDevices:
        def find_spec(self, fullname, path=None, target=None):
            if fullname in forbidden_modules:
                raise AssertionError(f'Forbidden in the zero-window suite: {fullname}')

    guard = NoDevices()
    sys.meta_path.insert(0, guard)
    try:
        suite = unittest.TestSuite()
        for name in MODULES:
            suite.addTests(unittest.defaultTestLoader.loadTestsFromName(name))
        result = unittest.TextTestRunner(verbosity=1).run(suite)
    finally:
        sys.meta_path.remove(guard)
    forbidden = sorted(forbidden_modules.intersection(sys.modules))
    if forbidden:
        result.errors.append((None, f"Display/image modules were initialized: {forbidden}"))
    success = result.wasSuccessful() and not forbidden and pyglet.options["headless"]
    print(
        f"ALL PHASES HEADLESS {'SUCCESS' if success else 'FAILED'}: "
        f"tests={result.testsRun}; failures={len(result.failures)}; "
        f"errors={len(result.errors)}; Pyglet windows=0; audio=disabled"
    )
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
