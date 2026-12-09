"""Launcher for Minecraft Python Edition.

Install dependencies explicitly with ``python -m pip install -r requirements.txt``
before running the game.  The launcher deliberately performs no package
installation, system-information collection, or other machine mutation.

The body is guarded by ``if __name__ == "__main__"`` because Windows
multiprocessing re-imports the entry point in every worker process.  Without
the guard, each worker would start a second copy of the game instead of just
generating chunks.
"""


def main():
    """Start the game using the already-installed project dependencies."""
    import minecraft_main_program  # noqa: F401


if __name__ == "__main__":
    main()
