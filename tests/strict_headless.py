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
)


def main():
    suite = unittest.TestSuite()
    for name in MODULES:
        suite.addTests(unittest.defaultTestLoader.loadTestsFromName(name))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    forbidden = [name for name in ("pyglet.window", "pyglet.image", "pyglet.resource")
                 if name in sys.modules]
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
