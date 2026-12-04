"""Synthetic mod fixtures shared by strict headless test modules."""

import json
import os


def write_mod(root, directory, manifest=None, code=""):
    path = os.path.join(root, directory)
    os.makedirs(path)
    mod_id = manifest.get("id", directory) if manifest else directory
    metadata = {
        "id": mod_id,
        "name": directory.replace("_", " ").title(),
        "version": "1.0.0",
        "author": "Test Author",
        "description": f"Description for {mod_id}",
        "dependencies": [],
        "sandbox": True,
    }
    if manifest:
        metadata.update(manifest)
    with open(os.path.join(path, "mod.json"), "w", encoding="utf-8") as handle:
        json.dump(metadata, handle)
    with open(os.path.join(path, "mod.py"), "w", encoding="utf-8") as handle:
        handle.write(code)
    return path


__all__ = ["write_mod"]
