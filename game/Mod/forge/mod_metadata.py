"""Metadata-only mod discovery.

Discovery never imports or executes a mod.  Directory mods may use ``mod.json``;
legacy Python mods are inspected with :mod:`ast` and ``literal_eval`` only.
"""

import ast
import json
import os
import zipfile
from dataclasses import dataclass


MAX_MANIFEST_SIZE = 64 * 1024
MAX_ID_LENGTH = 64
MAX_TEXT_LENGTH = 4096


@dataclass(frozen=True)
class ModInfo:
    mod_id: str
    name: str
    version: str
    author: str
    description: str
    dependencies: tuple = ()
    conflicts: tuple = ()
    permissions: tuple = ()
    documentation: str = ""
    source: str = ""
    entry: str = "mod.py"
    lazy: bool = False
    auto_unload: bool = False
    sandbox: bool = False
    enabled_by_default: bool = True
    error: str = ""

    @property
    def valid(self):
        return not self.error


def source_key(path):
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def normalize_mod_id(value):
    value = str(value).strip().lower()
    if not value or len(value) > MAX_ID_LENGTH:
        raise ValueError("Mod id must contain 1 to 64 characters")
    if not all(character.isalnum() or character in "_-" for character in value):
        raise ValueError("Mod id may only contain letters, numbers, '_' and '-'")
    return value


def fallback_mod_id(path):
    filename = os.path.basename(path)
    raw = (os.path.basename(os.path.dirname(path))
           if filename == "mod.py" else os.path.splitext(filename)[0])
    normalized = "".join(
        character if character.isalnum() or character in "_-" else "_"
        for character in raw.lower()
    ).strip("_-")
    return normalized or "unnamed_mod"


def _text(manifest, key, default="", maximum=MAX_TEXT_LENGTH):
    value = manifest.get(key, default)
    if not isinstance(value, str):
        raise TypeError(f"{key} must be a string")
    value = value.strip()
    if len(value) > maximum:
        raise ValueError(f"{key} is too long")
    return value


def _identifiers(manifest, key):
    values = manifest.get(key, ())
    if isinstance(values, str):
        values = (values,)
    if not isinstance(values, (list, tuple)):
        raise TypeError(f"{key} must be a list")
    if len(values) > 128:
        raise ValueError(f"{key} contains too many entries")
    if not all(isinstance(value, str) for value in values):
        raise TypeError(f"{key} entries must be strings")
    return tuple(dict.fromkeys(normalize_mod_id(value) for value in values))


def _permissions(manifest):
    values = manifest.get("permissions", ())
    if not isinstance(values, (list, tuple)):
        raise TypeError("permissions must be a list")
    if len(values) > 64 or not all(isinstance(value, str) for value in values):
        raise TypeError("permissions entries must be strings")
    result = []
    for value in values:
        value = value.strip().lower()
        if not value or len(value) > 64:
            raise ValueError("Invalid permission name")
        result.append(value)
    return tuple(dict.fromkeys(result))


def _boolean(manifest, key, default=False):
    value = manifest.get(key, default)
    if not isinstance(value, bool):
        raise TypeError(f"{key} must be a boolean")
    return value


def info_from_manifest(manifest, source, fallback_id=None):
    if not isinstance(manifest, dict):
        raise TypeError("Mod metadata must be an object")
    mod_id = normalize_mod_id(manifest.get("id", fallback_id or ""))
    version = _text(manifest, "version", "0.0.0", 64) or "0.0.0"
    name = _text(manifest, "name", mod_id.replace("_", " ").title(), 128)
    documentation = _text(
        manifest, "documentation", _text(manifest, "docs", "", 1024), 1024,
    )
    entry = _text(manifest, "entry", "mod.py", 512)
    return ModInfo(
        mod_id=mod_id,
        name=name or mod_id,
        version=version,
        author=_text(manifest, "author", "Unknown", 256) or "Unknown",
        description=_text(manifest, "description", "No description provided."),
        dependencies=_identifiers(manifest, "dependencies"),
        conflicts=_identifiers(manifest, "conflicts"),
        permissions=_permissions(manifest),
        documentation=documentation,
        source=os.path.abspath(os.fspath(source)),
        entry=entry,
        lazy=_boolean(manifest, "lazy"),
        auto_unload=_boolean(manifest, "auto_unload"),
        sandbox=_boolean(manifest, "sandbox"),
        enabled_by_default=_boolean(manifest, "enabled_by_default", True),
    )


def _read_json(path):
    if os.path.getsize(path) > MAX_MANIFEST_SIZE:
        raise ValueError("mod.json is too large")
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _legacy_manifest(path):
    with open(path, "r", encoding="utf-8") as handle:
        source = handle.read(MAX_MANIFEST_SIZE * 4 + 1)
    if len(source) > MAX_MANIFEST_SIZE * 4:
        raise ValueError("Legacy mod source is too large for metadata inspection")
    tree = ast.parse(source, filename=path)
    for node in tree.body:
        targets = ()
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = (node.target,)
        if any(isinstance(target, ast.Name) and target.id == "MOD_INFO"
               for target in targets):
            value = ast.literal_eval(node.value)
            if not isinstance(value, dict):
                raise TypeError("MOD_INFO must be a dictionary")
            return value
    return {}


def invalid_info(path, error):
    mod_id = fallback_mod_id(path)
    return ModInfo(
        mod_id=mod_id,
        name=mod_id.replace("_", " ").title(),
        version="unknown",
        author="Unknown",
        description="Metadata could not be read.",
        source=os.path.abspath(os.fspath(path)),
        error=f"{type(error).__name__}: {error}",
    )


def read_mod_info(path):
    """Read one mod's metadata without importing its Python entry point."""
    path = os.path.abspath(os.fspath(path))
    try:
        if path.lower().endswith(".mcpymod"):
            with zipfile.ZipFile(path) as archive:
                manifest_info = archive.getinfo("mod.json")
                if manifest_info.file_size > MAX_MANIFEST_SIZE:
                    raise ValueError("mod.json is too large")
                with archive.open(manifest_info) as handle:
                    raw = handle.read(MAX_MANIFEST_SIZE + 1)
                if len(raw) > MAX_MANIFEST_SIZE:
                    raise ValueError("mod.json is too large")
                manifest = json.loads(raw.decode("utf-8"))
                if isinstance(manifest, dict) and "entry" not in manifest:
                    manifest = dict(manifest)
                    names = set(archive.namelist())
                    manifest["entry"] = "mod.py" if "mod.py" in names else "__init__.py"
            return info_from_manifest(manifest, path, fallback_mod_id(path))

        manifest_path = (os.path.join(os.path.dirname(path), "mod.json")
                         if os.path.basename(path) == "mod.py" else None)
        if manifest_path and os.path.isfile(manifest_path):
            manifest = _read_json(manifest_path)
        else:
            manifest = _legacy_manifest(path)
        return info_from_manifest(manifest, path, fallback_mod_id(path))
    except Exception as error:
        return invalid_info(path, error)


def discover_mods(mods_path):
    """Return all immediate mod candidates in deterministic path order."""
    mods_path = os.path.abspath(os.fspath(mods_path))
    if not os.path.isdir(mods_path):
        return []
    candidates = []
    for entry in sorted(os.listdir(mods_path)):
        if entry.startswith("_"):
            continue
        path = os.path.join(mods_path, entry)
        if os.path.isfile(path) and entry.endswith((".py", ".mcpymod")):
            candidates.append(path)
        elif os.path.isdir(path) and os.path.isfile(os.path.join(path, "mod.py")):
            candidates.append(os.path.join(path, "mod.py"))
    return [read_mod_info(path) for path in candidates]


__all__ = [
    "ModInfo", "discover_mods", "fallback_mod_id", "info_from_manifest",
    "invalid_info", "normalize_mod_id", "read_mod_info", "source_key",
]
