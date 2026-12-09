"""Share strict zero-window checks without conflicting with rendering tests."""

import os
import sys

import pyglet
pyglet.options["shadow_window"] = False


def _strict_requested():
    value = os.environ.get("MINECRAFT_STRICT_HEADLESS")
    if value is not None:
        return value.lower() in ("1", "true", "yes")
    # Direct unittest execution remains strict.  The combined pytest/unittest
    # runners import tests.headless first and intentionally use invisible WGL on
    # Windows, so their rendering tests cannot also satisfy zero-window checks.
    return "tests.headless" not in sys.modules


STRICT = _strict_requested()


def configure_pyglet(pyglet):
    """Apply common silent settings and strict mode only when requested."""
    pyglet.options["shadow_window"] = False
    pyglet.options["audio"] = ("silent",)
    if STRICT:
        pyglet.options["headless"] = True


def assert_headless(test_case, *, image_modules=False):
    """Enforce zero-window invariants in strict sessions, not mixed GL runs."""
    if not STRICT:
        return
    test_case.assertTrue(pyglet.options["headless"])
    test_case.assertNotIn("pyglet.window", sys.modules)
    if image_modules:
        test_case.assertNotIn("pyglet.image", sys.modules)
        test_case.assertNotIn("pyglet.resource", sys.modules)
