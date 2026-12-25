"""Minecraft-style recipe matching.

A recipe result is independent of how large the ingredient stacks are: putting
64 logs into the grid still yields one craft (4 planks), exactly like Minecraft.

Two recipe families are supported, mirroring the vanilla recipe data:

* **shapeless** — the sorted multiset of ingredients decides the result, so
  placement inside the grid is irrelevant;
* **shaped** — the ingredient layout matters.  A pattern is matched against the
  grid trimmed to the bounding box of its filled cells, so a 2x2 recipe works at
  any offset inside the 3x3 table (and a 2x3 door recipe needs the full table).
"""

from math import isqrt

# Shapeless recipes: (sorted ingredient tuple) -> (result name, result count)
SHAPELESS_RECIPES = {
    ("log_oak",): ("planks_oak", 4),
    ("log_birch",): ("planks_oak", 4),
    ("log_acacia",): ("planks_oak", 4),
    ("planks_oak",) * 4: ("crafting_table", 1),
    ("planks_oak",) * 8: ("chest", 1),
    ("glass", "glass", "glass"): ("glass_bottle", 3),
    # Vanilla stone-mixing recipe (diorite + cobblestone -> 2 andesite).
    ("cobblestone", "diorite"): ("andesite", 2),
    # Compact 2x2 adaptation recipes use ingredients available in this engine.
    ("ancient_debris", "diamond_ore", "diamond_ore", "lamp"): ("mach_drive", 1),
    ("feather", "iron_ore", "log_oak"): ("capture_net", 1),
    ("book_and_quill", "feather"): ("envelope_letter_and_quill", 1),
    ("planks_oak", "planks_oak"): ("envelope_address_tag", 2),
    ("planks_oak", "planks_oak", "planks_oak"): ("envelope_package", 1),
    ("iron_ore", "planks_oak", "planks_oak", "planks_oak"): ("envelope_mailbox", 1),
}

# Shaped recipes taken from the vanilla recipe data: (pattern, key) -> result.
# Pattern rows use the recipe JSON layout; each symbol maps through ``key`` and
# a space means the cell must stay empty.
SHAPED_RECIPES = (
    # 6 planks in a 2-wide, 3-tall column yield 3 doors.
    ((("##", "##", "##"), {"#": "planks_oak"}), ("oak_door", 3)),
    # 2x2 stone -> 4 stone bricks; 2x2 of a stone -> 4 polished variant.
    ((("##", "##"), {"#": "stone"}), ("stone_bricks", 4)),
    ((("SS", "SS"), {"S": "andesite"}), ("polished_andesite", 4)),
    ((("SS", "SS"), {"S": "diorite"}), ("polished_diorite", 4)),
    ((("SS", "SS"), {"S": "granite"}), ("polished_granite", 4)),
)
MOD_RECIPE_RESULTS = frozenset((
    "mach_drive", "capture_net", "envelope_letter_and_quill",
    "envelope_address_tag", "envelope_package", "envelope_mailbox",
))


def recipe_enabled(scene, result):
    return (result not in MOD_RECIPE_RESULTS or result in getattr(scene,'inventory_textures',{})
            or result in getattr(scene,'block',{}))


def _ingredient_key(objects, numbers):
    ingredients = []
    for index, name in enumerate(objects):
        count = 0
        if index < len(numbers):
            try:
                count = int(numbers[index])
            except (TypeError, ValueError):
                count = 0
        if name and count > 0:
            ingredients.append(str(name))
    return tuple(sorted(ingredients))


def _grid_size(slot_count):
    """Side length of a square crafting grid, or ``None`` when ragged."""
    side = isqrt(slot_count)
    return side if side > 0 and side * side == slot_count else None


def _match_shaped(names):
    """Return ``[result, count]`` for a shaped recipe, else ``None``.

    ``names`` is the flat, row-major grid.  Its filled cells are trimmed to the
    bounding box and compared against every pattern, so a recipe matches at any
    offset and stack sizes are ignored (only the ingredient per cell matters).
    """
    size = _grid_size(len(names))
    if size is None:
        return None
    grid = [names[row * size:row * size + size] for row in range(size)]
    rows = [r for r in range(size) if any(grid[r])]
    if not rows:
        return None
    cols = [c for c in range(size) if any(grid[r][c] for r in range(size))]
    height, width = len(rows), len(cols)
    for (pattern, key), (result, count) in SHAPED_RECIPES:
        if len(pattern) != height or any(len(row) != width for row in pattern):
            continue
        matched = True
        for r in range(height):
            row = grid[rows[r]]
            for c in range(width):
                symbol = pattern[r][c]
                cell = row[cols[c]]
                if symbol == " ":
                    if cell:
                        matched = False
                        break
                elif cell != key.get(symbol, ""):
                    matched = False
                    break
            if not matched:
                break
        if matched:
            return [result, count]
    return None


def getCraftingItem(objects, tableType=False, numbers=None):
    """Return ``[name, count]`` for the recipe formed by ``objects``.

    ``objects`` is a flat list of slot contents and ``numbers`` the matching
    stack sizes.  Shaped recipes are tried first because they depend on
    placement; otherwise matching is shapeless and placement does not matter.
    """
    if not isinstance(objects, (list, tuple)):
        return ["", 0]

    if numbers is None:
        numbers = [1] * len(objects)

    shaped = _match_shaped(list(objects))
    if shaped is not None:
        return shaped

    key = _ingredient_key(objects, numbers)
    if not key:
        return ["", 0]

    recipe = SHAPELESS_RECIPES.get(key)
    if recipe is None:
        return ["", 0]

    name, count = recipe
    return [name, count]
