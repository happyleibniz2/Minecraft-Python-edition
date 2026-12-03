"""Unofficial Genshin character mob mod with self-contained local FBX assets."""

import hashlib
from functools import partial
from pathlib import Path
import re
import unicodedata

import pyglet

pyglet.options["shadow_window"] = False
pyglet.options["audio"] = ("silent",)

MOD_INFO = {
    "id": "genshin_characters",
    "version": "1.0.0",
    "dependencies": (),
}

ASSET_ROOT = Path(__file__).resolve().parent / "assets" / "Characters"

# Preserved byte-for-byte with the other assets, but the source file itself is
# truncated (Assimp: FBX block offset out of range). Do not register a mob that
# can only fail when spawned. Replace the FBX and remove this entry to enable it.
INVALID_MODELS = {
    "Xiangling/New Year's Cheer/NPC_Avatar_Girl_Pole_XianglingCostumeWinter.fbx",
}


def _slug(value):
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", value.lower())).strip("_")


def _entity_id(relative_path):
    parts = relative_path.parts
    identity = [parts[0]]
    identity.extend(part for part in parts[1:-1] if part.lower() != "default")
    entity_id = "genshin_" + "_".join(_slug(part) for part in identity if _slug(part))
    if len(entity_id) <= 64:
        return entity_id
    digest = hashlib.sha1(str(relative_path).encode("utf-8")).hexdigest()[:8]
    return entity_id[:55].rstrip("_") + "_" + digest


def _height(relative_path):
    filename = relative_path.name.lower()
    if "paimon" in filename:
        return 1.0
    if "avatar_loli" in filename:
        return 1.25
    return 1.8


def discover_character_models(root=ASSET_ROOT):
    """Return ``(entity_id, filename, height)`` for every copied FBX variant."""
    root = Path(root)
    definitions = []
    used = set()
    if not root.is_dir():
        return definitions
    for path in sorted(root.rglob("*"), key=lambda item: str(item).lower()):
        if not path.is_file() or path.suffix.lower() != ".fbx":
            continue
        relative = path.relative_to(root)
        if relative.as_posix() in INVALID_MODELS:
            continue
        entity_id = _entity_id(relative)
        if entity_id in used:
            digest = hashlib.sha1(str(relative).encode("utf-8")).hexdigest()[:8]
            entity_id = entity_id[:55].rstrip("_") + "_" + digest
        used.add(entity_id)
        definitions.append((entity_id, str(path.resolve()), _height(relative)))
    return definitions


def _egg_colors(entity_id):
    digest = hashlib.sha256(entity_id.encode("ascii")).digest()
    # Keep generated spawn eggs bright and distinct without looking at any of
    # the copyrighted texture assets.
    primary = (0x404040 + digest[0] * 0x10101) & 0xFFFFFF
    secondary = (0x303030 + digest[1] * 0x10101) & 0xFFFFFF
    return primary, secondary


def pre_init(api):
    from game.entity.FBXMob import FBXMob

    definitions = discover_character_models()
    for entity_id, filename, height in definitions:
        factory = partial(
            FBXMob,
            model_path=filename,
            entity_id=entity_id,
            target_height=height,
        )
        api.register_entity(entity_id, factory)
        # The strict headless harness must not open even the game's spawn-egg
        # images. Normal interactive mode gets one egg for every variant.
        if not pyglet.options["headless"]:
            primary, secondary = _egg_colors(entity_id)
            api.register_spawn_egg(entity_id, primary, secondary)
    print(
        f"GenshinCharacters: registered {len(definitions)} FBX mob variants; "
        f"skipped {len(INVALID_MODELS)} corrupt source model"
    )
