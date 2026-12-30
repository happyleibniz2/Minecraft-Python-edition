"""Shaderpack discovery, format detection and terrain-source loading.

A shaderpack lives in ``shaderpacks/<name>/`` with a ``shaders/`` directory.
Two authoring formats are supported — the two ways mod developers ship shaders:

* ``native`` ("ours"): a ``shaderpack.json`` manifest (name/description/metadata)
  plus ``shaders/``.  This is the engine's own format for packs authored against
  it.
* ``optifine``: a vanilla/Iris/OptiFine layout (``shaders/gbuffers_terrain.vsh``
  and ``.fsh``, optionally ``shaders.properties``).  This is the Modrinth /
  CurseForge format (BSL, Complimentary, ...), so those packs drop in unchanged.

Pure Python (no GL imports) so discovery and format detection are
headless-testable; compiling and drawing happen in the renderer and the iris
terrain-pass integration.
"""

import json
from dataclasses import dataclass
from pathlib import Path

NATIVE = "native"
OPTIFINE = "optifine"
TERRAIN_STAGES = ("gbuffers_terrain.vsh", "gbuffers_terrain.fsh")
MANIFEST = "shaderpack.json"


@dataclass(frozen=True)
class ShaderPack:
    """One discovered shaderpack folder and its detected format."""

    name: str
    path: Path
    type: str
    description: str = ""

    @property
    def is_native(self):
        return self.type == NATIVE

    @property
    def shaders_dir(self):
        return self.path / "shaders"


def _read_manifest(pack_dir):
    path = pack_dir / MANIFEST
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def classify(pack_dir):
    """Return ``(type, description)`` for a pack folder, or ``None`` when it has
    no usable terrain shader.

    A ``shaderpack.json`` manifest marks a pack *native*; otherwise a
    ``shaders/gbuffers_terrain.vsh``/``.fsh`` pair marks it *OptiFine/Iris*.
    """
    pack_dir = Path(pack_dir)
    if not pack_dir.is_dir():
        return None
    manifest = _read_manifest(pack_dir)
    if manifest is not None:
        return NATIVE, str(manifest.get("description", ""))
    shaders = pack_dir / "shaders"
    if all((shaders / stage).is_file() for stage in TERRAIN_STAGES):
        return OPTIFINE, ""
    return None


def discover(root):
    """List usable shaderpacks under ``root`` in deterministic order."""
    root = Path(root)
    if not root.is_dir():
        return []
    packs = []
    for entry in sorted(root.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
        if entry.name.startswith("."):
            continue
        info = classify(entry)
        if info is None:
            continue
        type_, description = info
        packs.append(ShaderPack(name=entry.name, path=entry, type=type_,
                                description=description))
    return packs


def terrain_sources(pack):
    """``(vertex, fragment)`` terrain shader source for a pack, includes resolved.

    ``pack`` is a :class:`ShaderPack` or a path to a pack folder.
    """
    from game.shader_utils import resolve_shader_includes
    path = Path(pack.path if isinstance(pack, ShaderPack) else pack)
    root = path / "shaders"
    return tuple(
        resolve_shader_includes((root / stage).read_text(encoding="utf-8"), root)
        for stage in TERRAIN_STAGES
    )


__all__ = ["NATIVE", "OPTIFINE", "TERRAIN_STAGES", "MANIFEST", "ShaderPack",
           "classify", "discover", "terrain_sources"]