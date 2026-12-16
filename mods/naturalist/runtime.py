"""Runtime environment helpers with no rendering or audio initialization."""

import os
import sys


def strict_headless():
    """Return true for the project's zero-window test/headless contract.

    The environment guard also works before Pyglet is imported.  Normal mode is
    otherwise detected from the loader's existing Pyglet configuration.
    """
    value = os.environ.get("MINECRAFT_STRICT_HEADLESS", "").lower()
    if value in ("1", "true", "yes"):
        return True
    pyglet = sys.modules.get("pyglet")
    return bool(pyglet is not None and pyglet.options.get("headless", False))


__all__ = ["strict_headless"]
