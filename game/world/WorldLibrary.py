"""Save-directory catalog and metadata for the world selection screen."""

import json
import os
import re
import time
from dataclasses import dataclass


METADATA_FILENAME = "world.json"
SAVE_FILENAME = "world.dat"


@dataclass(frozen=True)
class WorldEntry:
    path: str
    name: str
    seed: object = None
    last_played: float = 0.0
    has_save: bool = False

    @property
    def folder(self):
        return os.path.basename(self.path)


def _default_name(path):
    folder = os.path.basename(os.path.normpath(path))
    if folder == "Current_world":
        return "Current World"
    return folder.replace("_", " ").replace("-", " ").strip() or "World"


def _read_metadata(path):
    filename = os.path.join(path, METADATA_FILENAME)
    try:
        with open(filename, "r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _write_metadata(path, metadata):
    os.makedirs(path, exist_ok=True)
    filename = os.path.join(path, METADATA_FILENAME)
    temporary = filename + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(metadata, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, filename)


def touch_world(path, name=None, seed=None, timestamp=None):
    """Atomically update display metadata after a successful world save."""
    path = os.path.abspath(os.fspath(path))
    metadata = _read_metadata(path)
    if name is not None:
        metadata["name"] = str(name).strip() or _default_name(path)
    metadata.setdefault("name", _default_name(path))
    if seed is not None:
        metadata["seed"] = seed
    metadata["last_played"] = float(time.time() if timestamp is None else timestamp)
    metadata["version"] = 1
    _write_metadata(path, metadata)
    return metadata


class WorldLibrary:
    """List and create independent world folders without loading their blocks."""

    def __init__(self, root="saves"):
        self.root = os.path.abspath(os.fspath(root))

    def entry(self, path):
        path = os.path.abspath(os.fspath(path))
        metadata = _read_metadata(path)
        save_filename = os.path.join(path, SAVE_FILENAME)
        has_save = os.path.isfile(save_filename) or os.path.isfile(save_filename+'.bak')
        if not has_save and not metadata:
            return None
        try:
            modified = os.path.getmtime(save_filename)
        except OSError:
            modified = 0.0
        try:
            last_played = float(metadata.get("last_played", modified))
        except (TypeError, ValueError):
            last_played = modified
        return WorldEntry(
            path=path,
            name=str(metadata.get("name") or _default_name(path)),
            seed=metadata.get("seed"),
            last_played=last_played,
            has_save=has_save,
        )

    def list_worlds(self):
        if not os.path.isdir(self.root):
            return []
        entries = []
        for folder in os.listdir(self.root):
            path = os.path.join(self.root, folder)
            if not os.path.isdir(path):
                continue
            entry = self.entry(path)
            if entry is not None:
                entries.append(entry)
        return sorted(entries, key=lambda item: (-item.last_played, item.name.lower()))

    def create_world(self, name, seed):
        """Reserve a unique world folder and write its seed/display metadata."""
        display_name = " ".join(str(name).split()) or "New World"
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", display_name).strip("_-")
        slug = slug[:40] or "world"
        os.makedirs(self.root, exist_ok=True)
        candidate = slug
        suffix = 2
        while os.path.exists(os.path.join(self.root, candidate)):
            candidate = f"{slug}_{suffix}"
            suffix += 1
        path = os.path.join(self.root, candidate)
        os.makedirs(path)
        metadata = touch_world(path, display_name, seed)
        return WorldEntry(path, display_name, seed, metadata["last_played"], False)


__all__ = [
    "METADATA_FILENAME", "WorldEntry", "WorldLibrary", "touch_world",
]
