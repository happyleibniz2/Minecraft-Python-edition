"""Capture-net items, metadata stack handling and logical item registration."""

from mods.naturalist.runtime import strict_headless
from mods.naturalist.species import EGG_ITEMS, GROUNDED, LOOT_ITEMS, SPECIES


CAPTURE_NET = "capture_net"
CAUGHT_ENTITY = "caught_entity"
CAUGHT_METADATA_KEY = "naturalist"

# These source item icons are copied with attribution.  The generic caught
# stack intentionally reuses the net icon; metadata identifies its passenger.
ITEM_TEXTURES = {name: name + ".png" for name in sorted(LOOT_ITEMS | EGG_ITEMS)}
ITEM_TEXTURES["snail_shell"] = "snail_shell.png"  # copied from the brown shell variant
ITEM_TEXTURES[CAPTURE_NET] = "capture_net.png"
ITEM_TEXTURES[CAUGHT_ENTITY] = "capture_net.png"


def register_logical_items():
    """Register non-block semantics without decoding icons (safe headless)."""
    from game import Items

    Items.register_item(CAPTURE_NET, 1)
    Items.register_item(CAUGHT_ENTITY, 1)
    # Vanilla drops also need non-block semantics in this engine's compact item
    # registry; their icons are already owned by the base game.
    Items.register_item("feather", 64)
    Items.register_item("egg", 16)
    for name in sorted(LOOT_ITEMS):
        Items.register_item(name, 64)
    for name in sorted(EGG_ITEMS):
        Items.register_item(name, 16)
    for species_id in SPECIES:
        Items.register_item(species_id + "_spawn_egg", 64)


def register_visual_items(api):
    """Decode/register item icons in normal interactive mode only."""
    if strict_headless():
        return
    for name in (CAPTURE_NET, CAUGHT_ENTITY, *sorted(LOOT_ITEMS), *sorted(EGG_ITEMS)):
        filename = ITEM_TEXTURES.get(name)
        if filename:
            stack_size = 1 if name in (CAPTURE_NET, CAUGHT_ENTITY) else (16 if name in EGG_ITEMS else 64)
            api.register_item(name, api.get_asset_path("assets/item/" + filename), stack_size)


def _stack_valid(stack, expected):
    return (isinstance(stack, list) and len(stack) >= 2 and stack[0] == expected
            and isinstance(stack[1], int) and stack[1] > 0)


def _capturable(entity):
    if entity is None or getattr(entity, "is_dead", False):
        return False
    species = SPECIES.get(getattr(entity, "entity_id", ""))
    return bool(species and species.capturable
                and entity.width <= 1.4 and entity.height <= 1.5)


def capture_entity(scene, player, stack, entity):
    """Replace a held net with one metadata-capable caught-entity stack."""
    del player
    if not _stack_valid(stack, CAPTURE_NET) or not _capturable(entity):
        return False
    species = SPECIES[entity.entity_id]
    metadata = {
        "species": species.entity_id,
        "hp": float(entity.hp),
        "variant": entity.variant,
        "return_item": CAPTURE_NET,
        "version": 1,
    }
    # Suppress death loot: capture is removal from the world, not killing.
    entity._suppress_drops = True
    entity.die()
    stack[:] = [CAUGHT_ENTITY, 1, metadata]
    return True


def _caught_data(stack):
    if not _stack_valid(stack, CAUGHT_ENTITY) or len(stack) < 3:
        return None
    metadata = stack[2]
    if not isinstance(metadata, dict):
        return None
    data = metadata.get(CAUGHT_METADATA_KEY, metadata)
    if not isinstance(data, dict) or data.get("species") not in SPECIES:
        return None
    return data


def release_entity(scene, player, stack, placement=None):
    """Spawn the stored species and restore its hp/variant at the use position."""
    data = _caught_data(stack)
    if data is None or not hasattr(scene, "spawn_entity_by_id"):
        return False
    species = SPECIES[data["species"]]
    if isinstance(placement, (tuple, list)) and len(placement) == 3:
        position = list(placement)
        if species.movement == GROUNDED:
            position[1] += 1.75
    elif player is not None and hasattr(player, "position"):
        position = list(player.position)
    else:
        return False
    released = scene.spawn_entity_by_id(species.entity_id, position)
    if released is None:
        return False
    try:
        released.hp = max(0.1, min(released.max_hp, float(data.get("hp", species.hp))))
    except (TypeError, ValueError):
        released.hp = species.hp
    if data.get("variant") in species.variants:
        released.variant = data["variant"]

    if stack[1] == 1 and data.get("return_item") == CAPTURE_NET:
        stack[:] = [CAPTURE_NET, 1]
    elif stack[1] > 1:
        stack[1] -= 1
    else:
        stack[:] = ["", 0]
    return True


def item_used(scene, player, stack, slot, block, placement, entity):
    """Handle the engine's item-use event and return true when it is consumed.

    ``slot``, ``block`` and ``placement`` are supplied by the engine.  Capture
    targets ``entity``; caught stacks use ``placement`` or the player's feet.
    """
    del slot, block
    if _stack_valid(stack, CAPTURE_NET):
        return capture_entity(scene, player, stack, entity)
    if _stack_valid(stack, CAUGHT_ENTITY):
        return release_entity(scene, player, stack, placement)
    return False


__all__ = [
    "CAPTURE_NET", "CAUGHT_ENTITY", "capture_entity", "item_used",
    "register_logical_items", "register_visual_items", "release_entity",
]
