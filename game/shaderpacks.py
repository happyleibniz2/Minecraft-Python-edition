"""Shaderpack discovery, format detection and terrain-source loading.

A shaderpack lives in ``shaderpacks/<name>/`` with a ``shaders/`` directory,
or arrives as a ``shaderpacks/<name>.zip`` — the format Modrinth and
CurseForge distribute.  Zips are extracted (once, refreshed when the archive
changes) into ``shaderpacks/.extracted/<name>/`` so every downstream consumer
— include resolution, the pack menu, the iris terrain pass — sees plain
folders.  Two authoring formats are supported, the two ways mod developers
ship shaders:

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
import shutil
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile

NATIVE = "native"
OPTIFINE = "optifine"
TERRAIN_STAGES = ("gbuffers_terrain.vsh", "gbuffers_terrain.fsh")
MANIFEST = "shaderpack.json"
EXTRACT_DIR = ".extracted"
MARKER = ".shaderpack_src"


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


def _looks_like_pack(directory):
    """True when a folder holds a manifest or the terrain shader pair."""
    return ((directory / MANIFEST).is_file()
            or all((directory / "shaders" / stage).is_file()
                   for stage in TERRAIN_STAGES))


def _resolve_pack_dir(extracted):
    """Point at the real pack folder inside an extracted zip.

    Modrinth/CurseForge archives either hold ``shaders/`` at the zip root or
    nest everything under one top-level folder; both are accepted.
    """
    if _looks_like_pack(extracted):
        return extracted
    try:
        subdirs = [entry for entry in extracted.iterdir()
                   if entry.is_dir() and not entry.name.startswith(".")]
    except OSError:
        return extracted
    if len(subdirs) == 1 and _looks_like_pack(subdirs[0]):
        return subdirs[0]
    return extracted


def _safe_extract(archive, target):
    """Extract an archive, skipping entries that would escape ``target``."""
    target = target.resolve()
    for info in archive.infolist():
        if info.filename.endswith("/"):
            continue
        destination = (target / info.filename).resolve()
        try:
            destination.relative_to(target)
        except ValueError:
            continue                      # zip-slip: refuse the entry
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as source, open(destination, "wb") as out:
            shutil.copyfileobj(source, out)


def _ensure_extracted(zip_path):
    """Extract ``zip_path`` into ``.extracted/<stem>`` and return that folder.

    Re-extracts only when the archive's size or modification time changed, so
    the per-frame discovery path stays cheap while edited packs still refresh.
    """
    zip_path = Path(zip_path)
    stat = zip_path.stat()
    stamp = f"{stat.st_size}:{stat.st_mtime_ns}"
    target = zip_path.parent / EXTRACT_DIR / zip_path.stem
    marker = target / MARKER
    try:
        if (marker.is_file()
                and marker.read_text(encoding="utf-8").strip() == stamp):
            return target
    except OSError:
        pass
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)
    with ZipFile(zip_path) as archive:
        _safe_extract(archive, target)
    marker.write_text(stamp, encoding="utf-8")
    return target


def discover(root):
    """List usable shaderpacks under ``root`` in deterministic order.

    Both plain folders and ``.zip`` archives (the Modrinth/CurseForge
    distribution format) are discovered; archives are extracted into the
    hidden ``.extracted`` folder first.  A folder and an archive with the same
    name both appear; selection by name activates the first match.
    """
    root = Path(root)
    if not root.is_dir():
        return []
    packs = []
    for entry in sorted(root.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
        if entry.name.startswith("."):
            continue
        if entry.is_file() and entry.suffix.lower() == ".zip":
            try:
                pack_dir = _resolve_pack_dir(_ensure_extracted(entry))
            except (OSError, BadZipFile, ValueError):
                continue
            name = entry.stem
        else:
            pack_dir, name = entry, entry.name
        info = classify(pack_dir)
        if info is None:
            continue
        type_, description = info
        packs.append(ShaderPack(name=name, path=pack_dir, type=type_,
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


__all__ = ["NATIVE", "OPTIFINE", "TERRAIN_STAGES", "MANIFEST", "EXTRACT_DIR",
           "ShaderPack", "classify", "discover", "terrain_sources"]