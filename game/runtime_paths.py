"""Filesystem locations for a running — or compiled/packaged — game instance.

Run from a source checkout the project root anchors everything, exactly as a
normal ``python minecraft_main_program.py`` launch expects.  Compiled into a
standalone executable (PyInstaller, Nuitka, cx_Freeze, ...) the picture changes
twice over:

* the bundle is **read-only** (PyInstaller onefile extracts it to a temporary
  ``sys._MEIPASS`` that is deleted on exit), and
* the working directory is whatever the launcher happened to use, so the
  CWD-relative paths the game uses for its bundled art would miss.

This module splits the two concerns cleanly:

* **read-only bundled assets** (textures, shaders, sounds, languages) resolve
  through :func:`resource_dir` — the bundle when packaged, the project root
  from source;
* **user-writable game data** (mods, saves, logs, options) anchors to
  :func:`game_base_dir` — the *executable's own directory* when packaged, the
  project root from source.

That split is what makes a compiled game moddable: players drop mod folders
into the ``mods`` directory sitting next to the executable and the mod loader
picks them up at startup, while the game keeps writing saves/options/logs
beside itself instead of into a read-only bundle or an arbitrary CWD.
"""

import os
import shutil
import sys


def is_frozen():
    """True when running as a compiled/packaged executable.

    Covers PyInstaller/cx_Freeze/py2app (``sys.frozen``) and Nuitka (the
    ``__compiled__`` marker it injects into each compiled module).
    """
    if getattr(sys, "frozen", False):
        return True
    return "__compiled__" in globals()


def bundle_dir():
    """Read-only directory holding packaged data, or ``None`` when not bundled.

    PyInstaller exposes ``sys._MEIPASS``; onedir builds and Nuitka keep data
    beside the executable, which :func:`game_base_dir`/``resource_dir`` already
    cover, so ``None`` simply means "no separate bundle directory".
    """
    meipass = getattr(sys, "_MEIPASS", None)
    return os.path.abspath(meipass) if meipass else None


def _project_root():
    """The repository root: the parent of the ``game`` package."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def game_base_dir():
    """Anchor for user-writable game data (mods, saves, logs, options).

    Compiled: the executable's directory.  Source: the project root, so paths
    match a normal run from a checkout.
    """
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return _project_root()


def resource_dir():
    """Anchor for read-only bundled assets.

    Compiled: the bundle directory (``_MEIPASS``) when present, else the
    executable directory (onedir).  Source: the project root.
    """
    if is_frozen():
        return bundle_dir() or os.path.dirname(os.path.abspath(sys.executable))
    return _project_root()


def mods_dir():
    """Directory scanned for mods; created on demand so players have a target."""
    return os.path.join(game_base_dir(), "mods")


def logs_dir():
    return os.path.join(game_base_dir(), "logs")


def saves_dir():
    return os.path.join(game_base_dir(), "saves")


def options_file():
    return os.path.join(game_base_dir(), "gui", "options.json")


def bundled_mods_dir():
    """Bundled default-mods folder inside the package, or ``None`` if absent."""
    candidate = os.path.join(resource_dir(), "mods")
    return candidate if os.path.isdir(candidate) else None


def ensure_runtime_dirs():
    """Create the user-writable directories the game needs at startup."""
    for path in (mods_dir(), logs_dir(), saves_dir(),
                 os.path.join(game_base_dir(), "gui")):
        os.makedirs(path, exist_ok=True)


def install_default_mods():
    """Seed the user mods folder from bundled defaults on first run.

    Only copies when the game is compiled, a bundled ``mods`` folder exists and
    the user-facing one is still empty — so player-added or modified mods are
    never overwritten.  Returns the installed entry names (empty otherwise).
    """
    target = mods_dir()
    source = bundled_mods_dir()
    os.makedirs(target, exist_ok=True)
    if not is_frozen() or not source or os.listdir(target):
        return []
    installed = []
    for entry in sorted(os.listdir(source)):
        src = os.path.join(source, entry)
        dst = os.path.join(target, entry)
        if os.path.isdir(src):
            shutil.copytree(src, dst)
        elif not os.path.exists(dst):
            shutil.copy2(src, dst)
        installed.append(entry)
    return installed


__all__ = [
    "is_frozen", "bundle_dir", "game_base_dir", "resource_dir", "mods_dir",
    "logs_dir", "saves_dir", "options_file", "bundled_mods_dir",
    "ensure_runtime_dirs", "install_default_mods",
]